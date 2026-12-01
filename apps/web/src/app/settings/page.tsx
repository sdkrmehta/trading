"use client";

import React, { useEffect, useState } from "react";
import { AppShell } from "@/components/AppShell";
import { useTheme } from "@/components/ThemeProvider";
import {
  ApiError,
  getAiSettings,
  getAuditLogs,
  getReadiness,
  testAiConnection,
  updateAiSettings,
  updateMe,
} from "@/lib/api";
import type {
  AiProviderName,
  AiSettings,
  AuditLogItem,
  ReadinessStatus,
  ThemeMode,
  UserProfile,
} from "@/lib/types";

function SettingsContent({
  user,
  refreshUser,
}: {
  user: UserProfile;
  refreshUser: () => Promise<void>;
}) {
  const { setTheme } = useTheme();
  const [displayName, setDisplayName] = useState(user.display_name);
  const [timezone, setTimezone] = useState(user.timezone);
  const [baseCurrency, setBaseCurrency] = useState(user.base_currency);
  const [prefTheme, setPrefTheme] = useState<ThemeMode>(user.preferences.theme);
  const [riskPercent, setRiskPercent] = useState(user.preferences.default_risk_percent);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const [readiness, setReadiness] = useState<ReadinessStatus | null>(null);
  const [auditItems, setAuditItems] = useState<AuditLogItem[]>([]);

  // Phase 4 AI Provider & Spend Cap Settings
  const [aiSettings, setAiSettings] = useState<AiSettings | null>(null);
  const [aiProvider, setAiProvider] = useState<AiProviderName>("gemini");
  const [aiModel, setAiModel] = useState("gemini-3.8-flash");
  const [dailyCap, setDailyCap] = useState("2.00");
  const [monthlyCap, setMonthlyCap] = useState("25.00");
  const [geminiKeyInput, setGeminiKeyInput] = useState("");
  const [groqKeyInput, setGroqKeyInput] = useState("");
  const [openrouterKeyInput, setOpenrouterKeyInput] = useState("");
  const [aiMessage, setAiMessage] = useState<string | null>(null);
  const [aiError, setAiError] = useState<string | null>(null);
  const [aiBusy, setAiBusy] = useState(false);

  const loadDiagnostics = async () => {
    try {
      const [ready, audits, aiCfg] = await Promise.all([
        getReadiness(),
        getAuditLogs(15, 0),
        getAiSettings().catch(() => null),
      ]);
      setReadiness(ready);
      setAuditItems(audits.items);
      if (aiCfg) {
        setAiSettings(aiCfg);
        setAiProvider(aiCfg.default_provider);
        setAiModel(aiCfg.default_model);
        setDailyCap(aiCfg.daily_cost_cap_usd);
        setMonthlyCap(aiCfg.monthly_cost_cap_usd);
      }
    } catch {
      // Keep UI usable even if readiness check fails temporarily.
    }
  };

  useEffect(() => {
    void loadDiagnostics();
  }, []);

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setMessage(null);
    setError(null);
    try {
      const updated = await updateMe({
        display_name: displayName,
        timezone,
        base_currency: baseCurrency,
        preferences: {
          theme: prefTheme,
          default_risk_percent: riskPercent,
        },
      });
      setTheme(updated.preferences.theme);
      await refreshUser();
      await loadDiagnostics();
      setMessage("Settings saved and recorded in audit log.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save settings");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <div className="border-b border-border pb-4">
        <h1 className="text-xl font-semibold tracking-tight">Settings & Foundation Health</h1>
        <p className="mt-1 text-sm text-muted">
          Configure reporting base currency, IANA timezone, theme, and inspect user-scoped audit events.
        </p>
      </div>

      <form
        onSubmit={(e) => void handleSave(e)}
        className="space-y-4 rounded-lg border border-border bg-surface p-5"
      >
        <h2 className="text-sm font-semibold">Profile & Preferences</h2>

        {message && (
          <div className="rounded border border-gain/40 bg-gain/10 px-3 py-2 text-xs text-gain">
            {message}
          </div>
        )}
        {error && (
          <div className="rounded border border-loss/40 bg-loss/10 px-3 py-2 text-xs text-loss">
            {error}
          </div>
        )}

        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label htmlFor="pref-name" className="block text-xs font-medium text-muted">
              Display Name
            </label>
            <input
              id="pref-name"
              type="text"
              required
              value={displayName}
              onChange={(e) => setDisplayName(e.target.value)}
              className="mt-1 w-full rounded-md border border-border bg-canvas px-3 py-2 text-sm text-ink focus:border-accent focus:outline-none"
            />
          </div>

          <div>
            <label htmlFor="pref-tz" className="block text-xs font-medium text-muted">
              IANA Timezone
            </label>
            <input
              id="pref-tz"
              type="text"
              required
              value={timezone}
              onChange={(e) => setTimezone(e.target.value)}
              className="mt-1 w-full rounded-md border border-border bg-canvas px-3 py-2 font-mono text-sm text-ink focus:border-accent focus:outline-none"
              placeholder="Asia/Kolkata"
            />
          </div>

          <div>
            <label htmlFor="pref-ccy" className="block text-xs font-medium text-muted">
              Base Reporting Currency (ISO-3)
            </label>
            <input
              id="pref-ccy"
              type="text"
              required
              maxLength={3}
              value={baseCurrency}
              onChange={(e) => setBaseCurrency(e.target.value.toUpperCase())}
              className="mt-1 w-full rounded-md border border-border bg-canvas px-3 py-2 font-mono text-sm text-ink focus:border-accent focus:outline-none"
              placeholder="USD"
            />
          </div>

          <div>
            <label htmlFor="pref-risk" className="block text-xs font-medium text-muted">
              Default Risk Per Trade (%)
            </label>
            <input
              id="pref-risk"
              type="text"
              required
              value={riskPercent}
              onChange={(e) => setRiskPercent(e.target.value)}
              className="mt-1 w-full rounded-md border border-border bg-canvas px-3 py-2 font-mono text-sm text-ink focus:border-accent focus:outline-none"
              placeholder="1.0"
            />
          </div>

          <div>
            <label htmlFor="pref-theme" className="block text-xs font-medium text-muted">
              Workstation Theme
            </label>
            <select
              id="pref-theme"
              value={prefTheme}
              onChange={(e) => setPrefTheme(e.target.value as ThemeMode)}
              className="mt-1 w-full rounded-md border border-border bg-canvas px-3 py-2 text-sm text-ink focus:border-accent focus:outline-none"
            >
              <option value="dark">Dark (Default)</option>
              <option value="light">Light</option>
            </select>
          </div>
        </div>

        <div className="pt-2">
          <button
            type="submit"
            disabled={saving}
            className="rounded-md bg-accent px-4 py-2 text-sm font-medium text-white hover:opacity-90 disabled:opacity-50"
          >
            {saving ? "Saving..." : "Save Preferences"}
          </button>
        </div>
      </form>

      <section className="rounded-lg border border-border bg-surface p-5">
        <h2 className="text-sm font-semibold">Backend Readiness Checks</h2>
        <div className="mt-3 grid gap-3 font-mono text-xs sm:grid-cols-3">
          <div className="rounded border border-border bg-canvas p-3">
            <div className="text-muted">DATABASE PING</div>
            <div className="mt-1 text-sm font-semibold text-ink">
              {readiness?.checks.database ?? "checking..."}
            </div>
          </div>
          <div className="rounded border border-border bg-canvas p-3">
            <div className="text-muted">INDEX BOOTSTRAP</div>
            <div className="mt-1 text-sm font-semibold text-ink">
              {readiness ? String(readiness.checks.indexes_ready) : "checking..."}
            </div>
          </div>
          <div className="rounded border border-border bg-canvas p-3">
            <div className="text-muted">ENCRYPTION KEY</div>
            <div className="mt-1 text-sm font-semibold text-ink">
              {readiness ? String(readiness.checks.encryption_configured) : "checking..."}
            </div>
          </div>
        </div>
      </section>

      <section className="space-y-4 rounded-lg border border-border bg-surface p-5">
        <div className="flex flex-col justify-between gap-2 border-b border-border pb-3 sm:flex-row sm:items-center">
          <div>
            <h2 className="text-sm font-semibold">AI Provider Settings &amp; Model Usage</h2>
            <p className="text-xs text-muted">
              BYOK API keys are envelope-encrypted at rest and never exposed in browser logs or AI prompts.
            </p>
          </div>
          <button
            type="button"
            disabled={aiBusy}
            onClick={() => {
              void (async () => {
                setAiBusy(true);
                setAiError(null);
                setAiMessage(null);
                try {
                  const res = await testAiConnection({ provider: aiProvider, model: aiModel });
                  setAiMessage(
                    `Connected to ${res.provider}/${res.model} (${res.latency_ms}ms): ${res.message}`
                  );
                } catch (err) {
                  setAiError(err instanceof ApiError ? err.message : "AI connection test failed");
                } finally {
                  setAiBusy(false);
                }
              })();
            }}
            className="rounded border border-border bg-elevated px-3 py-1.5 text-xs font-medium text-ink hover:bg-border disabled:opacity-50"
          >
            Test AI Connection
          </button>
        </div>

        {aiMessage && (
          <div className="rounded border border-gain/40 bg-gain/10 px-3 py-2 text-xs text-gain">
            {aiMessage}
          </div>
        )}
        {aiError && (
          <div className="rounded border border-loss/40 bg-loss/10 px-3 py-2 text-xs text-loss">
            {aiError}
          </div>
        )}

        {aiSettings && (
          <div className="grid gap-3 font-mono text-xs sm:grid-cols-4">
            <div className="rounded border border-border bg-canvas p-3">
              <div className="text-[10px] text-muted">TODAY SPEND / CAP</div>
              <div className="mt-1 font-semibold text-ink">
                ${aiSettings.usage.daily_spend_usd} / ${aiSettings.usage.daily_cap_usd}
              </div>
            </div>
            <div className="rounded border border-border bg-canvas p-3">
              <div className="text-[10px] text-muted">MONTH SPEND / CAP</div>
              <div className="mt-1 font-semibold text-ink">
                ${aiSettings.usage.monthly_spend_usd} / ${aiSettings.usage.monthly_cap_usd}
              </div>
            </div>
            <div className="rounded border border-border bg-canvas p-3">
              <div className="text-[10px] text-muted">TOTAL TOKENS</div>
              <div className="mt-1 font-semibold text-ink">
                {aiSettings.usage.total_tokens.toLocaleString()}
              </div>
            </div>
            <div className="rounded border border-border bg-canvas p-3">
              <div className="text-[10px] text-muted">REVIEWS (CACHE HITS)</div>
              <div className="mt-1 font-semibold text-ink">
                {aiSettings.usage.total_reviews} ({aiSettings.usage.cached_hits})
              </div>
            </div>
          </div>
        )}

        <form
          onSubmit={(e) => {
            e.preventDefault();
            void (async () => {
              setAiBusy(true);
              setAiMessage(null);
              setAiError(null);
              try {
                const updated = await updateAiSettings({
                  default_provider: aiProvider,
                  default_model: aiModel,
                  daily_cost_cap_usd: dailyCap,
                  monthly_cost_cap_usd: monthlyCap,
                  gemini_api_key: geminiKeyInput.trim() || undefined,
                  groq_api_key: groqKeyInput.trim() || undefined,
                  openrouter_api_key: openrouterKeyInput.trim() || undefined,
                });
                setAiSettings(updated);
                setAiModel(updated.default_model);
                setGeminiKeyInput("");
                setGroqKeyInput("");
                setOpenrouterKeyInput("");
                await loadDiagnostics();
                setAiMessage("AI settings saved securely.");
              } catch (err) {
                setAiError(err instanceof ApiError ? err.message : "Failed to save AI settings");
              } finally {
                setAiBusy(false);
              }
            })();
          }}
          className="space-y-3"
        >
          <div className="grid gap-3 sm:grid-cols-4">
            <div>
              <label htmlFor="ai-provider" className="block text-xs text-muted">
                Default Provider
              </label>
              <select
                id="ai-provider"
                value={aiProvider}
                onChange={(e) => {
                  const p = e.target.value as AiProviderName;
                  setAiProvider(p);
                  if (p === "gemini") setAiModel("gemini-3.8-flash");
                  else if (p === "groq") setAiModel("meta-llama/llama-4-scout-17b-16e-instruct");
                  else setAiModel("google/gemini-3.8-flash");
                }}
                className="mt-1 w-full rounded border border-border bg-canvas px-2.5 py-1.5 text-xs text-ink"
              >
                <option value="gemini">Gemini Vision (Primary)</option>
                <option value="groq">Groq (OpenAI-Compat)</option>
                <option value="openrouter">OpenRouter (Multi-Model)</option>
              </select>
            </div>
            <div>
              <label htmlFor="ai-model" className="block text-xs text-muted">
                Model ID
              </label>
              <input
                id="ai-model"
                type="text"
                value={aiModel}
                onChange={(e) => setAiModel(e.target.value)}
                className="mt-1 w-full rounded border border-border bg-canvas px-2.5 py-1.5 font-mono text-xs text-ink"
              />
            </div>
            <div>
              <label htmlFor="ai-daily-cap" className="block text-xs text-muted">
                Daily Spend Cap ($)
              </label>
              <input
                id="ai-daily-cap"
                type="text"
                value={dailyCap}
                onChange={(e) => setDailyCap(e.target.value)}
                className="mt-1 w-full rounded border border-border bg-canvas px-2.5 py-1.5 font-mono text-xs text-ink"
              />
            </div>
            <div>
              <label htmlFor="ai-monthly-cap" className="block text-xs text-muted">
                Monthly Spend Cap ($)
              </label>
              <input
                id="ai-monthly-cap"
                type="text"
                value={monthlyCap}
                onChange={(e) => setMonthlyCap(e.target.value)}
                className="mt-1 w-full rounded border border-border bg-canvas px-2.5 py-1.5 font-mono text-xs text-ink"
              />
            </div>
          </div>

          <div className="grid gap-3 sm:grid-cols-3">
            <div>
              <label htmlFor="ai-gemini-key" className="block text-xs text-muted">
                Gemini Key ({aiSettings?.gemini_key_masked ?? "unset"})
              </label>
              <input
                id="ai-gemini-key"
                type="password"
                placeholder="AIza... (leave blank to keep)"
                value={geminiKeyInput}
                onChange={(e) => setGeminiKeyInput(e.target.value)}
                className="mt-1 w-full rounded border border-border bg-canvas px-2.5 py-1.5 font-mono text-xs text-ink"
              />
            </div>
            <div>
              <label htmlFor="ai-groq-key" className="block text-xs text-muted">
                Groq Key ({aiSettings?.groq_key_masked ?? "unset"})
              </label>
              <input
                id="ai-groq-key"
                type="password"
                placeholder="gsk_... (leave blank to keep)"
                value={groqKeyInput}
                onChange={(e) => setGroqKeyInput(e.target.value)}
                className="mt-1 w-full rounded border border-border bg-canvas px-2.5 py-1.5 font-mono text-xs text-ink"
              />
            </div>
            <div>
              <label htmlFor="ai-openrouter-key" className="block text-xs text-muted">
                OpenRouter Key ({aiSettings?.openrouter_key_masked ?? "unset"})
              </label>
              <input
                id="ai-openrouter-key"
                type="password"
                placeholder="sk-or-... (leave blank to keep)"
                value={openrouterKeyInput}
                onChange={(e) => setOpenrouterKeyInput(e.target.value)}
                className="mt-1 w-full rounded border border-border bg-canvas px-2.5 py-1.5 font-mono text-xs text-ink"
              />
            </div>
          </div>

          <button
            type="submit"
            disabled={aiBusy}
            className="rounded-md bg-accent px-4 py-1.5 text-xs font-medium text-white hover:opacity-90 disabled:opacity-50"
          >
            Save AI Settings
          </button>
        </form>
      </section>

      <section className="rounded-lg border border-border bg-surface">
        <div className="border-b border-border px-5 py-3">
          <h2 className="text-sm font-semibold">Recent Security Audit Events (User-Scoped)</h2>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-border bg-elevated text-muted">
              <tr>
                <th className="px-4 py-2 font-medium">Time (UTC)</th>
                <th className="px-4 py-2 font-medium">Action</th>
                <th className="px-4 py-2 font-medium">Resource</th>
                <th className="px-4 py-2 font-medium">Request ID</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border font-mono">
              {auditItems.length === 0 ? (
                <tr>
                  <td colSpan={4} className="px-4 py-4 text-center text-muted">
                    No audit records found.
                  </td>
                </tr>
              ) : (
                auditItems.map((item) => (
                  <tr key={item.id}>
                    <td className="px-4 py-2 text-muted">{item.created_at}</td>
                    <td className="px-4 py-2 text-ink">{item.action}</td>
                    <td className="px-4 py-2 text-muted">{item.resource_type}</td>
                    <td className="px-4 py-2 text-muted">{item.request_id ?? "—"}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}

export default function SettingsPage() {
  return (
    <AppShell>
      {({ user, refreshUser }) => <SettingsContent user={user} refreshUser={refreshUser} />}
    </AppShell>
  );
}
