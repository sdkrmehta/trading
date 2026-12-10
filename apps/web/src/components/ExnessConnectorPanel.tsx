"use client";

import React, { useCallback, useEffect, useState } from "react";
import { RefreshCw, ShieldCheck, Trash2 } from "lucide-react";
import {
  ApiError,
  connectExnessAccount,
  getDataQualityDashboard,
  getExnessSyncHealth,
  listExnessAccounts,
  revokeExnessCredentials,
  syncExnessAccount,
  testExnessAccount,
} from "@/lib/api";
import type {
  DataQualityDashboard,
  ExnessAccountStatus,
  ExnessSyncHealth,
} from "@/lib/types";

interface ExnessConnectorPanelProps {
  onSynced?: () => void;
}

export function ExnessConnectorPanel({ onSynced }: ExnessConnectorPanelProps) {
  const [exnessAccounts, setExnessAccounts] = useState<ExnessAccountStatus[]>([]);
  const [quality, setQuality] = useState<DataQualityDashboard | null>(null);
  const [selectedHealth, setSelectedHealth] = useState<ExnessSyncHealth | null>(null);

  // Connect / Update form
  const [editingAccountId, setEditingAccountId] = useState<string | null>(null);
  const [accountName, setAccountName] = useState("Exness Trading Account");
  const [externalId, setExternalId] = useState("");
  const [accessPoint, setAccessPoint] = useState("https://api.exness-api.com");
  const [credMode, setCredMode] = useState<"encrypted_db" | "env_vars">("encrypted_db");
  const [apiKey, setApiKey] = useState("");
  const [privateKey, setPrivateKey] = useState("");
  const [readOnlyConfirmed, setReadOnlyConfirmed] = useState(true);

  const [busyId, setBusyId] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadAll = useCallback(async () => {
    try {
      const [accts, qual] = await Promise.all([
        listExnessAccounts(),
        getDataQualityDashboard(),
      ]);
      setExnessAccounts(accts);
      setQuality(qual);
    } catch {
      // Handled silently on initial load
    }
  }, []);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const startEditAccount = (acct: ExnessAccountStatus) => {
    setError(null);
    setMessage(null);
    setEditingAccountId(acct.account_id);
    setAccountName(acct.account_name);
    setExternalId(acct.external_account_id);
    setAccessPoint(acct.access_point_url || "https://api.exness-api.com");
    setCredMode(acct.credential_mode === "env_vars" ? "env_vars" : "encrypted_db");
    setApiKey("");
    setPrivateKey("");
    setReadOnlyConfirmed(true);
  };

  const cancelEditAccount = () => {
    setEditingAccountId(null);
    setAccountName("Exness Trading Account");
    setExternalId("");
    setAccessPoint("https://api.exness-api.com");
    setCredMode("encrypted_db");
    setApiKey("");
    setPrivateKey("");
  };

  const handleConnect = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setMessage(null);
    setBusyId("connect");
    try {
      const wasEditing = Boolean(editingAccountId);
      const res = await connectExnessAccount({
        account_id: editingAccountId ?? undefined,
        account_name: accountName,
        external_account_id: externalId,
        access_point_url: accessPoint,
        credential_mode: credMode,
        api_key: credMode === "encrypted_db" ? apiKey : undefined,
        private_key: credMode === "encrypted_db" ? privateKey : undefined,
        read_only_confirmed: readOnlyConfirmed,
      });
      cancelEditAccount();
      setMessage(
        `${wasEditing ? "Updated" : "Saved"} Exness account ${res.external_account_id} (${
          res.api_key_masked ?? res.credential_mode
        }).`
      );
      await loadAll();
      onSynced?.();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to connect Exness account");
    } finally {
      setBusyId(null);
    }
  };

  const handleTest = async (acctId: string) => {
    setError(null);
    setMessage(null);
    setBusyId(acctId);
    try {
      const res = await testExnessAccount(acctId);
      setMessage(
        `Connection OK (${res.external_account_id}): ${res.account_currency}, ` +
          `accounting=${res.accounting_mode}, history cap=${res.history_max_days ?? "?"}d.`
      );
      await loadAll();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Connection test failed");
    } finally {
      setBusyId(null);
    }
  };

  const handleSync = async (acctId: string, fullSync = false) => {
    setError(null);
    setMessage(null);
    setBusyId(acctId);
    try {
      const job = await syncExnessAccount(
        acctId,
        fullSync ? { fullSync: true } : undefined
      );
      setMessage(
        `Sync ${job.status}: ${job.executions_imported} executions, ` +
          `${job.cash_imported} cash movements, ${job.reconstructed_trades} trades, ` +
          `${job.duplicates_skipped} duplicates skipped.`
      );
      const health = await getExnessSyncHealth(acctId);
      setSelectedHealth(health);
      await loadAll();
      onSynced?.();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Sync failed");
      await loadAll();
    } finally {
      setBusyId(null);
    }
  };

  const handleViewHealth = async (acctId: string) => {
    setError(null);
    try {
      const health = await getExnessSyncHealth(acctId);
      setSelectedHealth(health);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load sync health");
    }
  };

  const handleRevoke = async (acctId: string) => {
    setError(null);
    setMessage(null);
    try {
      await revokeExnessCredentials(acctId);
      setMessage("Exness API credentials revoked and wiped from account storage.");
      await loadAll();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to revoke credentials");
    }
  };

  return (
    <div className="space-y-6">
      <section className="space-y-4 rounded-lg border border-border bg-surface p-5">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border pb-3">
          <div>
            <h2 className="text-sm font-semibold">Exness Trading API (Read-Only Connector)</h2>
            <p className="text-xs text-muted">
              Ed25519 request-signed GET endpoints only. Credentials are envelope-encrypted at rest or read from server env vars.
            </p>
          </div>
          <span className="rounded border border-border bg-elevated px-2 py-0.5 font-mono text-[10px] text-accent">
            PHASE 2 LIVE
          </span>
        </div>

        {error && (
          <div role="alert" className="rounded border border-loss/40 bg-loss/10 px-3 py-2 text-xs text-loss">
            {error}
          </div>
        )}
        {message && (
          <div className="rounded border border-gain/40 bg-gain/10 px-3 py-2 text-xs text-gain">
            {message}
          </div>
        )}

        <div className="grid gap-6 lg:grid-cols-3">
          <form onSubmit={(e) => void handleConnect(e)} className="space-y-3 rounded border border-border bg-canvas p-4">
            <div className="flex items-center justify-between gap-2">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-muted">
                {editingAccountId ? `Update Credentials (${externalId})` : "Link Exness Account"}
              </h3>
              {editingAccountId && (
                <button
                  type="button"
                  onClick={cancelEditAccount}
                  className="text-[11px] text-muted underline hover:text-ink"
                >
                  Cancel
                </button>
              )}
            </div>
            <input
              type="text"
              required
              placeholder="Account Name"
              value={accountName}
              onChange={(e) => setAccountName(e.target.value)}
              className="w-full rounded border border-border bg-surface px-2.5 py-1.5 text-xs"
            />
            <input
              type="text"
              required
              placeholder="Exness Account ID (e.g. 123456789)"
              value={externalId}
              onChange={(e) => setExternalId(e.target.value)}
              className="w-full rounded border border-border bg-surface px-2.5 py-1.5 font-mono text-xs"
            />
            <input
              type="url"
              required
              placeholder="https://api.exness-api.com"
              value={accessPoint}
              onChange={(e) => setAccessPoint(e.target.value)}
              className="w-full rounded border border-border bg-surface px-2.5 py-1.5 font-mono text-xs"
            />
            <select
              value={credMode}
              onChange={(e) => setCredMode(e.target.value as "encrypted_db" | "env_vars")}
              className="w-full rounded border border-border bg-surface px-2.5 py-1.5 text-xs"
            >
              <option value="encrypted_db">Encrypted Secret in MongoDB</option>
              <option value="env_vars">Use Server Env Secrets (EXNESS_API_KEY)</option>
            </select>

            {credMode === "encrypted_db" ? (
              <>
                <input
                  type="text"
                  required
                  placeholder="EXN-API-KEY (e.g. exnsk-...)"
                  value={apiKey}
                  onChange={(e) => setApiKey(e.target.value)}
                  className="w-full rounded border border-border bg-surface px-2.5 py-1.5 font-mono text-xs"
                />
                <textarea
                  rows={2}
                  required
                  placeholder="Ed25519 Private Key (PEM, 64-char hex, or base64 seed)"
                  value={privateKey}
                  onChange={(e) => setPrivateKey(e.target.value)}
                  className="w-full rounded border border-border bg-surface px-2.5 py-1.5 font-mono text-xs"
                />
              </>
            ) : (
              <div className="rounded border border-border bg-surface px-2.5 py-2 text-[11px] text-muted">
                Reads <span className="font-mono text-ink">EXNESS_API_KEY</span> and{" "}
                <span className="font-mono text-ink">EXNESS_PRIVATE_KEY</span> from your Render /
                server environment variables at runtime.
              </div>
            )}

            <label className="flex items-start gap-2 text-[11px] text-muted">
              <input
                type="checkbox"
                checked={readOnlyConfirmed}
                onChange={(e) => setReadOnlyConfirmed(e.target.checked)}
                className="mt-0.5"
              />
              <span>Confirm this API key is restricted to read-only access (no trading permissions).</span>
            </label>

            <button
              type="submit"
              disabled={busyId === "connect"}
              className="w-full rounded bg-accent px-4 py-1.5 text-xs font-medium text-white hover:opacity-90 disabled:opacity-50"
            >
              {busyId === "connect"
                ? "Saving..."
                : editingAccountId
                  ? "Update Read-Only Connection"
                  : "Save Read-Only Connection"}
            </button>
          </form>

          <div className="space-y-3 lg:col-span-2">
            {exnessAccounts.length === 0 ? (
              <div className="rounded border border-border bg-canvas p-6 text-center text-xs text-muted">
                No Exness API accounts linked yet.
              </div>
            ) : (
              exnessAccounts.map((acct) => (
                <div key={acct.account_id} className="space-y-2 rounded border border-border bg-canvas p-4 text-xs">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <div className="font-semibold text-ink">
                        {acct.account_name} ({acct.external_account_id})
                      </div>
                      <div className="font-mono text-[11px] text-muted">
                        {acct.account_currency} &middot; {acct.accounting_mode} &middot; key:{" "}
                        {acct.api_key_masked ?? acct.credential_mode}
                        {!acct.has_credentials && (
                          <span className="ml-2 text-loss">(missing / expired — click Update Key)</span>
                        )}
                      </div>
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      <button
                        type="button"
                        onClick={() => startEditAccount(acct)}
                        className="rounded border border-border bg-surface px-2.5 py-1 text-[11px] hover:bg-elevated"
                      >
                        Update Key
                      </button>
                      <button
                        type="button"
                        disabled={!acct.has_credentials || busyId === acct.account_id}
                        onClick={() => void handleTest(acct.account_id)}
                        className="inline-flex items-center gap-1 rounded border border-border bg-surface px-2.5 py-1 text-[11px] hover:bg-elevated disabled:opacity-40"
                      >
                        <ShieldCheck className="h-3 w-3 text-accent" /> Test
                      </button>
                      <button
                        type="button"
                        disabled={!acct.has_credentials || busyId === acct.account_id}
                        onClick={() => void handleSync(acct.account_id)}
                        className="inline-flex items-center gap-1 rounded bg-accent px-2.5 py-1 text-[11px] font-medium text-white hover:opacity-90 disabled:opacity-40"
                      >
                        <RefreshCw className="h-3 w-3" /> Sync Now
                      </button>
                      <button
                        type="button"
                        disabled={!acct.has_credentials || busyId === acct.account_id}
                        onClick={() => void handleSync(acct.account_id, true)}
                        className="rounded border border-border bg-surface px-2.5 py-1 text-[11px] hover:bg-elevated disabled:opacity-40"
                      >
                        Full Resync
                      </button>
                      <button
                        type="button"
                        onClick={() => void handleViewHealth(acct.account_id)}
                        className="rounded border border-border bg-surface px-2.5 py-1 text-[11px] hover:bg-elevated"
                      >
                        Sync Health
                      </button>
                      {acct.has_credentials && (
                        <button
                          type="button"
                          onClick={() => void handleRevoke(acct.account_id)}
                          aria-label="Revoke Exness credentials"
                          className="inline-flex items-center gap-1 rounded border border-loss/40 px-2 py-1 text-[11px] text-loss hover:bg-loss/10"
                        >
                          <Trash2 className="h-3 w-3" /> Revoke
                        </button>
                      )}
                    </div>
                  </div>
                  {acct.history_coverage_warning && (
                    <div className="text-[11px] text-muted">{acct.history_coverage_warning}</div>
                  )}
                  {acct.reconciliation_warnings.length > 0 && (
                    <div className="rounded border border-loss/40 bg-loss/10 px-2.5 py-1.5 text-[11px] text-loss">
                      {acct.reconciliation_warnings.join(" | ")}
                    </div>
                  )}
                </div>
              ))
            )}

            {selectedHealth && (
              <div className="rounded border border-border bg-canvas p-3">
                <div className="mb-2 flex items-center justify-between text-xs font-semibold">
                  <span>Recent Sync Jobs ({selectedHealth.account.account_name})</span>
                  <span className="font-mono text-[11px] text-muted">
                    Last cursor: {selectedHealth.account.last_cursor ?? "—"}
                  </span>
                </div>
                <div className="overflow-x-auto">
                  <table className="w-full text-left font-mono text-[11px]">
                    <thead className="border-b border-border text-muted">
                      <tr>
                        <th className="py-1">Started</th>
                        <th className="py-1">Status</th>
                        <th className="py-1">Deals</th>
                        <th className="py-1">Orders</th>
                        <th className="py-1">Imported</th>
                        <th className="py-1">Dupes</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-border">
                      {selectedHealth.recent_jobs.map((j) => (
                        <React.Fragment key={j.id}>
                          <tr>
                            <td className="py-1 text-muted">{j.started_at.slice(0, 16)}</td>
                            <td
                              className={`py-1 uppercase ${
                                j.status === "failed" || j.status === "rate_limited"
                                  ? "text-loss"
                                  : j.status === "succeeded"
                                    ? "text-gain"
                                    : ""
                              }`}
                            >
                              {j.status}
                            </td>
                            <td className="py-1">{j.deals_fetched}</td>
                            <td className="py-1">{j.orders_fetched}</td>
                            <td className="py-1">
                              {j.executions_imported}E / {j.cash_imported}C
                            </td>
                            <td className="py-1 text-muted">{j.duplicates_skipped}</td>
                          </tr>
                          {j.errors.length > 0 && (
                            <tr>
                              <td colSpan={6} className="pb-1.5 font-sans text-[11px] text-loss">
                                {j.errors.join(" | ")}
                              </td>
                            </tr>
                          )}
                        </React.Fragment>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
          </div>
        </div>
      </section>

      {/* Blueprint Section 13.3 Data Quality Dashboard */}
      {quality && (
        <section className="space-y-3 rounded-lg border border-border bg-surface p-5">
          <h2 className="text-sm font-semibold">Data Quality Dashboard</h2>
          <div className="grid gap-3 font-mono text-xs sm:grid-cols-4">
            <div className="rounded border border-border bg-canvas p-3">
              <div className="text-[10px] text-muted">BROKER-LINKED TRADES</div>
              <div className="mt-1 text-base font-semibold text-ink">{quality.broker_linked_pct}%</div>
            </div>
            <div className="rounded border border-border bg-canvas p-3">
              <div className="text-[10px] text-muted">COMPLETE FEES COVERAGE</div>
              <div className="mt-1 text-base font-semibold text-ink">{quality.complete_fees_pct}%</div>
            </div>
            <div className="rounded border border-border bg-canvas p-3">
              <div className="text-[10px] text-muted">DUPLICATES PREVENTED</div>
              <div className="mt-1 text-base font-semibold text-gain">
                {quality.duplicate_events_prevented}
              </div>
            </div>
            <div className="rounded border border-border bg-canvas p-3">
              <div className="text-[10px] text-muted">SYNC FAILURES / UNCLASSIFIED</div>
              <div className="mt-1 text-base font-semibold text-ink">
                {quality.sync_failures_count} / {quality.unclassified_trades}
              </div>
            </div>
          </div>
          {quality.unresolved_symbols.length > 0 && (
            <div className="rounded border border-loss/40 bg-loss/10 px-3 py-2 font-mono text-xs text-loss">
              Unresolved symbols requiring custom instrument or alias mapping:{" "}
              {quality.unresolved_symbols.join(", ")}
            </div>
          )}
        </section>
      )}
    </div>
  );
}
