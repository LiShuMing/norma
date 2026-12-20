//! Typed error hierarchy for `norma-core`.

use std::fmt;
use std::io;

/// Unified error type returned by `norma-core` primitives.
#[derive(Debug)]
pub enum NormaError {
    /// A vector failed dimension, finiteness, or positive-norm invariants.
    VectorValidation(String),
    /// A contract payload violated schema or JSON parsing constraints.
    ContractValidation(String),
    /// A security or SSRF guardrail blocked an unsafe input.
    GuardrailViolation(String),
    /// A call was rejected because its circuit breaker is open.
    CircuitOpen(String),
    /// Stored blob bytes failed SHA-256 content verification.
    BlobCorruption(String),
    /// A versioned offline envelope failed schema or payload SHA-256 checks.
    Envelope(String),
    /// A caller passed an invalid parameter or malformed URL.
    InvalidInput(String),
    /// Filesystem I/O failure during atomic persistence.
    Io(io::Error),
}

/// Convenience result alias using [`NormaError`].
pub type Result<T> = std::result::Result<T, NormaError>;

impl fmt::Display for NormaError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::VectorValidation(msg) => write!(f, "vector validation error: {msg}"),
            Self::ContractValidation(msg) => write!(f, "contract validation error: {msg}"),
            Self::GuardrailViolation(msg) => write!(f, "guardrail violation: {msg}"),
            Self::CircuitOpen(msg) => write!(f, "circuit open: {msg}"),
            Self::BlobCorruption(msg) => write!(f, "blob corruption error: {msg}"),
            Self::Envelope(msg) => write!(f, "envelope error: {msg}"),
            Self::InvalidInput(msg) => write!(f, "invalid input: {msg}"),
            Self::Io(err) => write!(f, "io error: {err}"),
        }
    }
}

impl std::error::Error for NormaError {
    fn source(&self) -> Option<&(dyn std::error::Error + 'static)> {
        match self {
            Self::Io(err) => Some(err),
            _ => None,
        }
    }
}

impl From<io::Error> for NormaError {
    fn from(value: io::Error) -> Self {
        Self::Io(value)
    }
}
