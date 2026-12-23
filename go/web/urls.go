// Package web provides deterministic URL canonicalization aligned with Norma Python.
package web

import (
	"errors"
	"fmt"
	"net"
	"net/url"
	"slices"
	"strconv"
	"strings"
)

// DefaultTrackingParams lists query parameters stripped during canonicalization.
var DefaultTrackingParams = []string{
	"fbclid",
	"gclid",
	"igshid",
	"mc_cid",
	"mc_eid",
	"ref",
	"ref_src",
	"spm",
}

// CanonicalizeOptions configures CanonicalizeURL behavior.
type CanonicalizeOptions struct {
	StripFragments        bool
	StripTrackingParams   bool
	ExtraDropParams       []string
	StripWWW              bool
	PreserveTrailingSlash bool
}

// DefaultCanonicalizeOptions returns Norma's standard canonicalization defaults.
func DefaultCanonicalizeOptions() CanonicalizeOptions {
	return CanonicalizeOptions{
		StripFragments:      true,
		StripTrackingParams: true,
	}
}

type queryPair struct {
	key string
	val string
}

// CanonicalizeURL normalizes an HTTP(S) URL for deduplication, provenance, and cache keys.
func CanonicalizeURL(rawURL string, opts CanonicalizeOptions) (string, error) {
	cleaned := strings.TrimSpace(rawURL)
	if cleaned == "" {
		return "", errors.New("URL must be non-empty")
	}
	parsed, err := url.Parse(cleaned)
	if err != nil {
		return "", fmt.Errorf("invalid URL %q: %w", rawURL, err)
	}
	scheme := strings.ToLower(parsed.Scheme)
	hostname := parsed.Hostname()
	if scheme == "" || hostname == "" {
		return "", fmt.Errorf("invalid URL: %q", rawURL)
	}

	host := strings.TrimRight(strings.ToLower(hostname), ".")
	if host == "" {
		return "", fmt.Errorf("invalid URL: %q", rawURL)
	}
	if opts.StripWWW && strings.HasPrefix(host, "www.") && len(host) > 4 {
		host = host[4:]
	}
	port := parsed.Port()
	var portStr string
	var defaultPort bool
	if port != "" {
		portNum, portErr := strconv.ParseUint(port, 10, 16)
		if portErr != nil {
			return "", fmt.Errorf("invalid port %q in URL %q: %w", port, rawURL, portErr)
		}
		defaultPort = (scheme == "http" && portNum == 80) || (scheme == "https" && portNum == 443)
		portStr = strconv.FormatUint(portNum, 10)
	}
	var hostPort string
	switch {
	case portStr == "" || defaultPort:
		if strings.Contains(host, ":") {
			hostPort = "[" + host + "]"
		} else {
			hostPort = host
		}
	default:
		hostPort = net.JoinHostPort(host, portStr)
	}

	path := parsed.EscapedPath()
	if path == "" {
		path = "/"
	}
	if len(path) > 1 && !opts.PreserveTrailingSlash {
		path = strings.TrimRight(path, "/")
		if path == "" {
			path = "/"
		}
	}

	dropExact := make(map[string]struct{}, len(opts.ExtraDropParams)+len(DefaultTrackingParams))
	for _, p := range opts.ExtraDropParams {
		dropExact[strings.ToLower(p)] = struct{}{}
	}
	if opts.StripTrackingParams {
		for _, p := range DefaultTrackingParams {
			dropExact[p] = struct{}{}
		}
	}

	rawPairs := parseQueryPairs(parsed.RawQuery)
	kept := make([]queryPair, 0, len(rawPairs))
	for _, pair := range rawPairs {
		low := strings.ToLower(pair.key)
		if opts.StripTrackingParams && strings.HasPrefix(low, "utm_") {
			continue
		}
		if _, drop := dropExact[low]; drop {
			continue
		}
		kept = append(kept, pair)
	}
	slices.SortFunc(kept, func(a, b queryPair) int {
		if c := strings.Compare(a.key, b.key); c != 0 {
			return c
		}
		return strings.Compare(a.val, b.val)
	})

	var queryBuilder strings.Builder
	for i, pair := range kept {
		if i > 0 {
			queryBuilder.WriteByte('&')
		}
		queryBuilder.WriteString(url.QueryEscape(pair.key))
		queryBuilder.WriteByte('=')
		queryBuilder.WriteString(url.QueryEscape(pair.val))
	}

	var out strings.Builder
	out.WriteString(scheme)
	out.WriteString("://")
	if parsed.User != nil {
		if userinfo := parsed.User.String(); userinfo != "" {
			out.WriteString(userinfo)
			out.WriteByte('@')
		}
	}
	out.WriteString(hostPort)
	out.WriteString(path)
	if queryBuilder.Len() > 0 {
		out.WriteByte('?')
		out.WriteString(queryBuilder.String())
	}
	if !opts.StripFragments {
		if frag := parsed.EscapedFragment(); frag != "" {
			out.WriteByte('#')
			out.WriteString(frag)
		}
	}
	return out.String(), nil
}

func parseQueryPairs(rawQuery string) []queryPair {
	if rawQuery == "" {
		return nil
	}
	parts := strings.Split(rawQuery, "&")
	pairs := make([]queryPair, 0, len(parts))
	for _, part := range parts {
		if part == "" {
			continue
		}
		k, v, _ := strings.Cut(part, "=")
		key, err := url.QueryUnescape(k)
		if err != nil {
			key = k
		}
		val, err := url.QueryUnescape(v)
		if err != nil {
			val = v
		}
		pairs = append(pairs, queryPair{key: key, val: val})
	}
	return pairs
}
