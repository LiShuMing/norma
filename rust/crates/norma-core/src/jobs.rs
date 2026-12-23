//! Deterministic resilience primitives: three-state [`CircuitBreaker`] and atomic writes.

use std::collections::hash_map::RandomState;
use std::fs::{self, OpenOptions};
use std::hash::{BuildHasher, Hasher};
use std::io::Write;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Mutex, OnceLock};
use std::time::{Duration, Instant};

use crate::error::{NormaError, Result};

static TMP_COUNTER: AtomicU64 = AtomicU64::new(0);
static MONO_ORIGIN: OnceLock<Instant> = OnceLock::new();
const MAX_TEMP_ATTEMPTS: u64 = 64;

/// State of a three-state [`CircuitBreaker`].
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum BreakerState {
    /// Normal traffic flows through.
    Closed,
    /// Calls fail fast until the cooldown expires.
    Open,
    /// Bounded probe traffic tests upstream recovery.
    HalfOpen,
}

/// Point-in-time telemetry snapshot of a [`CircuitBreaker`].
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct BreakerSnapshot {
    /// Logical breaker name.
    pub name: String,
    /// Effective breaker state accounting for recovery cooldown.
    pub state: BreakerState,
    /// Consecutive recorded failure count.
    pub failure_count: usize,
    /// Consecutive failure threshold that opens the breaker.
    pub failure_threshold: usize,
    /// Cooldown duration before transitioning from open to half-open.
    pub recovery_timeout: Duration,
}

#[derive(Debug)]
struct InnerState {
    state: BreakerState,
    consecutive_failures: usize,
    opened_at: Option<Duration>,
    half_open_in_flight: usize,
    epoch: u64,
}

struct HalfOpenProbeGuard<'a, F>
where
    F: Fn() -> Duration,
{
    breaker: &'a CircuitBreaker<F>,
    admitted_epoch: u64,
    is_half_open: bool,
    completed: bool,
}

impl<F> HalfOpenProbeGuard<'_, F>
where
    F: Fn() -> Duration,
{
    fn disarm(&mut self) {
        self.completed = true;
    }
}

impl<F> Drop for HalfOpenProbeGuard<'_, F>
where
    F: Fn() -> Duration,
{
    fn drop(&mut self) {
        if !self.completed && self.is_half_open {
            self.breaker.release_half_open_probe(self.admitted_epoch);
        }
    }
}

/// Thread-safe three-state circuit breaker with an injectable monotonic clock.
pub struct CircuitBreaker<F = fn() -> Duration>
where
    F: Fn() -> Duration,
{
    name: String,
    failure_threshold: usize,
    recovery_timeout: Duration,
    half_open_max_calls: usize,
    clock: F,
    inner: Mutex<InnerState>,
}

fn default_clock() -> Duration {
    MONO_ORIGIN.get_or_init(Instant::now).elapsed()
}

impl CircuitBreaker<fn() -> Duration> {
    /// Construct a [`CircuitBreaker`] backed by a process-wide monotonic clock.
    pub fn new(
        name: impl Into<String>,
        failure_threshold: usize,
        recovery_timeout: Duration,
        half_open_max_calls: usize,
    ) -> Result<Self> {
        Self::with_clock(
            name,
            failure_threshold,
            recovery_timeout,
            half_open_max_calls,
            default_clock,
        )
    }
}

