from __future__ import annotations

import io
import json

import pytest
from PIL import Image

from tests.conftest import create_test_client


def _make_png_with_exif() -> bytes:
    img = Image.new("RGB", (800, 450), color=(20, 120, 110))
    exif = img.getexif()
    exif[0x010F] = "SecretCameraMake"
    exif[0x013B] = "TraderPersonalName"
    buf = io.BytesIO()
    img.save(buf, format="PNG", exif=exif.tobytes())
    return buf.getvalue()


@pytest.mark.asyncio
async def test_accounts_instruments_playbooks_plans_and_manual_trade_lifecycle() -> None:
    async with create_test_client() as (client, _mongo, _settings):
        await client.post(
            "/api/v1/auth/setup",
            json={
                "email": "trader@example.com",
                "password": "StrongPassword123!",
                "timezone": "Asia/Kolkata",
                "base_currency": "USD",
            },
        )

        # 1. Accounts: manual defaults to hedging; netting defaults to weighted_avg
        acct_manual = await client.post(
            "/api/v1/accounts",
            json={
                "account_name": "Manual Forex Journal",
                "account_currency": "USD",
                "starting_balance": "10000.00",
            },
        )
        assert acct_manual.status_code == 201
        manual_data = acct_manual.json()
        assert manual_data["accounting_mode"] == "hedging"
        assert manual_data["cost_basis_method"] == "weighted_avg"

        acct_netting = await client.post(
            "/api/v1/accounts",
            json={
                "account_name": "US Equities FIFO",
                "broker": "interactive_brokers",
                "account_type": "live",
                "accounting_mode": "netting",
                "cost_basis_method": "fifo",
            },
        )
        assert acct_netting.status_code == 201
        assert acct_netting.json()["accounting_mode"] == "netting"
        assert acct_netting.json()["cost_basis_method"] == "fifo"

        # 2. Seeded instruments & custom instrument
        inst_res = await client.get("/api/v1/instruments?q=EURUSD")
        assert inst_res.status_code == 200
        eurusd = inst_res.json()[0]
        assert eurusd["canonical_symbol"] == "EURUSD"
        assert eurusd["contract_size"] == "100000"

        custom_inst = await client.post(
            "/api/v1/instruments",
            json={
                "canonical_symbol": "NIFTY_FUT",
                "display_name": "Nifty 50 Futures",
                "asset_class": "futures",
                "quote_currency": "INR",
                "contract_size": "25",
                "pip_size": "0.05",
                "tick_size": "0.05",
                "profit_calc_mode": "futures",
                "trading_timezone": "Asia/Kolkata",
            },
        )
        assert custom_inst.status_code == 201

        # 3. Playbook immutable versioning (v1 -> v2)
        strat_v1 = await client.post(
            "/api/v1/strategies",
            json={
                "name": "London Breakout",
                "entry_rules": ["Break of Asian high/low", "Volume confirmation"],
                "checklist_items": [{"id": "c1", "label": "HTF trend aligned", "required": True}],
            },
        )
        assert strat_v1.status_code == 201
        v1 = strat_v1.json()
        assert v1["version"] == 1

        # 4. Pre-trade plan -> convert to trade
        plan_res = await client.post(
            "/api/v1/plans",
            json={
                "account_id": manual_data["id"],
                "instrument_id": eurusd["id"],
                "strategy_id": v1["id"],
                "side": "long",
                "thesis": "Clean retest of London range high",
                "skip_criteria": "High-impact NFP within 15 minutes",
                "planned_entry": "1.0800",
                "planned_stop": "1.0780",
                "planned_target": "1.0860",
                "planned_risk_amount": "100",
                "planned_size": "0.50",
                "checklist_responses": [
                    {"item_id": "c1", "label_snapshot": "HTF trend aligned", "checked": True}
                ],
            },
        )
        assert plan_res.status_code == 201
        plan = plan_res.json()
        assert plan["expected_r"] == "3"

        # Upgrade strategy to v2; converted trade must remain pinned to v1
        strat_v2 = await client.patch(
            f"/api/v1/strategies/{v1['id']}",
            json={"name": "London Breakout Revised"},
        )
        assert strat_v2.status_code == 200
        assert strat_v2.json()["version"] == 2

        conv_res = await client.post(
            f"/api/v1/plans/{plan['id']}/convert-to-trade",
            json={
                "entry_price": "1.0800",
                "exit_price": "1.0840",
                "open_time": "2026-12-01T08:00:00Z",
                "close_time": "2026-12-01T10:30:00Z",
                "commission": "5.00",
            },
        )
        assert conv_res.status_code == 201
        trade = conv_res.json()
        assert trade["strategy_version"] == 1
        assert trade["gross_pnl"] == "200"
        assert trade["net_pnl"] == "195"
        assert trade["r_multiple"] == "1.95"

        # 5. Add in-trade comment and post-trade review/psychology
        comment_res = await client.post(
            f"/api/v1/trades/{trade['id']}/comments",
            json={"event_type": "stop_move", "comment": "Moved stop to breakeven at +1R"},
        )
        assert comment_res.status_code == 201
        assert len(comment_res.json()["in_trade_comments"]) == 1

        patch_trade = await client.patch(
            f"/api/v1/trades/{trade['id']}",
            json={
                "tags": [{"tag_type": "setup", "value": "breakout"}],
                "psychology": {
                    "emotion_pre": "calm",
                    "emotion_during": "patient",
                    "emotion_post": "satisfied",
                    "confidence_score": 4,
                    "fatigue_level": 2,
                    "rule_followed": True,
                },
                "post_trade_review": {
                    "execution_grade": "A",
                    "plan_adherence": "followed",
                    "exit_quality": "planned",
                    "lesson": "Patient entry waited for candle close",
                },
            },
        )
        assert patch_trade.status_code == 200
        assert patch_trade.json()["post_trade_review"]["execution_grade"] == "A"

        # 6. Cash movement kept separate from trade P&L
        cash_res = await client.post(
            "/api/v1/cash-movements",
            json={
                "account_id": manual_data["id"],
                "movement_type": "deposit",
                "amount": "2500.00",
                "currency": "USD",
                "event_time": "2026-12-01T07:00:00Z",
                "notes": "Initial capital top-up",
            },
        )
        assert cash_res.status_code == 201

        # 7. Multi-fill manual open trade + add partial/closing execution
        open_res = await client.post(
            "/api/v1/trades/manual",
            json={
                "account_id": manual_data["id"],
                "instrument_id": eurusd["id"],
                "direction": "short",
                "qty": "0.20",
                "entry_price": "1.0900",
                "open_time": "2026-12-01T12:00:00Z",
            },
        )
        assert open_res.status_code == 201
        open_trade = open_res.json()
        assert open_trade["status"] == "open"

        close_fill = await client.post(
            f"/api/v1/trades/{open_trade['id']}/executions",
            json={
                "side": "buy",
                "deal_entry_type": "out",
                "qty": "0.20",
                "price": "1.0850",
                "event_time": "2026-12-01T14:00:00Z",
            },
        )
        assert close_fill.status_code == 201
        assert close_fill.json()["status"] == "closed"
        assert close_fill.json()["net_pnl"] == "100"

        # 8. Exports (CSV + full JSON backup)
        csv_res = await client.get("/api/v1/exports/trades.csv")
        assert csv_res.status_code == 200
        assert "EURUSD" in csv_res.text
        assert "195" in csv_res.text

        backup_res = await client.get("/api/v1/exports/backup.json")
        assert backup_res.status_code == 200
        backup = json.loads(backup_res.text)
        assert len(backup["positions_roundtrips"]) == 2
        assert len(backup["cash_movements"]) == 1


