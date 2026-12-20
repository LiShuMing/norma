package retrieval

import (
	"errors"
	"math"
	"testing"
)

func TestNormalizeUnitVector(t *testing.T) {
	unit, err := NormalizeUnitVector([]float64{3.0, 4.0}, 16)
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if math.Abs(unit[0]-0.6) > 1e-12 || math.Abs(unit[1]-0.8) > 1e-12 {
		t.Fatalf("unexpected unit vector: %v", unit)
	}

	for _, bad := range [][]float64{nil, {}, {0, 0}, {math.NaN(), 1}, {math.Inf(1), 1}} {
		if _, err := NormalizeUnitVector(bad, 16); !errors.Is(err, ErrVectorValidation) {
			t.Fatalf("expected ErrVectorValidation for %v, got %v", bad, err)
		}
	}
}

func TestFuseChannels(t *testing.T) {
	hits, err := FuseChannels(
		map[string][]string{
			"fts": {"doc-b", "doc-a", "doc-b"},
			"vec": {"doc-a", "doc-c"},
		},
		map[string]float64{"fts": 1.0, "vec": 2.0},
		60,
		2,
	)
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if len(hits) != 2 {
		t.Fatalf("expected 2 hits, got %d", len(hits))
	}
	if hits[0].DocID != "doc-a" {
		t.Fatalf("expected doc-a first, got %s", hits[0].DocID)
	}
	wantScoreA := 1.0/62.0 + 2.0/61.0
	if math.Abs(hits[0].Score-wantScoreA) > 1e-12 {
		t.Fatalf("score mismatch: got %.12f want %.12f", hits[0].Score, wantScoreA)
	}

	// Tie-breaking determinism: equal scores sort by DocID ascending.
	tied, err := FuseChannels(
		map[string][]string{"c1": {"z"}, "c2": {"a"}},
		nil,
		60,
		0,
	)
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if len(tied) != 2 || tied[0].DocID != "a" || tied[1].DocID != "z" {
		t.Fatalf("expected deterministic tie break [a, z], got %+v", tied)
	}
}
