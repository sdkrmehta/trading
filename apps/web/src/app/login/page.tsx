"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import React, { useEffect, useState } from "react";
import { BrandLogo } from "@/components/BrandLogo";
import { ApiError, getAuthStatus, loginUser } from "@/lib/api";

export default function LoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [checking, setChecking] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    getAuthStatus()
      .then((status) => {
        if (cancelled) return;
        if (status.needs_setup) {
          router.replace("/setup");
          return;
        }
        setChecking(false);
      })
      .catch(() => {
        if (!cancelled) {
          setChecking(false);
        }
      });
    return () => {
      cancelled = true;
    };
    // Run once on mount to check whether initial owner setup is needed.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await loginUser({ email, password });
      router.replace("/");
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.message);
      } else {
        setError("Unable to sign in right now");
      }
    } finally {
      setSubmitting(false);
    }
  };

  if (checking) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-canvas text-sm text-muted">
        Checking workstation status...
      </div>
    );
  }

  return (
    <main className="flex min-h-screen items-center justify-center bg-canvas p-4">
      <div className="w-full max-w-md rounded-lg border border-border bg-surface p-6">
        <div className="border-b border-border pb-4">
          <div className="flex items-center gap-3">
            <BrandLogo size="lg" showText={false} />
            <div>
              <p className="font-mono text-xs uppercase tracking-wider text-accent">
                Private Workstation
              </p>
              <h1 className="mt-0.5 text-xl font-semibold tracking-tight text-ink">
                Sign in to Trading Journal
              </h1>
            </div>
          </div>
          <p className="mt-2.5 text-xs text-muted">
            Authenticated session via HttpOnly cookie. No credentials are stored in browser storage.
          </p>
        </div>

        <form onSubmit={(e) => void handleSubmit(e)} className="mt-5 space-y-4">
          {error && (
            <div
              role="alert"
              className="rounded border border-loss/40 bg-loss/10 px-3 py-2 text-xs text-loss"
            >
              {error}
            </div>
          )}

          <div>
            <label htmlFor="login-email" className="block text-xs font-medium text-muted">
              Email
            </label>
            <input
              id="login-email"
              type="email"
              required
              autoComplete="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              className="mt-1 w-full rounded-md border border-border bg-canvas px-3 py-2 text-sm text-ink focus:border-accent focus:outline-none"
              placeholder="trader@example.com"
            />
          </div>

          <div>
            <label htmlFor="login-password" className="block text-xs font-medium text-muted">
              Password
            </label>
            <input
              id="login-password"
              type="password"
              required
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="mt-1 w-full rounded-md border border-border bg-canvas px-3 py-2 text-sm text-ink focus:border-accent focus:outline-none"
              placeholder="••••••••••••"
            />
          </div>

          <button
            type="submit"
            disabled={submitting}
            className="w-full rounded-md bg-accent px-4 py-2 text-sm font-medium text-white transition-opacity hover:opacity-90 disabled:opacity-50"
          >
            {submitting ? "Signing in..." : "Sign in"}
          </button>
        </form>

        <div className="mt-4 text-center text-xs text-muted">
          First-time deployment?{" "}
          <Link href="/setup" className="text-accent hover:underline">
            Initialize owner account
          </Link>
        </div>
      </div>
    </main>
  );
}
