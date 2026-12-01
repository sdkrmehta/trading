from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from bson import ObjectId

from app.services.rules_engine import evaluate_rules_and_habits
from tests.conftest import create_test_client


def test_golden_rules_engine_versioning_precedence_and_streaks() -> None:
    acct_main = ObjectId()
    acct_other = ObjectId()

    # Global rule effective Nov 1 - Dec 31: max_daily_loss=200
    r_global = {
        "_id": ObjectId(),
        "name": "Global Base",
        "account_id": None,
        "effective_from": datetime(2026, 11, 1, 0, 0, tzinfo=UTC),
        "effective_to": datetime(2026, 12, 3, 0, 0, tzinfo=UTC),
        "max_daily_loss": "200",
        "max_trades_per_day": 3,
        "max_consecutive_losses_per_day": 1,
        "require_stop_loss": True,
        "weekly_pnl_target": "500",
        "is_active": True,
    }
    # Newer tighter global rule starting Dec 3: max_daily_loss=100
    r_global_v2 = {
        "_id": ObjectId(),
        "name": "Global Tight v2",
        "account_id": None,
        "effective_from": datetime(2026, 12, 3, 0, 0, tzinfo=UTC),
        "effective_to": None,
        "max_daily_loss": "100",
        "max_trades_per_day": 3,
        "require_stop_loss": True,
        "weekly_pnl_target": "500",
        "is_active": True,
    }
    # Account-specific override for acct_other permitting missing stop & 500 loss
    r_acct_override = {
        "_id": ObjectId(),
        "name": "Swing Acct Override",
        "account_id": acct_other,
        "effective_from": datetime(2026, 11, 1, 0, 0, tzinfo=UTC),
        "effective_to": None,
        "max_daily_loss": "500",
        "require_stop_loss": False,
        "is_active": True,
    }

    trades = [
        # Dec 1: Day net -150 (ok under Dec 1 global 200), but missing stop & 2 consec losses!
        {
            "_id": ObjectId(),
            "account_id": acct_main,
            "symbol": "EURUSD",
            "status": "closed",
            "open_time": datetime(2026, 12, 1, 9, 0, tzinfo=UTC),
            "close_time": datetime(2026, 12, 1, 9, 30, tzinfo=UTC),
            "net_pnl": "-75",
            "planned_stop": None,
            "post_trade_review": {"execution_grade": "C", "plan_adherence": "partial"},
            "checklist_responses": [],
        },
        {
            "_id": ObjectId(),
            "account_id": acct_main,
            "symbol": "EURUSD",
            "status": "closed",
            "open_time": datetime(2026, 12, 1, 10, 0, tzinfo=UTC),
            "close_time": datetime(2026, 12, 1, 10, 30, tzinfo=UTC),
            "net_pnl": "-75",
            "planned_stop": "1.0950",
            "post_trade_review": {"execution_grade": "B", "plan_adherence": "followed"},
            "checklist_responses": [],
        },
        # Dec 2: clean day (+300 with stop)
        {
            "_id": ObjectId(),
            "account_id": acct_main,
            "symbol": "XAUUSD",
            "status": "closed",
            "open_time": datetime(2026, 12, 2, 11, 0, tzinfo=UTC),
            "close_time": datetime(2026, 12, 2, 12, 0, tzinfo=UTC),
            "net_pnl": "300",
            "planned_stop": "2640",
            "post_trade_review": {"execution_grade": "A", "plan_adherence": "followed"},
            "checklist_responses": [],
        },
        # Dec 3 on acct_other: missing stop & -150 allowed by account override
        {
            "_id": ObjectId(),
            "account_id": acct_other,
            "symbol": "BTCUSD",
            "status": "closed",
            "open_time": datetime(2026, 12, 3, 14, 0, tzinfo=UTC),
            "close_time": datetime(2026, 12, 3, 15, 0, tzinfo=UTC),
            "net_pnl": "-150",
            "planned_stop": None,
            "post_trade_review": {"execution_grade": "B", "plan_adherence": "followed"},
            "checklist_responses": [],
        },
    ]

    # Evaluate acct_main only first (to verify Dec 1 v1 rule vs Dec 2 clean)
    res_main = evaluate_rules_and_habits(
        trades=[t for t in trades if t["account_id"] == acct_main],
        journal_entries=[
            {
                "date": "2026-12-02",
                "pre_market_checklist_done": True,
                "post_market_review_done": True,
                "rule_violations": [],
            }
        ],
        rule_sets=[r_global, r_global_v2, r_acct_override],
        display_timezone="UTC",
        date_from="2026-12-01",
        date_to="2026-12-03",
        account_id=str(acct_main),
    )

    dec1 = next(d for d in res_main.day_evaluations if d.date == "2026-12-01")
    codes_dec1 = {b.rule_code for b in dec1.breaches}
    assert "MISSING_STOP_LOSS" in codes_dec1
    assert "CONSECUTIVE_LOSS_LIMIT" in codes_dec1
    assert "DAILY_LOSS_LIMIT" not in codes_dec1

    dec2 = next(d for d in res_main.day_evaluations if d.date == "2026-12-02")
    assert dec2.breach_count == 0
    assert dec2.adherence_score_pct == Decimal("100.00")
    assert res_main.current_clean_day_streak == 1
    assert res_main.best_clean_day_streak == 1

    # Verify acct_other honors account-specific override on Dec 3 (no DAILY_LOSS or MISSING_STOP)
    res_other = evaluate_rules_and_habits(
        trades=[t for t in trades if t["account_id"] == acct_other],
        journal_entries=[],
        rule_sets=[r_global, r_global_v2, r_acct_override],
        display_timezone="UTC",
        date_from="2026-12-01",
        date_to="2026-12-03",
        account_id=str(acct_other),
    )
    assert res_other.total_breaches == 0


