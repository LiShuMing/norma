// Package eval provides standard offline information retrieval metrics and
// linear-interpolated latency percentiles aligned with Norma Python.
package eval

import (
	"errors"
	"math"
	"slices"
)

func dedupPrefix(rankedIDs []string, k int) ([]string, error) {
	if k < 1 {
		return nil, errors.New("k must be >= 1")
	}
	seen := make(map[string]struct{}, min(len(rankedIDs), k))
	out := make([]string, 0, min(len(rankedIDs), k))
	for _, id := range rankedIDs {
		if _, dup := seen[id]; dup {
			continue
		}
		seen[id] = struct{}{}
		out = append(out, id)
		if len(out) == k {
			break
		}
	}
	return out, nil
}

// RecallAtK computes the fraction of relevant documents retrieved within top-k unique results.
func RecallAtK(rankedIDs []string, relevant map[string]struct{}, k int) (float64, error) {
	if len(relevant) == 0 {
		if k < 1 {
			return 0, errors.New("k must be >= 1")
		}
		return 0, nil
	}
	top, err := dedupPrefix(rankedIDs, k)
	if err != nil {
		return 0, err
	}
	hits := 0
	for _, id := range top {
		if _, ok := relevant[id]; ok {
			hits++
		}
	}
	return float64(hits) / float64(len(relevant)), nil
}

// PrecisionAtK computes the fraction of top-k slots occupied by relevant documents.
func PrecisionAtK(rankedIDs []string, relevant map[string]struct{}, k int) (float64, error) {
	top, err := dedupPrefix(rankedIDs, k)
	if err != nil {
		return 0, err
	}
	hits := 0
	for _, id := range top {
		if _, ok := relevant[id]; ok {
			hits++
		}
	}
	return float64(hits) / float64(k), nil
}

// HitRateAtK returns 1.0 if at least one relevant document appears in top-k, else 0.0.
func HitRateAtK(rankedIDs []string, relevant map[string]struct{}, k int) (float64, error) {
	top, err := dedupPrefix(rankedIDs, k)
	if err != nil {
		return 0, err
	}
	for _, id := range top {
		if _, ok := relevant[id]; ok {
			return 1.0, nil
		}
	}
	return 0.0, nil
}

// ReciprocalRank returns 1/rank of the first relevant result (capped at k when k > 0).
func ReciprocalRank(rankedIDs []string, relevant map[string]struct{}, k int) (float64, error) {
	if k < 0 {
		return 0, errors.New("k must be >= 0 (0 means unlimited)")
	}
	seen := make(map[string]struct{}, len(rankedIDs))
	rank := 0
	for _, id := range rankedIDs {
		if _, dup := seen[id]; dup {
			continue
		}
		seen[id] = struct{}{}
		rank++
		if k > 0 && rank > k {
			break
		}
		if _, ok := relevant[id]; ok {
			return 1.0 / float64(rank), nil
		}
	}
	return 0.0, nil
}

// NDCGAtK computes Normalized Discounted Cumulative Gain at k for graded relevance scores.
func NDCGAtK(rankedIDs []string, relevance map[string]float64, k int) (float64, error) {
	if k < 1 {
		return 0, errors.New("k must be >= 1")
	}
	positive := make(map[string]float64, len(relevance))
	idealGrades := make([]float64, 0, len(relevance))
	for id, grade := range relevance {
		if grade > 0 {
			positive[id] = grade
			idealGrades = append(idealGrades, grade)
		}
	}
	if len(positive) == 0 {
		return 0, nil
	}
	top, err := dedupPrefix(rankedIDs, k)
	if err != nil {
		return 0, err
	}
	dcg := 0.0
	for idx, id := range top {
		if grade, ok := positive[id]; ok {
			dcg += (math.Pow(2.0, grade) - 1.0) / math.Log2(float64(idx+2))
		}
	}
	slices.SortFunc(idealGrades, func(a, b float64) int {
		if b > a {
			return 1
		}
		if b < a {
			return -1
		}
		return 0
	})
	if len(idealGrades) > k {
		idealGrades = idealGrades[:k]
	}
	idcg := 0.0
	for idx, grade := range idealGrades {
		idcg += (math.Pow(2.0, grade) - 1.0) / math.Log2(float64(idx+2))
	}
	if idcg <= 0 {
		return 0, nil
	}
	return dcg / idcg, nil
}

// NDCGAtKBinary computes NDCG@k for binary relevance sets (each relevant item has grade 1.0).
func NDCGAtKBinary(rankedIDs []string, relevant map[string]struct{}, k int) (float64, error) {
	graded := make(map[string]float64, len(relevant))
	for id := range relevant {
		graded[id] = 1.0
	}
	return NDCGAtK(rankedIDs, graded, k)
}

// Percentile computes linear-interpolated percentile p (0..100) over values.
func Percentile(values []float64, p float64) (float64, error) {
	if math.IsNaN(p) || p < 0.0 || p > 100.0 {
		return 0, errors.New("p must be within [0, 100]")
	}
	if len(values) == 0 {
		return 0, nil
	}
	ordered := slices.Clone(values)
	slices.Sort(ordered)
	if len(ordered) == 1 {
		return ordered[0], nil
	}
	pos := (p / 100.0) * float64(len(ordered)-1)
	lo := int(math.Floor(pos))
	hi := int(math.Ceil(pos))
	if lo == hi {
		return ordered[lo], nil
	}
	frac := pos - float64(lo)
	return ordered[lo] + frac*(ordered[hi]-ordered[lo]), nil
}
