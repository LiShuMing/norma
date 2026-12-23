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

function percentEncodeQueryComponent(input: string): string {
  return encodeURIComponent(input)
    .replace(/%20/g, "+")
    .replace(/[!'()*]/g, (ch) => `%${ch.charCodeAt(0).toString(16).toUpperCase()}`);
}

function splitRawHostPort(hostport: string, rawUrl: string): readonly [string, number | null] {
  if (hostport.startsWith("[")) {
    const end = hostport.indexOf("]");
    if (end === -1) {
      throw new NormaError(`invalid URL: '${rawUrl}'`);
    }
    const host = hostport.slice(1, end);
    const after = hostport.slice(end + 1);
    if (after.length === 0) {
      return [host, null];
    }
    if (!after.startsWith(":")) {
      throw new NormaError(`invalid URL: '${rawUrl}'`);
    }
    const portStr = after.slice(1);
    if (portStr.length === 0) {
      return [host, null];
    }
    if (!/^[0-9]+$/.test(portStr)) {
      throw new NormaError(`invalid URL: '${rawUrl}'`);
    }
    const portNum = Number.parseInt(portStr, 10);
    if (portNum < 0 || portNum > 65535) {
      throw new NormaError(`invalid URL: '${rawUrl}'`);
    }
    return [host, portNum];
  }
  const colonIdx = hostport.lastIndexOf(":");
  if (colonIdx !== -1) {
    const host = hostport.slice(0, colonIdx);
    const portStr = hostport.slice(colonIdx + 1);
    if (host.includes(":")) {
      throw new NormaError(`invalid URL: '${rawUrl}'`);
    }
    if (portStr.length === 0) {
      return [host, null];
    }
    if (!/^[0-9]+$/.test(portStr)) {
      throw new NormaError(`invalid URL: '${rawUrl}'`);
    }
    const portNum = Number.parseInt(portStr, 10);
    if (portNum < 0 || portNum > 65535) {
      throw new NormaError(`invalid URL: '${rawUrl}'`);
    }
    return [host, portNum];
  }
  return [hostport, null];
}

/** Normalize an HTTP(S) URL for deduplication, provenance, and HTTP cache keys. */
export function canonicalizeUrl(rawUrl: string, options: CanonicalizeOptions = {}): string {
  const cleaned = rawUrl.trim();
  if (cleaned.length === 0) {
    throw new NormaError("URL must be non-empty");
  }
  // Validate structural URL syntax, IPv6 brackets, and port bounds via WHATWG URL.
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

  const sepIdx = cleaned.indexOf("://");
  if (sepIdx === -1) {
    throw new NormaError(`invalid URL: '${rawUrl}'`);
  }
  const afterScheme = cleaned.slice(sepIdx + 3);
  const hashIdx = afterScheme.indexOf("#");
  const withoutFrag = hashIdx === -1 ? afterScheme : afterScheme.slice(0, hashIdx);
  const rawFrag = hashIdx === -1 ? "" : afterScheme.slice(hashIdx + 1);

  const queryIdx = withoutFrag.indexOf("?");
  const beforeQuery = queryIdx === -1 ? withoutFrag : withoutFrag.slice(0, queryIdx);
  const rawQuery = queryIdx === -1 ? "" : withoutFrag.slice(queryIdx + 1);

  const slashIdx = beforeQuery.indexOf("/");
  const authority = slashIdx === -1 ? beforeQuery : beforeQuery.slice(0, slashIdx);
  let pathname = slashIdx === -1 ? "/" : beforeQuery.slice(slashIdx);

  const atIdx = authority.lastIndexOf("@");
  const userinfo = atIdx === -1 ? "" : authority.slice(0, atIdx);
  const hostport = atIdx === -1 ? authority : authority.slice(atIdx + 1);
  const [rawHost, portNum] = splitRawHostPort(hostport, rawUrl);

  const stripFragments = options.stripFragments ?? true;
  const stripTrackingParams = options.stripTrackingParams ?? true;
  const stripWww = options.stripWww ?? false;
  const preserveTrailingSlash = options.preserveTrailingSlash ?? false;

  let host = rawHost.toLowerCase().replace(/\.+$/, "");
  if (host.length === 0) {
    throw new NormaError(`invalid URL: '${rawUrl}'`);
  }
  if (stripWww && host.startsWith("www.") && host.length > 4) {
    host = host.slice(4);
  }
  const formattedHost = host.includes(":") ? `[${host}]` : host;
  const defaultPort =
    (scheme === "http" && portNum === 80) || (scheme === "https" && portNum === 443);
  let netloc = portNum === null || defaultPort ? formattedHost : `${formattedHost}:${portNum}`;
  if (userinfo.length > 0) {
    netloc = `${userinfo}@${netloc}`;
  }

  if (pathname.length === 0) {
    pathname = "/";
  }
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
  if (rawQuery.length > 0) {
    for (const [key, val] of new URLSearchParams(rawQuery).entries()) {
      const low = key.toLowerCase();
      if (stripTrackingParams && low.startsWith("utm_")) {
        continue;
      }
      if (dropExact.has(low)) {
        continue;
      }
      kept.push([key, val]);
    }
  }
  kept.sort((a, b) => {
    if (a[0] < b[0]) return -1;
    if (a[0] > b[0]) return 1;
    if (a[1] < b[1]) return -1;
    if (a[1] > b[1]) return 1;
    return 0;
  });

  const query = kept
    .map(([k, v]) => `${percentEncodeQueryComponent(k)}=${percentEncodeQueryComponent(v)}`)
    .join("&");
  const fragment = !stripFragments && rawFrag.length > 0 ? `#${rawFrag}` : "";
  return `${scheme}://${netloc}${pathname}${query.length > 0 ? `?${query}` : ""}${fragment}`;
}
