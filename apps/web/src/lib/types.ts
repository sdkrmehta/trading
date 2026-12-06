export type ThemeMode = "dark" | "light";

export interface UserPreferences {
  theme: ThemeMode;
  default_risk_percent: string;
}

export interface UserProfile {
  id: string;
  email: string;
  display_name: string;
  role: "owner" | "member";
  timezone: string;
  base_currency: string;
  preferences: UserPreferences;
  created_at: string;
  last_login_at: string | null;
}

export interface AuthStatus {
  needs_setup: boolean;
  registration_open: boolean;
}

export interface HealthStatus {
  status: "ok";
  app_name: string;
  environment: string;
  version: string;
}

export interface ReadinessStatus {
  status: "ready" | "degraded";
  environment: string;
  checks: {
    database: "ok" | "error";
    indexes_ready: boolean;
    encryption_configured: boolean;
  };
}

export interface AuditLogItem {
  id: string;
  user_id: string | null;
  action: string;
  resource_type: string;
  resource_id: string | null;
  request_id: string | null;
  ip_hash: string | null;
  metadata: Record<string, unknown>;
  created_at: string;
}

export interface AuditLogList {
  items: AuditLogItem[];
  total: number;
}

export type AccountType = "live" | "demo" | "paper" | "manual";
export type AccountingMode = "hedging" | "netting";
export type CostBasisMethod = "weighted_avg" | "fifo";
export type AccountStatus = "active" | "archived";

export interface TradingAccount {
  id: string;
  user_id: string;
  account_name: string;
  broker: string;
  account_type: AccountType;
  account_currency: string;
  timezone: string;
  starting_balance: string;
  accounting_mode: AccountingMode;
  cost_basis_method: CostBasisMethod;
  external_account_id: string | null;
  status: AccountStatus;
  created_at: string;
  updated_at: string;
}

export type AssetClass =
  | "forex"
  | "cfd"
  | "stocks_etfs"
  | "futures"
  | "options"
  | "crypto_spot"
  | "crypto_derivatives"
  | "commodities_indices";

export type ProfitCalcMode =
  | "forex"
  | "cfd"
  | "futures"
  | "stock"
  | "option"
  | "crypto_spot"
  | "crypto_perp";

export interface Instrument {
  id: string;
  canonical_symbol: string;
  display_name: string;
  aliases: string[];
  asset_class: AssetClass;
  quote_currency: string;
  base_currency: string | null;
  exchange: string;
  contract_size: string;
  pip_size: string;
  tick_size: string;
  qty_precision: number;
  price_precision: number;
  profit_calc_mode: ProfitCalcMode;
  trading_timezone: string;
  scope: "global" | "user";
  user_id: string | null;
  created_at: string;
}

export interface ChecklistItemDef {
  id: string;
  label: string;
  required: boolean;
}

export interface StrategyPlaybook {
  id: string;
  user_id: string;
  strategy_key: string;
  version: number;
  is_active: boolean;
  name: string;
  description: string;
  entry_rules: string[];
  exit_rules: string[];
  invalidation_rules: string[];
  checklist_items: ChecklistItemDef[];
  preferred_market_conditions: string[];
  preferred_timeframes: string[];
  created_at: string;
}

export type PlanStatus = "draft" | "watching" | "taken" | "skipped" | "expired";
export type TradeDirection = "long" | "short";

export interface ChecklistResponseItem {
  item_id: string;
  label_snapshot: string;
  checked: boolean;
  note: string;
}

export interface TradePlan {
  id: string;
  user_id: string;
  account_id: string;
  instrument_id: string;
  symbol: string;
  strategy_id: string | null;
  strategy_version: number | null;
  trade_id: string | null;
  side: TradeDirection;
  thesis: string;
  market_context: string;
  setup: string;
  entry_trigger: string;
  invalidation: string;
  skip_criteria: string;
  planned_entry: string | null;
  planned_stop: string | null;
  planned_target: string | null;
  planned_risk_amount: string | null;
  planned_size: string | null;
  expected_r: string | null;
  checklist_responses: ChecklistResponseItem[];
  status: PlanStatus;
  created_at: string;
  updated_at: string;
}

