from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from zoneinfo import ZoneInfo

from app.core.decimal_utils import to_decimal
from app.models.analytics import (
    AnalyticsAssumptions,
    AnalyticsOverviewResponse,
    AnalyticsSummaryKPIs,
    EquityCurvePoint,
    RiskExecutionAnalyticsResponse,
    SliceBreakdownItem,
    StrategyAnalyticsResponse,
    TimeAnalyticsResponse,
)
from app.services.account_service import validate_tz
from app.services.fx_service import FxRateResolver
from app.services.ledger_engine import CALCULATION_VERSION

_Q2 = Decimal("0.01")
_Q4 = Decimal("0.0001")

_WEEKDAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def _q2(val: Decimal) -> Decimal:
    return val.quantize(_Q2, rounding=ROUND_HALF_UP)


def _q4(val: Decimal) -> Decimal:
    return val.quantize(_Q4, rounding=ROUND_HALF_UP)


def _classify_session_utc(dt_utc: datetime) -> str:
    hour = dt_utc.hour
    if 0 <= hour < 8:
        return "Asia (00-08 UTC)"
    if 8 <= hour < 13:
        return "London (08-13 UTC)"
    if 13 <= hour < 17:
        return "London/NY Overlap (13-17 UTC)"
    if 17 <= hour < 22:
        return "New York (17-22 UTC)"
    return "Rollover (22-24 UTC)"


def _classify_hold_bucket(seconds: int | None) -> str:
    if seconds is None:
        return "Unknown"
    if seconds < 300:
        return "< 5m"
    if seconds < 1800:
        return "5m - 30m"
    if seconds < 7200:
        return "30m - 2h"
    if seconds < 86400:
        return "2h - 1d"
    return "> 1d"


def _trade_close_utc(trade: Mapping[str, Any]) -> datetime:
    dt = trade.get("close_time") or trade["open_time"]
    if isinstance(dt, datetime):
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
    raise ValueError("Invalid trade timestamp")


def _trade_open_utc(trade: Mapping[str, Any]) -> datetime:
    dt = trade["open_time"]
    if isinstance(dt, datetime):
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
    raise ValueError("Invalid trade open timestamp")


def _classify_outcome(trade: Mapping[str, Any], net_pnl: Decimal) -> str:
    if trade.get("is_breakeven") or net_pnl == Decimal("0"):
        return "breakeven"
    return "win" if net_pnl > Decimal("0") else "loss"


def _compute_slice_item(
    key: str,
    label: str,
    trades: Sequence[Mapping[str, Any]],
) -> SliceBreakdownItem:
    count = len(trades)
    wins = 0
    losses = 0
    bes = 0
    gross = Decimal("0")
    fees = Decimal("0")
    net = Decimal("0")
    gross_win_profit = Decimal("0")
    gross_loss_abs = Decimal("0")
    r_values: list[Decimal] = []
    checklist_checked = 0
    checklist_total = 0
    trade_ids: list[str] = []

    for t in trades:
        trade_ids.append(str(t["_id"]))
        t_gross = to_decimal(t["gross_pnl"])
        t_fees = (
            to_decimal(t.get("commission", "0"))
            + to_decimal(t.get("swap_financing", "0"))
            + to_decimal(t.get("other_fees", "0"))
            + to_decimal(t.get("taxes", "0"))
        )
        t_net = to_decimal(t["net_pnl"])
        gross += t_gross
        fees += t_fees
        net += t_net

        outcome = _classify_outcome(t, t_net)
        if outcome == "win":
            wins += 1
            gross_win_profit += t_net
        elif outcome == "loss":
            losses += 1
            gross_loss_abs += abs(t_net)
        else:
            bes += 1

        if t.get("r_multiple") is not None:
            r_values.append(to_decimal(t["r_multiple"]))

        for chk in t.get("checklist_responses", []):
            checklist_total += 1
            if chk.get("checked"):
                checklist_checked += 1

    win_rate = _q2(Decimal(wins) * Decimal("100") / Decimal(count)) if count > 0 else None
    pf = (
        _q4(gross_win_profit / gross_loss_abs)
        if gross_loss_abs > Decimal("0")
        else None
    )
    expectancy = _q4(net / Decimal(count)) if count > 0 else None
    avg_r = (
        _q4(sum(r_values, Decimal("0")) / Decimal(len(r_values)))
        if r_values
        else None
    )
    adherence = (
        _q2(Decimal(checklist_checked) * Decimal("100") / Decimal(checklist_total))
        if checklist_total > 0
        else None
    )

    return SliceBreakdownItem(
        key=key,
        label=label,
        trade_count=count,
        win_count=wins,
        loss_count=losses,
        breakeven_count=bes,
        win_rate_pct=win_rate,
        gross_pnl=_q4(gross),
        total_fees=_q4(fees),
        net_pnl=_q4(net),
        profit_factor=pf,
        expectancy=expectancy,
        avg_r=avg_r,
        checklist_adherence_pct=adherence,
        supporting_trade_ids=trade_ids,
    )


