package jobs

import (
	"errors"
	"os"
	"path/filepath"
	"sync"
	"testing"
	"time"
)

func TestCircuitBreakerTransitionsAndConcurrency(t *testing.T) {
	now := time.Date(2026, 1, 1, 0, 0, 0, 0, time.UTC)
	var clockMu sync.Mutex
	clock := func() time.Time {
		clockMu.Lock()
		defer clockMu.Unlock()
		return now
	}
	advance := func(d time.Duration) {
		clockMu.Lock()
		now = now.Add(d)
		clockMu.Unlock()
	}

	cb, err := NewCircuitBreaker("upstream", 2, 10*time.Second, 1, clock)
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	boom := errors.New("boom")

	if err := cb.Call(func() error { return boom }); !errors.Is(err, boom) {
		t.Fatalf("expected boom, got %v", err)
	}
	if cb.State() != StateClosed || cb.ConsecutiveFailures() != 1 {
		t.Fatalf("unexpected state after 1 failure: %+v", cb.Snapshot())
	}

	if err := cb.Call(func() error { return boom }); !errors.Is(err, boom) {
		t.Fatalf("expected boom, got %v", err)
	}
	if cb.State() != StateOpen {
		t.Fatalf("expected StateOpen, got %s", cb.State())
	}

	// Open breaker rejects immediately.
	if err := cb.Call(func() error { return nil }); !errors.Is(err, ErrCircuitOpen) {
		t.Fatalf("expected ErrCircuitOpen, got %v", err)
	}

	// After cooldown, half-open probe succeeds and closes breaker.
	advance(10 * time.Second)
	if cb.State() != StateHalfOpen {
		t.Fatalf("expected StateHalfOpen, got %s", cb.State())
	}
	if err := cb.Call(func() error { return nil }); err != nil {
		t.Fatalf("expected half-open probe success, got %v", err)
	}
	if cb.State() != StateClosed || cb.ConsecutiveFailures() != 0 {
		t.Fatalf("expected StateClosed after recovery, got %+v", cb.Snapshot())
	}

	// Concurrency safety check under -race.
	var wg sync.WaitGroup
	for range 16 {
		wg.Add(1)
		go func() {
			defer wg.Done()
			_ = cb.Call(func() error { return nil })
			_ = cb.Snapshot()
		}()
	}
	wg.Wait()
}

func TestAtomicWriteFile(t *testing.T) {
	dir := t.TempDir()
	target := filepath.Join(dir, "nested", "state.json")
	if err := AtomicWriteFile(target, []byte(`{"ok":true}`), 0o644, true); err != nil {
		t.Fatalf("AtomicWriteFile failed: %v", err)
	}
	data, err := os.ReadFile(target)
	if err != nil {
		t.Fatalf("read written file: %v", err)
	}
	if string(data) != `{"ok":true}` {
		t.Fatalf("unexpected content: %q", string(data))
	}
	entries, err := os.ReadDir(filepath.Dir(target))
	if err != nil {
		t.Fatalf("readdir: %v", err)
	}
	if len(entries) != 1 {
		t.Fatalf("expected no leftover temp files, got %d entries", len(entries))
	}
}

