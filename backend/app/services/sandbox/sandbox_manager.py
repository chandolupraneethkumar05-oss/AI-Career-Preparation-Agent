"""
Sandbox Manager and Job Coordinator
AI Career Preparation Agent
"""

import logging
import threading
import uuid
from collections import OrderedDict
from typing import Any, Dict, List, Optional

from ...core.config import get_runtime_setting, is_runtime_production
from .base_executor import SandboxExecutor
from .docker_executor import DockerSandboxExecutor
from .models import (
    SUPPORTED_LANGUAGES,
    ExecutionJob,
    ExecutionLimits,
    ExecutionResult,
    ExecutionStatus,
    TestCase,
)
from .process_executor import ProcessSandboxExecutor

logger = logging.getLogger("sandbox.manager")

MAX_STORED_JOBS = 1000


class SandboxManager:
    """
    Coordinates code execution requests, enforces Docker isolation in production
    (failing closed whenever Docker is unavailable), and manages bounded job history.
    """

    def __init__(self):
        self.docker_executor = DockerSandboxExecutor()
        self.process_executor = ProcessSandboxExecutor()
        self._lock = threading.Lock()
        self._jobs: OrderedDict[str, ExecutionJob] = OrderedDict()
        self._results: OrderedDict[str, ExecutionResult] = OrderedDict()

    def _effective_default_mode(self) -> str:
        if is_runtime_production():
            return "docker"
        configured = str(get_runtime_setting("SANDBOX_DEFAULT_EXECUTOR", "SANDBOX_DEFAULT_EXECUTOR") or "process").strip().lower()
        return configured if configured in ("docker", "container", "process") else "docker"

    def get_system_capabilities(self) -> Dict[str, Any]:
        """Inspects execution backends and returns host capability telemetry."""
        docker_caps = self.docker_executor.get_capabilities()
        process_caps = self.process_executor.get_capabilities()
        is_prod = is_runtime_production()

        if is_prod:
            default_exec = "docker"
        else:
            configured = self._effective_default_mode()
            if configured in ("docker", "container") and docker_caps["available"]:
                default_exec = "docker"
            elif configured == "process" and process_caps["available"]:
                default_exec = "process"
            elif docker_caps["available"]:
                default_exec = "docker"
            elif process_caps["available"]:
                default_exec = "process"
            else:
                default_exec = "docker"

        return {
            "default_executor": default_exec,
            "production_docker_required": is_prod,
            "supported_languages": sorted(SUPPORTED_LANGUAGES),
            "docker": docker_caps,
            "process": process_caps,
        }

    def get_executor(self, preferred_mode: Optional[str] = None) -> SandboxExecutor:
        """
        Selects appropriate sandbox executor enforcing strict fail-closed semantics:
        - In production, ONLY Docker is permitted. If Docker is unavailable, raise RuntimeError.
        - When Docker is explicitly requested, NEVER fall back to process execution.
        - Process execution is permitted ONLY in non-production when explicitly enabled.
        """
        is_prod = is_runtime_production()
        requested = (preferred_mode or "").strip().lower() if preferred_mode else ""

        if is_prod:
            if requested == "process":
                raise RuntimeError(
                    "Host process execution is strictly prohibited in production. Docker container isolation is mandatory."
                )
            if self.docker_executor.is_available():
                return self.docker_executor
            raise RuntimeError(
                "Docker container sandbox is mandatory in production, but the Docker daemon is unavailable. "
                "Host execution is not permitted (failing closed)."
            )

        mode = requested or self._effective_default_mode()

        if mode in ("docker", "container"):
            if self.docker_executor.is_available():
                return self.docker_executor
            raise RuntimeError(
                "Docker container sandbox was requested, but the Docker daemon is unreachable or not installed. "
                "Host execution is not permitted when container isolation is requested."
            )

        if mode == "process":
            if self.process_executor.is_available():
                return self.process_executor
            raise RuntimeError(
                "Local process sandbox is disabled by configuration. Enable ENABLE_LOCAL_PROCESS_SANDBOX in development "
                "or use Docker container isolation."
            )

        raise RuntimeError(f"Unsupported sandbox executor mode: '{mode}'.")

    def create_job(
        self,
        user_id: str,
        code: str,
        challenge_id: Optional[str] = None,
        language: str = "python",
        limits: Optional[ExecutionLimits] = None,
    ) -> ExecutionJob:
        """Instantiates a new ExecutionJob with bounded default resource limits."""
        job_id = f"job_{uuid.uuid4().hex[:12]}"
        effective_limits = limits or ExecutionLimits(
            max_test_cases=int(get_runtime_setting("SANDBOX_MAX_TEST_CASES", "SANDBOX_MAX_TEST_CASES") or 25),
            total_timeout_seconds=float(get_runtime_setting("SANDBOX_MAX_TOTAL_TIMEOUT_SECONDS", "SANDBOX_MAX_TOTAL_TIMEOUT_SECONDS") or 15.0),
            max_total_output_bytes=int(get_runtime_setting("SANDBOX_MAX_TOTAL_OUTPUT_BYTES", "SANDBOX_MAX_TOTAL_OUTPUT_BYTES") or 131072),
        )
        job = ExecutionJob(
            id=job_id,
            user_id=user_id,
            challenge_id=challenge_id,
            language=(language or "python").strip().lower(),
            code=code,
            status=ExecutionStatus.PENDING,
            limits=effective_limits,
        )
        with self._lock:
            self._jobs[job_id] = job
            while len(self._jobs) > MAX_STORED_JOBS:
                old_id, _ = self._jobs.popitem(last=False)
                self._results.pop(old_id, None)
        return job

    def run_job(
        self,
        job: ExecutionJob,
        test_cases: Optional[List[TestCase]] = None,
        preferred_mode: Optional[str] = None,
    ) -> ExecutionResult:
        """Synchronously executes the job and stores the result."""
        job.status = ExecutionStatus.RUNNING
        try:
            executor = self.get_executor(preferred_mode)
        except RuntimeError as mode_err:
            res = ExecutionResult(
                job_id=job.id,
                status=ExecutionStatus.SANDBOX_ERROR,
                error_message=str(mode_err),
                executor_type="docker" if (is_runtime_production() or (preferred_mode or "").lower() in ("docker", "container")) else "process",
            )
            job.status = res.status
            with self._lock:
                self._results[job.id] = res
            return res

        try:
            result = executor.execute(job, test_cases=test_cases)
            job.status = result.status
            with self._lock:
                self._results[job.id] = result
            return result
        except Exception as exc:
            logger.exception("Sandbox execution error on job %s: %s", job.id, type(exc).__name__)
            res = ExecutionResult(
                job_id=job.id,
                status=ExecutionStatus.SANDBOX_ERROR,
                error_message="Sandbox execution failed due to an internal error.",
                executor_type="unknown",
            )
            job.status = ExecutionStatus.SANDBOX_ERROR
            with self._lock:
                self._results[job.id] = res
            return res

    def get_job(self, job_id: str) -> Optional[ExecutionJob]:
        with self._lock:
            return self._jobs.get(job_id)

    def get_result(self, job_id: str) -> Optional[ExecutionResult]:
        with self._lock:
            return self._results.get(job_id)


# Global singleton instance
default_sandbox_manager = SandboxManager()
