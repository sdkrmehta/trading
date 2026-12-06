from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from zoneinfo import ZoneInfo

from app.core.decimal_utils import decimal_to_str, to_decimal
from app.models.rules import (
    CoachingLoopSummary,
    DayRuleEvaluation,
    HabitCompletionMetrics,
    RuleBreachItem,
    TopViolatedRuleItem,
)
from app.services.account_service import validate_tz

_Q2 = Decimal("0.01")

_RULE_LABELS: dict[str, str] = {
    "DAILY_LOSS_LIMIT": "Exceeded daily loss limit",
    "MAX_TRADES_PER_DAY": "Exceeded max trades per day",
    "CONSECUTIVE_LOSS_LIMIT": "Continued after max consecutive losses",
    "MAX_RISK_PER_TRADE": "Risked more than max per-trade risk",
    "MISSING_STOP_LOSS": "Entered without planned stop-loss",
    "MISSING_INITIAL_RISK": "Missing initial planned risk ($)",
    "MISSING_PLAYBOOK": "Trade not linked to a strategy playbook",
    "INCOMPLETE_CHECKLIST": "Pre-trade playbook checklist incomplete",
    "MISSING_POST_REVIEW": "Closed trade missing post-trade grade/adherence",
    "MISSING_DAILY_JOURNAL": "Missing pre-market or post-market daily journal",
    "PLAN_VIOLATED": "Marked plan adherence as violated",
    "MANUAL_RULE_VIOLATION": "Manual self-reported rule violation",
    "MAX_TOTAL_DRAWDOWN": "Exceeded max total drawdown limit",
    "MAX_TRAILING_DRAWDOWN": "Exceeded trailing peak-to-trough drawdown limit",
    "CONSISTENCY_RULE": "Best trading day exceeded consistency profit share cap",
}


def _q2(val: Decimal) -> Decimal:
    return val.quantize(_Q2, rounding=ROUND_HALF_UP)


def _ensure_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def resolve_effective_rule_set(
    rule_sets: Sequence[Mapping[str, Any]],
    *,
    account_id: str | None,
    at_utc: datetime,
) -> Mapping[str, Any] | None:
    """Resolve account-specific active rule set at `at_utc`, falling back to global."""
    target_dt = _ensure_utc(at_utc)

    def _matches(rs: Mapping[str, Any], want_account: bool) -> bool:
        if not rs.get("is_active", True):
            return False
        rs_acct = str(rs["account_id"]) if rs.get("account_id") is not None else None
        if want_account:
            if account_id is None or rs_acct != account_id:
                return False
        elif rs_acct is not None:
            return False

        eff_from = _ensure_utc(rs["effective_from"])
        if eff_from > target_dt:
            return False
        eff_to = rs.get("effective_to")
        return not (eff_to is not None and _ensure_utc(eff_to) <= target_dt)

    for want_acct in (True, False):
        candidates = [rs for rs in rule_sets if _matches(rs, want_acct)]
        if candidates:
            candidates.sort(
                key=lambda r: (_ensure_utc(r["effective_from"]), str(r.get("_id", ""))),
                reverse=True,
            )
            return candidates[0]
    return None


