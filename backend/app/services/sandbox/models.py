"""
Data Models and Enums for Secure Sandbox Execution
AI Career Preparation Agent
"""

from enum import Enum
from typing import List, Optional
from pydantic import BaseModel, Field
from datetime import datetime, timezone


SUPPORTED_LANGUAGES = {"python", "python3", "py"}


class ExecutionStatus(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    PASSED = "PASSED"
    FAILED = "FAILED"
    TIME_LIMIT_EXCEEDED = "TIME_LIMIT_EXCEEDED"
    MEMORY_LIMIT_EXCEEDED = "MEMORY_LIMIT_EXCEEDED"
    RUNTIME_ERROR = "RUNTIME_ERROR"
    COMPILE_ERROR = "COMPILE_ERROR"
    OUTPUT_LIMIT_EXCEEDED = "OUTPUT_LIMIT_EXCEEDED"
    SECURITY_VIOLATION = "SECURITY_VIOLATION"
    SANDBOX_ERROR = "SANDBOX_ERROR"


class TestCase(BaseModel):
    """Hidden server-side test case definition."""
    input_data: str = ""
    expected_output: str = ""
    is_hidden: bool = True
    description: Optional[str] = None


class SingleTestResult(BaseModel):
    """Result for a single test case execution."""
    test_index: int
    passed: bool
    is_hidden: bool
    input_display: str
    expected_display: Optional[str] = None
    actual_output: str = ""
    error: Optional[str] = None
    time_ms: float = 0.0


class ExecutionLimits(BaseModel):
    """Configurable resource limits for sandbox execution."""
    cpu_timeout_seconds: float = Field(default=2.0, gt=0.0, le=10.0)
    total_timeout_seconds: float = Field(default=15.0, gt=0.0, le=30.0)
    memory_limit_mb: int = Field(default=256, ge=32, le=512)
    max_output_bytes: int = Field(default=65536, ge=256, le=262144)  # 64 KB default
    max_total_output_bytes: int = Field(default=131072, ge=1024, le=524288)  # 128 KB aggregate
    max_input_bytes: int = Field(default=65536, ge=1024, le=262144)
    max_test_cases: int = Field(default=25, ge=1, le=50)
    pids_limit: int = Field(default=64, ge=8, le=128)
    cpu_quota: float = Field(default=1.0, gt=0.1, le=2.0)
    tmpfs_size_mb: int = Field(default=64, ge=8, le=128)
    network_enabled: bool = False


class ExecutionJob(BaseModel):
    """Job submitted for execution."""
    id: str
    user_id: str
    challenge_id: Optional[str] = None
    language: str = "python"
    code: str
    status: ExecutionStatus = ExecutionStatus.PENDING
    limits: ExecutionLimits = Field(default_factory=ExecutionLimits)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ExecutionResult(BaseModel):
    """Final output from sandbox execution."""
    job_id: str
    status: ExecutionStatus
    exit_code: int = 0
    stdout: str = ""
    stderr: str = ""
    execution_time_ms: float = 0.0
    memory_used_mb: float = 0.0
    total_tests: int = 0
    passed_tests: int = 0
    test_results: List[SingleTestResult] = Field(default_factory=list)
    error_message: Optional[str] = None
    executor_type: str = "unknown"
    completed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
