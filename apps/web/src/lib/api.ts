import type {
  AccountingMode,
  AccountStatus,
  AccountType,
  AiConnectionTestResponse,
  AiProviderName,
  AiReview,
  AiReviewFeedbackRating,
  AiReviewType,
  AiSettings,
  AiUsageSummary,
  AnalyticsOverviewResponse,
  ApplyExtractionResponse,
  AssetClass,
  AuditLogList,
  AuthStatus,
  BackupRestoreResult,
  BackupVerificationResult,
  BulkTradeUpdatePayload,
  BulkTradeUpdateResponse,
  CalendarMonthResponse,
  CandleImportResponse,
  CandleSource,
  CandleTimeframe,
  CashMovement,
  CashMovementType,
  ChecklistItemDef,
  ChecklistResponseItem,
  CoachingLoopSummary,
  CostBasisMethod,
  DataQualityDashboard,
  DecimalFormat,
  ExnessAccountStatus,
  ExnessConnectionTestResponse,
  ExnessSyncHealth,
  FxRate,
  FxSource,
  FxSyncResponse,
  HealthStatus,
  ImportBatch,
  ImportPreset,
  ImportPreviewResponse,
  Instrument,
  JournalEntry,
  JournalSession,
  MediaAsset,
  PlanStatus,
  PostTradeReview,
  ProfitCalcMode,
  PsychologyReport,
  ReadinessStatus,
  ReplaySimulationResponse,
  RiskExecutionAnalyticsResponse,
  ScreenshotStage,
  StatementExpectedTotals,
  StrategyAnalyticsResponse,
  StrategyGroup,
  StrategyGroupType,
  StrategyPlaybook,
  SyncJob,
  TimeAnalyticsResponse,
  TradeDetailResponse,
  TradeDirection,
  TradeListResponse,
  TradePlan,
  TradeRoundTrip,
  TradeTagItem,
  TradingAccount,
  TradingRuleSet,
  UserPreferences,
  UserProfile,
} from "./types";

export class ApiError extends Error {
  status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const isFormData = typeof FormData !== "undefined" && init?.body instanceof FormData;
  const method = (init?.method ?? "GET").toUpperCase();
  const isMutation = !["GET", "HEAD", "OPTIONS"].includes(method);
  const response = await fetch(`/api/v1${path}`, {
    ...init,
    credentials: "include",
    headers: {
      ...(isFormData ? {} : { "Content-Type": "application/json" }),
      ...(isMutation ? { "X-Requested-With": "TradingJournal" } : {}),
      ...(init?.headers ?? {}),
    },
  });

  if (response.status === 204) {
    return undefined as T;
  }

  const contentType = response.headers.get("content-type") ?? "";
  const isJson = contentType.includes("application/json");
  const body = isJson ? await response.json() : null;

  if (!response.ok) {
    const detail =
      body && typeof body === "object" && "detail" in body
        ? String((body as { detail: unknown }).detail)
        : `Request failed (${response.status})`;
    throw new ApiError(detail, response.status);
  }

  return body as T;
}

// --- Auth & Health ---
export function getAuthStatus(): Promise<AuthStatus> {
  return requestJson<AuthStatus>("/auth/status", { cache: "no-store" });
}