def _evaluate_trade_against_rules(
    *,
    trade: Mapping[str, Any],
    rule_set: Mapping[str, Any] | None,
    date_local: str,
) -> tuple[int, int, list[RuleBreachItem], bool, bool]:
    """Return (checks, passed, breaches, post_review_done, checklist_done) for one trade."""
    checks = 0
    passed = 0
    breaches: list[RuleBreachItem] = []

    tid = str(trade["_id"])
    acct_id = str(trade["account_id"]) if trade.get("account_id") is not None else None
    symbol = str(trade.get("symbol", ""))
    rs_name = str(rule_set["name"]) if rule_set else "Self-Check"

    review = trade.get("post_trade_review") or {}
    has_post_review = bool(
        review.get("execution_grade") is not None and review.get("plan_adherence") is not None
    )
    checklist_items = trade.get("checklist_responses") or []
    checklist_done = bool(checklist_items) and all(
        bool(item.get("checked")) for item in checklist_items
    )

    if review.get("plan_adherence") == "violated":
        checks += 1
        breaches.append(
            RuleBreachItem(
                rule_code="PLAN_VIOLATED",
                severity="critical",
                scope="trade",
                date_local=date_local,
                trade_id=tid,
                account_id=acct_id,
                rule_set_name=rs_name,
                message=f"{symbol}: post-trade review marked plan adherence as violated.",
            )
        )

    if rule_set is None:
        return checks, passed, breaches, has_post_review, checklist_done

    if rule_set.get("require_stop_loss"):
        checks += 1
        if trade.get("planned_stop") is not None:
            passed += 1
        else:
            breaches.append(
                RuleBreachItem(
                    rule_code="MISSING_STOP_LOSS",
                    severity="critical",
                    scope="trade",
                    date_local=date_local,
                    trade_id=tid,
                    account_id=acct_id,
                    rule_set_name=rs_name,
                    message=f"{symbol}: missing planned_stop.",
                )
            )

    if rule_set.get("require_initial_risk"):
        checks += 1
        if trade.get("initial_planned_risk") is not None:
            passed += 1
        else:
            breaches.append(
                RuleBreachItem(
                    rule_code="MISSING_INITIAL_RISK",
                    severity="warning",
                    scope="trade",
                    date_local=date_local,
                    trade_id=tid,
                    account_id=acct_id,
                    rule_set_name=rs_name,
                    message=f"{symbol}: missing initial_planned_risk.",
                )
            )

    if (
        rule_set.get("max_risk_per_trade") is not None
        and trade.get("initial_planned_risk") is not None
    ):
        checks += 1
        limit_r = to_decimal(rule_set["max_risk_per_trade"])
        actual_r = to_decimal(trade["initial_planned_risk"])
        if actual_r <= limit_r:
            passed += 1
        else:
            breaches.append(
                RuleBreachItem(
                    rule_code="MAX_RISK_PER_TRADE",
                    severity="critical",
                    scope="trade",
                    date_local=date_local,
                    trade_id=tid,
                    account_id=acct_id,
                    rule_set_name=rs_name,
                    message=(
                        f"{symbol}: risk {decimal_to_str(actual_r)} > "
                        f"limit {decimal_to_str(limit_r)}."
                    ),
                )
            )

    if rule_set.get("require_playbook"):
        checks += 1
        if trade.get("strategy_id") is not None:
            passed += 1
        else:
            breaches.append(
                RuleBreachItem(
                    rule_code="MISSING_PLAYBOOK",
                    severity="warning",
                    scope="trade",
                    date_local=date_local,
                    trade_id=tid,
                    account_id=acct_id,
                    rule_set_name=rs_name,
                    message=f"{symbol}: trade is not linked to a playbook.",
                )
            )

    if rule_set.get("require_pre_trade_checklist"):
        checks += 1
        if checklist_items and checklist_done:
            passed += 1
        else:
            breaches.append(
                RuleBreachItem(
                    rule_code="INCOMPLETE_CHECKLIST",
                    severity="warning",
                    scope="trade",
                    date_local=date_local,
                    trade_id=tid,
                    account_id=acct_id,
                    rule_set_name=rs_name,
                    message=f"{symbol}: pre-trade checklist incomplete or absent.",
                )
            )

    if rule_set.get("require_post_trade_review") and trade.get("status") == "closed":
        checks += 1
        if has_post_review:
            passed += 1
        else:
            breaches.append(
                RuleBreachItem(
                    rule_code="MISSING_POST_REVIEW",
                    severity="warning",
                    scope="habit",
                    date_local=date_local,
                    trade_id=tid,
                    account_id=acct_id,
                    rule_set_name=rs_name,
                    message=f"{symbol}: closed trade missing grade & adherence review.",
                )
            )

    return checks, passed, breaches, has_post_review, checklist_done


