from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from app.services.analytics_engine import (
    build_overview_analytics,
    build_time_analytics,
)
from tests.conftest import create_test_client


def _mock_trade(
    tid: str,
    *,
    net_pnl: str,
    gross_pnl: str | None = None,
    commission: str = "0",
    swap: str = "0",
    r_mult: str | None = None,
    day_offset: int = 0,
    hour_utc: int = 9,
    setup: str = "Breakout",
    currency: str = "USD",
) -> dict[str, object]:
    open_dt = datetime(2026, 11, 1 + day_offset, hour_utc, 0, tzinfo=UTC)
    close_dt = open_dt + timedelta(minutes=45)
    return {
        "_id": tid,
        "account_id": "acct-1",
        "symbol": "EURUSD",
        "asset_class": "forex",
        "direction": "long",
        "status": "closed",
        "open_time": open_dt,
        "close_time": close_dt,
        "hold_duration_seconds": 2700,
        "avg_entry_price": "1.0800",
        "gross_pnl": gross_pnl if gross_pnl is not None else net_pnl,
        "commission": commission,
        "swap_financing": swap,
        "other_fees": "0",
        "taxes": "0",
        "net_pnl": net_pnl,
        "r_multiple": r_mult,
        "is_breakeven": Decimal(net_pnl) == Decimal("0"),
        "currency": currency,
        "provenance": "manual",
        "setup": setup,
        "tags": [],
        "checklist_responses": [],
    }


def test_golden_analytics_kpis_zero_losses_breakeven_drawdown_and_cash_separation() -> None:
    # Scenario A: 2 wins, 0 losses, 1 breakeven -> profit_factor must be None (not infinity)
    only_wins = [
        _mock_trade("t1", net_pnl="200", gross_pnl="205", commission="5", r_mult="2", day_offset=0),
        _mock_trade("t2", net_pnl="0", gross_pnl="5", commission="5", r_mult="0", day_offset=1),
        _mock_trade(
            "t3",
            net_pnl="100",
            gross_pnl="105",
            commission="5",
            r_mult=None,
            day_offset=2,
        ),
    ]
    res_win = build_overview_analytics(
        closed_trades=only_wins,
        open_trades_count=1,
        starting_balance=Decimal("10000"),
        cash_movements=[],
        planned_entries_by_plan_id={},
        display_timezone="UTC",
    )
    assert res_win.kpis.total_closed_trades == 3
    assert res_win.kpis.open_trades_count == 1
    assert res_win.kpis.win_count == 2
    assert res_win.kpis.breakeven_count == 1
    assert res_win.kpis.win_rate_pct == Decimal("66.67")
    assert res_win.kpis.profit_factor is None
    assert res_win.kpis.max_drawdown == Decimal("0")
    assert res_win.kpis.recovery_factor is None
    assert res_win.kpis.expectancy == Decimal("100")
    assert res_win.kpis.r_sample_count == 2
    assert res_win.kpis.expectancy_r == Decimal("1")

    # Scenario B: Win +300, Loss -150, Loss -50, Win +200, plus a +5000 cash deposit
    mixed = [
        _mock_trade("t1", net_pnl="300", r_mult="3", day_offset=0, setup="Breakout"),
        _mock_trade("t2", net_pnl="-150", r_mult="-1.5", day_offset=1, setup="FOMO"),
        _mock_trade("t3", net_pnl="-50", r_mult="-0.5", day_offset=2, setup="FOMO"),
        _mock_trade("t4", net_pnl="200", r_mult="2", day_offset=3, setup="Breakout"),
    ]
    cash = [
        {
            "_id": "c1",
            "movement_type": "deposit",
            "amount": "5000",
            "event_time": datetime(2026, 11, 2, 12, 0, tzinfo=UTC),
        }
    ]
    res_mixed = build_overview_analytics(
        closed_trades=mixed,
        open_trades_count=0,
        starting_balance=Decimal("10000"),
        cash_movements=cash,
        planned_entries_by_plan_id={},
        display_timezone="UTC",
    )
    assert res_mixed.kpis.net_pnl == Decimal("300")
    assert res_mixed.kpis.profit_factor == Decimal("2.5")
    assert res_mixed.kpis.max_drawdown == Decimal("200")
    assert res_mixed.kpis.recovery_factor == Decimal("1.5")
    assert res_mixed.kpis.max_consecutive_losses == 2
    assert res_mixed.kpis.current_streak == 1
    assert res_mixed.kpis.sharpe_ratio is not None
    assert res_mixed.kpis.sqn is not None
    assert len(res_mixed.assumptions.sample_warnings) == 2

    # Cash deposit increases cash_flow_adjusted_equity but NEVER realized_equity
    last_pt = res_mixed.equity_curve[-1]
    assert last_pt.cumulative_trading_pnl == Decimal("300")
    assert last_pt.realized_equity == Decimal("10300")
    assert last_pt.cash_flow_adjusted_equity == Decimal("15300")

    assert res_mixed.best_setup is not None
    assert res_mixed.best_setup.label == "Breakout"
    assert res_mixed.worst_setup is not None
    assert res_mixed.worst_setup.label == "FOMO"


