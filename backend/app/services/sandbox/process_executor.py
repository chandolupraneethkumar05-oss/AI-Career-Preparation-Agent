"""
Isolated Process Sandbox Executor (Local Development / Trusted Testing Only)
AI Career Preparation Agent

WARNING: Subprocess execution on the backend host MUST NEVER be enabled in production.
DockerSandboxExecutor is mandatory in production environments.
"""

import logging
import os
import shutil
import sys
import tempfile
from typing import Any, Dict, List, Optional

from ...core.config import _parse_bool, get_runtime_setting, is_runtime_production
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

logger = logging.getLogger("sandbox.process")

# Sensitive environment variables to strictly sanitize from child process
SENSITIVE_ENV_VARS = {
    "GEMINI_API_KEY",
    "DATABASE_URL",
    "SECRET_KEY",
    "JWT_SECRET",
    "JWT_SECRET_KEY",
    "GITHUB_CLIENT_SECRET",
    "TOKEN_ENCRYPTION_KEY",
    "INTERNAL_SCHEDULER_KEY",
    "INTERNAL_SERVICE_KEY",
    "SMTP_PASSWORD",
    "SMTP_USER",
    "SMTP_HOST",
    "EMAIL_FROM",
    "GROQ_API_KEY",
    "GROQ_API_KEY_FALLBACK",
    "OPENAI_API_KEY",
    "NVIDIA_API_KEY",
    "REDIS_URL",
    "AWS_ACCESS_KEY_ID",
    "AWS_SECRET_ACCESS_KEY",
    "GOOGLE_API_KEY",
}


def _build_dev_sandbox_wrapper(script_filename: str, memory_mb: int, cpu_timeout_sec: float, pids_limit: int) -> str:
    """
    Defense-in-depth wrapper for LOCAL DEV process executor only:
    - Applies POSIX RLIMIT_CPU, RLIMIT_AS, RLIMIT_NPROC, RLIMIT_FSIZE where available.
    - Blocks outbound socket connections inside Python runtime.
    - Strips cwd/parent backend directories from sys.path (isolated mode -I also enforced).
    Note: Real OS-level isolation requires DockerSandboxExecutor (mandatory in production).
    """
    cpu_int = max(1, int(cpu_timeout_sec) + 1)
    mem_bytes = max(64, int(memory_mb)) * 1024 * 1024
    return (
        "import os, sys, socket\n"
        "try:\n"
        "    import resource\n"
        f"    resource.setrlimit(resource.RLIMIT_CPU, ({cpu_int}, {cpu_int}))\n"
        f"    resource.setrlimit(resource.RLIMIT_FSIZE, ({16 * 1024 * 1024}, {16 * 1024 * 1024}))\n"
        f"    if hasattr(resource, 'RLIMIT_AS'):\n"
        f"        resource.setrlimit(resource.RLIMIT_AS, ({mem_bytes}, {mem_bytes}))\n"
        # NOTE: Intentionally omit RLIMIT_NPROC in the dev-only process wrapper:
        # on Linux it is enforced UID-wide (not per-process), which breaks child
        # subprocesses on shared runners/CI. Real per-container PID caps (pids_limit)
        # are enforced by DockerSandboxExecutor via cgroups.
        "except Exception:\n"
        "    pass\n"
        "def _blocked_network(*args, **kwargs):\n"
        "    raise PermissionError('Network access is disabled inside the sandbox.')\n"
        "socket.socket = _blocked_network\n"
        "socket.create_connection = _blocked_network\n"
        "workdir = os.path.dirname(os.path.abspath(__file__))\n"
        "sys.path[:] = [p for p in sys.path if p == workdir or 'ai_interview_preparation_agent' not in p.replace('\\\\', '/')]\n"
        "if workdir not in sys.path:\n"
        "    sys.path.insert(0, workdir)\n"
        f"target = os.path.join(workdir, {script_filename!r})\n"
        "with open(target, 'r', encoding='utf-8') as _f:\n"
        "    _code = compile(_f.read(), target, 'exec')\n"
        "__name__ = '__main__'\n"
        "exec(_code, {'__name__': '__main__', '__file__': target})\n"
    )


