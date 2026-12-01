import { createHmac } from "node:crypto";
import { NextRequest, NextResponse } from "next/server";

export const dynamic = "force-dynamic";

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
  const rawForwardedHost = (request.headers.get("x-forwarded-host") || "")
    .split(",")[0]
    .trim();
  const isInternalHost =
    !rawHost ||
    rawHost.startsWith("127.0.0.1") ||
    rawHost.startsWith("localhost") ||
    rawHost.startsWith("0.0.0.0");
  const host = !isInternalHost ? rawHost : rawForwardedHost || rawHost;
  if (!host || (proto !== "http" && proto !== "https")) {
    return null;
  }
  return normalizeOrigin(`${proto}://${host}`);
}

async function proxyRequest(
  request: NextRequest,
  context: { params: Promise<{ path: string[] }> }
): Promise<NextResponse> {
  const { path } = await context.params;
  const targetUrl = new URL(`${getApiBaseUrl()}/api/v1/${path.join("/")}`);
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
  if (isMutation && sessionSecret) {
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
  const body = hasBody ? await request.arrayBuffer() : undefined;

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

  const responseBody = await upstream.arrayBuffer();
  return new NextResponse(responseBody, {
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
