"""Typed exception hierarchy for Norma."""

from __future__ import annotations


class NormaError(Exception):
    """Base error for all Norma infrastructure failures."""


class UnsupportedCapabilityError(NormaError):
    """Raised when a caller invokes an operation unsupported by the backend."""

    def __init__(self, backend: str, capability: str, detail: str = "") -> None:
        self.backend = backend
        self.capability = capability
        suffix = f": {detail}" if detail else ""
        super().__init__(f"Backend '{backend}' does not support '{capability}'{suffix}")


class BackendNotFoundError(NormaError):
    """Raised when no registered backend or entry point matches a scheme."""


class MigrationError(NormaError):
    """Raised when schema migration execution or validation fails."""


class SchemaChecksumMismatchError(MigrationError):
    """Raised when an already-applied migration differs from the current definition."""


class VectorValidationError(NormaError):
    """Raised when a vector payload fails finiteness, length, or norm invariants."""


class VectorModelMismatchError(VectorValidationError):
    """Raised when query model identity does not match the target vector generation."""


class VectorDimensionError(VectorValidationError):
    """Raised when vector dimensions do not match the target vector generation."""


class QueryBudgetExceededError(NormaError):
    """Raised when a bounded query or scan exceeds its configured deadline or row limit."""


class SyncConflictError(NormaError):
    """Raised when an incremental sync detects a conflicting or regressed watermark."""


class ProviderError(NormaError):
    """Raised when an LLM or embedding provider call fails."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        retryable: bool = False,
        response: object | None = None,
    ) -> None:
        self.status_code = status_code
        self.retryable = retryable
        self.response = response
        super().__init__(message)


class RateLimitError(ProviderError):
    """Raised when an upstream provider signals throttling or rate limiting."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = 429,
        response: object | None = None,
    ) -> None:
        super().__init__(message, status_code=status_code, retryable=True, response=response)


class GuardrailViolationError(NormaError):
    """Raised when a runtime or MCP guardrail rejects an unsafe operation."""


class BlobCorruptionError(NormaError):
    """Raised when stored blob bytes fail SHA-256 content verification."""


class EnvelopeError(NormaError):
    """Raised when a versioned offline envelope has an unknown version or tampered hash."""


class LockAcquisitionError(NormaError):
    """Raised when an advisory lock cannot be acquired within its configured timeout."""


class CircuitOpenError(NormaError):
    """Raised when a call is rejected because its circuit breaker is currently open."""
