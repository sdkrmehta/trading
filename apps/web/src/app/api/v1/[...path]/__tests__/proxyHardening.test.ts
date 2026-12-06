import { NextRequest } from "next/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { GET, POST } from "../route";

describe("BFF proxy hardening", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    delete process.env.APP_PUBLIC_URL;
    delete process.env.ALLOWED_ORIGINS;
    delete process.env.RENDER_EXTERNAL_URL;
    delete process.env.RENDER_EXTERNAL_HOSTNAME;
    delete process.env.SESSION_SECRET;
  });

  it("rejects dot-segment, encoded traversal, backslash, and NUL byte paths with 400", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch");

    const badPaths = [
      ["..", "internal"],
      ["%2e%2e", "secret"],
      ["trades", "foo\\bar"],
      ["trades", "."],
      ["trades", "bad%00id"],
    ];

    for (const segments of badPaths) {
      const req = new NextRequest("http://localhost:3000/api/v1/test", { method: "GET" });
      const res = await GET(req, { params: Promise.resolve({ path: segments }) });
      expect(res.status).toBe(400);
      const body = (await res.json()) as { detail: string };
      expect(body.detail).toBe("Invalid API path segment");
    }

    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("refuses to HMAC-sign spoofed x-forwarded-host or cross-site mutations", async () => {
    process.env.APP_PUBLIC_URL = "https://app.example.com";
    process.env.SESSION_SECRET = "test-session-secret-0123456789abcdef";

    const capturedHeaders: Headers[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation((_url, init) => {
      capturedHeaders.push(new Headers(init?.headers));
      return Promise.resolve(
        new Response(JSON.stringify({ ok: true }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        })
      );
    });

    const spoofedReq = new NextRequest("https://127.0.0.1:3000/api/v1/trades", {
      method: "POST",
      headers: {
        host: "127.0.0.1:3000",
        "x-forwarded-proto": "https",
        "x-forwarded-host": "evil.attacker.example",
        origin: "https://evil.attacker.example",
        "content-type": "application/json",
      },
      body: JSON.stringify({ hello: "world" }),
    });
    const res1 = await POST(spoofedReq, { params: Promise.resolve({ path: ["trades"] }) });
    expect(res1.status).toBe(200);
    expect(capturedHeaders.at(-1)?.get("x-tj-proxy-sig")).toBeNull();

    const crossSiteReq = new NextRequest("https://127.0.0.1:3000/api/v1/trades", {
      method: "POST",
      headers: {
        host: "127.0.0.1:3000",
        "x-forwarded-proto": "https",
        "x-forwarded-host": "app.example.com",
        origin: "https://app.example.com",
        "sec-fetch-site": "cross-site",
        "content-type": "application/json",
      },
      body: JSON.stringify({ hello: "world" }),
    });
    const res2 = await POST(crossSiteReq, { params: Promise.resolve({ path: ["trades"] }) });
    expect(res2.status).toBe(200);
    expect(capturedHeaders.at(-1)?.get("x-tj-proxy-sig")).toBeNull();

    const validReq = new NextRequest("https://127.0.0.1:3000/api/v1/trades", {
      method: "POST",
      headers: {
        host: "127.0.0.1:3000",
        "x-forwarded-proto": "https",
        "x-forwarded-host": "app.example.com",
        origin: "https://app.example.com",
        "sec-fetch-site": "same-origin",
        "content-type": "application/json",
      },
      body: JSON.stringify({ hello: "world" }),
    });
    const res3 = await POST(validReq, { params: Promise.resolve({ path: ["trades"] }) });
    expect(res3.status).toBe(200);
    expect(capturedHeaders.at(-1)?.get("x-tj-proxy-origin")).toBe("https://app.example.com");
    expect(capturedHeaders.at(-1)?.get("x-tj-proxy-sig")).toMatch(/^[a-f0-9]{64}$/);
  });

  it("refuses unverified x-forwarded-host in production when allowed origins are unset and forwards x-backup-sha256", async () => {
    const prevNodeEnv = process.env.NODE_ENV;
    (process.env as Record<string, string | undefined>).NODE_ENV = "production";
    process.env.SESSION_SECRET = "test-session-secret-0123456789abcdef";

    try {
      const capturedHeaders: Headers[] = [];
      vi.spyOn(globalThis, "fetch").mockImplementation((_url, init) => {
        capturedHeaders.push(new Headers(init?.headers));
        return Promise.resolve(
          new Response(new Uint8Array([1, 2, 3]), {
            status: 200,
            headers: {
              "Content-Type": "application/octet-stream",
              "X-Backup-SHA256": "deadbeef1234",
            },
          })
        );
      });

      const spoofedReq = new NextRequest("http://127.0.0.1:3000/api/v1/exports/backup.enc", {
        method: "GET",
        headers: {
          host: "127.0.0.1:3000",
          "x-forwarded-proto": "https",
          "x-forwarded-host": "evil.attacker.example",
        },
      });
      const res = await GET(spoofedReq, {
        params: Promise.resolve({ path: ["exports", "backup.enc"] }),
      });

      expect(res.status).toBe(200);
      expect(res.headers.get("x-backup-sha256")).toBe("deadbeef1234");
      expect(capturedHeaders.at(-1)?.get("x-tj-proxy-origin")).toBeNull();
      expect(capturedHeaders.at(-1)?.get("x-tj-proxy-sig")).toBeNull();
    } finally {
      if (prevNodeEnv === undefined) {
        delete (process.env as Record<string, string | undefined>).NODE_ENV;
      } else {
        (process.env as Record<string, string | undefined>).NODE_ENV = prevNodeEnv;
      }
    }
  });
});