export type TagType =
  | "setup"
  | "session"
  | "mistake"
  | "emotion"
  | "market_regime"
  | "catalyst"
  | "custom";

export interface TradeTagItem {
  tag_type: TagType;
  value: string;
  source?: "user" | "ai";
}

export interface PsychologyReport {
  emotion_pre: string;
  emotion_during: string;
  emotion_post: string;
  confidence_score: number | null;
  fatigue_level: number | null;
  rule_followed: boolean | null;
  psychology_notes: string;
}

export interface PostTradeReview {
  execution_grade: "A" | "B" | "C" | "D" | "F" | null;
  plan_adherence: "followed" | "partial" | "violated" | "no_plan" | null;
  exit_quality: "planned" | "early" | "late" | "stopped" | "manual" | null;
  what_went_well: string;
  what_failed: string;
  lesson: string;
  next_action: string;
}

export interface TradeComment {
  id: string;
  event_type: string;
  comment: string;
  event_time: string;
  created_at: string;
}

export interface TradeExecution {
  id: string;
  account_id: string;
  instrument_id: string;
  symbol: string;
  side: "buy" | "sell";
  deal_entry_type: "in" | "out" | "inout" | "out_by";
  qty: string;
  price: string;
  commission: string;
  swap: string;
  other_fees: string;
  taxes: string;
  broker_reported_pnl: string | null;
  currency: string;
  event_time: string;
  provenance: "manual" | "csv" | "broker";
  position_key: string | null;
  note: string;
}

export interface TradeRoundTrip {
  id: string;
  user_id: string;
  account_id: string;
  instrument_id: string;
  symbol: string;
  asset_class: string;
  accounting_mode: AccountingMode;
  cost_basis_method: CostBasisMethod;
  direction: TradeDirection;
  status: "open" | "closed";
  open_time: string;
  close_time: string | null;
  hold_duration_seconds: number | null;
  total_entry_qty: string;
  total_exit_qty: string;
  remaining_qty: string;
  avg_entry_price: string;
  avg_exit_price: string | null;
  planned_stop: string | null;
  planned_target: string | null;
  initial_planned_risk: string | null;
  mae_price?: string | null;
  mfe_price?: string | null;
  mae_amount?: string | null;
  mfe_amount?: string | null;
  mae_r?: string | null;
  mfe_r?: string | null;
  strategy_group_id?: string | null;
  strategy_group_name?: string | null;
  strategy_group_type?: string | null;
  gross_pnl: string;
  commission: string;
  swap_financing: string;
  other_fees: string;
  taxes: string;
  net_pnl: string;
  broker_reported_pnl: string | null;
  r_multiple: string | null;
  is_breakeven: boolean;
  currency: string;
  provenance: "manual" | "csv" | "broker";
  has_user_overrides: boolean;
  calculation_version: string;
  trade_plan_id: string | null;
  strategy_id: string | null;
  strategy_version: number | null;
  setup: string;
  timeframe: string;
  notes: string;
  tags: TradeTagItem[];
  checklist_responses: ChecklistResponseItem[];
  psychology: PsychologyReport;
  post_trade_review: PostTradeReview;
  in_trade_comments: TradeComment[];
  execution_ids: string[];
  screenshot_count: number;
  created_at: string;
  updated_at: string;
}

export interface TradeDetailResponse {
  trade: TradeRoundTrip;
  executions: TradeExecution[];
}

export interface TradeListResponse {
  items: TradeRoundTrip[];
  total: number;
}

export type ScreenshotStage = "pre_trade" | "entry" | "in_trade" | "exit" | "post_trade";

export interface MediaAsset {
  id: string;
  user_id: string;
  trade_id: string | null;
  trade_plan_id: string | null;
  journal_entry_id: string | null;
  strategy_id: string | null;
  stage: ScreenshotStage;
  timeframe: string;
  caption: string;
  mime_type: string;
  width: number;
  height: number;
  size_bytes: number;
  sha256_hash: string;
  exif_stripped: boolean;
  original_url: string;
  thumbnail_url: string;
  created_at: string;
}

