//! Regression tests for CircuitBreaker (Bugs 1, 2, 18, 27) and atomic_write_bytes (Bug 10).

use std::fs;
use std::panic::{catch_unwind, AssertUnwindSafe};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Barrier};
use std::thread;
use std::time::Duration;

use norma_core::jobs::{atomic_write_bytes, BreakerState, CallError, CircuitBreaker};

#[test]
fn breaker_stale_epoch_completions_cannot_corrupt_newer_state() {
    let ticks = Arc::new(AtomicU64::new(0));

    // Sequence A: stale failure admitted before reset() must not corrupt post-reset epoch.
    let cb = Arc::new(
        CircuitBreaker::with_clock("reset-fence", 1, Duration::from_secs(30), 1, {
            let t = Arc::clone(&ticks);
            move || Duration::from_secs(t.load(Ordering::SeqCst))
        })
        .unwrap(),
    );
    let entered = Arc::new(Barrier::new(2));
    let proceed = Arc::new(Barrier::new(2));

    let handle = {
        let cb = Arc::clone(&cb);
        let entered = Arc::clone(&entered);
        let proceed = Arc::clone(&proceed);
        thread::spawn(move || {
            cb.call(|| {
                entered.wait();
                proceed.wait();
                Err::<(), &str>("stale-boom")
            })
        })
    };

    entered.wait();
    cb.reset();
    proceed.wait();
    assert!(matches!(
        handle.join().unwrap(),
        Err(CallError::Operation("stale-boom"))
    ));
    assert_eq!(cb.state(), BreakerState::Closed);
    assert_eq!(cb.consecutive_failures(), 0);
    assert_eq!(cb.call(|| Ok::<i32, &str>(7)).unwrap(), 7);

    // Sequence B: stale closed-epoch success must not prematurely close an open breaker.
    let cb2 = Arc::new(
        CircuitBreaker::with_clock("open-fence", 2, Duration::from_secs(30), 1, {
            let t = Arc::clone(&ticks);
            move || Duration::from_secs(t.load(Ordering::SeqCst))
        })
        .unwrap(),
    );
    let b_in = Arc::new(Barrier::new(2));
    let b_go = Arc::new(Barrier::new(2));
    let slow_handle = {
        let cb2 = Arc::clone(&cb2);
        let b_in = Arc::clone(&b_in);
        let b_go = Arc::clone(&b_go);
        thread::spawn(move || {
            cb2.call(|| {
                b_in.wait();
                b_go.wait();
                Ok::<&str, &str>("late-ok")
            })
        })
    };
    b_in.wait();
    for _ in 0..2 {
        assert!(matches!(
            cb2.call(|| Err::<(), &str>("trip")),
            Err(CallError::Operation("trip"))
        ));
    }
    assert_eq!(cb2.state(), BreakerState::Open);
    b_go.wait();
    assert_eq!(slow_handle.join().unwrap().unwrap(), "late-ok");
    assert_eq!(cb2.state(), BreakerState::Open);
    assert!(matches!(
        cb2.call(|| Ok::<(), &str>(())),
        Err(CallError::CircuitOpen(_))
    ));
}

#[test]
fn breaker_half_open_panic_releases_probe_slot_and_preserves_epoch_isolation() {
    let ticks = Arc::new(AtomicU64::new(0));
    let cb = Arc::new(
        CircuitBreaker::with_clock("panic-single", 1, Duration::from_secs(5), 1, {
            let t = Arc::clone(&ticks);
            move || Duration::from_secs(t.load(Ordering::SeqCst))
        })
        .unwrap(),
    );

    let _ = cb.call(|| Err::<(), &str>("trip"));
    assert_eq!(cb.state(), BreakerState::Open);
    ticks.store(5, Ordering::SeqCst);
    assert_eq!(cb.state(), BreakerState::HalfOpen);

    // Panicking probe caught via catch_unwind must release slot and not wedge breaker.
    let unwound = catch_unwind(AssertUnwindSafe(|| {
        let _ = cb.call(|| -> Result<(), &str> { panic!("probe panicked") });
    }));
    assert!(unwound.is_err());
    assert_eq!(cb.state(), BreakerState::HalfOpen);
    assert_eq!(
        cb.call(|| Ok::<&str, &str>("recovered")).unwrap(),
        "recovered"
    );
    assert_eq!(cb.state(), BreakerState::Closed);

    // Worker thread panic with half_open_max_calls = 2 must not exhaust capacity.
    let cb2 = Arc::new(
        CircuitBreaker::with_clock("panic-multi", 1, Duration::from_secs(5), 2, {
            let t = Arc::clone(&ticks);
            move || Duration::from_secs(t.load(Ordering::SeqCst))
        })
        .unwrap(),
    );
    let _ = cb2.call(|| Err::<(), &str>("trip"));
    ticks.store(10, Ordering::SeqCst);
    for _ in 0..4 {
        let cb_ref = Arc::clone(&cb2);
        let jh = thread::spawn(move || {
            let _ = cb_ref.call(|| -> Result<(), &str> { panic!("worker panic") });
        });
        assert!(jh.join().is_err());
    }
    assert_eq!(cb2.state(), BreakerState::HalfOpen);
    assert_eq!(cb2.call(|| Ok::<i32, &str>(1)).unwrap(), 1);
    assert_eq!(cb2.state(), BreakerState::Closed);
}

#[test]
fn breaker_default_clock_transitions_monotonically() {
    let cb = CircuitBreaker::new("mono-default", 1, Duration::from_millis(20), 1).unwrap();
    let _ = cb.call(|| Err::<(), &str>("trip"));
    assert_eq!(cb.state(), BreakerState::Open);
    thread::sleep(Duration::from_millis(35));
    assert_eq!(cb.state(), BreakerState::HalfOpen);
    assert_eq!(cb.call(|| Ok::<&str, &str>("ok")).unwrap(), "ok");
    assert_eq!(cb.state(), BreakerState::Closed);
}

#[test]
fn atomic_write_bytes_handles_high_concurrency_without_eexist() {
    let dir = std::env::temp_dir().join(format!(
        "norma-rust-atomic-concurrent-{}",
        std::process::id()
    ));
    let _ = fs::remove_dir_all(&dir);
    fs::create_dir_all(&dir).unwrap();

    let writer_count = 48usize;
    let barrier = Arc::new(Barrier::new(writer_count));
    let mut handles = Vec::with_capacity(writer_count);
    for idx in 0..writer_count {
        let dir = dir.clone();
        let barrier = Arc::clone(&barrier);
        handles.push(thread::spawn(move || {
            let target = dir.join(format!("file-{idx}.txt"));
            let payload = format!("payload-{idx}");
            barrier.wait();
            atomic_write_bytes(&target, payload.as_bytes(), false).unwrap();
        }));
    }
    for h in handles {
        h.join().unwrap();
    }
    for idx in 0..writer_count {
        let content = fs::read_to_string(dir.join(format!("file-{idx}.txt"))).unwrap();
        assert_eq!(content, format!("payload-{idx}"));
    }
    let _ = fs::remove_dir_all(&dir);
}
