"""
Docker-based Isolated Sandbox Executor
AI Career Preparation Agent
"""

import logging
import os
import re
import shutil
import subprocess
import tempfile
import uuid
from typing import Any, Dict, List, Optional

from ...core.config import get_runtime_setting
from .base_executor import SandboxExecutor
from .io_runner import run_bounded_subprocess
from .models import (
    SUPPORTED_LANGUAGES,
    ExecutionJob,
    ExecutionResult,
    ExecutionStatus,
    SingleTestResult,
    TestCase,
)

logger = logging.getLogger("sandbox.docker")

_SAFE_IMAGE_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._/:@-]{0,127}$")


class DockerSandboxExecutor(SandboxExecutor):
    """
    Executes untrusted user code inside a disposable, unprivileged Docker container.
    Enforces:
    - Network isolation (--network none)
    - Read-only root filesystem (--read-only) + bounded noexec/nosuid tmpfs
    - Non-root user (--user 1000:1000)
    - Dropped Linux capabilities (--cap-drop ALL) & no-new-privileges
    - Strict CPU, memory, swap, PID, and ulimit caps
    - Incremental bounded stdout/stderr streaming
    - Guaranteed container termination & removal on timeout/failure
    - No host secrets, DB files, application source, or docker.sock mounts
    """

    def __init__(self, image: Optional[str] = None):
        configured = image or str(get_runtime_setting("SANDBOX_DOCKER_IMAGE", "SANDBOX_DOCKER_IMAGE") or "python:3.11-slim")
        self.image = configured if _SAFE_IMAGE_RE.match(configured) else "python:3.11-slim"
        self._available: Optional[bool] = None
        self._last_check_ts: float = 0.0

    def _availability_ttl(self) -> float:
        try:
            return max(1.0, float(get_runtime_setting("SANDBOX_DOCKER_AVAILABILITY_TTL_SECONDS", "SANDBOX_DOCKER_AVAILABILITY_TTL_SECONDS") or 10.0))
        except (TypeError, ValueError):
            return 10.0

    def is_available(self) -> bool:
        """Checks whether Docker CLI is installed, daemon is reachable, and image is present (TTL cached)."""
        import time

        now = time.time()
        if self._available is not None and (now - self._last_check_ts) < self._availability_ttl():
            return self._available

        self._last_check_ts = now
        docker_bin = shutil.which("docker")
        if not docker_bin:
            self._available = False
            return False

        try:
            res = subprocess.run(
                [docker_bin, "info"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=3,
            )
            if res.returncode != 0:
                self._available = False
                return False

            img_res = subprocess.run(
                [docker_bin, "image", "inspect", self.image],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=3,
            )
            self._available = img_res.returncode == 0
        except Exception as exc:
            logger.debug("Docker availability check failed: %s", type(exc).__name__)
            self._available = False

        return self._available

    def get_capabilities(self) -> Dict[str, Any]:
        available = self.is_available()
        return {
            "executor_type": "docker",
            "available": available,
            "image": self.image,
            "isolation": "container",
            "network_disabled": True,
            "read_only_root": True,
            "non_root_user": True,
            "cap_drop_all": True,
            "no_new_privileges": True,
            "cgroups_enforced": True,
            "output_bounded_streaming": True,
            "supported_languages": sorted(SUPPORTED_LANGUAGES),
            "status_message": "Docker container sandbox active" if available else "Docker daemon not available on host",
        }

    def _force_remove_container(self, docker_bin: str, container_name: str) -> None:
        try:
            subprocess.run(
                [docker_bin, "rm", "-f", container_name],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
                check=False,
            )
        except Exception:
            pass

    @staticmethod
    def _build_harness_source() -> str:
        return (
            "import sys\n"
            "input_text = sys.stdin.read()\n"
            "trimmed = input_text.strip()\n"
            "executed = False\n"
            "try:\n"
            "    import solution\n"
            "    if ';' in trimmed or '\\n' in trimmed or trimmed.startswith('print(') or '=' in trimmed:\n"
            "        exec(trimmed, solution.__dict__)\n"
            "        executed = True\n"
            "    elif trimmed:\n"
            "        val = eval(trimmed, solution.__dict__)\n"
            "        print(val if val is not None else 'None')\n"
            "        executed = True\n"
            "except (SyntaxError, NameError):\n"
            "    executed = False\n"
            "except Exception:\n"
            "    import traceback\n"
            "    traceback.print_exc()\n"
            "    sys.exit(1)\n"
            "if not executed:\n"
            "    import subprocess\n"
            "    p = subprocess.run([sys.executable, '-I', '-u', 'solution.py'], input=input_text, text=True, capture_output=True)\n"
            "    sys.stdout.write(p.stdout)\n"
            "    sys.stderr.write(p.stderr)\n"
            "    sys.exit(p.returncode)\n"
        )

    def _build_docker_cmd(
        self,
        docker_bin: str,
        container_name: str,
        temp_dir: str,
        entry_script: str,
        job: ExecutionJob,
    ) -> list[str]:
        limits = job.limits
        fsize_bytes = limits.tmpfs_size_mb * 1024 * 1024
        return [
            docker_bin, "run",
            "--name", container_name,
            "-i",
            "--rm",
            "--network", "none",
            "--ipc", "none",
            f"--memory={limits.memory_limit_mb}m",
            f"--memory-swap={limits.memory_limit_mb}m",
            f"--cpus={limits.cpu_quota:.2f}",
            f"--pids-limit={limits.pids_limit}",
            "--ulimit", f"fsize={fsize_bytes}:{fsize_bytes}",
            "--ulimit", "nofile=64:64",
            "--read-only",
            "--tmpfs", f"/tmp:rw,noexec,nosuid,nodev,size={limits.tmpfs_size_mb}m",
            "--user", "1000:1000",
            "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges:true",
            "-v", f"{temp_dir}:/workspace:ro",
            "-w", "/workspace",
            "-e", "PYTHONUNBUFFERED=1",
            "-e", "PYTHONDONTWRITEBYTECODE=1",
            "-e", "HOME=/tmp",
            "-e", "TMPDIR=/tmp",
            self.image,
            "python", "-u", entry_script,
        ]

    def execute(
        self,
        job: ExecutionJob,
        test_cases: Optional[List[TestCase]] = None,
    ) -> ExecutionResult:
        if job.language.lower().strip() not in SUPPORTED_LANGUAGES:
            return ExecutionResult(
                job_id=job.id,
                status=ExecutionStatus.RUNTIME_ERROR,
                error_message="Unsupported programming language. Only Python 3 is supported.",
                executor_type="docker",
            )

        if len(job.code.encode("utf-8")) > job.limits.max_input_bytes:
            return ExecutionResult(
                job_id=job.id,
                status=ExecutionStatus.SECURITY_VIOLATION,
                error_message=f"Input code size exceeds maximum limit of {job.limits.max_input_bytes} bytes.",
                executor_type="docker",
            )

        if not self.is_available():
            return ExecutionResult(
                job_id=job.id,
                status=ExecutionStatus.SANDBOX_ERROR,
                error_message="Docker sandbox executor is not available on this host.",
                executor_type="docker",
            )

        temp_dir = tempfile.mkdtemp(prefix="docker_sandbox_")
        docker_bin = shutil.which("docker") or "docker"

        try:
            # Ensure temp directory is readable by unprivileged container user 1000:1000
            try:
                os.chmod(temp_dir, 0o755)
            except Exception:
                pass

            script_path = os.path.join(temp_dir, "solution.py")
            with open(script_path, "w", encoding="utf-8") as f:
                f.write(job.code)
            try:
                os.chmod(script_path, 0o644)
            except Exception:
                pass

            timeout_sec = float(job.limits.cpu_timeout_seconds)
            total_timeout_sec = float(job.limits.total_timeout_seconds)
            max_bytes = int(job.limits.max_output_bytes)
            max_total_bytes = int(job.limits.max_total_output_bytes)
            mem_mb = int(job.limits.memory_limit_mb)

            if not test_cases:
                container_name = f"sandbox_{job.id[:12]}_{uuid.uuid4().hex[:6]}"
                cmd = self._build_docker_cmd(docker_bin, container_name, temp_dir, "solution.py", job)
                try:
                    exit_code, stdout_out, stderr_out, timed_out, output_exceeded, elapsed_ms = run_bounded_subprocess(
                        cmd,
                        timeout_seconds=timeout_sec + 2.0,
                        max_stdout_bytes=max_bytes,
                        max_stderr_bytes=max_bytes,
                        on_abort=lambda cn=container_name: self._force_remove_container(docker_bin, cn),
                    )
                finally:
                    self._force_remove_container(docker_bin, container_name)

                if timed_out:
                    return ExecutionResult(
                        job_id=job.id,
                        status=ExecutionStatus.TIME_LIMIT_EXCEEDED,
                        exit_code=124,
                        stdout=stdout_out,
                        stderr=f"Execution timed out after {timeout_sec} seconds (Time Limit Exceeded).",
                        execution_time_ms=round(timeout_sec * 1000, 2),
                        executor_type="docker",
                    )
                if output_exceeded:
                    return ExecutionResult(
                        job_id=job.id,
                        status=ExecutionStatus.OUTPUT_LIMIT_EXCEEDED,
                        exit_code=125,
                        stdout=stdout_out,
                        stderr=f"Output size exceeded limit of {max_bytes} bytes.",
                        execution_time_ms=elapsed_ms,
                        executor_type="docker",
                    )
                if exit_code == 0:
                    status = ExecutionStatus.PASSED
                elif exit_code == 137:
                    status = ExecutionStatus.MEMORY_LIMIT_EXCEEDED
                    stderr_out = f"Memory limit of {mem_mb}MB exceeded (OOM killed)."
                else:
                    status = ExecutionStatus.RUNTIME_ERROR

                return ExecutionResult(
                    job_id=job.id,
                    status=status,
                    exit_code=exit_code,
                    stdout=stdout_out,
                    stderr=stderr_out,
                    execution_time_ms=elapsed_ms,
                    total_tests=1,
                    passed_tests=1 if status == ExecutionStatus.PASSED else 0,
                    executor_type="docker",
                )

            # Test-case evaluation with aggregate limits & hidden test protection
            if len(test_cases) > job.limits.max_test_cases:
                return ExecutionResult(
                    job_id=job.id,
                    status=ExecutionStatus.SECURITY_VIOLATION,
                    error_message=f"Number of test cases exceeds maximum allowed limit ({job.limits.max_test_cases}).",
                    executor_type="docker",
                )

            harness_path = os.path.join(temp_dir, "harness.py")
            with open(harness_path, "w", encoding="utf-8") as f:
                f.write(self._build_harness_source())
            try:
                os.chmod(harness_path, 0o644)
            except Exception:
                pass

            total_tests = len(test_cases)
            passed_tests = 0
            test_results: List[SingleTestResult] = []
            overall_status = ExecutionStatus.PASSED
            total_elapsed_ms = 0.0
            total_output_bytes = 0

            for idx, tc in enumerate(test_cases, start=1):
                remaining_sec = total_timeout_sec - (total_elapsed_ms / 1000.0)
                if remaining_sec <= 0:
                    overall_status = ExecutionStatus.TIME_LIMIT_EXCEEDED
                    test_results.append(SingleTestResult(
                        test_index=idx,
                        passed=False,
                        is_hidden=tc.is_hidden,
                        input_display="[Hidden Input]" if tc.is_hidden else tc.input_data,
                        expected_display="[Hidden]" if tc.is_hidden else tc.expected_output.strip(),
                        actual_output="[Hidden]" if tc.is_hidden else "",
                        error="Aggregate execution time limit exceeded.",
                        time_ms=0.0,
                    ))
                    break

                expected_out = tc.expected_output.strip()
                per_case_timeout = min(timeout_sec + 2.0, remaining_sec + 1.0)
                remaining_output = max(256, max_total_bytes - total_output_bytes)
                stream_cap = min(max_bytes, remaining_output)
                container_name = f"sandbox_{job.id[:12]}_{idx}_{uuid.uuid4().hex[:6]}"
                cmd = self._build_docker_cmd(docker_bin, container_name, temp_dir, "harness.py", job)

                try:
                    exit_code, stdout_out, stderr_out, timed_out, output_exceeded, elapsed_ms = run_bounded_subprocess(
                        cmd,
                        input_data=tc.input_data,
                        timeout_seconds=per_case_timeout,
                        max_stdout_bytes=stream_cap,
                        max_stderr_bytes=stream_cap,
                        on_abort=lambda cn=container_name: self._force_remove_container(docker_bin, cn),
                    )
                finally:
                    self._force_remove_container(docker_bin, container_name)

                total_elapsed_ms += elapsed_ms
                total_output_bytes += len(stdout_out.encode("utf-8", errors="replace")) + len(stderr_out.encode("utf-8", errors="replace"))

                if timed_out:
                    overall_status = ExecutionStatus.TIME_LIMIT_EXCEEDED
                    test_results.append(SingleTestResult(
                        test_index=idx,
                        passed=False,
                        is_hidden=tc.is_hidden,
                        input_display="[Hidden Input]" if tc.is_hidden else tc.input_data,
                        expected_display="[Hidden]" if tc.is_hidden else expected_out,
                        actual_output="[Hidden]" if tc.is_hidden else "",
                        error=f"Timeout after {timeout_sec}s",
                        time_ms=round(timeout_sec * 1000, 2),
                    ))
                    break

                if output_exceeded or total_output_bytes > max_total_bytes:
                    overall_status = ExecutionStatus.OUTPUT_LIMIT_EXCEEDED
                    test_results.append(SingleTestResult(
                        test_index=idx,
                        passed=False,
                        is_hidden=tc.is_hidden,
                        input_display="[Hidden Input]" if tc.is_hidden else tc.input_data,
                        expected_display="[Hidden]" if tc.is_hidden else expected_out,
                        actual_output="[Hidden]" if tc.is_hidden else "",
                        error="Output size limit exceeded.",
                        time_ms=elapsed_ms,
                    ))
                    break

                actual_out = stdout_out.strip()
                hidden_actual = "[Hidden]" if tc.is_hidden else actual_out

                if exit_code == 137:
                    overall_status = ExecutionStatus.MEMORY_LIMIT_EXCEEDED
                    test_results.append(SingleTestResult(
                        test_index=idx,
                        passed=False,
                        is_hidden=tc.is_hidden,
                        input_display="[Hidden Input]" if tc.is_hidden else tc.input_data,
                        expected_display="[Hidden]" if tc.is_hidden else expected_out,
                        actual_output=hidden_actual,
                        error=f"Memory limit of {mem_mb}MB exceeded (OOM killed).",
                        time_ms=elapsed_ms,
                    ))
                    break
                elif exit_code != 0:
                    overall_status = ExecutionStatus.RUNTIME_ERROR
                    test_results.append(SingleTestResult(
                        test_index=idx,
                        passed=False,
                        is_hidden=tc.is_hidden,
                        input_display="[Hidden Input]" if tc.is_hidden else tc.input_data,
                        expected_display="[Hidden]" if tc.is_hidden else expected_out,
                        actual_output=hidden_actual,
                        error="[Runtime error on hidden test]" if tc.is_hidden else (stderr_out.strip() or f"Container exited with code {exit_code}"),
                        time_ms=elapsed_ms,
                    ))
                elif actual_out == expected_out:
                    passed_tests += 1
                    test_results.append(SingleTestResult(
                        test_index=idx,
                        passed=True,
                        is_hidden=tc.is_hidden,
                        input_display="[Hidden Input]" if tc.is_hidden else tc.input_data,
                        expected_display="[Hidden]" if tc.is_hidden else expected_out,
                        actual_output=hidden_actual,
                        time_ms=elapsed_ms,
                    ))
                else:
                    if overall_status == ExecutionStatus.PASSED:
                        overall_status = ExecutionStatus.FAILED
                    test_results.append(SingleTestResult(
                        test_index=idx,
                        passed=False,
                        is_hidden=tc.is_hidden,
                        input_display="[Hidden Input]" if tc.is_hidden else tc.input_data,
                        expected_display="[Hidden]" if tc.is_hidden else expected_out,
                        actual_output="[Output Mismatch]" if tc.is_hidden else actual_out,
                        error="Output did not match expected result",
                        time_ms=elapsed_ms,
                    ))

            return ExecutionResult(
                job_id=job.id,
                status=overall_status,
                execution_time_ms=round(total_elapsed_ms, 2),
                total_tests=total_tests,
                passed_tests=passed_tests,
                test_results=test_results,
                executor_type="docker",
            )

        except Exception as exc:
            logger.exception("Docker execution exception on job %s: %s", job.id, type(exc).__name__)
            return ExecutionResult(
                job_id=job.id,
                status=ExecutionStatus.SANDBOX_ERROR,
                error_message="Sandbox execution failed due to an internal error.",
                executor_type="docker",
            )
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)