@pytest.mark.asyncio
async def test_screenshot_upload_exif_stripping_validation_and_user_isolation() -> None:
    async with create_test_client(allow_open_registration=True) as (client, _mongo, _settings):
        await client.post(
            "/api/v1/auth/setup",
            json={"email": "u1@example.com", "password": "PasswordOne123!"},
        )
        acct = (
            await client.post("/api/v1/accounts", json={"account_name": "Main"})
        ).json()
        eurusd = (await client.get("/api/v1/instruments?q=EURUSD")).json()[0]
        trade = (
            await client.post(
                "/api/v1/trades/manual",
                json={
                    "account_id": acct["id"],
                    "instrument_id": eurusd["id"],
                    "direction": "long",
                    "qty": "0.10",
                    "entry_price": "1.0800",
                    "exit_price": "1.0820",
                    "open_time": "2026-12-01T09:00:00Z",
                    "close_time": "2026-12-01T10:00:00Z",
                },
            )
        ).json()

        # Upload real PNG containing EXIF metadata
        png_bytes = _make_png_with_exif()
        up_res = await client.post(
            "/api/v1/media/upload",
            data={
                "stage": "entry",
                "trade_id": trade["id"],
                "timeframe": "15m",
                "caption": "Breakout trigger candle",
            },
            files={"file": ("chart.png", png_bytes, "image/png")},
        )
        assert up_res.status_code == 201
        asset = up_res.json()
        assert asset["exif_stripped"] is True
        assert asset["width"] == 800
        assert asset["height"] == 450

        # Verify served original has no EXIF and thumbnail is WebP
        orig_res = await client.get(asset["original_url"])
        assert orig_res.status_code == 200
        with Image.open(io.BytesIO(orig_res.content)) as cleaned:
            assert len(cleaned.getexif()) == 0

        thumb_res = await client.get(asset["thumbnail_url"])
        assert thumb_res.status_code == 200
        assert thumb_res.headers["content-type"] == "image/webp"

        # Reject voice/audio or bogus payloads (voice notes deferred to P2)
        bad_file = await client.post(
            "/api/v1/media/upload",
            data={"stage": "in_trade"},
            files={"file": ("voice.mp3", b"ID3-fake-audio-data", "audio/mpeg")},
        )
        assert bad_file.status_code == 415

        # Switch to user 2 and verify cross-user media isolation
        await client.post("/api/v1/auth/logout")
        await client.post(
            "/api/v1/auth/register",
            json={"email": "u2@example.com", "password": "PasswordTwo123!"},
        )
        forbidden_media = await client.get(asset["original_url"])
        assert forbidden_media.status_code == 404