def _consolidate_strategy_groups(trades: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Combine multi-leg closed trades sharing strategy_group_id into single strategy records."""
    grouped: dict[str, list[Mapping[str, Any]]] = {}
    singles: list[dict[str, Any]] = []
    for t in trades:
        gid = t.get("strategy_group_id")
        if gid is not None:
            grouped.setdefault(str(gid), []).append(t)
        else:
            singles.append(dict(t))

    for gid, legs in grouped.items():
        if len(legs) == 1:
            singles.append(dict(legs[0]))
            continue
        legs_sorted = sorted(legs, key=lambda row: (_trade_open_utc(row), str(row["_id"])))
        first = legs_sorted[0]
        gross = sum((to_decimal(x["gross_pnl"]) for x in legs_sorted), Decimal("0"))
        comm = sum((to_decimal(x.get("commission", "0")) for x in legs_sorted), Decimal("0"))
        swap = sum((to_decimal(x.get("swap_financing", "0")) for x in legs_sorted), Decimal("0"))
        other = sum((to_decimal(x.get("other_fees", "0")) for x in legs_sorted), Decimal("0"))
        taxes = sum((to_decimal(x.get("taxes", "0")) for x in legs_sorted), Decimal("0"))
        net = sum((to_decimal(x["net_pnl"]) for x in legs_sorted), Decimal("0"))
        risks = [
            to_decimal(x["initial_planned_risk"])
            for x in legs_sorted
            if x.get("initial_planned_risk") is not None
        ]
        total_risk = sum(risks, Decimal("0")) if len(risks) == len(legs_sorted) else None
        r_mult = (
            (net / total_risk).quantize(_Q4, rounding=ROUND_HALF_UP)
            if total_risk is not None and total_risk > Decimal("0")
            else None
        )
        open_dt = min(_trade_open_utc(x) for x in legs_sorted)
        close_dt = max(_trade_close_utc(x) for x in legs_sorted)
        hold_sec = max(0, int((close_dt - open_dt).total_seconds()))
        singles.append(
            {
                **dict(first),
                "symbol": str(first.get("strategy_group_name") or f"Group:{gid[:6]}"),
                "setup": str(first.get("strategy_group_type") or first.get("setup") or ""),
                "open_time": open_dt,
                "close_time": close_dt,
                "hold_duration_seconds": hold_sec,
                "gross_pnl": gross,
                "commission": comm,
                "swap_financing": swap,
                "other_fees": other,
                "taxes": taxes,
                "net_pnl": net,
                "initial_planned_risk": total_risk,
                "r_multiple": r_mult,
                "is_breakeven": net == Decimal("0"),
                "trade_plan_id": None,
                "mae_amount": None,
                "mfe_amount": None,
                "mae_r": None,
                "mfe_r": None,
            }
        )
    return singles


def prepare_analytics_dataset(
    *,
    closed_trades: Sequence[Mapping[str, Any]],
    cash_movements: Sequence[Mapping[str, Any]],
    accounts: Sequence[Mapping[str, Any]],
    starting_balance: Decimal,
    reporting_currency: str | None = None,
    fx_resolver: FxRateResolver | None = None,
    group_multi_leg: bool = False,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], Decimal, dict[str, Any]]:
    """Apply optional multi-leg grouping and FX base-currency normalization."""
    working_trades = (
        _consolidate_strategy_groups(closed_trades)
        if group_multi_leg
        else [dict(t) for t in closed_trades]
    )
    working_cash = [dict(c) for c in cash_movements]

    target_ccy = reporting_currency.strip().upper() if reporting_currency else None
    fx_sources: set[str] = set()
    missing_pairs: set[str] = set()
    eff_starting = starting_balance

    if target_ccy and fx_resolver is not None:
        converted_start = Decimal("0")
        ref_now = datetime.now(UTC)
        for acct in accounts:
            a_ccy = str(acct.get("account_currency") or "USD").upper()
            a_bal = to_decimal(acct.get("starting_balance", "0"))
            rate, src, _ts = fx_resolver.resolve_rate(
                from_currency=a_ccy, to_currency=target_ccy, at_utc=ref_now
            )
            if rate is not None:
                converted_start += (a_bal * rate).quantize(_Q4, rounding=ROUND_HALF_UP)
                if src and src != "identity":
                    fx_sources.add(src)
            else:
                converted_start += a_bal
                if a_ccy != target_ccy:
                    missing_pairs.add(f"{a_ccy}->{target_ccy}")
        eff_starting = converted_start

        for t in working_trades:
            t_ccy = str(t.get("currency") or "USD").upper()
            if t_ccy == target_ccy:
                continue
            rate, src, _ts = fx_resolver.resolve_rate(
                from_currency=t_ccy,
                to_currency=target_ccy,
                at_utc=_trade_close_utc(t),
            )
            if rate is None:
                missing_pairs.add(f"{t_ccy}->{target_ccy}")
                continue
            if src:
                fx_sources.add(src)
            t["currency"] = target_ccy
            for mf in (
                "gross_pnl",
                "commission",
                "swap_financing",
                "other_fees",
                "taxes",
                "net_pnl",
                "initial_planned_risk",
                "mae_amount",
                "mfe_amount",
            ):
                if t.get(mf) is not None:
                    t[mf] = (to_decimal(t[mf]) * rate).quantize(_Q4, rounding=ROUND_HALF_UP)

        for cm in working_cash:
            c_ccy = str(cm.get("currency") or "USD").upper()
            if c_ccy == target_ccy:
                continue
            ev_dt = cm["event_time"]
            if isinstance(ev_dt, datetime) and ev_dt.tzinfo is None:
                ev_dt = ev_dt.replace(tzinfo=UTC)
            rate, src, _ts = fx_resolver.resolve_rate(
                from_currency=c_ccy, to_currency=target_ccy, at_utc=ev_dt
            )
            if rate is None:
                missing_pairs.add(f"{c_ccy}->{target_ccy}")
                continue
            if src:
                fx_sources.add(src)
            cm["currency"] = target_ccy
            cm["amount"] = (to_decimal(cm["amount"]) * rate).quantize(_Q4, rounding=ROUND_HALF_UP)

    meta = {
        "reporting_currency": target_ccy,
        "fx_conversion_applied": bool(target_ccy and fx_resolver is not None),
        "fx_sources_used": sorted(fx_sources),
        "fx_missing_pairs": sorted(missing_pairs),
        "multi_leg_grouping_applied": group_multi_leg,
    }
    return working_trades, working_cash, eff_starting, meta


def compute_equity_and_kpis(
    *,
    closed_trades: Sequence[Mapping[str, Any]],
    open_trades_count: int,
    starting_balance: Decimal,
    cash_movements: Sequence[Mapping[str, Any]],
    planned_entries_by_plan_id: Mapping[str, Decimal],
    display_timezone: str,
    fx_meta: Mapping[str, Any] | None = None,
) -> tuple[AnalyticsSummaryKPIs, list[EquityCurvePoint], AnalyticsAssumptions]:
    """Compute all deterministic summary KPIs, drawdown, Sharpe/Sortino, SQN, MAE/MFE, and curve."""
    tz_name = validate_tz(display_timezone)
    tz = ZoneInfo(tz_name)

    sorted_trades = sorted(closed_trades, key=lambda t: (_trade_close_utc(t), str(t["_id"])))

    wins = 0
    losses = 0
    bes = 0
    gross = Decimal("0")
    comm = Decimal("0")
    swap = Decimal("0")
    other_fees = Decimal("0")
    taxes = Decimal("0")
    net = Decimal("0")

    win_pnls: list[Decimal] = []
    loss_pnls: list[Decimal] = []
    r_values: list[Decimal] = []
    mae_r_values: list[Decimal] = []
    mfe_r_values: list[Decimal] = []
    capture_pcts: list[Decimal] = []
    excursion_count = 0
    hold_seconds_list: list[int] = []
    slippages: list[Decimal] = []
    currencies: set[str] = set()

    max_win_streak = 0
    max_loss_streak = 0
    cur_win_streak = 0
    cur_loss_streak = 0
    last_streak = 0

    for t in sorted_trades:
        currencies.add(str(t.get("currency") or "USD"))
        t_gross = to_decimal(t["gross_pnl"])
        t_comm = to_decimal(t.get("commission", "0"))
        t_swap = to_decimal(t.get("swap_financing", "0"))
        t_other = to_decimal(t.get("other_fees", "0"))
        t_tax = to_decimal(t.get("taxes", "0"))
        t_net = to_decimal(t["net_pnl"])

        gross += t_gross
        comm += t_comm
        swap += t_swap
        other_fees += t_other
        taxes += t_tax
        net += t_net

        outcome = _classify_outcome(t, t_net)
        if outcome == "win":
            wins += 1
            win_pnls.append(t_net)
            cur_win_streak += 1
            cur_loss_streak = 0
            max_win_streak = max(max_win_streak, cur_win_streak)
            last_streak = cur_win_streak
        elif outcome == "loss":
            losses += 1
            loss_pnls.append(t_net)
            cur_loss_streak += 1
            cur_win_streak = 0
            max_loss_streak = max(max_loss_streak, cur_loss_streak)
            last_streak = -cur_loss_streak
        else:
            bes += 1
            cur_win_streak = 0
            cur_loss_streak = 0
            last_streak = 0

        if t.get("r_multiple") is not None:
            r_values.append(to_decimal(t["r_multiple"]))
        has_exc = False
        if t.get("mae_r") is not None:
            mae_r_values.append(to_decimal(t["mae_r"]))
            has_exc = True
        if t.get("mfe_r") is not None:
            mfe_r_values.append(to_decimal(t["mfe_r"]))
            has_exc = True
        if t.get("mfe_amount") is not None:
            mfe_amt = to_decimal(t["mfe_amount"])
            has_exc = True
            if mfe_amt > Decimal("0"):
                capture_pcts.append((t_net * Decimal("100")) / mfe_amt)
        if has_exc:
            excursion_count += 1
        if t.get("hold_duration_seconds") is not None:
            hold_seconds_list.append(int(t["hold_duration_seconds"]))

        plan_id = t.get("trade_plan_id")
        if plan_id is not None and str(plan_id) in planned_entries_by_plan_id:
            planned_entry = planned_entries_by_plan_id[str(plan_id)]
            actual_entry = to_decimal(t["avg_entry_price"])
            slip = (
                actual_entry - planned_entry
                if t["direction"] == "long"
                else planned_entry - actual_entry
            )
            slippages.append(slip)

    # Build chronological timeline combining closed trades and cash movements
    timeline_events: list[tuple[datetime, int, str, Mapping[str, Any]]] = []
    for t in sorted_trades:
        timeline_events.append((_trade_close_utc(t), 0, str(t["_id"]), t))
    for cm in cash_movements:
        ev_dt = cm["event_time"]
        if isinstance(ev_dt, datetime) and ev_dt.tzinfo is None:
            ev_dt = ev_dt.replace(tzinfo=UTC)
        timeline_events.append((ev_dt, 1, str(cm["_id"]), cm))
    timeline_events.sort(key=lambda item: (item[0], item[1], item[2]))

    cum_trading_pnl = Decimal("0")
    cum_cash_flow = Decimal("0")
    peak_trading_equity = starting_balance
    max_dd = Decimal("0")
    max_dd_pct: Decimal | None = None
    curve: list[EquityCurvePoint] = []

    daily_pnl_by_date: dict[str, Decimal] = {}

    for idx, (ev_dt, kind, _eid, doc) in enumerate(timeline_events, start=1):
        local_date = ev_dt.astimezone(tz).strftime("%Y-%m-%d")
        if kind == 0:
            delta_pnl = to_decimal(doc["net_pnl"])
            cash_delta = Decimal("0")
            cum_trading_pnl += delta_pnl
            daily_pnl_by_date[local_date] = (
                daily_pnl_by_date.get(local_date, Decimal("0")) + delta_pnl
            )
            ev_type = "trade"
            trade_id: str | None = str(doc["_id"])
            symbol: str | None = str(doc["symbol"])
        else:
            delta_pnl = Decimal("0")
            amt = to_decimal(doc["amount"])
            mtype = str(doc["movement_type"])
            cash_delta = -amt if mtype in ("withdrawal", "fee_adjustment") else amt
            cum_cash_flow += cash_delta
            ev_type = "cash_movement"
            trade_id = None
            symbol = None

        realized_eq = starting_balance + cum_trading_pnl
        cash_adj_eq = realized_eq + cum_cash_flow

        if realized_eq > peak_trading_equity:
            peak_trading_equity = realized_eq
        dd = peak_trading_equity - realized_eq
        dd_pct = (
            _q2(dd * Decimal("100") / peak_trading_equity)
            if peak_trading_equity > Decimal("0")
            else None
        )
        if dd > max_dd:
            max_dd = dd
        if dd_pct is not None and (max_dd_pct is None or dd_pct > max_dd_pct):
            max_dd_pct = dd_pct

        curve.append(
            EquityCurvePoint(
                index=idx,
                timestamp=ev_dt,
                date_local=local_date,
                trade_id=trade_id,
                symbol=symbol,
                event_type=ev_type,
                delta_pnl=_q4(delta_pnl),
                cumulative_trading_pnl=_q4(cum_trading_pnl),
                realized_equity=_q4(realized_eq),
                cash_flow_delta=_q4(cash_delta),
                cash_flow_adjusted_equity=_q4(cash_adj_eq),
                drawdown=_q4(dd),
                drawdown_pct=dd_pct,
            )
        )

    total_closed = len(sorted_trades)
    total_fees = comm + swap + other_fees + taxes
    gross_profit_winners = sum(win_pnls, Decimal("0"))
    gross_loss_abs = sum((abs(p) for p in loss_pnls), Decimal("0"))

    win_rate = (
        _q2(Decimal(wins) * Decimal("100") / Decimal(total_closed))
        if total_closed > 0
        else None
    )
    profit_factor = _q4(gross_profit_winners / gross_loss_abs) if gross_loss_abs > 0 else None
    expectancy = _q4(net / Decimal(total_closed)) if total_closed > 0 else None
    expectancy_r = _q4(sum(r_values, Decimal("0")) / Decimal(len(r_values))) if r_values else None
    avg_win = _q4(gross_profit_winners / Decimal(wins)) if wins > 0 else None
    avg_loss = _q4(sum(loss_pnls, Decimal("0")) / Decimal(losses)) if losses > 0 else None
    largest_win = _q4(max(win_pnls)) if win_pnls else None
    largest_loss = _q4(min(loss_pnls)) if loss_pnls else None
    avg_hold = (
        int(sum(hold_seconds_list) / len(hold_seconds_list))
        if hold_seconds_list
        else None
    )
    recovery_factor = _q4(net / max_dd) if max_dd > Decimal("0") else None

    # Daily return series for Sharpe & Sortino (over active trading days)
    daily_returns: list[float] = []
    sample_warnings: list[str] = []
    if starting_balance > Decimal("0"):
        baseline_capital = float(starting_balance)
    else:
        baseline_capital = float(
            sum(
                (
                    to_decimal(cm["amount"])
                    if str(cm["movement_type"]) not in ("withdrawal", "fee_adjustment")
                    else -to_decimal(cm["amount"])
                )
                for cm in cash_movements
            )
        )

    if baseline_capital > 0:
        running_eq = baseline_capital
        for day_key in sorted(daily_pnl_by_date.keys()):
            if running_eq <= 0:
                daily_returns.clear()
                sample_warnings.append(
                    "Sharpe/Sortino omitted: running capital became non-positive."
                )
                break
            day_pnl = float(daily_pnl_by_date[day_key])
            daily_returns.append(day_pnl / running_eq)
            running_eq += day_pnl
    elif daily_pnl_by_date:
        sample_warnings.append(
            "Sharpe/Sortino omitted: positive starting balance or deposit capital required."
        )

    sharpe: Decimal | None = None
    sortino: Decimal | None = None
    trading_days = len(daily_returns)
    if trading_days >= 2:
        mean_ret = sum(daily_returns) / trading_days
        variance = sum((r - mean_ret) ** 2 for r in daily_returns) / (trading_days - 1)
        stdev = math.sqrt(variance)
        if stdev > 0:
            sharpe = _q4(Decimal(str((mean_ret / stdev) * math.sqrt(252.0))))
        downside_sq = [min(0.0, r) ** 2 for r in daily_returns]
        downside_dev = math.sqrt(sum(downside_sq) / trading_days)
        if downside_dev > 0:
            sortino = _q4(Decimal(str((mean_ret / downside_dev) * math.sqrt(252.0))))

    # Van Tharp SQN = sqrt(min(N, 100)) * mean(R) / stdev(R)
    sqn: Decimal | None = None
    if len(r_values) >= 2:
        r_floats = [float(r) for r in r_values]
        n_r = len(r_floats)
        mean_r = sum(r_floats) / n_r
        var_r = sum((r - mean_r) ** 2 for r in r_floats) / (n_r - 1)
        std_r = math.sqrt(var_r)
        if std_r > 0:
            sqn_val = math.sqrt(min(n_r, 100)) * (mean_r / std_r)
            sqn = _q4(Decimal(str(sqn_val)))

    avg_slippage = (
        _q4(sum(slippages, Decimal("0")) / Decimal(len(slippages)))
        if slippages
        else None
    )

    if total_closed > 0 and trading_days >= 1 and trading_days < 20:
        sample_warnings.append(
            f"Small daily sample ({trading_days} trading days < 20): Sharpe/Sortino are noisy."
        )
    if r_values and len(r_values) < 30:
        sample_warnings.append(
            f"Small R-multiple sample ({len(r_values)} trades < 30): treat SQN cautiously."
        )

    avg_mae_r = (
        _q4(sum(mae_r_values, Decimal("0")) / Decimal(len(mae_r_values)))
        if mae_r_values
        else None
    )
    avg_mfe_r = (
        _q4(sum(mfe_r_values, Decimal("0")) / Decimal(len(mfe_r_values)))
        if mfe_r_values
        else None
    )
    avg_capture = (
        _q2(sum(capture_pcts, Decimal("0")) / Decimal(len(capture_pcts)))
        if capture_pcts
        else None
    )

    sorted_currencies = sorted(currencies)
    rep_ccy = fx_meta.get("reporting_currency") if fx_meta else None
    fx_applied = bool(fx_meta.get("fx_conversion_applied")) if fx_meta else False
    fx_sources = list(fx_meta.get("fx_sources_used", [])) if fx_meta else []
    fx_missing = list(fx_meta.get("fx_missing_pairs", [])) if fx_meta else []
    multi_leg_on = bool(fx_meta.get("multi_leg_grouping_applied")) if fx_meta else False

    if fx_missing:
        sample_warnings.append(
            f"Missing FX rates for {', '.join(fx_missing)}; affected trades kept native currency."
        )

    multi_currency_warn: str | None = None
    if len(sorted_currencies) > 1:
        if fx_applied:
            multi_currency_warn = (
                f"Incomplete FX normalization across {', '.join(sorted_currencies)}; "
                f"missing pairs: {', '.join(fx_missing) or 'unknown'}."
            )
        else:
            ccys = ", ".join(sorted_currencies)
            multi_currency_warn = (
                f"Selected trades span multiple account currencies ({ccys}); "
                "select a Reporting Currency to normalize via stored FX rates."
            )

    assumptions = AnalyticsAssumptions(
        calculation_version=CALCULATION_VERSION,
        display_timezone=tz_name,
        breakeven_rule="net_pnl == 0",
        equity_curve_basis="realized_equity (starting_balance + cumulative net trading P&L)",
        sharpe_return_interval="daily_active_trading_days",
        annualization_days=252,
        risk_free_rate="0",
        slippage_reference="trade_plan.planned_entry",
        reporting_currency=str(rep_ccy) if rep_ccy else None,
        fx_conversion_applied=fx_applied,
        fx_sources_used=fx_sources,
        fx_missing_pairs=fx_missing,
        multi_leg_grouping_applied=multi_leg_on,
        multi_currency_warning=multi_currency_warn,
        sample_warnings=sample_warnings,
    )

    kpis = AnalyticsSummaryKPIs(
        total_closed_trades=total_closed,
        open_trades_count=open_trades_count,
        win_count=wins,
        loss_count=losses,
        breakeven_count=bes,
        gross_pnl=_q4(gross),
        total_commission=_q4(comm),
        total_swap=_q4(swap),
        total_other_fees=_q4(other_fees),
        total_taxes=_q4(taxes),
        total_fees=_q4(total_fees),
        net_pnl=_q4(net),
        win_rate_pct=win_rate,
        profit_factor=profit_factor,
        expectancy=expectancy,
        expectancy_r=expectancy_r,
        r_sample_count=len(r_values),
        avg_win=avg_win,
        avg_loss=avg_loss,
        largest_win=largest_win,
        largest_loss=largest_loss,
        avg_hold_seconds=avg_hold,
        max_drawdown=_q4(max_dd),
        max_drawdown_pct=max_dd_pct,
        recovery_factor=recovery_factor,
        max_consecutive_wins=max_win_streak,
        max_consecutive_losses=max_loss_streak,
        current_streak=last_streak,
        sharpe_ratio=sharpe,
        sortino_ratio=sortino,
        trading_days_count=trading_days,
        sqn=sqn,
        avg_execution_slippage=avg_slippage,
        slippage_sample_count=len(slippages),
        avg_mae_r=avg_mae_r,
        avg_mfe_r=avg_mfe_r,
        avg_capture_efficiency_pct=avg_capture,
        excursion_sample_count=excursion_count,
        currencies_present=sorted_currencies,
    )
    return kpis, curve, assumptions


def build_overview_analytics(
    *,
    closed_trades: Sequence[Mapping[str, Any]],
    open_trades_count: int,
    starting_balance: Decimal,
    cash_movements: Sequence[Mapping[str, Any]],
    planned_entries_by_plan_id: Mapping[str, Decimal],
    display_timezone: str,
    fx_meta: Mapping[str, Any] | None = None,
) -> AnalyticsOverviewResponse:
    kpis, curve, assumptions = compute_equity_and_kpis(
        closed_trades=closed_trades,
        open_trades_count=open_trades_count,
        starting_balance=starting_balance,
        cash_movements=cash_movements,
        planned_entries_by_plan_id=planned_entries_by_plan_id,
        display_timezone=display_timezone,
        fx_meta=fx_meta,
    )
    by_setup = _group_trades_into_slices(
        closed_trades,
        key_fn=lambda t: str(t.get("setup") or "").strip() or "Unlabeled",
    )
    by_setup_ranked = sorted(by_setup, key=lambda s: s.net_pnl, reverse=True)
    best_setup = by_setup_ranked[0] if by_setup_ranked else None
    worst_setup = by_setup_ranked[-1] if len(by_setup_ranked) > 1 else None

    return AnalyticsOverviewResponse(
        assumptions=assumptions,
        kpis=kpis,
        best_setup=best_setup,
        worst_setup=worst_setup,
        equity_curve=curve,
    )


def _group_trades_into_slices(
    trades: Sequence[Mapping[str, Any]],
    *,
    key_fn: Any,
    label_fn: Any | None = None,
) -> list[SliceBreakdownItem]:
    buckets: dict[str, list[Mapping[str, Any]]] = {}
    labels: dict[str, str] = {}
    for t in trades:
        key = str(key_fn(t))
        buckets.setdefault(key, []).append(t)
        if key not in labels:
            labels[key] = str(label_fn(t)) if label_fn is not None else key
    items = [_compute_slice_item(k, labels[k], rows) for k, rows in buckets.items()]
    items.sort(key=lambda i: i.net_pnl, reverse=True)
    return items


def build_strategy_analytics(
    *,
    closed_trades: Sequence[Mapping[str, Any]],
    strategy_names_by_id: Mapping[str, str],
    assumptions: AnalyticsAssumptions,
) -> StrategyAnalyticsResponse:
    def strat_key(t: Mapping[str, Any]) -> str:
        sid = t.get("strategy_id")
        ver = t.get("strategy_version")
        return f"{sid}:v{ver}" if sid is not None else "unassigned"

    def strat_label(t: Mapping[str, Any]) -> str:
        sid = t.get("strategy_id")
        ver = t.get("strategy_version")
        if sid is None:
            return "No Playbook"
        name = strategy_names_by_id.get(str(sid), "Playbook")
        return f"{name} (v{ver})" if ver is not None else name

    by_strategy = _group_trades_into_slices(
        closed_trades,
        key_fn=strat_key,
        label_fn=strat_label,
    )
    by_setup = _group_trades_into_slices(
        closed_trades,
        key_fn=lambda t: str(t.get("setup") or "").strip() or "Unlabeled",
    )

    tag_buckets: dict[str, list[Mapping[str, Any]]] = {}
    for t in closed_trades:
        for tag in t.get("tags", []):
            tag_key = f"{tag.get('tag_type')}:{tag.get('value')}"
            tag_buckets.setdefault(tag_key, []).append(t)
    by_tag = [_compute_slice_item(k, k, rows) for k, rows in tag_buckets.items()]
    by_tag.sort(key=lambda i: i.net_pnl, reverse=True)

    return StrategyAnalyticsResponse(
        assumptions=assumptions,
        by_strategy=by_strategy,
        by_setup=by_setup,
        by_tag=by_tag,
    )


def build_time_analytics(
    *,
    closed_trades: Sequence[Mapping[str, Any]],
    display_timezone: str,
    assumptions: AnalyticsAssumptions,
) -> TimeAnalyticsResponse:
    tz = ZoneInfo(validate_tz(display_timezone))

    hour_buckets: dict[int, list[Mapping[str, Any]]] = {}
    weekday_buckets: dict[int, list[Mapping[str, Any]]] = {}
    session_buckets: dict[str, list[Mapping[str, Any]]] = {}
    hold_buckets: dict[str, list[Mapping[str, Any]]] = {}

    for t in closed_trades:
        open_utc = _trade_open_utc(t)
        open_local = open_utc.astimezone(tz)
        hour_buckets.setdefault(open_local.hour, []).append(t)
        weekday_buckets.setdefault(open_local.weekday(), []).append(t)
        session_buckets.setdefault(_classify_session_utc(open_utc), []).append(t)
        hold_buckets.setdefault(_classify_hold_bucket(t.get("hold_duration_seconds")), []).append(t)

    by_hour = [
        _compute_slice_item(f"{h:02d}", f"{h:02d}:00", hour_buckets[h])
        for h in sorted(hour_buckets.keys())
    ]
    by_weekday = [
        _compute_slice_item(_WEEKDAY_NAMES[w], _WEEKDAY_NAMES[w], weekday_buckets[w])
        for w in sorted(weekday_buckets.keys())
    ]
    by_session = [
        _compute_slice_item(s, s, rows) for s, rows in session_buckets.items()
    ]
    by_session.sort(key=lambda i: i.net_pnl, reverse=True)

    hold_order = ["< 5m", "5m - 30m", "30m - 2h", "2h - 1d", "> 1d", "Unknown"]
    by_hold = [
        _compute_slice_item(b, b, hold_buckets[b])
        for b in hold_order
        if b in hold_buckets
    ]

    return TimeAnalyticsResponse(
        assumptions=assumptions,
        by_hour=by_hour,
        by_weekday=by_weekday,
        by_session=by_session,
        by_hold_bucket=by_hold,
    )


def build_risk_execution_analytics(
    *,
    closed_trades: Sequence[Mapping[str, Any]],
    kpis: AnalyticsSummaryKPIs,
    account_names_by_id: Mapping[str, str],
    assumptions: AnalyticsAssumptions,
) -> RiskExecutionAnalyticsResponse:
    by_direction = _group_trades_into_slices(
        closed_trades,
        key_fn=lambda t: str(t["direction"]),
        label_fn=lambda t: str(t["direction"]).upper(),
    )
    by_grade = _group_trades_into_slices(
        closed_trades,
        key_fn=lambda t: (t.get("post_trade_review") or {}).get("execution_grade") or "Ungraded",
    )
    by_adherence = _group_trades_into_slices(
        closed_trades,
        key_fn=lambda t: (t.get("post_trade_review") or {}).get("plan_adherence") or "unreviewed",
    )
    by_account = _group_trades_into_slices(
        closed_trades,
        key_fn=lambda t: str(t["account_id"]),
        label_fn=lambda t: account_names_by_id.get(str(t["account_id"]), str(t["account_id"])),
    )
    by_instrument = _group_trades_into_slices(
        closed_trades,
        key_fn=lambda t: str(t["symbol"]),
    )
    by_asset_class = _group_trades_into_slices(
        closed_trades,
        key_fn=lambda t: str(t["asset_class"]),
    )
    by_provenance = _group_trades_into_slices(
        closed_trades,
        key_fn=lambda t: str(t["provenance"]),
    )
    by_emotion = _group_trades_into_slices(
        closed_trades,
        key_fn=lambda t: (
            str(
                (t.get("psychology") or {}).get("emotion_pre")
                or (t.get("psychology") or {}).get("emotion_during")
                or "Unrecorded"
            ).strip()
            or "Unrecorded"
        ),
    )
    by_confidence = _group_trades_into_slices(
        closed_trades,
        key_fn=lambda t: (
            f"{(t.get('psychology') or {}).get('confidence_score')}/5"
            if (t.get("psychology") or {}).get("confidence_score") is not None
            else "Unrated"
        ),
    )
    mistake_buckets: dict[str, list[Mapping[str, Any]]] = {}
    for t in closed_trades:
        for tag in t.get("tags", []):
            if tag.get("tag_type") in ("mistake", "emotion"):
                t_key = f"{tag.get('tag_type')}:{tag.get('value')}"
                mistake_buckets.setdefault(t_key, []).append(t)
    by_mistake_tag = [_compute_slice_item(k, k, rows) for k, rows in mistake_buckets.items()]
    by_mistake_tag.sort(key=lambda i: i.net_pnl, reverse=True)

    return RiskExecutionAnalyticsResponse(
        assumptions=assumptions,
        kpis=kpis,
        by_direction=by_direction,
        by_execution_grade=by_grade,
        by_plan_adherence=by_adherence,
        by_account=by_account,
        by_instrument=by_instrument,
        by_asset_class=by_asset_class,
        by_provenance=by_provenance,
        by_emotion=by_emotion,
        by_confidence=by_confidence,
        by_mistake_tag=by_mistake_tag,
    )