export type JournalSession = "pre_market" | "asia" | "london" | "new_york" | "daily" | "other";

export interface JournalEntry {
  id: string;
  user_id: string;
  date: string;
  session: JournalSession;
  account_ids: string[];
  preparation: string;
  watchlist_notes: string;
  market_conditions: string;
  session_plan: string;
  emotional_state: string;
  fatigue_level: number | null;
  daily_review: string;
  lessons: string;
  tomorrows_focus: string;
  daily_loss_limit: string | null;
  max_trades_limit: number | null;
  rule_violations: string[];
  pre_market_checklist_done: boolean;
  post_market_review_done: boolean;
  created_at: string;
  updated_at: string;
}

export interface CalendarDaySummary {
  date: string;
  trade_count: number;
  win_count: number;
  loss_count: number;
  breakeven_count: number;
  gross_pnl: string;
  net_pnl: string;
  daily_r: string | null;
  screenshot_count: number;
  rule_violation_count: number;
  critical_breach_count?: number;
  adherence_score_pct?: string;
  breach_codes?: string[];
  breach_messages?: string[];
  pre_market_done?: boolean;
  post_market_done?: boolean;
  has_journal_entry: boolean;
  trade_ids: string[];
}

export interface CalendarMonthResponse {
  year: number;
  month: number;
  timezone: string;
  total_trades: number;
  total_net_pnl: string;
  days: CalendarDaySummary[];
}

export type CashMovementType =
  | "deposit"
  | "withdrawal"
  | "dividend"
  | "fee_adjustment"
  | "interest";

export interface CashMovement {
  id: string;
  user_id: string;
  account_id: string;
  movement_type: CashMovementType;
  amount: string;
  currency: string;
  event_time: string;
  provenance: string;
  notes: string;
  created_at: string;
}

export type ImportPreset =
  | "auto"
  | "exness_mt5_deals"
  | "generic_executions"
  | "generic_roundtrips";

export type DecimalFormat = "dot" | "comma";

export interface StatementExpectedTotals {
  expected_net_pnl?: string | null;
  expected_commission?: string | null;
  expected_swap?: string | null;
  expected_cash_flow?: string | null;
}

export interface ImportRowPreview {
  row_number: number;
  status: "valid" | "duplicate" | "error" | "unknown_symbol" | "cash_movement";
  symbol: string;
  side: string;
  qty: string;
  price: string;
  event_time_utc: string;
  commission: string;
  swap: string;
  broker_reported_pnl: string | null;
  error: string | null;
}

export interface ImportComputedTotals {
  execution_rows: number;
  cash_movement_rows: number;
  duplicate_rows: number;
  error_rows: number;
  unknown_symbol_rows: number;
  total_commission: string;
  total_swap: string;
  total_other_fees: string;
  total_broker_pnl: string;
  total_cash_flow: string;
}

export interface ImportPreviewResponse {
  filename: string;
  file_hash: string;
  detected_preset: "exness_mt5_deals" | "generic_executions" | "generic_roundtrips";
  sheet_names: string[];
  selected_sheet: string | null;
  headers: string[];
  suggested_mapping: Record<string, string>;
  total_rows: number;
  unknown_symbols: string[];
  computed_totals: ImportComputedTotals;
  reconciliation_warnings: string[];
  sample_rows: ImportRowPreview[];
  raw_sample_rows: Record<string, string>[];
}

export interface ImportBatch {
  id: string;
  user_id: string;
  account_id: string;
  filename: string;
  file_hash: string;
  preset_used: string;
  source_timezone: string;
  decimal_format: DecimalFormat;
  status: "committed" | "rolled_back";
  total_rows: number;
  imported_executions_count: number;
  imported_cash_count: number;
  reconstructed_trades_count: number;
  skipped_duplicate_count: number;
  error_row_count: number;
  unknown_symbols: string[];
  skipped_rows: ImportRowPreview[];
  computed_totals: ImportComputedTotals;
  statement_expected_totals: StatementExpectedTotals | null;
  reconciliation_warnings: string[];
  created_at: string;
  rolled_back_at: string | null;
}

