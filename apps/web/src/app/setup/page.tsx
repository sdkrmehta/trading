"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import React, { useEffect, useState } from "react";
import { BrandLogo } from "@/components/BrandLogo";
import { ApiError, getAuthStatus, setupOwner } from "@/lib/api";

const COMMON_TIMEZONES = [
  "UTC",
  "Asia/Kolkata",
  "America/New_York",
  "Europe/London",
  "Asia/Singapore",
  "Asia/Tokyo",
];

const COMMON_CURRENCIES = ["USD", "INR", "EUR", "GBP", "JPY", "AUD", "SGD"];

export default function SetupPage() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [displayName, setDisplayName] = useState("Owner");
  const [timezone, setTimezone] = useState("UTC");
  const [baseCurrency, setBaseCurrency] = useState("USD");
  const [checking, setChecking] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    getAuthStatus()
      .then((status) => {
        if (cancelled) return;
        if (!status.needs_setup) {
          router.replace("/login");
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
    // Run once on mount to redirect if initial setup is already complete.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await setupOwner({
        email,
        password,
        display_name: displayName,
        timezone,
        base_currency: baseCurrency,
      });
      router.replace("/");
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.message);
      } else {
        setError("Setup failed. Verify API connectivity.");
      }
    } finally {
      setSubmitting(false);
    }
  };

  if (checking) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-canvas text-sm text-muted">
        Checking setup status...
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
                Initial Bootstrap
              </p>
              <h1 className="mt-0.5 text-xl font-semibold tracking-tight text-ink">
                Create Journal Owner Account
              </h1>
            </div>
          </div>
          <p className="mt-2.5 text-xs text-muted">
            One-time setup for your private journal. Public registration stays disabled by default.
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
            <label htmlFor="setup-name" className="block text-xs font-medium text-muted">
              Display Name
            </label>
            <input
              id="setup-name"
              type="text"
              required
              value={displayName}
              onChange={(e) => setDisplayName(e.target.value)}
              className="mt-1 w-full rounded-md border border-border bg-canvas px-3 py-2 text-sm text-ink focus:border-accent focus:outline-none"
            />
          </div>

          <div>
            <label htmlFor="setup-email" className="block text-xs font-medium text-muted">
              Owner Email
            </label>
            <input
              id="setup-email"
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              className="mt-1 w-full rounded-md border border-border bg-canvas px-3 py-2 text-sm text-ink focus:border-accent focus:outline-none"
              placeholder="owner@example.com"
            />
          </div>

          <div>
            <label htmlFor="setup-password" className="block text-xs font-medium text-muted">
              Password (minimum 10 characters)
            </label>
            <input
              id="setup-password"
              type="password"
              required
              minLength={10}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="mt-1 w-full rounded-md border border-border bg-canvas px-3 py-2 text-sm text-ink focus:border-accent focus:outline-none"
            />
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label htmlFor="setup-tz" className="block text-xs font-medium text-muted">
                Display Timezone
              </label>
              <select
                id="setup-tz"
                value={timezone}
                onChange={(e) => setTimezone(e.target.value)}
                className="mt-1 w-full rounded-md border border-border bg-canvas px-2.5 py-2 text-sm text-ink focus:border-accent focus:outline-none"
              >
                {COMMON_TIMEZONES.map((tz) => (
                  <option key={tz} value={tz}>
                    {tz}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label htmlFor="setup-ccy" className="block text-xs font-medium text-muted">
                Base Currency
              </label>
              <select
                id="setup-ccy"
                value={baseCurrency}
                onChange={(e) => setBaseCurrency(e.target.value)}
                className="mt-1 w-full rounded-md border border-border bg-canvas px-2.5 py-2 text-sm text-ink focus:border-accent focus:outline-none"
              >
                {COMMON_CURRENCIES.map((ccy) => (
                  <option key={ccy} value={ccy}>
                    {ccy}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <button
            type="submit"
            disabled={submitting}
            className="w-full rounded-md bg-accent px-4 py-2 text-sm font-medium text-white transition-opacity hover:opacity-90 disabled:opacity-50"
          >
            {submitting ? "Creating account..." : "Complete Setup"}
          </button>
        </form>

        <div className="mt-4 text-center text-xs text-muted">
          Already initialized?{" "}
          <Link href="/login" className="text-accent hover:underline">
            Return to sign in
          </Link>
        </div>
      </div>
    </main>
  );
}