def test_multi_currency_warning_and_timezone_hour_bucketing() -> None:
    trades = [
        _mock_trade("t1", net_pnl="100", hour_utc=22, currency="USD"),
        _mock_trade("t2", net_pnl="5000", hour_utc=23, currency="INR"),
    ]
    res = build_overview_analytics(
        closed_trades=trades,
        open_trades_count=0,
        starting_balance=Decimal("0"),
        cash_movements=[],
        planned_entries_by_plan_id={},
        display_timezone="Asia/Kolkata",
    )
    assert res.assumptions.multi_currency_warning is not None
    assert "INR" in res.assumptions.multi_currency_warning

    time_res = build_time_analytics(
        closed_trades=trades,
        display_timezone="Asia/Kolkata",
        assumptions=res.assumptions,
    )
    # 22:00 UTC -> 03:30 IST (hour 03); 23:00 UTC -> 04:30 IST (hour 04)
    hours = {h.key for h in time_res.by_hour}
    assert hours == {"03", "04"}


@pytest.mark.asyncio
async def test_analytics_api_endpoints_filters_slippage_and_drilldown() -> None:
    async with create_test_client() as (client, _mongo, _settings):
        await client.post(
            "/api/v1/auth/setup",
            json={"email": "an@example.com", "password": "AnalyticsPass123!"},
        )
        acct = (
            await client.post(
                "/api/v1/accounts",
                json={"account_name": "Main FX", "starting_balance": "10000"},
            )
        ).json()
        eurusd = (await client.get("/api/v1/instruments?q=EURUSD")).json()[0]
        strat = (
            await client.post(
                "/api/v1/strategies",
                json={
                    "name": "NY Reversal",
                    "checklist_items": [{"id": "c1", "label": "Sweep low", "required": True}],
                },
            )
        ).json()

        # Planned entry at 1.0800 -> actual fill at 1.0805 => signed slippage +0.0005
        plan = (
            await client.post(
                "/api/v1/plans",
                json={
                    "account_id": acct["id"],
                    "instrument_id": eurusd["id"],
                    "strategy_id": strat["id"],
                    "side": "long",
                    "thesis": "Liquidity sweep",
                    "setup": "Sweep",
                    "planned_entry": "1.0800",
                    "planned_stop": "1.0780",
                    "planned_target": "1.0850",
                    "planned_risk_amount": "100",
                    "planned_size": "0.50",
                    "checklist_responses": [
                        {"item_id": "c1", "label_snapshot": "Sweep low", "checked": True}
                    ],
                },
            )
        ).json()

        t1 = (
            await client.post(
                f"/api/v1/plans/{plan['id']}/convert-to-trade",
                json={
                    "entry_price": "1.0805",
                    "exit_price": "1.0845",
                    "open_time": "2026-11-20T14:00:00Z",
                    "close_time": "2026-11-20T15:00:00Z",
                    "commission": "5",
                },
            )
        ).json()
        await client.patch(
            f"/api/v1/trades/{t1['id']}",
            json={
                "tags": [{"tag_type": "session", "value": "ny_open"}],
                "post_trade_review": {"execution_grade": "A", "plan_adherence": "followed"},
            },
        )

        # Second trade (short, no plan)
        await client.post(
            "/api/v1/trades/manual",
            json={
                "account_id": acct["id"],
                "instrument_id": eurusd["id"],
                "direction": "short",
                "qty": "0.50",
                "entry_price": "1.0900",
                "exit_price": "1.0920",
                "open_time": "2026-11-21T09:00:00Z",
                "close_time": "2026-11-21T10:00:00Z",
                "commission": "5",
                "initial_planned_risk": "100",
                "setup": "Fade",
            },
        )

        ov = (await client.get("/api/v1/analytics/overview")).json()
        assert ov["kpis"]["total_closed_trades"] == 2
        assert ov["kpis"]["slippage_sample_count"] == 1
        assert ov["kpis"]["avg_execution_slippage"] == "0.0005"
        assert ov["kpis"]["net_pnl"] == "90"

        # Filter strictly by direction=long -> only t1
        ov_long = (await client.get("/api/v1/analytics/overview?direction=long")).json()
        assert ov_long["kpis"]["total_closed_trades"] == 1
        assert ov_long["kpis"]["net_pnl"] == "195"

        strat_res = (await client.get("/api/v1/analytics/strategies")).json()
        assert len(strat_res["by_strategy"]) == 2
        ny_slice = next(s for s in strat_res["by_strategy"] if "NY Reversal" in s["label"])
        assert ny_slice["checklist_adherence_pct"] == "100"
        assert t1["id"] in ny_slice["supporting_trade_ids"]

        time_res = (await client.get("/api/v1/analytics/time")).json()
        assert len(time_res["by_session"]) >= 1

        risk_res = (await client.get("/api/v1/analytics/risk-execution")).json()
        assert len(risk_res["by_execution_grade"]) == 2
        assert len(risk_res["by_provenance"]) == 1