export interface ExnessAccountStatus {
  account_id: string;
  account_name: string;
  external_account_id: string;
  access_point_url: string;
  credential_mode: "encrypted_db" | "env_vars" | "none";
  api_key_masked: string | null;
  has_credentials: boolean;
  read_only_scope: boolean;
  accounting_mode: AccountingMode;
  account_currency: string;
  history_max_days: number | null;
  last_sync_at: string | null;
  last_sync_status: string | null;
  last_cursor: string | null;
  history_coverage_warning: string | null;
  reconciliation_warnings: string[];
}

export interface ExnessConnectionTestResponse {
  ok: boolean;
  external_account_id: string;
  account_currency: string;
  accounting_mode: AccountingMode;
  history_max_days: number | null;
  max_deals_per_request: number;
  unsupported_markets_note: string;
  warnings: string[];
}

export interface SyncJob {
  id: string;
  account_id: string;
  connector: string;
  status: "running" | "succeeded" | "failed" | "rate_limited";
  started_at: string;
  completed_at: string | null;
  cursor: string | null;
  deals_fetched: number;
  orders_fetched: number;
  executions_imported: number;
  cash_imported: number;
  duplicates_skipped: number;
  reconstructed_trades: number;
  unknown_symbols: string[];
  reconciliation_warnings: string[];
  errors: string[];
}

export interface ExnessSyncHealth {
  account: ExnessAccountStatus;
  recent_jobs: SyncJob[];
}

export interface DataQualityDashboard {
  total_trades: number;
  complete_fees_pct: string;
  broker_linked_pct: string;
  unresolved_symbols: string[];
  unknown_timezone_accounts: number;
  duplicate_events_prevented: number;
  unclassified_trades: number;
  sync_failures_count: number;
}

export interface AnalyticsAssumptions {
  calculation_version: string;
  display_timezone: string;
  breakeven_rule: string;
  equity_curve_basis: string;
  sharpe_return_interval: string;
  annualization_days: number;
  risk_free_rate: string;
  slippage_reference: string;
  reporting_currency?: string | null;
  fx_conversion_applied?: boolean;
  fx_sources_used?: string[];
  fx_missing_pairs?: string[];
  multi_leg_grouping_applied?: boolean;
  multi_currency_warning: string | null;
  sample_warnings: string[];
}

export interface AnalyticsSummaryKPIs {
  total_closed_trades: number;
  open_trades_count: number;
  win_count: number;
  loss_count: number;
  breakeven_count: number;
  gross_pnl: string;
  total_commission: string;
  total_swap: string;
  total_other_fees: string;
  total_taxes: string;
  total_fees: string;
  net_pnl: string;
  win_rate_pct: string | null;
  profit_factor: string | null;
  expectancy: string | null;
  expectancy_r: string | null;
  r_sample_count: number;
  avg_win: string | null;
  avg_loss: string | null;
  largest_win: string | null;
  largest_loss: string | null;
  avg_hold_seconds: number | null;
  max_drawdown: string;
  max_drawdown_pct: string | null;
  recovery_factor: string | null;
  max_consecutive_wins: number;
  max_consecutive_losses: number;
  current_streak: number;
  sharpe_ratio: string | null;
  sortino_ratio: string | null;
  trading_days_count: number;
  sqn: string | null;
  avg_execution_slippage: string | null;
  slippage_sample_count: number;
  avg_mae_r?: string | null;
  avg_mfe_r?: string | null;
  avg_capture_efficiency_pct?: string | null;
  excursion_sample_count?: number;
  currencies_present: string[];
}

export interface EquityCurvePoint {
  index: number;
  timestamp: string;
  date_local: string;
  trade_id: string | null;
  symbol: string | null;
  event_type: "trade" | "cash_movement";
  delta_pnl: string;
  cumulative_trading_pnl: string;
  realized_equity: string;
  cash_flow_delta: string;
  cash_flow_adjusted_equity: string;
  drawdown: string;
  drawdown_pct: string | null;
}

