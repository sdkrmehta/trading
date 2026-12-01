"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import React, { useEffect, useState } from "react";
import {
  Activity,
  BarChart3,
  BookOpen,
  Bot,
  Compass,
  Link2,
  LogOut,
  Moon,
  Settings,
  Sun,
} from "lucide-react";
import { ApiError, getAuthStatus, getMe, logoutUser } from "@/lib/api";
import type { UserProfile } from "@/lib/types";
import { useTheme } from "./ThemeProvider";

export interface NavItem {
  label: string;
  href: string;
  icon: React.ComponentType<{ className?: string }>;
  phaseBadge?: string;
}

export const NAV_ITEMS: NavItem[] = [
  { label: "Overview", href: "/", icon: Activity },
  { label: "Journal", href: "/journal", icon: BookOpen, phaseBadge: "P1" },
  { label: "Plan", href: "/plan", icon: Compass, phaseBadge: "P1" },
  { label: "Analytics", href: "/analytics", icon: BarChart3, phaseBadge: "P3" },
  { label: "AI Coach", href: "/ai-coach", icon: Bot, phaseBadge: "P4" },
  { label: "Connections", href: "/connections", icon: Link2, phaseBadge: "P2" },
  { label: "Settings", href: "/settings", icon: Settings },
];

interface AppShellProps {
  children: (ctx: {
    user: UserProfile;
    refreshUser: () => Promise<void>;
  }) => React.ReactNode;
}

export function AppShell({ children }: AppShellProps) {
  const pathname = usePathname();
  const router = useRouter();
  const { theme, setTheme, toggleTheme } = useTheme();
  const [user, setUser] = useState<UserProfile | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadSession = async () => {
    try {
      const profile = await getMe();
      setUser(profile);
      setTheme(profile.preferences.theme);
      setError(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        try {
          const status = await getAuthStatus();
          router.replace(status.needs_setup ? "/setup" : "/login");
          return;
        } catch {
          router.replace("/login");
          return;
        }
      }
      setError(err instanceof Error ? err.message : "Unable to load workspace session");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadSession();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleSignOut = async () => {
    try {
      await logoutUser();
    } finally {
      router.replace("/login");
    }
  };

  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-canvas text-sm text-muted">
        Initializing trading workstation...
      </div>
    );
  }

  if (error || !user) {
    return (
      <div className="flex min-h-screen flex-col items-center justify-center gap-3 bg-canvas p-6 text-center">
        <p className="text-sm text-loss">{error ?? "Session unavailable"}</p>
        <button
          type="button"
          onClick={() => void loadSession()}
          className="rounded border border-border bg-surface px-4 py-2 text-xs font-medium text-ink hover:bg-elevated"
        >
          Retry
        </button>
      </div>
    );
  }

  return (
    <div className="flex min-h-screen bg-canvas text-ink">
      <aside className="hidden w-60 shrink-0 flex-col border-r border-border bg-surface md:flex">
        <div className="flex h-14 items-center justify-between border-b border-border px-4">
          <div>
            <div className="text-sm font-semibold tracking-tight">Trading Journal</div>
            <div className="font-mono text-[11px] text-muted">PHASE 0 FOUNDATION</div>
          </div>
        </div>

        <nav className="flex-1 space-y-1 p-3" aria-label="Main navigation">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active =
              item.href === "/" ? pathname === "/" : pathname.startsWith(item.href);
            return (
              <Link
                key={item.href}
                href={item.href}
                className={`flex items-center justify-between rounded-md px-3 py-2 text-sm transition-colors ${
                  active
                    ? "bg-elevated font-medium text-ink"
                    : "text-muted hover:bg-elevated/60 hover:text-ink"
                }`}
              >
                <span className="flex items-center gap-2.5">
                  <Icon className={`h-4 w-4 ${active ? "text-accent" : ""}`} />
                  {item.label}
                </span>
                {item.phaseBadge && (
                  <span className="rounded border border-border px-1.5 py-0.5 font-mono text-[10px] text-muted">
                    {item.phaseBadge}
                  </span>
                )}
              </Link>
            );
          })}
        </nav>

        <div className="border-t border-border p-3 text-xs text-muted">
          <div className="truncate font-medium text-ink">{user.display_name}</div>
          <div className="truncate">{user.email}</div>
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-14 items-center justify-between border-b border-border bg-surface px-4 md:px-6">
          <div className="flex items-center gap-3">
            <span className="font-semibold md:hidden">Trading Journal</span>
            <div className="hidden items-center gap-2 font-mono text-xs text-muted sm:flex">
              <span className="rounded bg-elevated px-2 py-0.5 text-ink">
                TZ: {user.timezone}
              </span>
              <span className="rounded bg-elevated px-2 py-0.5 text-ink">
                BASE: {user.base_currency}
              </span>
              <span className="rounded bg-elevated px-2 py-0.5 text-ink">
                RISK: {user.preferences.default_risk_percent}%
              </span>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={toggleTheme}
              aria-label="Toggle color theme"
              className="inline-flex h-8 w-8 items-center justify-center rounded-md border border-border bg-canvas text-muted hover:text-ink"
            >
              {theme === "dark" ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
            </button>
            <button
              type="button"
              onClick={() => void handleSignOut()}
              className="inline-flex items-center gap-1.5 rounded-md border border-border bg-canvas px-3 py-1.5 text-xs font-medium text-muted hover:text-ink"
            >
              <LogOut className="h-3.5 w-3.5" />
              Sign out
            </button>
          </div>
        </header>

        <nav
          className="flex gap-1 overflow-x-auto border-b border-border bg-surface px-3 py-2 md:hidden"
          aria-label="Mobile navigation"
        >
          {NAV_ITEMS.map((item) => {
            const active =
              item.href === "/" ? pathname === "/" : pathname.startsWith(item.href);
            return (
              <Link
                key={item.href}
                href={item.href}
                className={`shrink-0 rounded px-2.5 py-1 text-xs ${
                  active ? "bg-elevated font-medium text-ink" : "text-muted"
                }`}
              >
                {item.label}
              </Link>
            );
          })}
        </nav>

        <main className="flex-1 p-4 md:p-6">{children({ user, refreshUser: loadSession })}</main>
      </div>
    </div>
  );
}