func TestCircuitBreakerStaleEpochIsolation(t *testing.T) {
	now := time.Date(2026, 1, 1, 0, 0, 0, 0, time.UTC)
	var clockMu sync.Mutex
	clock := func() time.Time {
		clockMu.Lock()
		defer clockMu.Unlock()
		return now
	}
	advance := func(d time.Duration) {
		clockMu.Lock()
		now = now.Add(d)
		clockMu.Unlock()
	}

	// Sequence A: stale failure admitted before Reset() must not corrupt post-reset epoch.
	cb, err := NewCircuitBreaker("reset-fence", 1, 30*time.Second, 1, clock)
	if err != nil {
		t.Fatalf("NewCircuitBreaker: %v", err)
	}
	entered := make(chan struct{})
	proceed := make(chan struct{})
	done := make(chan error, 1)
	go func() {
		done <- cb.Call(func() error {
			close(entered)
			<-proceed
			return errors.New("stale fail")
		})
	}()
	<-entered
	cb.Reset()
	close(proceed)
	if callErr := <-done; callErr == nil {
		t.Fatalf("expected stale failure error to propagate")
	}
	if cb.State() != StateClosed || cb.ConsecutiveFailures() != 0 {
		t.Fatalf("stale pre-reset failure corrupted state: %+v", cb.Snapshot())
	}
	if callErr := cb.Call(func() error { return nil }); callErr != nil {
		t.Fatalf("fresh post-reset call should succeed, got %v", callErr)
	}

	// Sequence B: stale closed-epoch success must not close an open breaker.
	cb2, err := NewCircuitBreaker("open-fence", 2, 30*time.Second, 1, clock)
	if err != nil {
		t.Fatalf("NewCircuitBreaker: %v", err)
	}
	slowEntered := make(chan struct{})
	slowRelease := make(chan struct{})
	slowDone := make(chan error, 1)
	go func() {
		slowDone <- cb2.Call(func() error {
			close(slowEntered)
			<-slowRelease
			return nil
		})
	}()
	<-slowEntered
	for range 2 {
		_ = cb2.Call(func() error { return errors.New("trip") })
	}
	if cb2.State() != StateOpen {
		t.Fatalf("expected StateOpen, got %s", cb2.State())
	}
	close(slowRelease)
	if callErr := <-slowDone; callErr != nil {
		t.Fatalf("expected slow call to return nil, got %v", callErr)
	}
	if cb2.State() != StateOpen {
		t.Fatalf("stale success prematurely closed open breaker: %+v", cb2.Snapshot())
	}
	if callErr := cb2.Call(func() error { return nil }); !errors.Is(callErr, ErrCircuitOpen) {
		t.Fatalf("expected ErrCircuitOpen during cooldown, got %v", callErr)
	}

	// Sequence C: stale half-open epoch-1 probe must not close epoch-2 half-open.
	cb3, err := NewCircuitBreaker("halfopen-fence", 1, 5*time.Second, 2, clock)
	if err != nil {
		t.Fatalf("NewCircuitBreaker: %v", err)
	}
	_ = cb3.Call(func() error { return errors.New("trip") })
	advance(5 * time.Second)
	p1In := make(chan struct{})
	p1Go := make(chan struct{})
	p1Done := make(chan error, 1)
	go func() {
		p1Done <- cb3.Call(func() error {
			close(p1In)
			<-p1Go
			return nil
		})
	}()
	<-p1In
	// Second probe fails -> re-opens.
	_ = cb3.Call(func() error { return errors.New("probe-fail") })
	if cb3.State() != StateOpen {
		t.Fatalf("expected StateOpen, got %s", cb3.State())
	}
	advance(5 * time.Second)
	if cb3.State() != StateHalfOpen {
		t.Fatalf("expected StateHalfOpen epoch 2, got %s", cb3.State())
	}
	close(p1Go)
	if callErr := <-p1Done; callErr != nil {
		t.Fatalf("expected stale epoch-1 probe to return nil, got %v", callErr)
	}
	if cb3.State() != StateHalfOpen {
		t.Fatalf("stale epoch-1 probe closed epoch-2 half-open: %+v", cb3.Snapshot())
	}
}

func TestCircuitBreakerHalfOpenPanicReleasesProbeSlot(t *testing.T) {
	now := time.Date(2026, 1, 1, 0, 0, 0, 0, time.UTC)
	var clockMu sync.Mutex
	clock := func() time.Time {
		clockMu.Lock()
		defer clockMu.Unlock()
		return now
	}
	advance := func(d time.Duration) {
		clockMu.Lock()
		now = now.Add(d)
		clockMu.Unlock()
	}

	callAndRecover := func(cb *CircuitBreaker, fn func() error) (panicked bool, err error) {
		defer func() {
			if r := recover(); r != nil {
				panicked = true
			}
		}()
		return false, cb.Call(fn)
	}

	// Single-slot breaker: panic in half_open must release slot and propagate panic.
	cb, err := NewCircuitBreaker("panic-single", 1, 5*time.Second, 1, clock)
	if err != nil {
		t.Fatalf("NewCircuitBreaker: %v", err)
	}
	_ = cb.Call(func() error { return errors.New("trip") })
	advance(5 * time.Second)
	if cb.State() != StateHalfOpen {
		t.Fatalf("expected StateHalfOpen, got %s", cb.State())
	}

	panicked, _ := callAndRecover(cb, func() error { panic("handler boom") })
	if !panicked {
		t.Fatalf("expected panic to propagate")
	}
	if cb.State() != StateHalfOpen {
		t.Fatalf("expected StateHalfOpen after aborted probe, got %s", cb.State())
	}
	if callErr := cb.Call(func() error { return nil }); callErr != nil {
		t.Fatalf("expected next healthy probe to succeed after panic slot release, got %v", callErr)
	}
	if cb.State() != StateClosed {
		t.Fatalf("expected StateClosed after recovery, got %s", cb.State())
	}

	// Multi-slot breaker: K panics must not leak slots.
	cb2, err := NewCircuitBreaker("panic-multi", 1, 5*time.Second, 2, clock)
	if err != nil {
		t.Fatalf("NewCircuitBreaker: %v", err)
	}
	_ = cb2.Call(func() error { return errors.New("trip") })
	advance(5 * time.Second)
	for range 4 {
		p, _ := callAndRecover(cb2, func() error { panic("boom") })
		if !p {
			t.Fatalf("expected panic")
		}
	}
	if callErr := cb2.Call(func() error { return nil }); callErr != nil {
		t.Fatalf("expected healthy call after multi-panic recovery, got %v", callErr)
	}
	if cb2.State() != StateClosed {
		t.Fatalf("expected StateClosed, got %s", cb2.State())
	}
}
