//! Zero-dependency Rust foundation primitives and cross-language contracts for Norma.
//!
//! All modules mirror the semantics of the Python, Go, and TypeScript Norma libraries
//! and validate directly against the shared JSON fixtures under `contracts/fixtures/`.

pub mod blobs;
pub mod contracts;
pub mod error;
pub mod eval;
pub mod jobs;
pub mod json;
pub mod retrieval;
pub mod security;
pub mod web;

pub use error::{NormaError, Result};

/// Lockstep SemVer release version synchronized with repository root `VERSION`.
pub const VERSION: &str = env!("CARGO_PKG_VERSION");
