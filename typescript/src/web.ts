/**
 * Deterministic URL canonicalization and tracking-parameter stripping.
 */

import { NormaError } from "./errors.ts";

export const DEFAULT_TRACKING_PARAMS: ReadonlySet<string> = new Set([
  "fbclid",
  "gclid",
  "igshid",
  "mc_cid",
  "mc_eid",
  "ref",
  "ref_src",
  "spm",
]);

export interface CanonicalizeOptions {
  readonly stripFragments?: boolean;
  readonly stripTrackingParams?: boolean;
  readonly extraDropParams?: readonly string[];
  readonly stripWww?: boolean;
  readonly preserveTrailingSlash?: boolean;
}

/** Normalize an HTTP(S) URL for deduplication, provenance, and HTTP cache keys. */
export function canonicalizeUrl(rawUrl: string, options: CanonicalizeOptions = {}): string {
  const cleaned = rawUrl.trim();
  if (cleaned.length === 0) {
    throw new NormaError("URL must be non-empty");
  }
  let parsed: URL;
  try {
    parsed = new URL(cleaned);
  } catch {
    throw new NormaError(`invalid URL: '${rawUrl}'`);
  }
  const scheme = parsed.protocol.replace(/:$/, "").toLowerCase();
  if (scheme.length === 0 || parsed.hostname.length === 0) {
    throw new NormaError(`invalid URL: '${rawUrl}'`);
  }

  const stripFragments = options.stripFragments ?? true;
  const stripTrackingParams = options.stripTrackingParams ?? true;
  const stripWww = options.stripWww ?? false;
  const preserveTrailingSlash = options.preserveTrailingSlash ?? false;

  let host = parsed.hostname.replace(/^\[|\]$/g, "").toLowerCase().replace(/\.+$/, "");
  if (stripWww && host.startsWith("www.") && host.length > 4) {
    host = host.slice(4);
  }
  const formattedHost = host.includes(":") ? `[${host}]` : host;
  const port = parsed.port;
  const defaultPort =
    (scheme === "http" && port === "80") || (scheme === "https" && port === "443");
  let netloc = port.length === 0 || defaultPort ? formattedHost : `${formattedHost}:${port}`;
  if (parsed.username.length > 0) {
    const userinfo =
      parsed.password.length > 0 ? `${parsed.username}:${parsed.password}` : parsed.username;
    netloc = `${userinfo}@${netloc}`;
  }

  let pathname = parsed.pathname || "/";
  if (pathname.length > 1 && !preserveTrailingSlash) {
    pathname = pathname.replace(/\/+$/, "") || "/";
  }

  const dropExact = new Set((options.extraDropParams ?? []).map((p) => p.toLowerCase()));
  if (stripTrackingParams) {
    for (const p of DEFAULT_TRACKING_PARAMS) {
      dropExact.add(p);
    }
  }

  const kept: Array<[string, string]> = [];
  for (const [key, val] of parsed.searchParams.entries()) {
    const low = key.toLowerCase();
    if (stripTrackingParams && low.startsWith("utm_")) {
      continue;
    }
    if (dropExact.has(low)) {
      continue;
    }
    kept.push([key, val]);
  }
  kept.sort((a, b) => {
    if (a[0] < b[0]) return -1;
    if (a[0] > b[0]) return 1;
    if (a[1] < b[1]) return -1;
    if (a[1] > b[1]) return 1;
    return 0;
  });

  const queryParams = new URLSearchParams();
  for (const [k, v] of kept) {
    queryParams.append(k, v);
  }
  const query = queryParams.toString();
  const fragment = stripFragments ? "" : parsed.hash;
  return `${scheme}://${netloc}${pathname}${query.length > 0 ? `?${query}` : ""}${fragment}`;
}
