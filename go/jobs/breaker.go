// Package jobs provides deterministic resilience primitives including a
// three-state CircuitBreaker and atomic file writes.
package jobs

import (
	"errors"
	"fmt"
	"sync"
	"time"
)

// BreakerState enumerates the states of a CircuitBreaker.
type BreakerState string

const (
	// StateClosed allows normal traffic.
	StateClosed BreakerState = "closed"
	// StateOpen short-circuits calls until the recovery cooldown elapses.
	StateOpen BreakerState = "open"
	// StateHalfOpen allows bounded probe calls to verify upstream recovery.
	StateHalfOpen BreakerState = "half_open"
)

// ErrCircuitOpen is returned when a call is rejected because the circuit breaker is open.
var ErrCircuitOpen = errors.New("circuit breaker is open")

// BreakerSnapshot captures a point-in-time health snapshot of a CircuitBreaker.
type BreakerSnapshot struct {
	Name             string        `json:"name"`
	State            BreakerState  `json:"state"`
	FailureCount     int           `json:"failure_count"`
	FailureThreshold int           `json:"failure_threshold"`
	RecoveryTimeout  time.Duration `json:"recovery_timeout"`
}

// CircuitBreaker is a concurrency-safe three-state circuit breaker.
type CircuitBreaker struct {
	name                string
	failureThreshold    int
	recoveryTimeout     time.Duration
	halfOpenMaxCalls    int
	clock               func() time.Time
	mu                  sync.Mutex
	state               BreakerState
	consecutiveFailures int
	openedAt            time.Time
	hasOpenedAt         bool
	halfOpenInFlight    int
}

// NewCircuitBreaker constructs a CircuitBreaker with validated parameters.
// Passing nil for clock defaults to time.Now.
func NewCircuitBreaker(
	name string,
	failureThreshold int,
	recoveryTimeout time.Duration,
	halfOpenMaxCalls int,
	clock func() time.Time,
) (*CircuitBreaker, error) {
	if failureThreshold < 1 {
		return nil, errors.New("failureThreshold must be >= 1")
	}
	if recoveryTimeout < 0 {
		return nil, errors.New("recoveryTimeout must be >= 0")
	}
	if halfOpenMaxCalls < 1 {
		return nil, errors.New("halfOpenMaxCalls must be >= 1")
	}
	if name == "" {
		name = "default"
	}
	if clock == nil {
		clock = time.Now
	}
	return &CircuitBreaker{
		name:             name,
		failureThreshold: failureThreshold,
		recoveryTimeout:  recoveryTimeout,
		halfOpenMaxCalls: halfOpenMaxCalls,
		clock:            clock,
		state:            StateClosed,
	}, nil
}

// State returns the effective breaker state accounting for recovery cooldown.
func (b *CircuitBreaker) State() BreakerState {
	b.mu.Lock()
	defer b.mu.Unlock()
	b.maybeTransitionToHalfOpenLocked()
	return b.state
}

// ConsecutiveFailures returns the current consecutive failure counter.
func (b *CircuitBreaker) ConsecutiveFailures() int {
	b.mu.Lock()
	defer b.mu.Unlock()
	return b.consecutiveFailures
}

// Snapshot returns a concurrency-safe telemetry snapshot.
func (b *CircuitBreaker) Snapshot() BreakerSnapshot {
	b.mu.Lock()
	defer b.mu.Unlock()
	b.maybeTransitionToHalfOpenLocked()
	return BreakerSnapshot{
		Name:             b.name,
		State:            b.state,
		FailureCount:     b.consecutiveFailures,
		FailureThreshold: b.failureThreshold,
		RecoveryTimeout:  b.recoveryTimeout,
	}
}

// Call executes fn guarded by the circuit breaker.
func (b *CircuitBreaker) Call(fn func() error) error {
	if err := b.beforeCall(); err != nil {
		return err
	}
	if err := fn(); err != nil {
		b.recordFailure()
		return err
	}
	b.recordSuccess()
	return nil
}

// Reset manually restores the circuit breaker to StateClosed.
func (b *CircuitBreaker) Reset() {
	b.recordSuccess()
}

func (b *CircuitBreaker) maybeTransitionToHalfOpenLocked() {
	if b.state == StateOpen && b.hasOpenedAt && b.clock().Sub(b.openedAt) >= b.recoveryTimeout {
		b.state = StateHalfOpen
		b.halfOpenInFlight = 0
	}
}

func (b *CircuitBreaker) beforeCall() error {
	b.mu.Lock()
	defer b.mu.Unlock()
	b.maybeTransitionToHalfOpenLocked()
	if b.state == StateOpen {
		return fmt.Errorf("%w: circuit breaker %q is open", ErrCircuitOpen, b.name)
	}
	if b.state == StateHalfOpen {
		if b.halfOpenInFlight >= b.halfOpenMaxCalls {
			return fmt.Errorf("%w: circuit breaker %q half-open probe capacity exhausted", ErrCircuitOpen, b.name)
		}
		b.halfOpenInFlight++
	}
	return nil
}

func (b *CircuitBreaker) recordSuccess() {
	b.mu.Lock()
	defer b.mu.Unlock()
	b.state = StateClosed
	b.consecutiveFailures = 0
	b.hasOpenedAt = false
	b.halfOpenInFlight = 0
}

func (b *CircuitBreaker) recordFailure() {
	b.mu.Lock()
	defer b.mu.Unlock()
	b.consecutiveFailures++
	if b.state == StateHalfOpen || b.consecutiveFailures >= b.failureThreshold {
		b.state = StateOpen
		b.openedAt = b.clock()
		b.hasOpenedAt = true
		b.halfOpenInFlight = 0
	}
}