export interface SliceBreakdownItem {
  key: string;
  label: string;
  trade_count: number;
  win_count: number;
  loss_count: number;
  breakeven_count: number;
  win_rate_pct: string | null;
  gross_pnl: string;
  total_fees: string;
  net_pnl: string;
  profit_factor: string | null;
  expectancy: string | null;
  avg_r: string | null;
  checklist_adherence_pct: string | null;
  supporting_trade_ids: string[];
}

export interface AnalyticsOverviewResponse {
  assumptions: AnalyticsAssumptions;
  kpis: AnalyticsSummaryKPIs;
  best_setup: SliceBreakdownItem | null;
  worst_setup: SliceBreakdownItem | null;
  equity_curve: EquityCurvePoint[];
}

export interface StrategyAnalyticsResponse {
  assumptions: AnalyticsAssumptions;
  by_strategy: SliceBreakdownItem[];
  by_setup: SliceBreakdownItem[];
  by_tag: SliceBreakdownItem[];
}

export interface TimeAnalyticsResponse {
  assumptions: AnalyticsAssumptions;
  by_hour: SliceBreakdownItem[];
  by_weekday: SliceBreakdownItem[];
  by_session: SliceBreakdownItem[];
  by_hold_bucket: SliceBreakdownItem[];
}

export interface RiskExecutionAnalyticsResponse {
  assumptions: AnalyticsAssumptions;
  kpis: AnalyticsSummaryKPIs;
  by_direction: SliceBreakdownItem[];
  by_execution_grade: SliceBreakdownItem[];
  by_plan_adherence: SliceBreakdownItem[];
  by_account: SliceBreakdownItem[];
  by_instrument: SliceBreakdownItem[];
  by_asset_class: SliceBreakdownItem[];
  by_provenance: SliceBreakdownItem[];
  by_emotion?: SliceBreakdownItem[];
  by_confidence?: SliceBreakdownItem[];
  by_mistake_tag?: SliceBreakdownItem[];
}

// --- Phase 4 AI Trade Review & Vision Extraction ---
export type AiProviderName = "gemini" | "groq" | "openrouter";
export type AiReviewType =
  | "screenshot_extract"
  | "trade_review"
  | "session_summary"
  | "qa_answer";

export interface EvidenceRef {
  ref_type:
    | "trade"
    | "execution"
    | "screenshot"
    | "trade_plan"
    | "journal_entry"
    | "strategy"
    | "period_summary"
    | "aggregate_slice";
  ref_id: string;
  label: string;
}

export interface ExtractedCandidateField {
  value: string | null;
  confidence: "high" | "medium" | "low";
  needs_confirmation: boolean;
  rationale: string;
}

export interface ScreenshotExtractionData {
  schema_version: string;
  media_id: string;
  detected_symbol: ExtractedCandidateField;
  detected_direction: ExtractedCandidateField;
  detected_timeframe: ExtractedCandidateField;
  chart_timestamp_text: ExtractedCandidateField;
  timezone_warning: string | null;
  candidate_entry_price: ExtractedCandidateField;
  candidate_stop_loss: ExtractedCandidateField;
  candidate_take_profit: ExtractedCandidateField;
  candidate_exit_price: ExtractedCandidateField;
  visible_annotations: string[];
  chart_structure_observations: string[];
  broker_cross_check: string[];
  uncertainties: string[];
  pii_redaction_notice: string;
}

export interface TradeReviewReport {
  schema_version: string;
  summary: string;
  what_went_well: string[];
  what_went_wrong: string[];
  checklist_alignment: string[];
  screenshot_observations: string[];
  broker_cross_check: string[];
  psychology_flags: string[];
  uncertainty: string[];
  evidence: EvidenceRef[];
  next_action: string;
  suggested_tags: string[];
}

export interface SessionSummaryReport {
  schema_version: string;
  period_label: string;
  summary: string;
  key_metrics_cited: Record<string, string>;
  strengths: string[];
  leaks_and_risks: string[];
  evidence: EvidenceRef[];
  sample_warnings: string[];
  next_focus: string;
}