class ProcessSandboxExecutor(SandboxExecutor):
    """
    Child process sandbox strictly restricted to explicit local development and trusted testing.
    Refuses to run in production environments.
    """

    def is_available(self) -> bool:
        """Enabled ONLY in non-production environments when ENABLE_LOCAL_PROCESS_SANDBOX is true."""
        if is_runtime_production():
            return False
        return _parse_bool(
            get_runtime_setting("ENABLE_LOCAL_PROCESS_SANDBOX", "ENABLE_LOCAL_PROCESS_SANDBOX"),
            default=True,
        )

    def get_capabilities(self) -> Dict[str, Any]:
        available = self.is_available()
        return {
            "executor_type": "process",
            "available": available,
            "dev_only": True,
            "isolation": "subprocess_jail_dev_only",
            "secret_isolation": True,
            "timeout_enforced": True,
            "output_bounded_streaming": True,
            "process_tree_termination": True,
            "network_guard": "python_socket_block_dev_only",
            "supported_languages": sorted(SUPPORTED_LANGUAGES),
            "status_message": (
                "Local development process sandbox active (non-production only)"
                if available
                else "Local process sandbox disabled (Docker sandbox required)"
            ),
        }

    def _build_clean_environment(self, temp_dir: str) -> Dict[str, str]:
        """Builds a minimal sanitized environment stripped of application secrets."""
        clean_env: Dict[str, str] = {}
        allowed_keys = {"SYSTEMROOT", "WINDIR", "PATH", "PATHEXT", "PYTHONHOME", "COMSPEC"}
        for k, v in os.environ.items():
            k_upper = k.upper()
            if k_upper in allowed_keys and k_upper not in SENSITIVE_ENV_VARS:
                clean_env[k] = v

        clean_env["TMP"] = temp_dir
        clean_env["TEMP"] = temp_dir
        clean_env["TMPDIR"] = temp_dir
        clean_env["HOME"] = temp_dir
        clean_env["PYTHONUNBUFFERED"] = "1"
        clean_env["PYTHONDONTWRITEBYTECODE"] = "1"
        clean_env["PYTHONIOENCODING"] = "utf-8"
        clean_env["PYTHONNOUSERSITE"] = "1"
        return clean_env

    def execute(
        self,
        job: ExecutionJob,
        test_cases: Optional[List[TestCase]] = None,
    ) -> ExecutionResult:
        if is_runtime_production() or not self.is_available():
            return ExecutionResult(
                job_id=job.id,
                status=ExecutionStatus.SANDBOX_ERROR,
                error_message="Host process execution is disabled. Docker sandbox isolation is required.",
                executor_type="process",
            )

        if job.language.lower().strip() not in SUPPORTED_LANGUAGES:
            return ExecutionResult(
                job_id=job.id,
                status=ExecutionStatus.RUNTIME_ERROR,
                error_message="Unsupported programming language. Only Python 3 is supported.",
                executor_type="process",
            )

        if len(job.code.encode("utf-8")) > job.limits.max_input_bytes:
            return ExecutionResult(
                job_id=job.id,
                status=ExecutionStatus.SECURITY_VIOLATION,
                error_message=f"Input code size exceeds maximum limit of {job.limits.max_input_bytes} bytes.",
                executor_type="process",
            )

        temp_dir = tempfile.mkdtemp(prefix="proc_sandbox_")
        clean_env = self._build_clean_environment(temp_dir)
        timeout_sec = float(job.limits.cpu_timeout_seconds)
        total_timeout_sec = float(job.limits.total_timeout_seconds)
        max_bytes = int(job.limits.max_output_bytes)
        max_total_bytes = int(job.limits.max_total_output_bytes)

        try:
            script_path = os.path.join(temp_dir, "solution.py")
            with open(script_path, "w", encoding="utf-8") as f:
                f.write(job.code)

            if not test_cases:
                wrapper_path = os.path.join(temp_dir, "_runner.py")
                with open(wrapper_path, "w", encoding="utf-8") as f:
                    f.write(
                        _build_dev_sandbox_wrapper(
                            "solution.py",
                            job.limits.memory_limit_mb,
                            timeout_sec,
                            job.limits.pids_limit,
                        )
                    )

                exit_code, stdout_out, stderr_out, timed_out, output_exceeded, elapsed_ms = run_bounded_subprocess(
                    [sys.executable, "-I", "-u", wrapper_path],
                    cwd=temp_dir,
                    env=clean_env,
                    timeout_seconds=timeout_sec,
                    max_stdout_bytes=max_bytes,
                    max_stderr_bytes=max_bytes,
                )

                if timed_out:
                    return ExecutionResult(
                        job_id=job.id,
                        status=ExecutionStatus.TIME_LIMIT_EXCEEDED,
                        exit_code=124,
                        stdout=stdout_out,
                        stderr=f"Execution timed out after {timeout_sec}s (Time Limit Exceeded). Check for infinite loops.",
                        execution_time_ms=round(timeout_sec * 1000, 2),
                        executor_type="process",
                    )

                if output_exceeded:
                    return ExecutionResult(
                        job_id=job.id,
                        status=ExecutionStatus.OUTPUT_LIMIT_EXCEEDED,
                        exit_code=125,
                        stdout=stdout_out,
                        stderr=f"Output size exceeded limit of {max_bytes} bytes.",
                        execution_time_ms=elapsed_ms,
                        executor_type="process",
                    )

                status = ExecutionStatus.PASSED if exit_code == 0 else ExecutionStatus.RUNTIME_ERROR
                return ExecutionResult(
                    job_id=job.id,
                    status=status,
                    exit_code=exit_code,
                    stdout=stdout_out,
                    stderr=stderr_out,
                    execution_time_ms=elapsed_ms,
                    total_tests=1,
                    passed_tests=1 if status == ExecutionStatus.PASSED else 0,
                    executor_type="process",
                )

            if len(test_cases) > job.limits.max_test_cases:
                return ExecutionResult(
                    job_id=job.id,
                    status=ExecutionStatus.SECURITY_VIOLATION,
                    error_message=f"Number of test cases exceeds maximum allowed limit ({job.limits.max_test_cases}).",
                    executor_type="process",
                )

            total_tests = len(test_cases)
            passed_tests = 0
            test_results: List[SingleTestResult] = []
            overall_status = ExecutionStatus.PASSED
            total_elapsed_ms = 0.0
            total_output_bytes = 0
            accumulated_stdout: List[str] = []
            accumulated_stderr: List[str] = []

            harness_path = os.path.join(temp_dir, "harness.py")
            with open(harness_path, "w", encoding="utf-8") as f:
                f.write(
                    "import os, sys, socket\n"
                    "try:\n"
                    "    import resource\n"
                    f"    resource.setrlimit(resource.RLIMIT_CPU, ({max(1, int(timeout_sec) + 1)}, {max(1, int(timeout_sec) + 1)}))\n"
                    f"    resource.setrlimit(resource.RLIMIT_FSIZE, ({16 * 1024 * 1024}, {16 * 1024 * 1024}))\n"
                    f"    if hasattr(resource, 'RLIMIT_AS'):\n"
                    f"        resource.setrlimit(resource.RLIMIT_AS, ({max(64, int(job.limits.memory_limit_mb)) * 1024 * 1024}, {max(64, int(job.limits.memory_limit_mb)) * 1024 * 1024}))\n"
                    "except Exception:\n"
                    "    pass\n"
                    "def _blocked_network(*args, **kwargs):\n"
                    "    raise PermissionError('Network access is disabled inside the sandbox.')\n"
                    "socket.socket = _blocked_network\n"
                    "socket.create_connection = _blocked_network\n"
                    "workdir = os.path.dirname(os.path.abspath(__file__))\n"
                    "if workdir not in sys.path:\n"
                    "    sys.path.insert(0, workdir)\n"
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
                per_case_timeout = min(timeout_sec, remaining_sec)
                remaining_output = max(256, max_total_bytes - total_output_bytes)
                stream_cap = min(max_bytes, remaining_output)

                exit_code, stdout_out, stderr_out, timed_out, output_exceeded, elapsed_ms = run_bounded_subprocess(
                    [sys.executable, "-I", "-u", harness_path],
                    cwd=temp_dir,
                    env=clean_env,
                    input_data=tc.input_data,
                    timeout_seconds=per_case_timeout,
                    max_stdout_bytes=stream_cap,
                    max_stderr_bytes=stream_cap,
                )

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
                        error=f"Time Limit Exceeded ({timeout_sec}s)",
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
                # Never leak stdout/stderr/actual outputs for hidden test cases
                if not tc.is_hidden:
                    if stdout_out:
                        accumulated_stdout.append(f"[Test {idx}] {stdout_out[:500]}")
                    if stderr_out:
                        accumulated_stderr.append(f"[Test {idx}] {stderr_out[:500]}")

                hidden_actual = "[Hidden]" if tc.is_hidden else actual_out

                if exit_code != 0:
                    overall_status = ExecutionStatus.RUNTIME_ERROR
                    test_results.append(SingleTestResult(
                        test_index=idx,
                        passed=False,
                        is_hidden=tc.is_hidden,
                        input_display="[Hidden Input]" if tc.is_hidden else tc.input_data,
                        expected_display="[Hidden]" if tc.is_hidden else expected_out,
                        actual_output=hidden_actual,
                        error="[Runtime error on hidden test]" if tc.is_hidden else (stderr_out.strip() or f"Process exited with code {exit_code}"),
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
                stdout="\n".join(accumulated_stdout)[:max_bytes],
                stderr="\n".join(accumulated_stderr)[:max_bytes],
                execution_time_ms=round(total_elapsed_ms, 2),
                total_tests=total_tests,
                passed_tests=passed_tests,
                test_results=test_results,
                executor_type="process",
            )

        except Exception as exc:
            logger.exception("Process sandbox exception on job %s: %s", job.id, type(exc).__name__)
            return ExecutionResult(
                job_id=job.id,
                status=ExecutionStatus.SANDBOX_ERROR,
                error_message="Sandbox execution failed due to an internal error.",
                executor_type="process",
            )
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)
