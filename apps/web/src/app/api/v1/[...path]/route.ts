import { createHmac } from "node:crypto";
import { NextRequest, NextResponse } from "next/server";

export const dynamic = "force-dynamic";

const MAX_PROXY_BODY_BYTES = 55 * 1024 * 1024;
const VALID_HOST_HEADER_RE = /^[a-zA-Z0-9.-]+(:\d{1,5})?$/;

function getApiBaseUrl(): string {
  const configured = process.env.API_BASE_URL?.trim();
  if (configured) {
    return configured.replace(/\/+$/, "");
  }
  const internalPort = (process.env.INTERNAL_API_PORT || "8000").trim();
  return `http://127.0.0.1:${internalPort}`;
}

function normalizeOrigin(raw: string | null | undefined): string | null {
  if (!raw) return null;
  const cleaned = raw.trim().replace(/^["']|["']$/g, "").replace(/\/+$/, "");
  if (!cleaned) return null;
  try {
    const parsed = new URL(cleaned);
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
      return null;
    }
    return parsed.origin.toLowerCase();
  } catch {
    return null;
  }
}

function getConfiguredAllowedHosts(): Set<string> | null {
  const rawSources = [
    ...(process.env.ALLOWED_ORIGINS || "").split(","),
    process.env.APP_PUBLIC_URL || "",
    process.env.RENDER_EXTERNAL_URL || "",
  ];
  const hosts = new Set<string>();
  for (const item of rawSources) {
    const origin = normalizeOrigin(item);
    if (origin) {
      hosts.add(new URL(origin).host.toLowerCase());
    }
  }
  const renderHost = (process.env.RENDER_EXTERNAL_HOSTNAME || "").trim().toLowerCase();
  if (renderHost && VALID_HOST_HEADER_RE.test(renderHost)) {
    hosts.add(renderHost);
  }
  return hosts.size > 0 ? hosts : null;
}

function resolveRequestOrigin(request: NextRequest): string | null {
  const rawForwardedProto = (request.headers.get("x-forwarded-proto") || "")
    .split(",")[0]
    .trim()
    .toLowerCase();
  const fallbackProto = request.nextUrl.protocol.replace(":", "").toLowerCase();
  const proto =
    rawForwardedProto === "http" || rawForwardedProto === "https"
      ? rawForwardedProto
      : fallbackProto;

  const rawHost = (request.headers.get("host") || "").split(",")[0].trim();
  const rawForwardedHost =
    (request.headers.get("x-forwarded-host") || "")
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean)
      .pop() || "";
  const isInternalHost =
    !rawHost ||
    rawHost.startsWith("127.0.0.1") ||
    rawHost.startsWith("localhost") ||
    rawHost.startsWith("0.0.0.0");

  let host = rawHost;
  if (isInternalHost && rawForwardedHost && VALID_HOST_HEADER_RE.test(rawForwardedHost)) {
    const allowedHosts = getConfiguredAllowedHosts();
    if (allowedHosts) {
      if (!allowedHosts.has(rawForwardedHost.toLowerCase())) {
        return null;
      }
      host = rawForwardedHost;
    } else if (process.env.NODE_ENV !== "production") {
      host = rawForwardedHost;
    } else {
      return null;
    }
  }
  if (!host || !VALID_HOST_HEADER_RE.test(host) || (proto !== "http" && proto !== "https")) {
    return null;
  }
  return normalizeOrigin(`${proto}://${host}`);
}

async function readBoundedBody(
  request: NextRequest,
  maxBytes: number
): Promise<{ body: Uint8Array; tooLarge: boolean }> {
  const stream = request.body;
  if (!stream) {
    return { body: new Uint8Array(0), tooLarge: false };
  }
  const reader = stream.getReader();
  const chunks: Uint8Array[] = [];
  let total = 0;
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      if (value) {
        total += value.byteLength;
        if (total > maxBytes) {
          await reader.cancel();
          return { body: new Uint8Array(0), tooLarge: true };
        }
        chunks.push(value);
      }
    }
  } finally {
    reader.releaseLock();
  }
  const merged = new Uint8Array(total);
  let offset = 0;
  for (const chunk of chunks) {
    merged.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return { body: merged, tooLarge: false };
}