export interface JournalQaResponseReport {
  schema_version: string;
  question: string;
  query_filters_used: Record<string, string | null>;
  answer: string;
  key_findings: string[];
  sample_size: number;
  sample_warnings: string[];
  uncertainty: string[];
  evidence: EvidenceRef[];
}

export interface TokenUsageMetrics {
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  estimated_cost_usd: string;
}

export type AiReviewFeedbackRating = "useful" | "wrong" | "uncertain";

export interface AiReviewFeedback {
  rating: AiReviewFeedbackRating;
  comment: string;
  updated_at: string;
}

export interface AiReview {
  id: string;
  user_id: string;
  review_type: AiReviewType;
  schema_version: string;
  provider: AiProviderName;
  model: string;
  status: "succeeded" | "failed";
  cached: boolean;
  trade_ids: string[];
  media_ids: string[];
  input_hash: string;
  redactions_applied: string[];
  output_json: Record<string, unknown>;
  token_usage: TokenUsageMetrics;
  error_message: string | null;
  feedback?: AiReviewFeedback | null;
  created_at: string;
}

export interface ApplyExtractionResponse {
  target_type: "draft_plan" | "trade_plan" | "trade_metadata";
  target_id: string;
  message: string;
}

export interface AiUsageSummary {
  daily_spend_usd: string;
  daily_cap_usd: string;
  monthly_spend_usd: string;
  monthly_cap_usd: string;
  total_reviews: number;
  cached_hits: number;
  total_input_tokens: number;
  total_output_tokens: number;
  total_tokens: number;
}

export interface AiSettings {
  default_provider: AiProviderName;
  default_model: string;
  daily_cost_cap_usd: string;
  monthly_cost_cap_usd: string;
  has_gemini_key: boolean;
  gemini_key_masked: string | null;
  gemini_key_source: "db" | "env" | "none";
  has_groq_key: boolean;
  groq_key_masked: string | null;
  groq_key_source: "db" | "env" | "none";
  has_openrouter_key: boolean;
  openrouter_key_masked: string | null;
  openrouter_key_source: "db" | "env" | "none";
  usage: AiUsageSummary;
  updated_at: string | null;
}

export interface AiConnectionTestResponse {
  ok: boolean;
  provider: AiProviderName;
  model: string;
  latency_ms: number;
  message: string;
  token_usage: TokenUsageMetrics;
}

