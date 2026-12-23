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

func TestCanonicalizeURLCrossLanguageParityRegressions(t *testing.T) {
	opts := DefaultCanonicalizeOptions()
	cases := []struct {
		name string
		in   string
		want string
	}{
		{
			name: "percent2f_path_segment_preserved",
			in:   "https://example.com/projects/group%2Frepo/issues",
			want: "https://example.com/projects/group%2Frepo/issues",
		},
		{
			name: "percent2f_trailing_segment_preserved",
			in:   "https://example.com/items/foo%2F",
			want: "https://example.com/items/foo%2F",
		},
		{
			name: "double_trailing_dot_hostname",
			in:   "https://example.com../path",
			want: "https://example.com/path",
		},
		{
			name: "query_encoding_tilde_and_star",
			in:   "https://example.com/search?a=~tilde&b=a*b",
			want: "https://example.com/search?a=~tilde&b=a%2Ab",
		},
		{
			name: "path_dot_segments_preserved",
			in:   "https://example.com/a/b/../c",
			want: "https://example.com/a/b/../c",
		},
		{
			name: "uncompressed_ipv6_preserved",
			in:   "https://[2001:0db8:0000:0000:0000:0000:0000:0001]/path",
			want: "https://[2001:0db8:0000:0000:0000:0000:0000:0001]/path",
		},
		{
			name: "password_only_userinfo_preserved",
			in:   "https://:secret@example.com/path",
			want: "https://:secret@example.com/path",
		},
		{
			name: "empty_password_userinfo_preserved",
			in:   "https://user:@example.com/path",
			want: "https://user:@example.com/path",
		},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			got, err := CanonicalizeURL(tc.in, opts)
			if err != nil {
				t.Fatalf("unexpected error for %q: %v", tc.in, err)
			}
			if got != tc.want {
				t.Fatalf("got %q, want %q", got, tc.want)
			}
		})
	}

	invalid := []string{
		"https://[::1]:notaport/path",
		"https://[::1]garbage/path",
		"https://example.com:99999/path",
		"https://[::1]:99999/path",
		"https://.../path",
	}
	for _, raw := range invalid {
		t.Run("invalid_"+raw, func(t *testing.T) {
			if got, err := CanonicalizeURL(raw, opts); err == nil {
				t.Fatalf("expected error for %q, got %q", raw, got)
			}
		})
	}
}