async function proxyRequest(
  request: NextRequest,
  context: { params: Promise<{ path: string[] }> }
): Promise<NextResponse> {
  const { path } = await context.params;
  for (const segment of path) {
    let decoded = segment;
    try {
      decoded = decodeURIComponent(segment);
    } catch {
      return NextResponse.json({ detail: "Invalid API path encoding" }, { status: 400 });
    }
    if (
      !segment ||
      segment === "." ||
      segment === ".." ||
      decoded === "." ||
      decoded === ".." ||
      decoded.includes("..") ||
      decoded.includes("/") ||
      decoded.includes("\\") ||
      decoded.includes("\0")
    ) {
      return NextResponse.json({ detail: "Invalid API path segment" }, { status: 400 });
    }
  }

  const targetUrl = new URL(`${getApiBaseUrl()}/api/v1/${path.join("/")}`);
  if (!targetUrl.pathname.startsWith("/api/v1/")) {
    return NextResponse.json({ detail: "Invalid API target path" }, { status: 400 });
  }
  targetUrl.search = request.nextUrl.search;

  const headers = new Headers();
  const forwardHeaders = [
    "cookie",
    "content-type",
    "accept",
    "origin",
    "referer",
    "user-agent",
    "x-request-id",
    "x-requested-with",
    "sec-fetch-site",
    "authorization",
    "x-forwarded-for",
    "x-forwarded-proto",
    "x-forwarded-host",
    "x-forwarded-port",
    "x-real-ip",
  ];

  for (const name of forwardHeaders) {
    const value = request.headers.get(name);
    if (value) {
      headers.set(name, value);
    }
  }

  if (!headers.has("x-forwarded-host")) {
    const host = request.headers.get("host");
    if (host) {
      headers.set("x-forwarded-host", host);
    }
  }

  const isMutation = !["GET", "HEAD", "OPTIONS"].includes(request.method.toUpperCase());
  const sessionSecret = process.env.SESSION_SECRET?.trim();
  const secFetchSite = (request.headers.get("sec-fetch-site") || "").trim().toLowerCase();
  if (isMutation && sessionSecret && secFetchSite !== "cross-site") {
    const targetOrigin = resolveRequestOrigin(request);
    const rawOrigin = request.headers.get("origin");
    const claimedOrigin = rawOrigin
      ? normalizeOrigin(rawOrigin)
      : normalizeOrigin(request.headers.get("referer"));
    if (targetOrigin && claimedOrigin && claimedOrigin === targetOrigin) {
      const signature = createHmac("sha256", sessionSecret)
        .update(`tj-proxy-origin:${targetOrigin}`)
        .digest("hex");
      headers.set("x-tj-proxy-origin", targetOrigin);
      headers.set("x-tj-proxy-sig", signature);
    }
  }

  const hasBody = !["GET", "HEAD"].includes(request.method);
  let body: BodyInit | undefined;
  if (hasBody) {
    const declaredLen = Number(request.headers.get("content-length") || "0");
    if (Number.isFinite(declaredLen) && declaredLen > MAX_PROXY_BODY_BYTES) {
      return NextResponse.json(
        { detail: "Request payload exceeds 55 MB proxy limit" },
        { status: 413 }
      );
    }
    const readRes = await readBoundedBody(request, MAX_PROXY_BODY_BYTES);
    if (readRes.tooLarge) {
      return NextResponse.json(
        { detail: "Request payload exceeds 55 MB proxy limit" },
        { status: 413 }
      );
    }
    body = readRes.body.byteLength > 0 ? Buffer.from(readRes.body) : undefined;
  }

  let upstream: Response;
  try {
    upstream = await fetch(targetUrl, {
      method: request.method,
      headers,
      body,
      redirect: "manual",
      cache: "no-store",
    });
  } catch {
    return NextResponse.json(
      { detail: "API service is unreachable" },
      { status: 502 }
    );
  }

  const responseHeaders = new Headers();
  const passThroughHeaders = [
    "content-type",
    "content-disposition",
    "content-length",
    "cache-control",
    "x-request-id",
    "x-backup-sha256",
    "retry-after",
  ];
  for (const name of passThroughHeaders) {
    const value = upstream.headers.get(name);
    if (value) {
      responseHeaders.set(name, value);
    }
  }

  const headersWithCookies = upstream.headers as Headers & {
    getSetCookie?: () => string[];
  };
  const setCookies = headersWithCookies.getSetCookie?.() ?? [];
  if (setCookies.length > 0) {
    for (const cookie of setCookies) {
      responseHeaders.append("set-cookie", cookie);
    }
  } else {
    const singleCookie = upstream.headers.get("set-cookie");
    if (singleCookie) {
      responseHeaders.append("set-cookie", singleCookie);
    }
  }

  if (upstream.status === 204 || upstream.status === 304) {
    return new NextResponse(null, {
      status: upstream.status,
      headers: responseHeaders,
    });
  }

  return new NextResponse(upstream.body ?? null, {
    status: upstream.status,
    headers: responseHeaders,
  });
}

export const GET = proxyRequest;
export const HEAD = proxyRequest;
export const POST = proxyRequest;
export const PUT = proxyRequest;
export const PATCH = proxyRequest;
export const DELETE = proxyRequest;
export const OPTIONS = proxyRequest;