// --- Phase 5 Rules, Habits & Coaching Loop ---
export interface TradingRuleSet {
  id: string;
  user_id: string;
  account_id: string | null;
  name: string;
  effective_from: string;
  effective_to: string | null;
  max_daily_loss: string | null;
  max_trades_per_day: number | null;
  max_consecutive_losses_per_day: number | null;
  max_risk_per_trade: string | null;
  max_total_drawdown?: string | null;
  max_trailing_drawdown?: string | null;
  max_best_day_profit_share_pct?: string | null;
  require_stop_loss: boolean;
  require_initial_risk: boolean;
  require_playbook: boolean;
  require_pre_trade_checklist: boolean;
  require_post_trade_review: boolean;
  require_daily_journal: boolean;
  weekly_pnl_target: string | null;
  weekly_min_adherence_pct: string;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface RuleBreachItem {
  rule_code: string;
  severity: "critical" | "warning";
  scope: "day" | "trade" | "habit";
  date_local: string;
  trade_id: string | null;
  account_id: string | null;
  rule_set_name: string;
  message: string;
}

export interface DayRuleEvaluation {
  date: string;
  trade_count: number;
  net_pnl: string;
  adherence_score_pct: string;
  breach_count: number;
  critical_breach_count: number;
  breaches: RuleBreachItem[];
  has_pre_market_done: boolean;
  has_post_market_done: boolean;
  has_daily_journal: boolean;
}

export interface TopViolatedRuleItem {
  rule_code: string;
  count: number;
  label: string;
}

export interface HabitCompletionMetrics {
  pre_market_pct: string | null;
  post_market_pct: string | null;
  post_review_pct: string | null;
  checklist_pct: string | null;
  trading_days: number;
  closed_trades: number;
}

export interface CoachingLoopSummary {
  window_label: string;
  date_from: string;
  date_to: string;
  display_timezone: string;
  active_rule_set_names: string[];
  total_trading_days: number;
  green_days_no_breach: number;
  current_clean_day_streak: number;
  best_clean_day_streak: number;
  overall_adherence_score_pct: string;
  total_breaches: number;
  critical_breaches: number;
  top_violated_rules: TopViolatedRuleItem[];
  habit_completion: HabitCompletionMetrics;
  weekly_pnl: string;
  weekly_pnl_target: string | null;
  weekly_target_progress_pct: string | null;
  day_evaluations: DayRuleEvaluation[];
  action_items: string[];
}

export type FxSource = "manual" | "broker_settlement" | "frankfurter_ecb";

export interface FxRate {
  id: string;
  base_currency: string;
  quote_currency: string;
  rate: string;
  rate_time: string;
  source: string;
  created_at: string;
}

export interface FxSyncResponse {
  base_currency: string;
  synced_count: number;
  rates: FxRate[];
}

export type StrategyGroupType =
  | "vertical_spread"
  | "iron_condor"
  | "straddle"
  | "strangle"
  | "calendar"
  | "basket"
  | "custom";

export interface StrategyGroup {
  id: string;
  user_id: string;
  name: string;
  group_type: StrategyGroupType;
  trade_ids: string[];
  combined_net_pnl: string;
  currency: string;
  notes: string;
  created_at: string;
}

export type CandleSource = "csv_import" | "manual" | "exness_candles" | "other";
export type CandleTimeframe = "1m" | "5m" | "15m" | "1h" | "4h" | "1d";

export interface CandleImportResponse {
  symbol: string;
  timeframe: CandleTimeframe;
  source: CandleSource;
  license_note: string;
  inserted_count: number;
  updated_count: number;
}

export interface ReplayFillMarker {
  execution_id: string;
  event_time: string;
  side: string;
  deal_entry_type: string;
  qty: string;
  price: string;
  commission: string;
}

export interface ReplayBarPoint {
  index: number;
  timestamp: string;
  open: string;
  high: string;
  low: string;
  close: string;
  volume: string;
  running_pnl: string;
  running_r: string | null;
  triggered_event: "none" | "stop" | "target" | "trailing_stop" | "end_of_window";
}

export interface WhatIfComparison {
  actual_net_pnl: string;
  actual_r_multiple: string | null;
  simulated_exit_time: string | null;
  simulated_exit_price: string | null;
  simulated_exit_reason: "stop" | "target" | "trailing_stop" | "end_of_window" | "no_bars";
  simulated_gross_pnl: string;
  simulated_fees: string;
  simulated_net_pnl: string;
  simulated_r_multiple: string | null;
  delta_net_pnl: string;
  bar_conflict_count: number;
}

export interface ReplaySimulationResponse {
  trade_id: string;
  symbol: string;
  direction: "long" | "short";
  timeframe: CandleTimeframe;
  candles: ReplayBarPoint[];
  fill_markers: ReplayFillMarker[];
  comparison: WhatIfComparison;
  data_provenance: string[];
  license_notices: string[];
  assumptions: Record<string, string>;
  limitations: string[];
}

export interface BackupVerificationResult {
  valid: boolean;
  export_version: string;
  user_id: string;
  exported_at_utc: string;
  sha256_plaintext: string;
  collection_counts: Record<string, number>;
}

export interface BackupRestoreResult {
  valid: boolean;
  export_version: string;
  user_id: string;
  sha256_plaintext: string;
  restored_counts: Record<string, number>;
  skipped_existing_counts: Record<string, number>;
}

export interface BulkTradeUpdatePayload {
  trade_ids: string[];
  strategy_id?: string | null;
  setup?: string | null;
  timeframe?: string | null;
  add_tags?: TradeTagItem[];
  remove_tag_values?: string[];
}

export interface BulkTradeUpdateResponse {
  updated_count: number;
  trade_ids: string[];
}