@pytest.mark.asyncio
async def test_phase5_rules_crud_calendar_breach_badges_and_user_isolation() -> None:
    async with create_test_client(allow_open_registration=True) as (client, _mongo, _settings):
        setup = await client.post(
            "/api/v1/auth/setup",
            json={
                "email": "rules-owner@example.com",
                "password": "StrongPassword123!",
                "display_name": "Rules Trader",
                "timezone": "UTC",
                "base_currency": "USD",
            },
        )
        assert setup.status_code == 201

        acct = await client.post(
            "/api/v1/accounts",
            json={
                "account_name": "Disciplined Main",
                "broker": "exness",
                "account_type": "live",
                "account_currency": "USD",
                "timezone": "UTC",
                "starting_balance": "10000",
            },
        )
        assert acct.status_code == 201
        acct_id = acct.json()["id"]

        inst_res = await client.get("/api/v1/instruments", params={"q": "EURUSD"})
        assert inst_res.status_code == 200
        assert inst_res.json()[0]["canonical_symbol"] == "EURUSD"
        instr_id = inst_res.json()[0]["id"]

        # Create active rule set
        create_rule = await client.post(
            "/api/v1/rules",
            json={
                "name": "Prop Guardrails v1",
                "max_daily_loss": "150",
                "max_trades_per_day": 1,
                "require_stop_loss": True,
                "require_post_trade_review": True,
                "weekly_pnl_target": "300",
            },
        )
        assert create_rule.status_code == 201
        rule_id = create_rule.json()["id"]

        # Create 2 losing trades without stops on 2026-12-01 (total net -204)
        for hour_offset in (9, 11):
            t_open = datetime(2026, 12, 1, hour_offset, 0, tzinfo=UTC)
            t_res = await client.post(
                "/api/v1/trades/manual",
                json={
                    "account_id": acct_id,
                    "instrument_id": instr_id,
                    "direction": "long",
                    "qty": "0.10",
                    "entry_price": "1.1000",
                    "exit_price": "1.0900",
                    "open_time": t_open.isoformat(),
                    "close_time": (t_open + timedelta(minutes=20)).isoformat(),
                    "commission": "2",
                },
            )
            assert t_res.status_code == 201

        # Add clean winning day on 2026-12-02 with stop + journal
        day2_open = datetime(2026, 12, 2, 10, 0, tzinfo=UTC)
        t_clean = await client.post(
            "/api/v1/trades/manual",
            json={
                "account_id": acct_id,
                "instrument_id": instr_id,
                "direction": "long",
                "qty": "0.10",
                "entry_price": "1.1000",
                "exit_price": "1.1200",
                "open_time": day2_open.isoformat(),
                "close_time": (day2_open + timedelta(minutes=30)).isoformat(),
                "planned_stop": "1.0950",
                "initial_planned_risk": "50",
                "commission": "2",
            },
        )
        assert t_clean.status_code == 201
        clean_tid = t_clean.json()["id"]
        await client.patch(
            f"/api/v1/trades/{clean_tid}",
            json={
                "post_trade_review": {
                    "execution_grade": "A",
                    "plan_adherence": "followed",
                }
            },
        )
        await client.put(
            "/api/v1/journal",
            json={
                "date": "2026-12-02",
                "session": "daily",
                "pre_market_checklist_done": True,
                "post_market_review_done": True,
            },
        )

        # Evaluate coaching loop across 2026-12-01..2026-12-07
        ev = await client.get(
            "/api/v1/rules/evaluate",
            params={"date_from": "2026-12-01", "date_to": "2026-12-07"},
        )
        assert ev.status_code == 200
        ev_json = ev.json()
        assert ev_json["total_trading_days"] == 2
        assert ev_json["green_days_no_breach"] == 1
        assert ev_json["current_clean_day_streak"] == 1
        assert ev_json["critical_breaches"] >= 4

        # Verify Calendar month includes rule breach counts, codes, and habit indicators
        cal = await client.get(
            "/api/v1/calendar",
            params={"year": 2026, "month": 12},
        )
        assert cal.status_code == 200
        days_map = {d["date"]: d for d in cal.json()["days"]}
        assert days_map["2026-12-01"]["rule_violation_count"] >= 5
        assert "DAILY_LOSS_LIMIT" in days_map["2026-12-01"]["breach_codes"]
        assert "MAX_TRADES_PER_DAY" in days_map["2026-12-01"]["breach_codes"]
        assert "MISSING_STOP_LOSS" in days_map["2026-12-01"]["breach_codes"]
        assert days_map["2026-12-02"]["rule_violation_count"] == 0
        assert days_map["2026-12-02"]["pre_market_done"] is True
        assert days_map["2026-12-02"]["post_market_done"] is True

        # Update rule name
        patch_res = await client.patch(
            f"/api/v1/rules/{rule_id}",
            json={"name": "Prop Guardrails Updated"},
        )
        assert patch_res.status_code == 200
        assert patch_res.json()["name"] == "Prop Guardrails Updated"

        # Cross-user isolation check
        reg_b = await client.post(
            "/api/v1/auth/register",
            json={
                "email": "user-b@example.com",
                "password": "StrongPassword123!",
                "display_name": "Other User",
            },
        )
        assert reg_b.status_code == 201
        list_b = await client.get("/api/v1/rules")
        assert list_b.status_code == 200
        assert list_b.json() == []
        del_b = await client.delete(f"/api/v1/rules/{rule_id}")
        assert del_b.status_code == 404
