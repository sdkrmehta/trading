"use client";

import React, { useCallback, useEffect, useState } from "react";
import { AppShell } from "@/components/AppShell";
import {
  ApiError,
  createAccount,
  createCashMovement,
  createCustomInstrument,
  listAccounts,
  listCashMovements,
  listInstruments,
} from "@/lib/api";
import type {
  AccountingMode,
  AccountType,
  AssetClass,
  CashMovement,
  CashMovementType,
  CostBasisMethod,
  Instrument,
  ProfitCalcMode,
  TradingAccount,
} from "@/lib/types";

function ConnectionsContent() {
  const [accounts, setAccounts] = useState<TradingAccount[]>([]);
  const [instruments, setInstruments] = useState<Instrument[]>([]);
  const [cashList, setCashList] = useState<CashMovement[]>([]);
  const [error, setError] = useState<string | null>(null);

  // New account state
  const [accountName, setAccountName] = useState("");
  const [broker, setBroker] = useState("manual");
  const [accountType, setAccountType] = useState<AccountType>("manual");
  const [currency, setCurrency] = useState("USD");
  const [startingBalance, setStartingBalance] = useState("10000");
  const [accountingMode, setAccountingMode] = useState<AccountingMode>("hedging");
  const [costBasis, setCostBasis] = useState<CostBasisMethod>("weighted_avg");

  // Cash movement state
  const [cashAcctId, setCashAcctId] = useState("");
  const [cashType, setCashType] = useState<CashMovementType>("deposit");
  const [cashAmount, setCashAmount] = useState("");
  const [cashNotes, setCashNotes] = useState("");

  // Custom instrument state
  const [symbol, setSymbol] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [assetClass, setAssetClass] = useState<AssetClass>("forex");
  const [quoteCurrency, setQuoteCurrency] = useState("USD");
  const [contractSize, setContractSize] = useState("100000");
  const [calcMode, setCalcMode] = useState<ProfitCalcMode>("forex");

  const loadAll = useCallback(async () => {
    const [accts, insts, cash] = await Promise.all([
      listAccounts(),
      listInstruments(),
      listCashMovements(),
    ]);
    setAccounts(accts);
    setInstruments(insts);
    setCashList(cash);
    if (!cashAcctId && accts[0]) setCashAcctId(accts[0].id);
  }, [cashAcctId]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const handleCreateAccount = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      await createAccount({
        account_name: accountName,
        broker,
        account_type: accountType,
        account_currency: currency,
        starting_balance: startingBalance,
        accounting_mode: accountingMode,
        cost_basis_method: costBasis,
      });
      setAccountName("");
      await loadAll();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to create account");
    }
  };

  const handleAddCash = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    const acct = accounts.find((a) => a.id === (cashAcctId || accounts[0]?.id));
    if (!acct) {
      setError("Create an account first.");
      return;
    }
    try {
      await createCashMovement({
        account_id: acct.id,
        movement_type: cashType,
        amount: cashAmount,
        currency: acct.account_currency,
        event_time: new Date().toISOString(),
        notes: cashNotes,
      });
      setCashAmount("");
      setCashNotes("");
      await loadAll();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to add cash movement");
    }
  };

  const handleAddInstrument = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      await createCustomInstrument({
        canonical_symbol: symbol,
        display_name: displayName,
        asset_class: assetClass,
        quote_currency: quoteCurrency,
        contract_size: contractSize,
        pip_size: "0.0001",
        tick_size: "0.0001",
        profit_calc_mode: calcMode,
      });
      setSymbol("");
      setDisplayName("");
      await loadAll();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to add instrument");
    }
  };

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <div className="border-b border-border pb-4">
        <h1 className="text-xl font-semibold tracking-tight">
          Accounts, Instruments &amp; Connections
        </h1>
        <p className="mt-1 text-xs text-muted">
          Manage manual/paper accounts, cash flows, and instrument specs. CSV imports arrive in Phase 1B; Exness read-only API sync arrives in Phase 2.
        </p>
      </div>

      {error && (
        <div role="alert" className="rounded border border-loss/40 bg-loss/10 px-3 py-2 text-xs text-loss">
          {error}
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-3">
        <form
          onSubmit={(e) => void handleCreateAccount(e)}
          className="space-y-3 rounded-lg border border-border bg-surface p-4"
        >
          <h2 className="text-sm font-semibold">Add Trading Account</h2>
          <input
            type="text"
            required
            placeholder="Account Name (e.g. Exness Raw Demo)"
            value={accountName}
            onChange={(e) => setAccountName(e.target.value)}
            className="w-full rounded border border-border bg-canvas px-2.5 py-1.5 text-xs"
          />
          <div className="grid grid-cols-2 gap-2">
            <input
              type="text"
              value={broker}
              onChange={(e) => setBroker(e.target.value)}
              placeholder="Broker"
              className="rounded border border-border bg-canvas px-2 py-1.5 text-xs"
            />
            <select
              value={accountType}
              onChange={(e) => setAccountType(e.target.value as AccountType)}
              className="rounded border border-border bg-canvas px-2 py-1.5 text-xs"
            >
              <option value="manual">Manual</option>
              <option value="paper">Paper</option>
              <option value="demo">Demo</option>
              <option value="live">Live</option>
            </select>
          </div>
          <div className="grid grid-cols-2 gap-2">
            <input
              type="text"
              maxLength={3}
              value={currency}
              onChange={(e) => setCurrency(e.target.value.toUpperCase())}
              placeholder="Currency"
              className="rounded border border-border bg-canvas px-2 py-1.5 font-mono text-xs"
            />
            <input
              type="text"
              value={startingBalance}
              onChange={(e) => setStartingBalance(e.target.value)}
              placeholder="Starting Balance"
              className="rounded border border-border bg-canvas px-2 py-1.5 font-mono text-xs"
            />
          </div>
          <div className="grid grid-cols-2 gap-2">
            <div>
              <label className="block text-[11px] text-muted">Accounting Mode</label>
              <select
                value={accountingMode}
                onChange={(e) => setAccountingMode(e.target.value as AccountingMode)}
                className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1 text-xs"
              >
                <option value="hedging">Hedging (Default)</option>
                <option value="netting">Netting</option>
              </select>
            </div>
            <div>
              <label className="block text-[11px] text-muted">Netting Cost Basis</label>
              <select
                value={costBasis}
                onChange={(e) => setCostBasis(e.target.value as CostBasisMethod)}
                className="mt-1 w-full rounded border border-border bg-canvas px-2 py-1 text-xs"
              >
                <option value="weighted_avg">Weighted Average</option>
                <option value="fifo">FIFO</option>
              </select>
            </div>
          </div>
          <button
            type="submit"
            className="w-full rounded bg-accent px-4 py-1.5 text-xs font-medium text-white hover:opacity-90"
          >
            Create Account
          </button>
        </form>

        <div className="space-y-4 lg:col-span-2">
          <div className="rounded-lg border border-border bg-surface">
            <div className="border-b border-border px-4 py-3">
              <h2 className="text-sm font-semibold">Configured Accounts ({accounts.length})</h2>
            </div>
            <div className="divide-y divide-border">
              {accounts.length === 0 ? (
                <div className="p-4 text-xs text-muted">No accounts created yet.</div>
              ) : (
                accounts.map((a) => (
                  <div key={a.id} className="flex flex-wrap items-center justify-between gap-2 px-4 py-3 text-xs">
                    <div>
                      <div className="font-semibold text-ink">{a.account_name}</div>
                      <div className="font-mono text-[11px] text-muted">
                        {a.broker} &middot; {a.account_type} &middot; {a.accounting_mode} (
                        {a.cost_basis_method})
                      </div>
                    </div>
                    <div className="font-mono text-right">
                      <div className="text-ink">
                        {a.starting_balance} {a.account_currency}
                      </div>
                      <div className="text-[11px] text-muted">{a.timezone}</div>
                    </div>
                  </div>
                ))
              )}
            </div>
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <div className="rounded-lg border border-border bg-surface p-4">
              <div className="flex items-center justify-between">
                <h3 className="text-xs font-semibold">CSV / Excel Importer</h3>
                <span className="rounded border border-border px-1.5 py-0.5 font-mono text-[10px] text-accent">
                  PHASE 1B
                </span>
              </div>
              <p className="mt-1 text-xs text-muted">
                Column mapper, duplicate detection, batch rollback, and statement reconciliation.
              </p>
            </div>
            <div className="rounded-lg border border-border bg-surface p-4">
              <div className="flex items-center justify-between">
                <h3 className="text-xs font-semibold">Exness Read-Only API Sync</h3>
                <span className="rounded border border-border px-1.5 py-0.5 font-mono text-[10px] text-accent">
                  PHASE 2
                </span>
              </div>
              <p className="mt-1 text-xs text-muted">
                Ed25519 signed deals/orders sync, cursor pagination, and snapshot reconciliation.
              </p>
            </div>
          </div>
        </div>
      </div>

      {/* Cash Movements & Instrument Registry */}
      <div className="grid gap-6 lg:grid-cols-2">
        <section className="space-y-3 rounded-lg border border-border bg-surface p-4">
          <h2 className="text-sm font-semibold">Cash Movements (Separated from Trading P&amp;L)</h2>
          <form onSubmit={(e) => void handleAddCash(e)} className="grid grid-cols-4 gap-2">
            <select
              value={cashAcctId}
              onChange={(e) => setCashAcctId(e.target.value)}
              className="rounded border border-border bg-canvas px-2 py-1 text-xs"
            >
              {accounts.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.account_name}
                </option>
              ))}
            </select>
            <select
              value={cashType}
              onChange={(e) => setCashType(e.target.value as CashMovementType)}
              className="rounded border border-border bg-canvas px-2 py-1 text-xs"
            >
              <option value="deposit">Deposit</option>
              <option value="withdrawal">Withdrawal</option>
              <option value="dividend">Dividend</option>
              <option value="fee_adjustment">Fee Adj</option>
            </select>
            <input
              type="text"
              required
              placeholder="Amount"
              value={cashAmount}
              onChange={(e) => setCashAmount(e.target.value)}
              className="rounded border border-border bg-canvas px-2 py-1 font-mono text-xs"
            />
            <button
              type="submit"
              className="rounded bg-elevated px-3 py-1 text-xs font-medium text-ink hover:bg-border"
            >
              Record
            </button>
          </form>
          <div className="space-y-1.5 font-mono text-xs">
            {cashList.map((c) => (
              <div key={c.id} className="flex justify-between rounded border border-border bg-canvas px-3 py-1.5">
                <span className="uppercase text-muted">{c.movement_type}</span>
                <span className="text-ink">
                  {c.amount} {c.currency}
                </span>
              </div>
            ))}
          </div>
        </section>

        <section className="space-y-3 rounded-lg border border-border bg-surface p-4">
          <h2 className="text-sm font-semibold">Instrument Registry ({instruments.length})</h2>
          <form onSubmit={(e) => void handleAddInstrument(e)} className="grid grid-cols-6 gap-2">
            <input
              type="text"
              required
              placeholder="Symbol"
              value={symbol}
              onChange={(e) => setSymbol(e.target.value.toUpperCase())}
              className="rounded border border-border bg-canvas px-2 py-1 font-mono text-xs"
            />
            <input
              type="text"
              required
              placeholder="Display Name"
              value={displayName}
              onChange={(e) => setDisplayName(e.target.value)}
              className="rounded border border-border bg-canvas px-2 py-1 text-xs"
            />
            <select
              value={assetClass}
              onChange={(e) => {
                const ac = e.target.value as AssetClass;
                setAssetClass(ac);
                setCalcMode(ac === "stocks_etfs" ? "stock" : ac === "futures" ? "futures" : "cfd");
              }}
              className="rounded border border-border bg-canvas px-1.5 py-1 text-xs"
            >
              <option value="forex">Forex</option>
              <option value="cfd">CFD</option>
              <option value="stocks_etfs">Stock</option>
              <option value="futures">Futures</option>
              <option value="crypto_derivatives">Crypto Perp</option>
            </select>
            <input
              type="text"
              required
              maxLength={6}
              placeholder="Quote"
              value={quoteCurrency}
              onChange={(e) => setQuoteCurrency(e.target.value.toUpperCase())}
              className="rounded border border-border bg-canvas px-2 py-1 font-mono text-xs"
            />
            <input
              type="text"
              required
              placeholder="Contract"
              value={contractSize}
              onChange={(e) => setContractSize(e.target.value)}
              className="rounded border border-border bg-canvas px-2 py-1 font-mono text-xs"
            />
            <button
              type="submit"
              className="rounded bg-elevated px-2 py-1 text-xs font-medium text-ink hover:bg-border"
            >
              Add
            </button>
          </form>
          <div className="max-h-44 overflow-y-auto divide-y divide-border font-mono text-xs">
            {instruments.map((inst) => (
              <div key={inst.id} className="flex justify-between py-1.5">
                <span className="font-semibold text-ink">
                  {inst.canonical_symbol}{" "}
                  <span className="font-normal text-muted">({inst.asset_class})</span>
                </span>
                <span className="text-muted">
                  size={inst.contract_size} · {inst.quote_currency}
                </span>
              </div>
            ))}
          </div>
        </section>
      </div>
    </div>
  );
}

export default function ConnectionsPage() {
  return <AppShell>{() => <ConnectionsContent />}</AppShell>;
}
