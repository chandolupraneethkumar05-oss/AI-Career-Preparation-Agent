"""
Shared Bounded Subprocess Execution Utilities
AI Career Preparation Agent

Streams stdout/stderr incrementally while enforcing hard byte ceilings and
terminating the entire process tree (or container) on timeout/output excess.
"""

import os
import signal
import subprocess
import threading
import time
from typing import Callable, Optional, Tuple


def terminate_process_tree(proc: subprocess.Popen) -> None:
    """Terminates a subprocess and all of its descendant child processes."""
    if proc.poll() is not None:
        return
    try:
        if os.name == "nt":
            # Kill full process tree on Windows
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=3,
                check=False,
            )
        else:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def run_bounded_subprocess(
    cmd: list[str],
    *,
    cwd: Optional[str] = None,
    env: Optional[dict[str, str]] = None,
    input_data: Optional[str] = None,
    timeout_seconds: float = 2.0,
    max_stdout_bytes: int = 65536,
    max_stderr_bytes: int = 65536,
    on_abort: Optional[Callable[[], None]] = None,
) -> Tuple[int, str, str, bool, bool, float]:
    """
    Executes a command while streaming stdout and stderr in bounded chunks.
    Immediately terminates the entire process group (and invokes `on_abort`, e.g.
    `docker rm -f <container>`) if execution exceeds `timeout_seconds` or either
    stream exceeds its byte limit.

    Returns:
        (exit_code, stdout_text, stderr_text, timed_out, output_exceeded, elapsed_ms)
    """
    popen_kwargs = {
        "stdin": subprocess.PIPE if input_data is not None else subprocess.DEVNULL,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "cwd": cwd,
        "env": env,
        "bufsize": 0,
    }
    if os.name == "nt":
        popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        popen_kwargs["start_new_session"] = True

    start_time = time.perf_counter()
    proc = subprocess.Popen(cmd, **popen_kwargs)

    stdout_buf = bytearray()
    stderr_buf = bytearray()
    output_exceeded_event = threading.Event()
    timed_out_event = threading.Event()

    def _read_stream(stream, target_buf: bytearray, limit: int):
        try:
            while True:
                chunk = stream.read(4096)
                if not chunk:
                    break
                remaining = limit - len(target_buf)
                if remaining > 0:
                    target_buf.extend(chunk[:remaining])
                if len(chunk) > max(0, remaining):
                    output_exceeded_event.set()
                    if on_abort:
                        try:
                            on_abort()
                        except Exception:
                            pass
                    terminate_process_tree(proc)
                    break
        except Exception:
            pass
        finally:
            try:
                stream.close()
            except Exception:
                pass

    def _write_stdin():
        if input_data is None or proc.stdin is None:
            return
        try:
            payload = input_data.encode("utf-8", errors="replace")
            proc.stdin.write(payload)
            proc.stdin.flush()
        except Exception:
            pass
        finally:
            try:
                proc.stdin.close()
            except Exception:
                pass

    t_out = threading.Thread(target=_read_stream, args=(proc.stdout, stdout_buf, max_stdout_bytes), daemon=True)
    t_err = threading.Thread(target=_read_stream, args=(proc.stderr, stderr_buf, max_stderr_bytes), daemon=True)
    t_out.start()
    t_err.start()

    t_in = None
    if input_data is not None:
        t_in = threading.Thread(target=_write_stdin, daemon=True)
        t_in.start()

    try:
        proc.wait(timeout=max(0.05, timeout_seconds))
    except subprocess.TimeoutExpired:
        timed_out_event.set()
        if on_abort:
            try:
                on_abort()
            except Exception:
                pass
        terminate_process_tree(proc)
        try:
            proc.wait(timeout=2.0)
        except Exception:
            pass

    if t_in is not None:
        t_in.join(timeout=1.0)
    t_out.join(timeout=1.0)
    t_err.join(timeout=1.0)

    elapsed_ms = round((time.perf_counter() - start_time) * 1000, 2)
    exit_code = proc.returncode if proc.returncode is not None else (124 if timed_out_event.is_set() else -1)
    stdout_text = stdout_buf.decode("utf-8", errors="replace")
    stderr_text = stderr_buf.decode("utf-8", errors="replace")
    return (
        exit_code,
        stdout_text,
        stderr_text,
        timed_out_event.is_set(),
        output_exceeded_event.is_set(),
        elapsed_ms,
    )