def _max_consecutive_losses(day_trades: Sequence[Mapping[str, Any]]) -> int:
    max_streak = 0
    cur = 0
    for t in day_trades:
        net = to_decimal(t["net_pnl"])
        if net < Decimal("0") and not t.get("is_breakeven"):
            cur += 1
            max_streak = max(max_streak, cur)
        elif net > Decimal("0"):
            cur = 0
    return max_streak


def evaluate_rules_and_habits(
    *,
    trades: Sequence[Mapping[str, Any]],
    journal_entries: Sequence[Mapping[str, Any]],
    rule_sets: Sequence[Mapping[str, Any]],
    display_timezone: str,
    date_from: str,
    date_to: str,
    window_label: str = "Selected Window",
    account_id: str | None = None,
) -> CoachingLoopSummary:
    """Deterministically evaluate rule adherence, daily breaches, streaks, and habit completion."""
    tz = ZoneInfo(validate_tz(display_timezone))

    trades_by_day: dict[str, list[Mapping[str, Any]]] = {}
    for t in trades:
        ref_dt = t.get("close_time") or t["open_time"]
        local_date = _ensure_utc(ref_dt).astimezone(tz).strftime("%Y-%m-%d")
        if local_date < date_from or local_date > date_to:
            continue
        trades_by_day.setdefault(local_date, []).append(t)

    journal_by_day: dict[str, list[Mapping[str, Any]]] = {}
    for j in journal_entries:
        j_date = str(j["date"])
        if j_date < date_from or j_date > date_to:
            continue
        journal_by_day.setdefault(j_date, []).append(j)

    all_dates = sorted(set(trades_by_day.keys()) | set(journal_by_day.keys()))
    day_evals: list[DayRuleEvaluation] = []
    all_breaches: list[RuleBreachItem] = []

    total_checks = 0
    total_passed = 0
    pre_market_days = 0
    post_market_days = 0
    closed_trades_count = 0
    post_reviewed_count = 0
    checklist_trades_total = 0
    checklist_trades_done = 0

    total_pnl = Decimal("0")
    peak_pnl = Decimal("0")
    active_names: set[str] = set()
    latest_weekly_target: Decimal | None = None
    day_net_records: list[tuple[str, Decimal, Any]] = []
    day_score_counts: dict[str, list[int]] = {}

    for day_str in all_dates:
        day_trades = sorted(
            trades_by_day.get(day_str, []),
            key=lambda t: (_ensure_utc(t.get("close_time") or t["open_time"]), str(t["_id"])),
        )
        day_journals = journal_by_day.get(day_str, [])

        day_checks = 0
        day_passed = 0
        day_breaches: list[RuleBreachItem] = []
        day_net = Decimal("0")

        # Day-level representative UTC noon in display timezone to resolve rule versions
        local_mid = datetime.strptime(day_str, "%Y-%m-%d").replace(
            hour=12, tzinfo=tz
        ).astimezone(UTC)
        day_rule = resolve_effective_rule_set(rule_sets, account_id=account_id, at_utc=local_mid)
        if day_rule is not None:
            active_names.add(str(day_rule["name"]))
            if day_rule.get("weekly_pnl_target") is not None:
                latest_weekly_target = to_decimal(day_rule["weekly_pnl_target"])

        for t in day_trades:
            t_dt = _ensure_utc(t.get("close_time") or t["open_time"])
            t_acct = str(t["account_id"]) if t.get("account_id") is not None else account_id
            t_rule = resolve_effective_rule_set(rule_sets, account_id=t_acct, at_utc=t_dt)
            if t_rule is not None:
                active_names.add(str(t_rule["name"]))
            day_net += to_decimal(t["net_pnl"])
            if t.get("status") == "closed":
                closed_trades_count += 1
            if t.get("checklist_responses"):
                checklist_trades_total += 1
                if all(bool(c.get("checked")) for c in t.get("checklist_responses", [])):
                    checklist_trades_done += 1

            c, p, b_list, has_rev, _chk = _evaluate_trade_against_rules(
                trade=t, rule_set=t_rule, date_local=day_str
            )
            day_checks += c
            day_passed += p
            day_breaches.extend(b_list)
            if t.get("status") == "closed" and has_rev:
                post_reviewed_count += 1

        # Combine manual daily journal overrides + global/account rule limits
        day_loss_limit: Decimal | None = (
            to_decimal(day_rule["max_daily_loss"])
            if day_rule and day_rule.get("max_daily_loss") is not None
            else None
        )
        day_max_trades: int | None = (
            int(day_rule["max_trades_per_day"])
            if day_rule and day_rule.get("max_trades_per_day") is not None
            else None
        )
        rs_label = str(day_rule["name"]) if day_rule else "Daily Journal Override"

        has_pre = any(bool(j.get("pre_market_checklist_done")) for j in day_journals)
        has_post = any(bool(j.get("post_market_review_done")) for j in day_journals)

        for j in day_journals:
            if j.get("daily_loss_limit") is not None:
                day_loss_limit = to_decimal(j["daily_loss_limit"])
            if j.get("max_trades_limit") is not None:
                day_max_trades = int(j["max_trades_limit"])
            for v in j.get("rule_violations", []):
                clean_v = str(v).strip()
                if clean_v:
                    day_checks += 1
                    day_breaches.append(
                        RuleBreachItem(
                            rule_code="MANUAL_RULE_VIOLATION",
                            severity="warning",
                            scope="day",
                            date_local=day_str,
                            account_id=account_id,
                            rule_set_name="Daily Journal",
                            message=f"Self-logged violation: {clean_v}",
                        )
                    )

        if day_trades:
            if has_pre:
                pre_market_days += 1
            if has_post:
                post_market_days += 1

            if day_loss_limit is not None:
                day_checks += 1
                if day_net >= -day_loss_limit:
                    day_passed += 1
                else:
                    day_breaches.append(
                        RuleBreachItem(
                            rule_code="DAILY_LOSS_LIMIT",
                            severity="critical",
                            scope="day",
                            date_local=day_str,
                            account_id=account_id,
                            rule_set_name=rs_label,
                            message=(
                                f"Net P&L {decimal_to_str(day_net)} breached daily loss "
                                f"limit -{decimal_to_str(day_loss_limit)}."
                            ),
                        )
                    )

            if day_max_trades is not None:
                day_checks += 1
                if len(day_trades) <= day_max_trades:
                    day_passed += 1
                else:
                    day_breaches.append(
                        RuleBreachItem(
                            rule_code="MAX_TRADES_PER_DAY",
                            severity="critical",
                            scope="day",
                            date_local=day_str,
                            account_id=account_id,
                            rule_set_name=rs_label,
                            message=(
                                f"{len(day_trades)} trades exceeded daily max {day_max_trades}."
                            ),
                        )
                    )

            if day_rule and day_rule.get("max_consecutive_losses_per_day") is not None:
                max_consec = int(day_rule["max_consecutive_losses_per_day"])
                actual_consec = _max_consecutive_losses(day_trades)
                day_checks += 1
                if actual_consec <= max_consec:
                    day_passed += 1
                else:
                    day_breaches.append(
                        RuleBreachItem(
                            rule_code="CONSECUTIVE_LOSS_LIMIT",
                            severity="critical",
                            scope="day",
                            date_local=day_str,
                            account_id=account_id,
                            rule_set_name=rs_label,
                            message=(
                                f"{actual_consec} consecutive losses exceeded cap {max_consec}."
                            ),
                        )
                    )

            if day_rule and day_rule.get("require_daily_journal"):
                day_checks += 1
                if day_journals and (has_pre or has_post):
                    day_passed += 1
                else:
                    day_breaches.append(
                        RuleBreachItem(
                            rule_code="MISSING_DAILY_JOURNAL",
                            severity="warning",
                            scope="habit",
                            date_local=day_str,
                            account_id=account_id,
                            rule_set_name=rs_label,
                            message="Trading day missing completed pre/post-market journal.",
                        )
                    )

        total_pnl += day_net
        peak_pnl = max(peak_pnl, total_pnl)
        if day_trades:
            day_net_records.append((day_str, day_net, day_rule))

        if day_trades and day_rule:
            max_total_dd = (
                to_decimal(day_rule["max_total_drawdown"])
                if day_rule.get("max_total_drawdown") is not None
                else None
            )
            if max_total_dd is not None:
                day_checks += 1
                total_dd = max(Decimal("0"), -total_pnl)
                if total_dd <= max_total_dd:
                    day_passed += 1
                else:
                    day_breaches.append(
                        RuleBreachItem(
                            rule_code="MAX_TOTAL_DRAWDOWN",
                            severity="critical",
                            scope="day",
                            date_local=day_str,
                            account_id=account_id,
                            rule_set_name=rs_label,
                            message=(
                                f"Cumulative drawdown {decimal_to_str(total_dd)} exceeded max "
                                f"limit {decimal_to_str(max_total_dd)}."
                            ),
                        )
                    )

            max_trail_dd = (
                to_decimal(day_rule["max_trailing_drawdown"])
                if day_rule.get("max_trailing_drawdown") is not None
                else None
            )
            if max_trail_dd is not None:
                day_checks += 1
                trailing_dd = max(Decimal("0"), peak_pnl - total_pnl)
                if trailing_dd <= max_trail_dd:
                    day_passed += 1
                else:
                    day_breaches.append(
                        RuleBreachItem(
                            rule_code="MAX_TRAILING_DRAWDOWN",
                            severity="critical",
                            scope="day",
                            date_local=day_str,
                            account_id=account_id,
                            rule_set_name=rs_label,
                            message=(
                                f"Trailing drawdown {decimal_to_str(trailing_dd)} exceeded max "
                                f"limit {decimal_to_str(max_trail_dd)}."
                            ),
                        )
                    )

        total_checks += day_checks
        total_passed += day_passed
        all_breaches.extend(day_breaches)

        day_score = (
            _q2((Decimal(day_passed) / Decimal(day_checks)) * Decimal("100"))
            if day_checks > 0
            else (Decimal("0") if day_breaches else Decimal("100"))
        )
        crit_count = sum(1 for b in day_breaches if b.severity == "critical")
        day_score_counts[day_str] = [day_checks, day_passed]

        day_evals.append(
            DayRuleEvaluation(
                date=day_str,
                trade_count=len(day_trades),
                net_pnl=_q2(day_net),
                adherence_score_pct=day_score,
                breach_count=len(day_breaches),
                critical_breach_count=crit_count,
                breaches=day_breaches,
                has_pre_market_done=has_pre,
                has_post_market_done=has_post,
                has_daily_journal=len(day_journals) > 0,
            )
        )

    if total_pnl > Decimal("0") and day_net_records:
        for d_str, d_net, d_rule in day_net_records:
            if not d_rule or d_rule.get("max_best_day_profit_share_pct") is None or d_net <= 0:
                continue
            cap_pct = to_decimal(d_rule["max_best_day_profit_share_pct"])
            share_pct = _q2((d_net * Decimal("100")) / total_pnl)
            total_checks += 1
            counts = day_score_counts.get(d_str)
            if counts is not None:
                counts[0] += 1
            if share_pct <= cap_pct:
                total_passed += 1
                if counts is not None:
                    counts[1] += 1
                    for ev in day_evals:
                        if ev.date == d_str:
                            ev.adherence_score_pct = _q2(
                                (Decimal(counts[1]) / Decimal(counts[0])) * Decimal("100")
                            )
                            break
            else:
                breach = RuleBreachItem(
                    rule_code="CONSISTENCY_RULE",
                    severity="warning",
                    scope="day",
                    date_local=d_str,
                    account_id=account_id,
                    rule_set_name=str(d_rule["name"]),
                    message=(
                        f"Best day share {decimal_to_str(share_pct)}% exceeded consistency cap "
                        f"{decimal_to_str(cap_pct)}%."
                    ),
                )
                all_breaches.append(breach)
                for ev in day_evals:
                    if ev.date == d_str:
                        ev.breaches.append(breach)
                        ev.breach_count += 1
                        if counts is not None and counts[0] > 0:
                            ev.adherence_score_pct = _q2(
                                (Decimal(counts[1]) / Decimal(counts[0])) * Decimal("100")
                            )
                        break

    green_days_no_breach = 0
    cur_clean_streak = 0
    best_clean_streak = 0
    for ev in day_evals:
        if ev.trade_count > 0:
            if len(ev.breaches) == 0:
                green_days_no_breach += 1
                cur_clean_streak += 1
                best_clean_streak = max(best_clean_streak, cur_clean_streak)
            else:
                cur_clean_streak = 0

    trading_days = sum(1 for d in day_evals if d.trade_count > 0)
    overall_score = (
        _q2((Decimal(total_passed) / Decimal(total_checks)) * Decimal("100"))
        if total_checks > 0
        else (Decimal("0") if all_breaches else Decimal("100"))
    )

    counts_by_code: dict[str, int] = {}
    for b in all_breaches:
        counts_by_code[b.rule_code] = counts_by_code.get(b.rule_code, 0) + 1
    top_violated = [
        TopViolatedRuleItem(
            rule_code=code,
            count=cnt,
            label=_RULE_LABELS.get(code, code),
        )
        for code, cnt in sorted(counts_by_code.items(), key=lambda x: (-x[1], x[0]))[:6]
    ]

    habit = HabitCompletionMetrics(
        pre_market_pct=(
            _q2((Decimal(pre_market_days) / Decimal(trading_days)) * Decimal("100"))
            if trading_days > 0
            else None
        ),
        post_market_pct=(
            _q2((Decimal(post_market_days) / Decimal(trading_days)) * Decimal("100"))
            if trading_days > 0
            else None
        ),
        post_review_pct=(
            _q2((Decimal(post_reviewed_count) / Decimal(closed_trades_count)) * Decimal("100"))
            if closed_trades_count > 0
            else None
        ),
        checklist_pct=(
            _q2((Decimal(checklist_trades_done) / Decimal(checklist_trades_total)) * Decimal("100"))
            if checklist_trades_total > 0
            else None
        ),
        trading_days=trading_days,
        closed_trades=closed_trades_count,
    )

    target_progress: Decimal | None = None
    if latest_weekly_target is not None and latest_weekly_target > Decimal("0"):
        target_progress = _q2((total_pnl / latest_weekly_target) * Decimal("100"))

    action_items: list[str] = []
    if top_violated:
        top = top_violated[0]
        action_items.append(
            f"Priority guardrail fix: {top.label} ({top.count}x in window)."
        )
    if habit.pre_market_pct is not None and habit.pre_market_pct < Decimal("80"):
        action_items.append(
            f"Raise pre-market prep completion (currently {decimal_to_str(habit.pre_market_pct)}%)."
        )
    if habit.post_review_pct is not None and habit.post_review_pct < Decimal("80"):
        rev_pct = decimal_to_str(habit.post_review_pct)
        action_items.append(
            f"Grade closed trades in post-trade review ({rev_pct}%)."
        )
    if not action_items:
        action_items.append(
            "Discipline score is clean across this window. Maintain process consistency."
        )

    return CoachingLoopSummary(
        window_label=window_label,
        date_from=date_from,
        date_to=date_to,
        display_timezone=display_timezone,
        active_rule_set_names=sorted(active_names),
        total_trading_days=trading_days,
        green_days_no_breach=green_days_no_breach,
        current_clean_day_streak=cur_clean_streak,
        best_clean_day_streak=best_clean_streak,
        overall_adherence_score_pct=overall_score,
        total_breaches=len(all_breaches),
        critical_breaches=sum(1 for b in all_breaches if b.severity == "critical"),
        top_violated_rules=top_violated,
        habit_completion=habit,
        weekly_pnl=_q2(total_pnl),
        weekly_pnl_target=latest_weekly_target,
        weekly_target_progress_pct=target_progress,
        day_evaluations=day_evals,
        action_items=action_items,
    )
