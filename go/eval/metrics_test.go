package eval

import (
	"encoding/json"
	"math"
	"os"
	"path/filepath"
	"testing"

	"github.com/LiShuMing/norma/go/blobs"
	"github.com/LiShuMing/norma/go/retrieval"
	"github.com/LiShuMing/norma/go/security"
	"github.com/LiShuMing/norma/go/web"
)

func TestSharedPrimitivesParityFixtures(t *testing.T) {
	raw, err := os.ReadFile(filepath.Join("..", "..", "contracts", "fixtures", "primitives-v1.json"))
	if err != nil {
		t.Fatalf("read primitives fixture: %v", err)
	}
	var data struct {
		CanonicalizeURL []struct {
			Name                  string `json:"name"`
			Input                 string `json:"input"`
			StripWWW              bool   `json:"strip_www"`
			PreserveTrailingSlash bool   `json:"preserve_trailing_slash"`
			Expected              string `json:"expected"`
		} `json:"canonicalize_url"`
		SSRFGuard []struct {
			URL       string `json:"url"`
			AllowHTTP bool   `json:"allow_http"`
			Allowed   bool   `json:"allowed"`
		} `json:"ssrf_guard"`
		SHA256 []struct {
			Input    string `json:"input"`
			Expected string `json:"expected"`
		} `json:"sha256"`
		RRF struct {
			Channels         map[string][]string `json:"channels"`
			Weights          map[string]float64  `json:"weights"`
			RRFK             int                 `json:"rrf_k"`
			Limit            int                 `json:"limit"`
			ExpectedOrder    []string            `json:"expected_order"`
			ExpectedTopScore float64             `json:"expected_top_score"`
		} `json:"rrf"`
		EvalMetrics struct {
			Ranked           []string           `json:"ranked"`
			Relevant         []string           `json:"relevant"`
			Graded           map[string]float64 `json:"graded"`
			K                int                `json:"k"`
			RecallAtK        float64            `json:"recall_at_k"`
			PrecisionAtK     float64            `json:"precision_at_k"`
			HitRateAtK       float64            `json:"hit_rate_at_k"`
			MRRAtK           float64            `json:"mrr_at_k"`
			NDCGBinaryAtK    float64            `json:"ndcg_binary_at_k"`
			NDCGGradedAtK    float64            `json:"ndcg_graded_at_k"`
			PercentileValues []float64          `json:"percentile_values"`
			P50              float64            `json:"p50"`
			P95              float64            `json:"p95"`
		} `json:"eval_metrics"`
	}
	if err := json.Unmarshal(raw, &data); err != nil {
		t.Fatalf("unmarshal primitives fixture: %v", err)
	}

	for _, tc := range data.CanonicalizeURL {
		opts := web.DefaultCanonicalizeOptions()
		opts.StripWWW = tc.StripWWW
		opts.PreserveTrailingSlash = tc.PreserveTrailingSlash
		got, err := web.CanonicalizeURL(tc.Input, opts)
		if err != nil || got != tc.Expected {
			t.Fatalf("canonicalize %s: got (%q, %v) want %q", tc.Name, got, err, tc.Expected)
		}
	}

	for _, tc := range data.SSRFGuard {
		_, err := security.ValidatePublicHTTPURL(tc.URL, tc.AllowHTTP)
		if tc.Allowed && err != nil {
			t.Fatalf("ssrf %s should be allowed, got %v", tc.URL, err)
		}
		if !tc.Allowed && err == nil {
			t.Fatalf("ssrf %s should be blocked", tc.URL)
		}
	}

	for _, tc := range data.SHA256 {
		if got := blobs.SHA256Text(tc.Input); got != tc.Expected {
			t.Fatalf("sha256(%q) = %s, want %s", tc.Input, got, tc.Expected)
		}
	}

	hits, err := retrieval.FuseChannels(
		data.RRF.Channels,
		data.RRF.Weights,
		data.RRF.RRFK,
		data.RRF.Limit,
	)
	if err != nil {
		t.Fatalf("FuseChannels: %v", err)
	}
	for i, wantID := range data.RRF.ExpectedOrder {
		if hits[i].DocID != wantID {
			t.Fatalf("rrf order[%d] = %s, want %s", i, hits[i].DocID, wantID)
		}
	}
	if math.Abs(hits[0].Score-data.RRF.ExpectedTopScore) > 1e-12 {
		t.Fatalf("rrf top score = %.12f, want %.12f", hits[0].Score, data.RRF.ExpectedTopScore)
	}

	ev := data.EvalMetrics
	relSet := make(map[string]struct{}, len(ev.Relevant))
	for _, id := range ev.Relevant {
		relSet[id] = struct{}{}
	}
	assertClose := func(label string, got, want float64, err error) {
		t.Helper()
		if err != nil {
			t.Fatalf("%s returned error: %v", label, err)
		}
		if math.Abs(got-want) > 1e-12 {
			t.Fatalf("%s = %.12f, want %.12f", label, got, want)
		}
	}

	v, err := RecallAtK(ev.Ranked, relSet, ev.K)
	assertClose("recall@k", v, ev.RecallAtK, err)
	v, err = PrecisionAtK(ev.Ranked, relSet, ev.K)
	assertClose("precision@k", v, ev.PrecisionAtK, err)
	v, err = HitRateAtK(ev.Ranked, relSet, ev.K)
	assertClose("hit_rate@k", v, ev.HitRateAtK, err)
	v, err = ReciprocalRank(ev.Ranked, relSet, ev.K)
	assertClose("mrr@k", v, ev.MRRAtK, err)
	v, err = NDCGAtKBinary(ev.Ranked, relSet, ev.K)
	assertClose("ndcg_binary@k", v, ev.NDCGBinaryAtK, err)
	v, err = NDCGAtK(ev.Ranked, ev.Graded, ev.K)
	assertClose("ndcg_graded@k", v, ev.NDCGGradedAtK, err)
	v, err = Percentile(ev.PercentileValues, 50.0)
	assertClose("p50", v, ev.P50, err)
	v, err = Percentile(ev.PercentileValues, 95.0)
	assertClose("p95", v, ev.P95, err)
}