export function setupOwner(payload: {
  email: string;
  password: string;
  display_name: string;
  timezone: string;
  base_currency: string;
}): Promise<UserProfile> {
  return requestJson<UserProfile>("/auth/setup", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function loginUser(payload: { email: string; password: string }): Promise<UserProfile> {
  return requestJson<UserProfile>("/auth/login", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function logoutUser(): Promise<void> {
  return requestJson<void>("/auth/logout", {
    method: "POST",
  });
}

export function getMe(): Promise<UserProfile> {
  return requestJson<UserProfile>("/auth/me", { cache: "no-store" });
}

export function updateMe(payload: {
  display_name?: string;
  timezone?: string;
  base_currency?: string;
  preferences?: UserPreferences;
}): Promise<UserProfile> {
  return requestJson<UserProfile>("/auth/me", {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function getHealth(): Promise<HealthStatus> {
  return requestJson<HealthStatus>("/health", { cache: "no-store" });
}

export function getReadiness(): Promise<ReadinessStatus> {
  return requestJson<ReadinessStatus>("/health/ready", { cache: "no-store" });
}

export function getAuditLogs(limit = 20, offset = 0): Promise<AuditLogList> {
  return requestJson<AuditLogList>(`/audit-logs?limit=${limit}&offset=${offset}`, {
    cache: "no-store",
  });
}

// --- Accounts ---
export function listAccounts(): Promise<TradingAccount[]> {
  return requestJson<TradingAccount[]>("/accounts", { cache: "no-store" });
}

export function createAccount(payload: {
  account_name: string;
  broker?: string;
  account_type?: AccountType;
  account_currency?: string;
  timezone?: string;
  starting_balance?: string;
  accounting_mode?: AccountingMode;
  cost_basis_method?: CostBasisMethod;
}): Promise<TradingAccount> {
  return requestJson<TradingAccount>("/accounts", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateAccount(
  accountId: string,
  payload: {
    account_name?: string;
    timezone?: string;
    starting_balance?: string;
    accounting_mode?: AccountingMode;
    cost_basis_method?: CostBasisMethod;
    status?: AccountStatus;
  }
): Promise<TradingAccount> {
  return requestJson<TradingAccount>(`/accounts/${accountId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

// --- Instruments ---
export function listInstruments(query?: string): Promise<Instrument[]> {
  const qs = query ? `?q=${encodeURIComponent(query)}` : "";
  return requestJson<Instrument[]>(`/instruments${qs}`, { cache: "no-store" });
}

export function createCustomInstrument(payload: {
  canonical_symbol: string;
  display_name: string;
  aliases?: string[];
  asset_class: AssetClass;
  quote_currency: string;
  base_currency?: string;
  exchange?: string;
  contract_size: string;
  pip_size: string;
  tick_size: string;
  qty_precision?: number;
  price_precision?: number;
  profit_calc_mode?: ProfitCalcMode;
  trading_timezone?: string;
}): Promise<Instrument> {
  return requestJson<Instrument>("/instruments", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

// --- Strategies / Playbooks ---
export function listStrategies(includeHistory = false): Promise<StrategyPlaybook[]> {
  return requestJson<StrategyPlaybook[]>(
    `/strategies?include_history=${includeHistory ? "true" : "false"}`,
    { cache: "no-store" }
  );
}

export function createStrategy(payload: {
  name: string;
  description?: string;
  entry_rules?: string[];
  exit_rules?: string[];
  invalidation_rules?: string[];
  checklist_items?: ChecklistItemDef[];
  preferred_market_conditions?: string[];
  preferred_timeframes?: string[];
}): Promise<StrategyPlaybook> {
  return requestJson<StrategyPlaybook>("/strategies", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateStrategy(
  strategyId: string,
  payload: {
    name?: string;
    description?: string;
    entry_rules?: string[];
    exit_rules?: string[];
    invalidation_rules?: string[];
    checklist_items?: ChecklistItemDef[];
    is_active?: boolean;
  }
): Promise<StrategyPlaybook> {
  return requestJson<StrategyPlaybook>(`/strategies/${strategyId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

// --- Pre-Trade Plans ---
export function listPlans(status?: PlanStatus): Promise<TradePlan[]> {
  const qs = status ? `?status=${encodeURIComponent(status)}` : "";
  return requestJson<TradePlan[]>(`/plans${qs}`, { cache: "no-store" });
}

export function createPlan(payload: {
  account_id: string;
  instrument_id: string;
  strategy_id?: string | null;
  side: TradeDirection;
  thesis: string;
  market_context?: string;
  setup?: string;
  entry_trigger?: string;
  invalidation?: string;
  skip_criteria?: string;
  planned_entry?: string | null;
  planned_stop?: string | null;
  planned_target?: string | null;
  planned_risk_amount?: string | null;
  planned_size?: string | null;
  checklist_responses?: ChecklistResponseItem[];
  status?: PlanStatus;
}): Promise<TradePlan> {
  return requestJson<TradePlan>("/plans", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updatePlan(
  planId: string,
  payload: {
    status?: PlanStatus;
    thesis?: string;
  }
): Promise<TradePlan> {
  return requestJson<TradePlan>(`/plans/${planId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function convertPlanToTrade(
  planId: string,
  payload: {
    qty?: string;
    entry_price?: string;
    exit_price?: string | null;
    open_time: string;
    close_time?: string | null;
    commission?: string;
    swap?: string;
    other_fees?: string;
    taxes?: string;
    notes?: string;
  }
): Promise<TradeRoundTrip> {
  return requestJson<TradeRoundTrip>(`/plans/${planId}/convert-to-trade`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

// --- Trades ---
export function listTrades(params?: {
  account_id?: string;
  symbol?: string;
  direction?: TradeDirection | "";
  status?: "open" | "closed" | "";
  strategy_id?: string;
  tag?: string;
  limit?: number;
  offset?: number;
}): Promise<TradeListResponse> {
  const sp = new URLSearchParams();
  if (params?.account_id) sp.set("account_id", params.account_id);
  if (params?.symbol) sp.set("symbol", params.symbol);
  if (params?.direction) sp.set("direction", params.direction);
  if (params?.status) sp.set("status", params.status);
  if (params?.strategy_id) sp.set("strategy_id", params.strategy_id);
  if (params?.tag) sp.set("tag", params.tag);
  if (params?.limit) sp.set("limit", String(params.limit));
  if (params?.offset) sp.set("offset", String(params.offset));
  const qs = sp.toString();
  return requestJson<TradeListResponse>(`/trades${qs ? `?${qs}` : ""}`, { cache: "no-store" });
}

export function getTradeDetail(tradeId: string): Promise<TradeDetailResponse> {
  return requestJson<TradeDetailResponse>(`/trades/${tradeId}`, { cache: "no-store" });
}

export function createManualTrade(payload: {
  account_id: string;
  instrument_id: string;
  direction?: TradeDirection;
  qty?: string;
  entry_price?: string;
  exit_price?: string | null;
  open_time?: string;
  close_time?: string | null;
  commission?: string;
  swap?: string;
  other_fees?: string;
  taxes?: string;
  executions?: Array<{
    side: "buy" | "sell";
    deal_entry_type: "in" | "out" | "inout" | "out_by";
    qty: string;
    price: string;
    commission?: string;
    swap?: string;
    other_fees?: string;
    taxes?: string;
    event_time: string;
    note?: string;
  }>;
  strategy_id?: string | null;
  planned_stop?: string | null;
  planned_target?: string | null;
  initial_planned_risk?: string | null;
  setup?: string;
  timeframe?: string;
  notes?: string;
  tags?: TradeTagItem[];
}): Promise<TradeRoundTrip> {
  return requestJson<TradeRoundTrip>("/trades/manual", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateTrade(
  tradeId: string,
  payload: {
    strategy_id?: string | null;
    setup?: string;
    timeframe?: string;
    planned_stop?: string | null;
    planned_target?: string | null;
    initial_planned_risk?: string | null;
    mae_price?: string | null;
    mfe_price?: string | null;
    mae_amount?: string | null;
    mfe_amount?: string | null;
    notes?: string;
    tags?: TradeTagItem[];
    checklist_responses?: ChecklistResponseItem[];
    psychology?: PsychologyReport;
    post_trade_review?: PostTradeReview;
  }
): Promise<TradeRoundTrip> {
  return requestJson<TradeRoundTrip>(`/trades/${tradeId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function addTradeExecution(
  tradeId: string,
  payload: {
    side: "buy" | "sell";
    deal_entry_type: "in" | "out";
    qty: string;
    price: string;
    commission?: string;
    swap?: string;
    other_fees?: string;
    taxes?: string;
    event_time: string;
    note?: string;
  }
): Promise<TradeRoundTrip> {
  return requestJson<TradeRoundTrip>(`/trades/${tradeId}/executions`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function addTradeComment(
  tradeId: string,
  payload: {
    event_type: "management" | "stop_move" | "partial_exit" | "add_on" | "missed_action" | "note";
    comment: string;
  }
): Promise<TradeRoundTrip> {
  return requestJson<TradeRoundTrip>(`/trades/${tradeId}/comments`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function deleteManualTrade(tradeId: string): Promise<void> {
  return requestJson<void>(`/trades/${tradeId}`, { method: "DELETE" });
}

// --- Media Screenshots ---
export function listMedia(params: {
  trade_id?: string;
  trade_plan_id?: string;
  journal_entry_id?: string;
}): Promise<MediaAsset[]> {
  const sp = new URLSearchParams();
  if (params.trade_id) sp.set("trade_id", params.trade_id);
  if (params.trade_plan_id) sp.set("trade_plan_id", params.trade_plan_id);
  if (params.journal_entry_id) sp.set("journal_entry_id", params.journal_entry_id);
  return requestJson<MediaAsset[]>(`/media?${sp.toString()}`, { cache: "no-store" });
}

export function uploadScreenshot(payload: {
  file: File;
  stage: ScreenshotStage;
  trade_id?: string;
  trade_plan_id?: string;
  journal_entry_id?: string;
  timeframe?: string;
  caption?: string;
}): Promise<MediaAsset> {
  const form = new FormData();
  form.append("file", payload.file);
  form.append("stage", payload.stage);
  if (payload.trade_id) form.append("trade_id", payload.trade_id);
  if (payload.trade_plan_id) form.append("trade_plan_id", payload.trade_plan_id);
  if (payload.journal_entry_id) form.append("journal_entry_id", payload.journal_entry_id);
  if (payload.timeframe) form.append("timeframe", payload.timeframe);
  if (payload.caption) form.append("caption", payload.caption);
  return requestJson<MediaAsset>("/media/upload", {
    method: "POST",
    body: form,
  });
}

export function deleteMedia(mediaId: string): Promise<void> {
  return requestJson<void>(`/media/${mediaId}`, { method: "DELETE" });
}

// --- Journal & Calendar ---
export function listJournalEntries(dateFrom?: string, dateTo?: string): Promise<JournalEntry[]> {
  const sp = new URLSearchParams();
  if (dateFrom) sp.set("date_from", dateFrom);
  if (dateTo) sp.set("date_to", dateTo);
  const qs = sp.toString();
  return requestJson<JournalEntry[]>(`/journal${qs ? `?${qs}` : ""}`, { cache: "no-store" });
}

export function upsertJournalEntry(payload: {
  date: string;
  session: JournalSession;
  account_ids?: string[];
  preparation?: string;
  watchlist_notes?: string;
  market_conditions?: string;
  session_plan?: string;
  emotional_state?: string;
  fatigue_level?: number | null;
  daily_review?: string;
  lessons?: string;
  tomorrows_focus?: string;
  daily_loss_limit?: string | null;
  max_trades_limit?: number | null;
  rule_violations?: string[];
  pre_market_checklist_done?: boolean;
  post_market_review_done?: boolean;
}): Promise<JournalEntry> {
  return requestJson<JournalEntry>("/journal", {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export function getCalendarMonth(params: {
  year: number;
  month: number;
  account_id?: string;
  timezone?: string;
}): Promise<CalendarMonthResponse> {
  const sp = new URLSearchParams({
    year: String(params.year),
    month: String(params.month),
  });
  if (params.account_id) sp.set("account_id", params.account_id);
  if (params.timezone) sp.set("timezone", params.timezone);
  return requestJson<CalendarMonthResponse>(`/calendar?${sp.toString()}`, { cache: "no-store" });
}

// --- Cash Movements ---
export function listCashMovements(accountId?: string): Promise<CashMovement[]> {
  const qs = accountId ? `?account_id=${encodeURIComponent(accountId)}` : "";
  return requestJson<CashMovement[]>(`/cash-movements${qs}`, { cache: "no-store" });
}

export function createCashMovement(payload: {
  account_id: string;
  movement_type: CashMovementType;
  amount: string;
  currency: string;
  event_time: string;
  notes?: string;
}): Promise<CashMovement> {
  return requestJson<CashMovement>("/cash-movements", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export const EXPORT_TRADES_CSV_URL = "/api/v1/exports/trades.csv";
export const EXPORT_BACKUP_JSON_URL = "/api/v1/exports/backup.json";

// --- CSV / Excel Imports ---
function buildImportFormData(payload: {
  file: File;
  account_id: string;
  preset?: ImportPreset;
  source_timezone?: string;
  decimal_format?: DecimalFormat;
  sheet_name?: string;
  mapping?: Record<string, string>;
  expected_totals?: StatementExpectedTotals;
}): FormData {
  const form = new FormData();
  form.append("file", payload.file);
  form.append("account_id", payload.account_id);
  form.append("preset", payload.preset ?? "auto");
  form.append("source_timezone", payload.source_timezone ?? "UTC");
  form.append("decimal_format", payload.decimal_format ?? "dot");
  if (payload.sheet_name) form.append("sheet_name", payload.sheet_name);
  if (payload.mapping) form.append("mapping_json", JSON.stringify(payload.mapping));
  if (payload.expected_totals) {
    form.append("expected_totals_json", JSON.stringify(payload.expected_totals));
  }
  return form;
}

export function previewImport(payload: {
  file: File;
  account_id: string;
  preset?: ImportPreset;
  source_timezone?: string;
  decimal_format?: DecimalFormat;
  sheet_name?: string;
  mapping?: Record<string, string>;
  expected_totals?: StatementExpectedTotals;
}): Promise<ImportPreviewResponse> {
  return requestJson<ImportPreviewResponse>("/imports/preview", {
    method: "POST",
    body: buildImportFormData(payload),
  });
}

export function commitImport(payload: {
  file: File;
  account_id: string;
  preset?: ImportPreset;
  source_timezone?: string;
  decimal_format?: DecimalFormat;
  sheet_name?: string;
  mapping?: Record<string, string>;
  expected_totals?: StatementExpectedTotals;
}): Promise<ImportBatch> {
  return requestJson<ImportBatch>("/imports/commit", {
    method: "POST",
    body: buildImportFormData(payload),
  });
}

export function listImportBatches(): Promise<ImportBatch[]> {
  return requestJson<ImportBatch[]>("/imports/batches", { cache: "no-store" });
}

export function rollbackImportBatch(batchId: string): Promise<ImportBatch> {
  return requestJson<ImportBatch>(`/imports/batches/${batchId}/rollback`, {
    method: "POST",
  });
}

// --- Exness Connector & Data Quality ---
export function listExnessAccounts(): Promise<ExnessAccountStatus[]> {
  return requestJson<ExnessAccountStatus[]>("/connectors/exness", { cache: "no-store" });
}

export function connectExnessAccount(payload: {
  account_id?: string;
  account_name?: string;
  external_account_id: string;
  access_point_url: string;
  credential_mode: "encrypted_db" | "env_vars";
  api_key?: string;
  private_key?: string;
  read_only_confirmed: boolean;
}): Promise<ExnessAccountStatus> {
  return requestJson<ExnessAccountStatus>("/connectors/exness/connect", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function testExnessAccount(accountId: string): Promise<ExnessConnectionTestResponse> {
  return requestJson<ExnessConnectionTestResponse>(`/connectors/exness/${accountId}/test`, {
    method: "POST",
  });
}

export function syncExnessAccount(
  accountId: string,
  options?: { fullSync?: boolean }
): Promise<SyncJob> {
  const qs = options?.fullSync ? "?full_sync=true" : "";
  return requestJson<SyncJob>(`/connectors/exness/${accountId}/sync${qs}`, {
    method: "POST",
  });
}

export function getExnessSyncHealth(accountId: string): Promise<ExnessSyncHealth> {
  return requestJson<ExnessSyncHealth>(`/connectors/exness/${accountId}/health`, {
    cache: "no-store",
  });
}

export function revokeExnessCredentials(accountId: string): Promise<ExnessAccountStatus> {
  return requestJson<ExnessAccountStatus>(`/connectors/exness/${accountId}/credentials`, {
    method: "DELETE",
  });
}

export function getDataQualityDashboard(): Promise<DataQualityDashboard> {
  return requestJson<DataQualityDashboard>("/quality", { cache: "no-store" });
}

// --- Phase 3 Analytics ---
export interface AnalyticsFilterParams {
  account_id?: string;
  symbol?: string;
  asset_class?: string;
  direction?: TradeDirection | "";
  strategy_id?: string;
  setup?: string;
  tag?: string;
  provenance?: string;
  date_from?: string;
  date_to?: string;
  timezone?: string;
  reporting_currency?: string;
  group_multi_leg?: boolean;
}

function buildAnalyticsQuery(filters?: AnalyticsFilterParams): string {
  if (!filters) return "";
  const sp = new URLSearchParams();
  for (const [key, val] of Object.entries(filters)) {
    if (val !== undefined && val !== "") {
      sp.set(key, String(val));
    }
  }
  const qs = sp.toString();
  return qs ? `?${qs}` : "";
}

export function getAnalyticsOverview(
  filters?: AnalyticsFilterParams
): Promise<AnalyticsOverviewResponse> {
  return requestJson<AnalyticsOverviewResponse>(
    `/analytics/overview${buildAnalyticsQuery(filters)}`,
    { cache: "no-store" }
  );
}

export function getAnalyticsStrategies(
  filters?: AnalyticsFilterParams
): Promise<StrategyAnalyticsResponse> {
  return requestJson<StrategyAnalyticsResponse>(
    `/analytics/strategies${buildAnalyticsQuery(filters)}`,
    { cache: "no-store" }
  );
}

export function getAnalyticsTime(
  filters?: AnalyticsFilterParams
): Promise<TimeAnalyticsResponse> {
  return requestJson<TimeAnalyticsResponse>(
    `/analytics/time${buildAnalyticsQuery(filters)}`,
    { cache: "no-store" }
  );
}

export function getAnalyticsRiskExecution(
  filters?: AnalyticsFilterParams
): Promise<RiskExecutionAnalyticsResponse> {
  return requestJson<RiskExecutionAnalyticsResponse>(
    `/analytics/risk-execution${buildAnalyticsQuery(filters)}`,
    { cache: "no-store" }
  );
}

// --- Phase 4 AI Trade Review & Vision Coach ---
export function getAiSettings(): Promise<AiSettings> {
  return requestJson<AiSettings>("/ai/settings", { cache: "no-store" });
}

export function updateAiSettings(payload: {
  default_provider: AiProviderName;
  default_model: string;
  daily_cost_cap_usd: string;
  monthly_cost_cap_usd: string;
  gemini_api_key?: string | null;
  groq_api_key?: string | null;
  openrouter_api_key?: string | null;
  clear_gemini_key?: boolean;
  clear_groq_key?: boolean;
  clear_openrouter_key?: boolean;
}): Promise<AiSettings> {
  return requestJson<AiSettings>("/ai/settings", {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function getAiUsage(): Promise<AiUsageSummary> {
  return requestJson<AiUsageSummary>("/ai/usage", { cache: "no-store" });
}

export function testAiConnection(params?: {
  provider?: AiProviderName;
  model?: string;
}): Promise<AiConnectionTestResponse> {
  const sp = new URLSearchParams();
  if (params?.provider) sp.set("provider", params.provider);
  if (params?.model) sp.set("model", params.model);
  const qs = sp.toString();
  return requestJson<AiConnectionTestResponse>(`/ai/settings/test${qs ? `?${qs}` : ""}`, {
    method: "POST",
  });
}

export function listAiReviews(params?: {
  trade_id?: string;
  review_type?: AiReviewType;
  limit?: number;
}): Promise<AiReview[]> {
  const sp = new URLSearchParams();
  if (params?.trade_id) sp.set("trade_id", params.trade_id);
  if (params?.review_type) sp.set("review_type", params.review_type);
  if (params?.limit) sp.set("limit", String(params.limit));
  const qs = sp.toString();
  return requestJson<AiReview[]>(`/ai/reviews${qs ? `?${qs}` : ""}`, { cache: "no-store" });
}

export function extractScreenshot(payload: {
  media_id: string;
  trade_id?: string | null;
  trade_plan_id?: string | null;
  provider?: AiProviderName;
  model?: string;
  force_refresh?: boolean;
}): Promise<AiReview> {
  return requestJson<AiReview>("/ai/screenshots/extract", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function applyExtraction(payload: {
  media_id: string;
  review_id?: string | null;
  account_id?: string | null;
  trade_id?: string | null;
  trade_plan_id?: string | null;
  symbol?: string | null;
  direction?: TradeDirection | null;
  timeframe?: string | null;
  planned_entry?: string | null;
  planned_stop?: string | null;
  planned_target?: string | null;
  notes?: string;
}): Promise<ApplyExtractionResponse> {
  return requestJson<ApplyExtractionResponse>("/ai/screenshots/apply", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function reviewTradeWithAi(
  tradeId: string,
  payload?: {
    provider?: AiProviderName;
    model?: string;
    include_screenshots?: boolean;
    focus_prompt?: string;
    force_refresh?: boolean;
  }
): Promise<AiReview> {
  return requestJson<AiReview>(`/ai/trades/${tradeId}/review`, {
    method: "POST",
    body: JSON.stringify(payload ?? {}),
  });
}

export function summarizePeriodWithAi(payload: {
  date_from?: string | null;
  date_to?: string | null;
  account_id?: string | null;
  symbol?: string | null;
  strategy_id?: string | null;
  period_label?: string;
  provider?: AiProviderName;
  model?: string;
  force_refresh?: boolean;
}): Promise<AiReview> {
  return requestJson<AiReview>("/ai/summaries", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function askAiCoach(payload: {
  question: string;
  date_from?: string | null;
  date_to?: string | null;
  account_id?: string | null;
  provider?: AiProviderName;
  model?: string;
  force_refresh?: boolean;
}): Promise<AiReview> {
  return requestJson<AiReview>("/ai/qa", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function submitAiReviewFeedback(
  reviewId: string,
  payload: { rating: AiReviewFeedbackRating; comment?: string }
): Promise<AiReview> {
  return requestJson<AiReview>(`/ai/reviews/${encodeURIComponent(reviewId)}/feedback`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

// --- Phase 5 Rules, Habits & Coaching Loop ---
export function listRules(accountId?: string): Promise<TradingRuleSet[]> {
  const qs = accountId ? `?account_id=${encodeURIComponent(accountId)}` : "";
  return requestJson<TradingRuleSet[]>(`/rules${qs}`, { cache: "no-store" });
}

export function createRuleSet(payload: {
  name: string;
  account_id?: string | null;
  effective_from?: string | null;
  close_previous?: boolean;
  max_daily_loss?: string | null;
  max_trades_per_day?: number | null;
  max_consecutive_losses_per_day?: number | null;
  max_risk_per_trade?: string | null;
  max_total_drawdown?: string | null;
  max_trailing_drawdown?: string | null;
  max_best_day_profit_share_pct?: string | null;
  require_stop_loss?: boolean;
  require_initial_risk?: boolean;
  require_playbook?: boolean;
  require_pre_trade_checklist?: boolean;
  require_post_trade_review?: boolean;
  require_daily_journal?: boolean;
  weekly_pnl_target?: string | null;
  weekly_min_adherence_pct?: string;
  is_active?: boolean;
}): Promise<TradingRuleSet> {
  return requestJson<TradingRuleSet>("/rules", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateRuleSet(
  ruleId: string,
  payload: {
    name?: string;
    is_active?: boolean;
    max_daily_loss?: string | null;
    max_trades_per_day?: number | null;
    max_total_drawdown?: string | null;
    max_trailing_drawdown?: string | null;
    max_best_day_profit_share_pct?: string | null;
  }
): Promise<TradingRuleSet> {
  return requestJson<TradingRuleSet>(`/rules/${ruleId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function deleteRuleSet(ruleId: string): Promise<void> {
  return requestJson<void>(`/rules/${ruleId}`, { method: "DELETE" });
}

export function evaluateCoachingLoop(params?: {
  days?: number;
  date_from?: string;
  date_to?: string;
  account_id?: string;
  timezone?: string;
}): Promise<CoachingLoopSummary> {
  const sp = new URLSearchParams();
  if (params?.days) sp.set("days", String(params.days));
  if (params?.date_from) sp.set("date_from", params.date_from);
  if (params?.date_to) sp.set("date_to", params.date_to);
  if (params?.account_id) sp.set("account_id", params.account_id);
  if (params?.timezone) sp.set("timezone", params.timezone);
  const qs = sp.toString();
  return requestJson<CoachingLoopSummary>(`/rules/evaluate${qs ? `?${qs}` : ""}`, {
    cache: "no-store",
  });
}

export function listFxRates(params?: {
  base_currency?: string;
  quote_currency?: string;
}): Promise<FxRate[]> {
  const sp = new URLSearchParams();
  if (params?.base_currency) sp.set("base_currency", params.base_currency);
  if (params?.quote_currency) sp.set("quote_currency", params.quote_currency);
  const qs = sp.toString();
  return requestJson<FxRate[]>(`/fx-rates${qs ? `?${qs}` : ""}`, {
    cache: "no-store",
  });
}

export function upsertFxRate(payload: {
  base_currency: string;
  quote_currency: string;
  rate: string;
  rate_time?: string;
  source?: FxSource;
}): Promise<FxRate> {
  return requestJson<FxRate>("/fx-rates", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function syncFxRates(baseCurrency = "USD"): Promise<FxSyncResponse> {
  const sp = new URLSearchParams({ base_currency: baseCurrency });
  return requestJson<FxSyncResponse>(`/fx-rates/sync?${sp.toString()}`, {
    method: "POST",
  });
}

export function listStrategyGroups(): Promise<StrategyGroup[]> {
  return requestJson<StrategyGroup[]>("/trades/groups", {
    cache: "no-store",
  });
}

export function createStrategyGroup(payload: {
  name: string;
  group_type: StrategyGroupType;
  trade_ids: string[];
  notes?: string;
}): Promise<StrategyGroup> {
  return requestJson<StrategyGroup>("/trades/groups", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function deleteStrategyGroup(groupId: string): Promise<void> {
  return requestJson<void>(`/trades/groups/${groupId}`, {
    method: "DELETE",
  });
}

export function buildReportExportUrl(
  format: "pdf" | "html",
  filters?: AnalyticsFilterParams
): string {
  const qs = buildAnalyticsQuery(filters);
  return `/api/v1/exports/report.${format}${qs}`;
}

export const EXPORT_BACKUP_ENC_URL = "/api/v1/exports/backup.enc";

export function verifyEncryptedBackup(file: File): Promise<BackupVerificationResult> {
  const form = new FormData();
  form.append("file", file);
  return requestJson<BackupVerificationResult>("/exports/backup/verify", {
    method: "POST",
    body: form,
  });
}

export function restoreEncryptedBackup(file: File): Promise<BackupRestoreResult> {
  const form = new FormData();
  form.append("file", file);
  return requestJson<BackupRestoreResult>("/exports/backup/restore", {
    method: "POST",
    body: form,
  });
}

export function bulkUpdateTrades(payload: BulkTradeUpdatePayload): Promise<BulkTradeUpdateResponse> {
  return requestJson<BulkTradeUpdateResponse>("/trades/bulk-update", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function importCandlesCsv(payload: {
  file: File;
  symbol: string;
  timeframe: CandleTimeframe;
  source?: CandleSource;
  license_note?: string;
  timezone_name?: string;
}): Promise<CandleImportResponse> {
  const form = new FormData();
  form.append("file", payload.file);
  form.append("symbol", payload.symbol);
  form.append("timeframe", payload.timeframe);
  form.append("source", payload.source ?? "csv_import");
  form.append(
    "license_note",
    payload.license_note ?? "User-imported OHLC CSV (personal historical data)"
  );
  form.append("timezone_name", payload.timezone_name ?? "UTC");
  return requestJson<CandleImportResponse>("/replay/candles/import", {
    method: "POST",
    body: form,
  });
}

export function fetchExnessCandlesForTrade(
  tradeId: string,
  timeframe: CandleTimeframe = "15m"
): Promise<CandleImportResponse> {
  const sp = new URLSearchParams({ timeframe });
  return requestJson<CandleImportResponse>(
    `/replay/trades/${tradeId}/exness-candles?${sp.toString()}`,
    { method: "POST" }
  );
}

export function simulateTradeReplay(
  tradeId: string,
  payload: {
    timeframe: CandleTimeframe;
    hypothetical_stop_price?: string | null;
    hypothetical_target_price?: string | null;
    trailing_stop_points?: string | null;
    slippage_points?: string;
    simulated_commission?: string | null;
    conservative_stop_first?: boolean;
  }
): Promise<ReplaySimulationResponse> {
  return requestJson<ReplaySimulationResponse>(`/replay/trades/${tradeId}/simulate`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}
