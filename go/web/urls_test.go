package web

import "testing"

func TestCanonicalizeURL(t *testing.T) {
	opts := DefaultCanonicalizeOptions()
	got, err := CanonicalizeURL(
		"HTTPS://Example.COM:443/docs/page/?b=2&utm_source=x&fbclid=y&a=1#frag",
		opts,
	)
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	want := "https://example.com/docs/page?a=1&b=2"
	if got != want {
		t.Fatalf("got %q, want %q", got, want)
	}

	opts.StripWWW = true
	opts.PreserveTrailingSlash = true
	got2, err := CanonicalizeURL("http://www.Example.org:80/dir/?ref=home&k=v", opts)
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	want2 := "http://example.org/dir/?k=v"
	if got2 != want2 {
		t.Fatalf("got %q, want %q", got2, want2)
	}

	if _, err := CanonicalizeURL("   ", opts); err == nil {
		t.Fatal("expected error for blank URL")
	}
}