@pytest.mark.asyncio
async def test_calendar_timezone_boundary_and_daily_journal() -> None:
    async with create_test_client() as (client, _mongo, _settings):
        await client.post(
            "/api/v1/auth/setup",
            json={
                "email": "tz@example.com",
                "password": "TimezonePass123!",
                "timezone": "Asia/Kolkata",
            },
        )
        acct = (
            await client.post("/api/v1/accounts", json={"account_name": "Main"})
        ).json()
        eurusd = (await client.get("/api/v1/instruments?q=EURUSD")).json()[0]

        # Closed at 22:30 UTC on Dec 1 -> Dec 1 in UTC, Dec 2 (04:00 IST) in Asia/Kolkata!
        await client.post(
            "/api/v1/trades/manual",
            json={
                "account_id": acct["id"],
                "instrument_id": eurusd["id"],
                "direction": "long",
                "qty": "0.10",
                "entry_price": "1.0800",
                "exit_price": "1.0850",
                "open_time": "2026-12-01T21:00:00Z",
                "close_time": "2026-12-01T22:30:00Z",
                "initial_planned_risk": "25",
            },
        )

        j_res = await client.put(
            "/api/v1/journal",
            json={
                "date": "2026-12-02",
                "session": "daily",
                "preparation": "Focused on NY/Asia overlap",
                "fatigue_level": 2,
                "rule_violations": ["Entered slightly before candle close"],
            },
        )
        assert j_res.status_code == 200

        cal_ist = await client.get("/api/v1/calendar?year=2026&month=12&timezone=Asia/Kolkata")
        assert cal_ist.status_code == 200
        days_ist = {d["date"]: d for d in cal_ist.json()["days"]}
        assert "2026-12-02" in days_ist
        assert days_ist["2026-12-02"]["trade_count"] == 1
        assert days_ist["2026-12-02"]["net_pnl"] == "50"
        assert days_ist["2026-12-02"]["daily_r"] == "2"
        assert days_ist["2026-12-02"]["rule_violation_count"] == 1

        cal_utc = await client.get("/api/v1/calendar?year=2026&month=12&timezone=UTC")
        assert cal_utc.status_code == 200
        days_utc = {d["date"]: d for d in cal_utc.json()["days"]}
        assert days_utc["2026-12-01"]["trade_count"] == 1
