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

	// Tie-breaking determinism with UnlimitedLimit: equal scores sort by DocID ascending.
	tied, err := FuseChannels(
		map[string][]string{"c1": {"z"}, "c2": {"a"}},
		nil,
		60,
		UnlimitedLimit,
	)
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if len(tied) != 2 || tied[0].DocID != "a" || tied[1].DocID != "z" {
		t.Fatalf("expected deterministic tie break [a, z], got %+v", tied)
	}

	// Cross-language parity (Bug 37): limit == 0 returns an empty slice.
	empty, err := FuseChannels(
		map[string][]string{"c1": {"z"}, "c2": {"a"}},
		nil,
		60,
		0,
	)
	if err != nil {
		t.Fatalf("unexpected error for limit=0: %v", err)
	}
	if len(empty) != 0 {
		t.Fatalf("expected empty slice for limit=0, got %+v", empty)
	}
}

func TestFuseChannelsWithOptions(t *testing.T) {
	channels := map[string][]string{
		"fts": {"doc-b", "doc-a"},
		"vec": {"doc-a", "doc-c"},
	}

	// Nil Limit returns all fused hits; zero RRFK defaults to DefaultRRFK (60).
	allHits, err := FuseChannelsWithOptions(channels, FuseChannelsOptions{})
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if len(allHits) != 3 || allHits[0].DocID != "doc-a" {
		t.Fatalf("unexpected unlimited hits: %+v", allHits)
	}

	// Explicit zero or negative limit returns empty slice.
	for _, lim := range []int{0, -5} {
		l := lim
		got, err := FuseChannelsWithOptions(channels, FuseChannelsOptions{
			RRFK:  60,
			Limit: &l,
		})
		if err != nil {
			t.Fatalf("unexpected error for limit=%d: %v", lim, err)
		}
		if len(got) != 0 {
			t.Fatalf("expected empty slice for limit=%d, got %+v", lim, got)
		}
	}

	// Invalid RRFK and invalid weights fail closed.
	if _, err := FuseChannels(channels, nil, 0, 5); err == nil {
		t.Fatal("expected error for rrfK=0")
	}
	if _, err := FuseChannels(channels, nil, -1, 5); err == nil {
		t.Fatal("expected error for rrfK=-1")
	}
	for _, badW := range []float64{-0.5, math.NaN(), math.Inf(1)} {
		if _, err := FuseChannels(channels, map[string]float64{"fts": badW}, 60, 5); err == nil {
			t.Fatalf("expected error for invalid weight %v", badW)
		}
	}
}