impl<F> CircuitBreaker<F>
where
    F: Fn() -> Duration,
{
    /// Construct a [`CircuitBreaker`] using a custom clock closure for deterministic tests.
    pub fn with_clock(
        name: impl Into<String>,
        failure_threshold: usize,
        recovery_timeout: Duration,
        half_open_max_calls: usize,
        clock: F,
    ) -> Result<Self> {
        if failure_threshold < 1 {
            return Err(NormaError::InvalidInput(
                "failure_threshold must be >= 1".to_string(),
            ));
        }
        if half_open_max_calls < 1 {
            return Err(NormaError::InvalidInput(
                "half_open_max_calls must be >= 1".to_string(),
            ));
        }
        let raw_name = name.into();
        let resolved = if raw_name.is_empty() {
            "default".to_string()
        } else {
            raw_name
        };
        Ok(Self {
            name: resolved,
            failure_threshold,
            recovery_timeout,
            half_open_max_calls,
            clock,
            inner: Mutex::new(InnerState {
                state: BreakerState::Closed,
                consecutive_failures: 0,
                opened_at: None,
                half_open_in_flight: 0,
                epoch: 0,
            }),
        })
    }

    fn maybe_transition_to_half_open(&self, guard: &mut InnerState) {
        if guard.state == BreakerState::Open {
            if let Some(opened_at) = guard.opened_at {
                let elapsed = (self.clock)().saturating_sub(opened_at);
                if elapsed >= self.recovery_timeout {
                    guard.state = BreakerState::HalfOpen;
                    guard.half_open_in_flight = 0;
                    guard.epoch = guard.epoch.wrapping_add(1);
                }
            }
        }
    }

    /// Return the effective current breaker state.
    pub fn state(&self) -> BreakerState {
        let mut guard = self.inner.lock().unwrap_or_else(|e| e.into_inner());
        self.maybe_transition_to_half_open(&mut guard);
        guard.state
    }

    /// Return the current consecutive failure count.
    pub fn consecutive_failures(&self) -> usize {
        let guard = self.inner.lock().unwrap_or_else(|e| e.into_inner());
        guard.consecutive_failures
    }

    /// Return a thread-safe health/telemetry snapshot.
    pub fn snapshot(&self) -> BreakerSnapshot {
        let mut guard = self.inner.lock().unwrap_or_else(|e| e.into_inner());
        self.maybe_transition_to_half_open(&mut guard);
        BreakerSnapshot {
            name: self.name.clone(),
            state: guard.state,
            failure_count: guard.consecutive_failures,
            failure_threshold: self.failure_threshold,
            recovery_timeout: self.recovery_timeout,
        }
    }

    /// Execute `op` guarded by the circuit breaker.
    pub fn call<T, E, Op>(&self, op: Op) -> std::result::Result<T, CallError<E>>
    where
        Op: FnOnce() -> std::result::Result<T, E>,
    {
        let (admitted_epoch, is_half_open) = {
            let mut guard = self.inner.lock().unwrap_or_else(|e| e.into_inner());
            self.maybe_transition_to_half_open(&mut guard);
            match guard.state {
                BreakerState::Open => {
                    return Err(CallError::CircuitOpen(NormaError::CircuitOpen(format!(
                        "circuit breaker '{}' is open",
                        self.name
                    ))));
                }
                BreakerState::HalfOpen => {
                    if guard.half_open_in_flight >= self.half_open_max_calls {
                        return Err(CallError::CircuitOpen(NormaError::CircuitOpen(format!(
                            "circuit breaker '{}' half-open probe capacity exhausted",
                            self.name
                        ))));
                    }
                    guard.half_open_in_flight += 1;
                    (guard.epoch, true)
                }
                BreakerState::Closed => (guard.epoch, false),
            }
        };

        let mut probe_guard = HalfOpenProbeGuard {
            breaker: self,
            admitted_epoch,
            is_half_open,
            completed: false,
        };
        let result = op();
        probe_guard.disarm();

        match result {
            Ok(val) => {
                self.record_success(admitted_epoch);
                Ok(val)
            }
            Err(err) => {
                self.record_failure(admitted_epoch);
                Err(CallError::Operation(err))
            }
        }
    }

    /// Manually reset the breaker to [`BreakerState::Closed`].
    pub fn reset(&self) {
        let mut guard = self.inner.lock().unwrap_or_else(|e| e.into_inner());
        guard.state = BreakerState::Closed;
        guard.consecutive_failures = 0;
        guard.opened_at = None;
        guard.half_open_in_flight = 0;
        guard.epoch = guard.epoch.wrapping_add(1);
    }

    fn release_half_open_probe(&self, admitted_epoch: u64) {
        let mut guard = self.inner.lock().unwrap_or_else(|e| e.into_inner());
        if guard.state == BreakerState::HalfOpen && guard.epoch == admitted_epoch {
            guard.half_open_in_flight = guard.half_open_in_flight.saturating_sub(1);
        }
    }

    fn record_success(&self, admitted_epoch: u64) {
        let mut guard = self.inner.lock().unwrap_or_else(|e| e.into_inner());
        if admitted_epoch != guard.epoch {
            return;
        }
        let was_half_open = guard.state == BreakerState::HalfOpen;
        guard.state = BreakerState::Closed;
        guard.consecutive_failures = 0;
        guard.opened_at = None;
        guard.half_open_in_flight = 0;
        if was_half_open {
            guard.epoch = guard.epoch.wrapping_add(1);
        }
    }

    fn record_failure(&self, admitted_epoch: u64) {
        let mut guard = self.inner.lock().unwrap_or_else(|e| e.into_inner());
        if admitted_epoch != guard.epoch {
            return;
        }
        guard.consecutive_failures += 1;
        if guard.state == BreakerState::HalfOpen
            || guard.consecutive_failures >= self.failure_threshold
        {
            guard.state = BreakerState::Open;
            guard.opened_at = Some((self.clock)());
            guard.half_open_in_flight = 0;
            guard.epoch = guard.epoch.wrapping_add(1);
        }
    }
}

