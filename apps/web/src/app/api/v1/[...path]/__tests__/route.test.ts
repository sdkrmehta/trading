import { NextRequest } from "next/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { GET, HEAD, POST } from "../route";

describe("API internal proxy (/api/v1/[...path])", () => {
  const originalEnv = { ...process.env };

  beforeEach(() => {
    process.env = { ...originalEnv };
    delete process.env.API_BASE_URL;
    delete process.env.INTERNAL_API_PORT;
  });

  afterEach(() => {
    process.env = originalEnv;
    vi.restoreAllMocks();
  });

  it("defaults to loopback 127.0.0.1 and forwards proxy headers and Set-Cookie", async () => {
    process.env.INTERNAL_API_PORT = "8123";
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ status: "ok" }), {
        status: 200,
        headers: {
          "content-type": "application/json",
          "set-cookie": "tj_session=abc; HttpOnly; Path=/",
        },
      })
    );

    const req = new NextRequest("https://journal.example.com/api/v1/health?verbose=1", {
      method: "GET",
      headers: {
        host: "journal.example.com",
        cookie: "tj_session=prev",
        "x-forwarded-for": "203.0.113.5",
        "x-forwarded-proto": "https",
      },
    });

    const res = await GET(req, { params: Promise.resolve({ path: ["health"] }) });
    expect(res.status).toBe(200);
    expect(await res.json()).toEqual({ status: "ok" });

    expect(fetchSpy).toHaveBeenCalledTimes(1);
    const [targetUrl, init] = fetchSpy.mock.calls[0];
    expect(String(targetUrl)).toBe("http://127.0.0.1:8123/api/v1/health?verbose=1");
    const forwardedHeaders = init?.headers as Headers;
    expect(forwardedHeaders.get("cookie")).toBe("tj_session=prev");
    expect(forwardedHeaders.get("x-forwarded-for")).toBe("203.0.113.5");
    expect(forwardedHeaders.get("x-forwarded-proto")).toBe("https");
    expect(forwardedHeaders.get("x-forwarded-host")).toBe("journal.example.com");
    expect(res.headers.get("set-cookie")).toContain("tj_session=abc");
  });

  it("supports API_BASE_URL override, HEAD probes, 204 responses, and 502 on upstream failure", async () => {
    process.env.API_BASE_URL = "http://127.0.0.1:9000/";
    const fetchSpy = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(new Response(null, { status: 204 }))
      .mockResolvedValueOnce(new Response(null, { status: 200 }))
      .mockRejectedValueOnce(new Error("ECONNREFUSED"));

    const logoutReq = new NextRequest("https://journal.example.com/api/v1/auth/logout", {
      method: "POST",
      headers: { origin: "https://journal.example.com" },
      body: JSON.stringify({}),
    });
    const logoutRes = await POST(logoutReq, {
      params: Promise.resolve({ path: ["auth", "logout"] }),
    });
    expect(logoutRes.status).toBe(204);
    expect(String(fetchSpy.mock.calls[0][0])).toBe("http://127.0.0.1:9000/api/v1/auth/logout");

    const headReq = new NextRequest("https://journal.example.com/api/v1/health", {
      method: "HEAD",
    });
    const headRes = await HEAD(headReq, { params: Promise.resolve({ path: ["health"] }) });
    expect(headRes.status).toBe(200);

    const failReq = new NextRequest("https://journal.example.com/api/v1/health", {
      method: "GET",
    });
    const failRes = await GET(failReq, { params: Promise.resolve({ path: ["health"] }) });
    expect(failRes.status).toBe(502);
    expect(await failRes.json()).toEqual({ detail: "API service is unreachable" });
  });
});
