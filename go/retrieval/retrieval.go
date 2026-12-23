// Package retrieval implements cross-language retrieval primitives including
// L2 unit-vector normalization and deterministic weighted Reciprocal Rank Fusion (RRF).
package retrieval

import (
	"cmp"
	"errors"
	"fmt"
	"math"
	"slices"
)

// DefaultMaxVectorDimension is the default maximum accepted vector length.
const DefaultMaxVectorDimension = 16384

// ErrVectorValidation indicates that a vector failed finiteness, length, or norm checks.
var ErrVectorValidation = errors.New("vector validation failed")

// NormalizeUnitVector validates finite elements and returns an L2-normalized unit vector.
func NormalizeUnitVector(values []float64, maxDimension int) ([]float64, error) {
	if maxDimension <= 0 {
		maxDimension = DefaultMaxVectorDimension
	}
	if len(values) == 0 || len(values) > maxDimension {
		return nil, fmt.Errorf("%w: vector must have 1..%d dimensions", ErrVectorValidation, maxDimension)
	}
	sqSum := 0.0
	for _, v := range values {
		if math.IsNaN(v) || math.IsInf(v, 0) {
			return nil, fmt.Errorf("%w: vector elements must be finite", ErrVectorValidation)
		}
		sqSum += v * v
	}
	norm := math.Sqrt(sqSum)
	if math.IsNaN(norm) || math.IsInf(norm, 0) || norm < 1e-12 {
		return nil, fmt.Errorf("%w: vector norm must be strictly positive", ErrVectorValidation)
	}
	out := make([]float64, len(values))
	for i, v := range values {
		out[i] = v / norm
	}
	return out, nil
}

// DefaultRRFK is the default Reciprocal Rank Fusion smoothing constant.
const DefaultRRFK = 60

// UnlimitedLimit disables result truncation when passed as the limit to FuseChannels.
const UnlimitedLimit = -1

// FusedChannelHit represents a document fused across N ranked retrieval channels.
type FusedChannelHit struct {
	DocID                string
	Score                float64
	ChannelRanks         map[string]int
	ChannelContributions map[string]float64
}

// FuseChannelsOptions configures weighted Reciprocal Rank Fusion with an explicit optional limit.
// When Limit is nil, all fused hits are returned; when *Limit <= 0, an empty slice is returned.
type FuseChannelsOptions struct {
	Weights map[string]float64
	RRFK    int
	Limit   *int
}

// FuseChannels combines N ranked document ID lists via weighted Reciprocal Rank Fusion.
//
// Each doc ID votes at most once per channel (first occurrence wins). Channel weights
// default to 1.0 and must be finite and non-negative. Ties break deterministically by
// DocID ascending.
//
// Passing limit == 0 returns an empty slice (matching Python, Rust, and TypeScript).
// Pass UnlimitedLimit (< 0) or use FuseChannelsWithOptions with Limit == nil for all hits.
func FuseChannels(
	channels map[string][]string,
	weights map[string]float64,
	rrfK int,
	limit int,
) ([]FusedChannelHit, error) {
	if rrfK < 1 {
		return nil, errors.New("rrfK must be a positive integer")
	}
	var limitPtr *int
	if limit >= 0 {
		limitPtr = &limit
	}
	return FuseChannelsWithOptions(channels, FuseChannelsOptions{
		Weights: weights,
		RRFK:    rrfK,
		Limit:   limitPtr,
	})
}

// FuseChannelsWithOptions combines N ranked document ID lists via weighted Reciprocal Rank Fusion.
// If opts.RRFK is 0, DefaultRRFK (60) is used; negative RRFK returns an error.
// If opts.Limit is nil, all hits are returned; if *opts.Limit <= 0, an empty slice is returned.
func FuseChannelsWithOptions(
	channels map[string][]string,
	opts FuseChannelsOptions,
) ([]FusedChannelHit, error) {
	rrfK := opts.RRFK
	if rrfK == 0 {
		rrfK = DefaultRRFK
	}
	if rrfK < 1 {
		return nil, errors.New("rrfK must be a positive integer")
	}
	if opts.Limit != nil && *opts.Limit <= 0 {
		return []FusedChannelHit{}, nil
	}

	weights := opts.Weights
	scores := make(map[string]float64)
	ranksMap := make(map[string]map[string]int)
	contribMap := make(map[string]map[string]float64)

	channelNames := make([]string, 0, len(channels))
	for name := range channels {
		channelNames = append(channelNames, name)
	}
	slices.Sort(channelNames)

	for _, name := range channelNames {
		weight := 1.0
		if weights != nil {
			if configured, ok := weights[name]; ok {
				weight = configured
			}
		}
		if math.IsNaN(weight) || math.IsInf(weight, 0) || weight < 0.0 {
			return nil, fmt.Errorf("invalid weight for channel %q: %v", name, weight)
		}
		if weight == 0.0 {
			continue
		}

		seen := make(map[string]struct{}, len(channels[name]))
		rank := 0
		for _, docID := range channels[name] {
			if _, dup := seen[docID]; dup {
				continue
			}
			seen[docID] = struct{}{}
			rank++
			contribution := weight / float64(rrfK+rank)
			scores[docID] += contribution
			if ranksMap[docID] == nil {
				ranksMap[docID] = make(map[string]int)
				contribMap[docID] = make(map[string]float64)
			}
			ranksMap[docID][name] = rank
			contribMap[docID][name] = contribution
		}
	}

	fused := make([]FusedChannelHit, 0, len(scores))
	for docID, total := range scores {
		fused = append(fused, FusedChannelHit{
			DocID:                docID,
			Score:                total,
			ChannelRanks:         ranksMap[docID],
			ChannelContributions: contribMap[docID],
		})
	}
	slices.SortFunc(fused, func(a, b FusedChannelHit) int {
		if c := cmp.Compare(b.Score, a.Score); c != 0 {
			return c
		}
		return cmp.Compare(a.DocID, b.DocID)
	})
	if opts.Limit != nil && len(fused) > *opts.Limit {
		fused = fused[:*opts.Limit]
	}
	return fused, nil
}