/// Error returned by [`CircuitBreaker::call`], separating open-circuit rejections from operation errors.
#[derive(Debug)]
pub enum CallError<E> {
    /// Call was short-circuited because the breaker is open.
    CircuitOpen(NormaError),
    /// The wrapped operation executed and returned an error.
    Operation(E),
}

fn unique_temp_suffix(pid: u32, seq: u64, attempt: u64) -> String {
    let mut hasher = RandomState::new().build_hasher();
    hasher.write_u32(pid);
    hasher.write_u64(seq);
    hasher.write_u64(attempt);
    let nonce = hasher.finish();
    format!("{pid}-{seq}-{nonce:016x}")
}

/// Write `data` to a sibling temp file, optionally `sync_all`, and atomically rename into `path`.
pub fn atomic_write_bytes(path: impl AsRef<Path>, data: &[u8], fsync: bool) -> Result<PathBuf> {
    let target = path.as_ref().to_path_buf();
    let parent = target.parent().unwrap_or_else(|| Path::new("."));
    fs::create_dir_all(parent)?;

    let pid = std::process::id();
    let mut attempt: u64 = 0;
    let (tmp_path, mut file) = loop {
        let seq = TMP_COUNTER.fetch_add(1, Ordering::Relaxed);
        let suffix = unique_temp_suffix(pid, seq, attempt);
        let candidate = parent.join(format!(".norma-tmp-{suffix}"));
        match OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(&candidate)
        {
            Ok(file) => break (candidate, file),
            Err(err)
                if err.kind() == std::io::ErrorKind::AlreadyExists
                    && attempt + 1 < MAX_TEMP_ATTEMPTS =>
            {
                attempt += 1;
            }
            Err(err) => return Err(NormaError::Io(err)),
        }
    };

    let write_res = (|| -> std::io::Result<()> {
        file.write_all(data)?;
        file.flush()?;
        if fsync {
            file.sync_all()?;
        }
        Ok(())
    })();

    drop(file);
    if let Err(err) = write_res {
        let _ = fs::remove_file(&tmp_path);
        return Err(NormaError::Io(err));
    }

    if let Err(err) = fs::rename(&tmp_path, &target) {
        let _ = fs::remove_file(&tmp_path);
        return Err(NormaError::Io(err));
    }
    Ok(target)
}

/// Atomically write UTF-8 text to `path`.
pub fn atomic_write_text(path: impl AsRef<Path>, text: &str, fsync: bool) -> Result<PathBuf> {
    atomic_write_bytes(path, text.as_bytes(), fsync)
}
