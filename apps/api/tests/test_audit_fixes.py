from __future__ import annotations

import io
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx
import pytest
from bson import ObjectId
from cryptography.fernet import Fernet
from PIL import Image
from pymongo import ASCENDING, DESCENDING, IndexModel

from app.connectors.exness.client import validate_exness_base_url
from app.core.decimal_utils import to_decimal
from app.core.security import SecretBox
from app.db.indexes import ensure_indexes
from app.services.account_service import DomainError
from app.services.ai_gateway import ToolFreeHttpAiGateway
from app.services.analytics_engine import build_overview_analytics
from app.services.backup_service import decrypt_and_verify_backup, encrypt_backup_json
from app.services.import_parser import parse_decimal_cell
from app.services.ledger_engine import calculate_leg_gross_pnl, reconstruct_roundtrips
from app.services.media_service import process_screenshot_image
from app.services.media_storage import build_object_storage
from app.services.trade_service import build_reconstructed_roundtrip_doc
from app.worker import _execute_claimed_maintenance_job, claim_next_job, enqueue_background_job
from tests.conftest import InMemoryDatabase, create_test_client


async def _setup_owner_and_account(
    client: httpx.AsyncClient,
    *,
    email: str,
    accounting_mode: str = "hedging",
    starting_balance: str = "1000",
    headers: dict[str, str] | None = None,
) -> str:
    reg = await client.post(
        "/api/v1/auth/setup",
        json={"email": email, "password": "StrongPassword!123", "display_name": "Audit User"},
        headers=headers,
    )
    assert reg.status_code == 201, reg.text
    acct = await client.post(
        "/api/v1/accounts",
        json={
            "account_name": f"{email}-acct",
            "broker": "manual",
            "account_type": "manual",
            "account_currency": "USD",
            "accounting_mode": accounting_mode,
            "starting_balance": starting_balance,
        },
        headers=headers,
    )
    assert acct.status_code == 201, acct.text
    return str(acct.json()["id"])


async def _find_instrument(client: httpx.AsyncClient, symbol: str) -> dict[str, object]:
    res = await client.get("/api/v1/instruments", params={"q": symbol})
    assert res.status_code == 200
    items = res.json()
    match = next((x for x in items if x["canonical_symbol"] == symbol), items[0])
    return dict(match)


@pytest.mark.asyncio
async def test_fx_manual_defaults_rate_time_and_isolates_per_user() -> None:
    async with create_test_client(allow_open_registration=True) as (client, _mongo, _settings):
        await _setup_owner_and_account(client, email="owner-fx@example.com")

        res_m1 = await client.post(
            "/api/v1/auth/register",
            json={
                "email": "member1-fx@example.com",
                "password": "StrongPassword!123",
                "display_name": "Member One",
            },
        )
        assert res_m1.status_code == 201

        # Missing rate_time now defaults automatically without HTTP 422
        fx1 = await client.post(
            "/api/v1/fx-rates",
            json={"base_currency": "EUR", "quote_currency": "USD", "rate": "1.1100"},
        )
        assert fx1.status_code == 201, fx1.text
        assert fx1.json()["rate_time"] is not None

        # Register third user and verify cross-user isolation
        res_m2 = await client.post(
            "/api/v1/auth/register",
            json={
                "email": "member2-fx@example.com",
                "password": "StrongPassword!123",
                "display_name": "Member Two",
            },
        )
        assert res_m2.status_code == 201
        listed_m2 = await client.get("/api/v1/fx-rates")
        assert listed_m2.status_code == 200
        assert all(Decimal(str(r["rate"])) != Decimal("1.11") for r in listed_m2.json())

        # Log back in as member1 and verify rate persists for them
        login_m1 = await client.post(
            "/api/v1/auth/login",
            json={"email": "member1-fx@example.com", "password": "StrongPassword!123"},
        )
        assert login_m1.status_code == 200
        listed_m1 = await client.get("/api/v1/fx-rates")
        assert any(Decimal(str(r["rate"])) == Decimal("1.11") for r in listed_m1.json())


@pytest.mark.asyncio
async def test_trade_null_clearing_bulk_update_netting_merge_and_delete_group_cleanup() -> None:
    async with create_test_client(allow_open_registration=True) as (client, _mongo, _settings):
        acct_hedge = await _setup_owner_and_account(client, email="trade-fixes@example.com")
        eurusd = await _find_instrument(client, "EURUSD")
        eur_id = str(eurusd["id"])

        open_dt = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
        t1 = (
            await client.post(
                "/api/v1/trades/manual",
                json={
                    "account_id": acct_hedge,
                    "instrument_id": eur_id,
                    "direction": "long",
                    "qty": "0.10",
                    "entry_price": "1.1000",
                    "exit_price": "1.1050",
                    "open_time": open_dt.isoformat(),
                    "close_time": (open_dt + timedelta(hours=1)).isoformat(),
                    "planned_stop": "1.0950",
                    "initial_planned_risk": "50",
                },
            )
        ).json()
        t2 = (
            await client.post(
                "/api/v1/trades/manual",
                json={
                    "account_id": acct_hedge,
                    "instrument_id": eur_id,
                    "direction": "long",
                    "qty": "0.10",
                    "entry_price": "1.1010",
                    "exit_price": "1.1040",
                    "open_time": (open_dt + timedelta(hours=2)).isoformat(),
                    "close_time": (open_dt + timedelta(hours=3)).isoformat(),
                },
            )
        ).json()

        # Patch MAE/MFE prices -> computes excursion amounts, then clear them to None cleanly
        patched = await client.patch(
            f"/api/v1/trades/{t1['id']}",
            json={"mae_price": "1.0980", "mfe_price": "1.1070"},
        )
        assert patched.status_code == 200
        assert patched.json()["mae_amount"] is not None
        assert patched.json()["mfe_amount"] is not None

        cleared = await client.patch(
            f"/api/v1/trades/{t1['id']}",
            json={"mae_price": None, "mfe_price": None, "planned_stop": None},
        )
        assert cleared.status_code == 200
        c_body = cleared.json()
        assert c_body["mae_price"] is None
        assert c_body["mae_amount"] is None
        assert c_body["mfe_price"] is None
        assert c_body["mfe_amount"] is None
        assert c_body["planned_stop"] is None

        # Bulk edit applies setup and tags across selected trades
        bulk = await client.post(
            "/api/v1/trades/bulk-update",
            json={
                "trade_ids": [t1["id"], t2["id"]],
                "setup": "London Sweep",
                "add_tags": [{"tag_type": "custom", "value": "A-Setup", "source": "user"}],
            },
        )
        assert bulk.status_code == 200, bulk.text
        assert bulk.json()["updated_count"] == 2
        t2_after = (await client.get(f"/api/v1/trades/{t2['id']}")).json()["trade"]
        assert t2_after["setup"] == "London Sweep"
        assert any(tag["value"] == "A-Setup" for tag in t2_after["tags"])

        # Group t1 & t2, then delete t1 -> dissolves 2-leg group and clears strategy_group_id on t2
        grp = await client.post(
            "/api/v1/trades/groups",
            json={"name": "EUR Pair", "group_type": "basket", "trade_ids": [t1["id"], t2["id"]]},
        )
        assert grp.status_code == 201, grp.text
        del_res = await client.delete(f"/api/v1/trades/{t1['id']}")
        assert del_res.status_code == 204
        assert (await client.get("/api/v1/trades/groups")).json() == []
        t2_ungrouped = (await client.get(f"/api/v1/trades/{t2['id']}")).json()["trade"]
        assert t2_ungrouped["strategy_group_id"] is None

        # Netting account merges manual executions on existing open position
        acct_net = (
            await client.post(
                "/api/v1/accounts",
                json={
                    "account_name": "Netting Manual",
                    "broker": "manual",
                    "account_type": "manual",
                    "account_currency": "USD",
                    "accounting_mode": "netting",
                    "starting_balance": "1000",
                },
            )
        ).json()["id"]
        open1 = await client.post(
            "/api/v1/trades/manual",
            json={
                "account_id": acct_net,
                "instrument_id": eur_id,
                "direction": "long",
                "qty": "0.10",
                "entry_price": "1.1000",
                "open_time": "2026-12-02T08:00:00Z",
            },
        )
        assert open1.status_code == 201
        close2 = await client.post(
            "/api/v1/trades/manual",
            json={
                "account_id": acct_net,
                "instrument_id": eur_id,
                "direction": "short",
                "qty": "0.10",
                "entry_price": "1.1050",
                "open_time": "2026-12-02T09:00:00Z",
            },
        )
        assert close2.status_code == 201
        net_trades = (
            await client.get("/api/v1/trades", params={"account_id": acct_net})
        ).json()["items"]
        assert len(net_trades) == 1
        assert net_trades[0]["status"] == "closed"
        assert len(net_trades[0]["execution_ids"]) == 2


def test_reconstructed_roundtrip_preserves_excursion_and_group_metadata() -> None:
    uid = ObjectId()
    aid = ObjectId()
    iid = ObjectId()
    gid = ObjectId()
    now = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
    exec_docs = [
        {
            "_id": ObjectId(),
            "side": "buy",
            "deal_entry_type": "in",
            "qty": "0.10",
            "price": "1.1000",
            "commission": "0",
            "swap": "0",
            "other_fees": "0",
            "taxes": "0",
            "event_time": now,
            "position_key": "pos-1",
        },
        {
            "_id": ObjectId(),
            "side": "sell",
            "deal_entry_type": "out",
            "qty": "0.10",
            "price": "1.1100",
            "commission": "0",
            "swap": "0",
            "other_fees": "0",
            "taxes": "0",
            "event_time": now + timedelta(hours=1),
            "position_key": "pos-1",
        },
    ]
    rts = reconstruct_roundtrips(
        exec_docs,
        contract_size=Decimal("100000"),
        accounting_mode="hedging",
        cost_basis_method="weighted_avg",
        profit_calc_mode="cfd",
    )
    prev = {
        "_id": ObjectId(),
        "initial_planned_risk": "50",
        "mae_price": "1.0980",
        "mfe_price": "1.1120",
        "strategy_group_id": gid,
        "strategy_group_name": "Spread A",
        "strategy_group_type": "basket",
        "notes": "Keep this note",
        "created_at": now,
    }
    doc = build_reconstructed_roundtrip_doc(
        user_id=uid,
        account={
            "_id": aid,
            "accounting_mode": "hedging",
            "cost_basis_method": "weighted_avg",
            "account_currency": "USD",
        },
        instrument={"_id": iid, "canonical_symbol": "EURUSD", "asset_class": "forex"},
        contract_size=Decimal("100000"),
        rt=rts[0],
        provenance="broker",
        prev=prev,
        now=now,
    )
    assert doc["strategy_group_id"] == gid
    assert doc["strategy_group_name"] == "Spread A"
    assert doc["mae_price"] == "1.0980"
    assert doc["mfe_price"] == "1.1120"
    assert doc["mae_amount"] is not None
    assert doc["notes"] == "Keep this note"


@pytest.mark.asyncio
async def test_csrf_production_origin_guard_and_idempotent_logout() -> None:
    async with create_test_client(
        app_env="production",
        allow_open_registration=False,
        session_secret="prod-audit-session-secret-0123456789abcdef0123",
        credentials_encryption_key=Fernet.generate_key().decode("utf-8"),
        allowed_origins="https://testserver,http://testserver",
    ) as (
        client,
        _mongo,
        settings,
    ):
        reg = await client.post(
            "/api/v1/auth/setup",
            json={
                "email": "csrf@example.com",
                "password": "StrongPassword!123",
                "display_name": "CSRF User",
            },
            headers={"Origin": "https://testserver"},
        )
        assert reg.status_code == 201, reg.text
        cookie_val = reg.cookies.get(settings.session_cookie_name)
        assert cookie_val
        cookie_hdr = f"{settings.session_cookie_name}={cookie_val}"

        # Cookie mutation without Origin/Referer/X-Requested-With in production is rejected (403)
        missing_origin = await client.post(
            "/api/v1/accounts",
            headers={"Cookie": cookie_hdr},
            json={
                "account_name": "Blocked Acct",
                "broker": "manual",
                "account_type": "manual",
                "account_currency": "USD",
            },
        )
        assert missing_origin.status_code == 403

        # Sec-Fetch-Site: cross-site is always blocked even if Origin matches
        cross_site = await client.post(
            "/api/v1/accounts",
            headers={
                "Cookie": cookie_hdr,
                "Sec-Fetch-Site": "cross-site",
                "Origin": "https://testserver",
            },
            json={
                "account_name": "Cross Site",
                "broker": "manual",
                "account_type": "manual",
                "account_currency": "USD",
            },
        )
        assert cross_site.status_code == 403

        # Custom header X-Requested-With: TradingJournal passes fallback check when Origin absent
        with_xhr = await client.post(
            "/api/v1/accounts",
            headers={"Cookie": cookie_hdr, "X-Requested-With": "TradingJournal"},
            json={
                "account_name": "XHR Allowed",
                "broker": "manual",
                "account_type": "manual",
                "account_currency": "USD",
            },
        )
        assert with_xhr.status_code == 201

        # Logout revokes session and second logout remains idempotent 204
        out1 = await client.post(
            "/api/v1/auth/logout",
            headers={"Cookie": cookie_hdr, "Origin": "https://testserver"},
        )
        assert out1.status_code == 204
        out2 = await client.post(
            "/api/v1/auth/logout",
            headers={"Origin": "https://testserver"},
        )
        assert out2.status_code == 204


def test_exness_ssrf_url_validation() -> None:
    for bad in (
        "http://my.exness.com",
        "https://127.0.0.1",
        "https://169.254.169.254/latest",
        "https://user:pass@my.exness.com",
        "https://attacker.com",
        "https://my.exness.com?redirect=1",
    ):
        with pytest.raises(ValueError):
            validate_exness_base_url(bad)

    assert (
        validate_exness_base_url("https://ap-123.exness-api.com/")
        == "https://ap-123.exness-api.com"
    )


@pytest.mark.asyncio
async def test_ledger_usdjpy_inverse_crypto_and_analytics_open_filter_sharpe_omission() -> None:
    usd_jpy = calculate_leg_gross_pnl(
        entry_price=Decimal("150.00"),
        exit_price=Decimal("151.00"),
        qty=Decimal("1.0"),
        contract_size=Decimal("100000"),
        direction="long",
        profit_calc_mode="forex",
        quote_currency="JPY",
        base_currency="USD",
        account_currency="USD",
    )
    assert usd_jpy > Decimal("662") and usd_jpy < Decimal("663")

    btc_inv = calculate_leg_gross_pnl(
        entry_price=Decimal("50000"),
        exit_price=Decimal("100000"),
        qty=Decimal("1"),
        contract_size=Decimal("100000"),
        direction="long",
        profit_calc_mode="crypto_perp",
        quote_currency="USD",
        base_currency="BTC",
        account_currency="BTC",
    )
    assert btc_inv == Decimal("1")

    # Zero starting_balance without deposits omits Sharpe/Sortino instead of using fake 10000
    overview = build_overview_analytics(
        closed_trades=[
            {
                "_id": "t1",
                "account_id": "a1",
                "symbol": "EURUSD",
                "asset_class": "forex",
                "direction": "long",
                "status": "closed",
                "open_time": datetime(2026, 12, 1, 9, 0, tzinfo=UTC),
                "close_time": datetime(2026, 12, 1, 10, 0, tzinfo=UTC),
                "hold_duration_seconds": 3600,
                "gross_pnl": "100",
                "commission": "0",
                "swap_financing": "0",
                "other_fees": "0",
                "taxes": "0",
                "net_pnl": "100",
            },
            {
                "_id": "t2",
                "account_id": "a1",
                "symbol": "EURUSD",
                "asset_class": "forex",
                "direction": "long",
                "status": "closed",
                "open_time": datetime(2026, 12, 2, 9, 0, tzinfo=UTC),
                "close_time": datetime(2026, 12, 2, 10, 0, tzinfo=UTC),
                "hold_duration_seconds": 3600,
                "gross_pnl": "-50",
                "commission": "0",
                "swap_financing": "0",
                "other_fees": "0",
                "taxes": "0",
                "net_pnl": "-50",
            },
        ],
        cash_movements=[],
        starting_balance=Decimal("0"),
        planned_entries_by_plan_id={},
        display_timezone="UTC",
        open_trades_count=0,
    )
    assert overview.kpis.sharpe_ratio is None
    assert overview.kpis.sortino_ratio is None
    assert any("Sharpe/Sortino omitted" in w for w in overview.assumptions.sample_warnings)

    # Open trades count inherits analytics symbol filter
    async with create_test_client(allow_open_registration=True) as (client, _mongo, _settings):
        acct_id = await _setup_owner_and_account(client, email="analytics-open@example.com")
        gbp = await _find_instrument(client, "GBPUSD")
        eur = await _find_instrument(client, "EURUSD")

        await client.post(
            "/api/v1/trades/manual",
            json={
                "account_id": acct_id,
                "instrument_id": str(gbp["id"]),
                "direction": "long",
                "qty": "0.10",
                "entry_price": "1.2700",
                "open_time": "2026-12-01T09:00:00Z",
            },
        )
        await client.post(
            "/api/v1/trades/manual",
            json={
                "account_id": acct_id,
                "instrument_id": str(eur["id"]),
                "direction": "long",
                "qty": "0.10",
                "entry_price": "1.1000",
                "exit_price": "1.1050",
                "open_time": "2026-12-01T10:00:00Z",
                "close_time": "2026-12-01T11:00:00Z",
            },
        )

        ov = await client.get("/api/v1/analytics/overview", params={"symbol": "EURUSD"})
        assert ov.status_code == 200
        assert ov.json()["kpis"]["open_trades_count"] == 0


@pytest.mark.asyncio
async def test_csv_formula_escaping_and_encrypted_backup_v12_restore() -> None:
    async with create_test_client(allow_open_registration=True) as (client, _mongo, _settings):
        acct_id = await _setup_owner_and_account(client, email="backup-csv@example.com")
        eur = await _find_instrument(client, "EURUSD")

        t1 = (
            await client.post(
                "/api/v1/trades/manual",
                json={
                    "account_id": acct_id,
                    "instrument_id": str(eur["id"]),
                    "direction": "long",
                    "qty": "0.10",
                    "entry_price": "1.1000",
                    "exit_price": "1.1050",
                    "open_time": "2026-12-01T09:00:00Z",
                    "close_time": "2026-12-01T10:00:00Z",
                    "setup": "=CMD('calc')",
                    "notes": "+SUM(A1:A2)",
                },
            )
        ).json()
        t2 = (
            await client.post(
                "/api/v1/trades/manual",
                json={
                    "account_id": acct_id,
                    "instrument_id": str(eur["id"]),
                    "direction": "long",
                    "qty": "0.10",
                    "entry_price": "1.1020",
                    "exit_price": "1.1040",
                    "open_time": "2026-12-01T11:00:00Z",
                    "close_time": "2026-12-01T12:00:00Z",
                    "setup": "@SUM(1,2)",
                },
            )
        ).json()

        csv_res = await client.get("/api/v1/exports/trades.csv")
        assert csv_res.status_code == 200
        csv_text = csv_res.text
        assert "'=CMD('calc')" in csv_text
        assert "'+SUM(A1:A2)" in csv_text
        assert "'@SUM(1,2)" in csv_text

        b_json = await client.get("/api/v1/exports/backup.json")
        assert b_json.status_code == 200
        payload = json.loads(b_json.content.decode("utf-8"))
        assert payload["export_version"] == "1.2"
        assert "orders" in payload and "user_ai_settings" in payload

        enc_res = await client.get("/api/v1/exports/backup.enc")
        assert enc_res.status_code == 200

        del_res = await client.delete(f"/api/v1/trades/{t1['id']}")
        assert del_res.status_code == 204
        assert (await client.get("/api/v1/trades")).json()["total"] == 1

        restore_res = await client.post(
            "/api/v1/exports/backup/restore",
            files={"file": ("backup.json.enc", enc_res.content, "application/octet-stream")},
        )
        assert restore_res.status_code == 200, restore_res.text
        body = restore_res.json()
        assert body["valid"] is True
        assert body["restored_counts"]["positions_roundtrips"] == 1
        assert body["skipped_existing_counts"]["positions_roundtrips"] >= 1
        assert (await client.get("/api/v1/trades")).json()["total"] == 2
        assert t2["id"] is not None


@pytest.mark.asyncio
async def test_ai_invalidation_rules_qa_cache_feedback_and_prop_firm_rules() -> None:
    calls = 0
    seen_review_prompt = ""

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls, seen_review_prompt
        calls += 1
        body = json.loads(request.content.decode("utf-8"))
        user_text = body["contents"][0]["parts"][0]["text"]
        if "TRADE_CONTEXT_JSON" in user_text:
            seen_review_prompt = user_text
            data = {
                "schema_version": "1.0.0",
                "summary": "Reviewed invalidation discipline.",
                "what_went_well": ["Followed setup"],
                "what_went_wrong": [],
                "checklist_alignment": [],
                "screenshot_observations": [],
                "broker_cross_check": ["Clean fill"],
                "psychology_flags": [],
                "uncertainty": [],
                "evidence": [],
                "next_action": "Track prop-firm limits.",
                "suggested_tags": [],
            }
        elif "User Question:" in user_text:
            data = {
                "symbol": None,
                "direction": None,
                "date_from": None,
                "date_to": None,
                "strategy_name": None,
                "setup": None,
                "tag": None,
                "provenance": None,
                "focus_dimension": "overview",
            }
        else:
            data = {
                "schema_version": "1.0.0",
                "question": "How is my edge?",
                "query_filters_used": {},
                "answer": "Positive net expectancy across sample.",
                "key_findings": ["Net profit positive"],
                "sample_size": 1,
                "sample_warnings": [],
                "uncertainty": [],
                "evidence": [],
            }
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": json.dumps(data)}]}}]},
        )

    gw = ToolFreeHttpAiGateway(transport=httpx.MockTransport(handler), retry_delays=(0.0,))
    async with create_test_client(
        ai_gateway_override=gw,
        allow_open_registration=True,
        gemini_api_key="AIzaFakeGeminiKeyTest999",
    ) as (client, _mongo, _settings):
        acct_id = await _setup_owner_and_account(client, email="ai-prop@example.com")
        eur = await _find_instrument(client, "EURUSD")

        strat = (
            await client.post(
                "/api/v1/strategies",
                json={"name": "Breakout", "invalidation_rules": ["Close back inside Asian range"]},
            )
        ).json()

        # Trade 1 hits CONSISTENCY_RULE (>40% single-day profit); 2 & 3 trigger drawdowns
        t1 = (
            await client.post(
                "/api/v1/trades/manual",
                json={
                    "account_id": acct_id,
                    "instrument_id": str(eur["id"]),
                    "strategy_id": strat["id"],
                    "direction": "long",
                    "qty": "0.50",
                    "entry_price": "1.1000",
                    "exit_price": "1.1100",
                    "open_time": "2026-12-01T09:00:00Z",
                    "close_time": "2026-12-01T10:00:00Z",
                    "planned_stop": "1.0950",
                    "initial_planned_risk": "100",
                },
            )
        ).json()
        await client.post(
            "/api/v1/trades/manual",
            json={
                "account_id": acct_id,
                "instrument_id": str(eur["id"]),
                "direction": "long",
                "qty": "0.50",
                "entry_price": "1.1000",
                "exit_price": "1.0880",
                "open_time": "2026-12-02T09:00:00Z",
                "close_time": "2026-12-02T10:00:00Z",
                "planned_stop": "1.0850",
                "initial_planned_risk": "100",
            },
        )
        await client.post(
            "/api/v1/trades/manual",
            json={
                "account_id": acct_id,
                "instrument_id": str(eur["id"]),
                "direction": "long",
                "qty": "0.50",
                "entry_price": "1.1000",
                "exit_price": "1.1160",
                "open_time": "2026-12-03T09:00:00Z",
                "close_time": "2026-12-03T10:00:00Z",
                "planned_stop": "1.0950",
                "initial_planned_risk": "100",
            },
        )

        # AI trade review includes invalidation_rules & accepts useful/wrong/uncertain feedback
        rev = await client.post(f"/api/v1/ai/trades/{t1['id']}/review", json={})
        assert rev.status_code == 200, rev.text
        assert '"invalidation_rules":["Close back inside Asian range"]' in seen_review_prompt
        assert '"risk_rules"' not in seen_review_prompt

        fb = await client.post(
            f"/api/v1/ai/reviews/{rev.json()['id']}/feedback",
            json={"rating": "useful", "comment": "Good stop discipline reminder"},
        )
        assert fb.status_code == 200
        assert fb.json()["feedback"]["rating"] == "useful"

        # Journal Q&A second call hits cache ($0 and 0 new gateway calls)
        qa1 = await client.post(
            "/api/v1/ai/qa",
            json={"question": "How is my edge?", "account_id": acct_id},
        )
        assert qa1.status_code == 200
        assert qa1.json()["cached"] is False
        calls_after_qa1 = calls

        qa2 = await client.post(
            "/api/v1/ai/qa",
            json={"question": "How is my edge?", "account_id": acct_id},
        )
        assert qa2.status_code == 200
        assert qa2.json()["cached"] is True
        assert calls == calls_after_qa1

        # Prop-firm trailing drawdown + consistency + total drawdown checks
        rule_res = await client.post(
            "/api/v1/rules",
            json={
                "name": "Prop Challenge",
                "effective_from": "2026-11-30T00:00:00Z",
                "max_total_drawdown": "50",
                "max_trailing_drawdown": "200",
                "max_best_day_profit_share_pct": "40",
            },
        )
        assert rule_res.status_code == 201
        ev = await client.get(
            "/api/v1/rules/evaluate",
            params={"date_from": "2026-12-01", "date_to": "2026-12-04"},
        )
        assert ev.status_code == 200
        breach_codes = {
            b["rule_code"]
            for d in ev.json()["day_evaluations"]
            for b in d["breaches"]
        }
        assert "MAX_TRAILING_DRAWDOWN" in breach_codes
        assert "MAX_TOTAL_DRAWDOWN" in breach_codes
        assert "CONSISTENCY_RULE" in breach_codes


@pytest.mark.asyncio
async def test_worker_maintenance_step_failure_reschedules_with_backoff() -> None:
    async with create_test_client() as (_client, mongo_mgr, settings):
        db = mongo_mgr.db
        now = datetime.now(UTC)
        job = await enqueue_background_job(
            db,
            job_type="scheduled_maintenance",
            run_after=now,
            max_attempts=3,
        )
        claimed = await claim_next_job(
            db,
            worker_id="test-worker",
            job_type="scheduled_maintenance",
            lease_seconds=60,
        )
        assert claimed is not None

        storage = build_object_storage(settings)
        failing_fx = httpx.MockTransport(lambda _req: httpx.Response(503))

        with pytest.raises(RuntimeError, match="fx:"):
            await _execute_claimed_maintenance_job(
                db,
                settings,
                storage,
                claimed=claimed,
                worker_id="test-worker",
                now_utc=now,
                fx_transport=failing_fx,
                retry_on_error=True,
            )

        updated = await db["background_jobs"].find_one({"_id": job["_id"]})
        assert updated is not None
        assert updated["status"] == "pending"
        assert "fx:" in str(updated["last_error"])
        assert updated["run_after"] > now


@pytest.mark.asyncio
async def test_media_rejects_oversized_dimensions_and_decompression_bomb(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    oversized = Image.new("1", (8500, 8500), 1)
    buf_big = io.BytesIO()
    oversized.save(buf_big, format="PNG")
    big_bytes = buf_big.getvalue()

    with pytest.raises(DomainError) as exc_dim:
        process_screenshot_image(big_bytes)
    assert exc_dim.value.status_code == 422

    small = Image.new("RGB", (32, 32), color=(10, 20, 30))
    buf_small = io.BytesIO()
    small.save(buf_small, format="PNG")
    small_bytes = buf_small.getvalue()

    def _raise_bomb(self: Image.Image) -> None:
        raise Image.DecompressionBombError("pixel bomb")

    monkeypatch.setattr(Image.Image, "verify", _raise_bomb)
    with pytest.raises(DomainError) as exc_bomb:
        process_screenshot_image(small_bytes)
    assert exc_bomb.value.status_code == 413

    monkeypatch.undo()
    async with create_test_client() as (client, _mongo, _settings):
        await _setup_owner_and_account(client, email="media-dim@example.com")
        up = await client.post(
            "/api/v1/media/upload",
            data={"stage": "post_trade", "caption": "Too huge"},
            files={"file": ("huge.png", big_bytes, "image/png")},
        )
        assert up.status_code == 422


@pytest.mark.asyncio
async def test_auth_ip_spray_and_heavy_route_rate_limits() -> None:
    async with create_test_client(
        allow_open_registration=True,
        auth_rate_limit_max_attempts=10,
        auth_ip_rate_limit_max_attempts=2,
        auth_rate_limit_window_seconds=60,
        heavy_rate_limit_max_attempts=2,
        heavy_rate_limit_window_seconds=60,
    ) as (client, _mongo, _settings):
        await _setup_owner_and_account(client, email="spray-owner@example.com")
        r1 = await client.post(
            "/api/v1/auth/login",
            json={"email": "user1@example.com", "password": "WrongPassword123!"},
        )
        r2 = await client.post(
            "/api/v1/auth/login",
            json={"email": "user2@example.com", "password": "WrongPassword123!"},
        )
        r3 = await client.post(
            "/api/v1/auth/login",
            json={"email": "user3@example.com", "password": "WrongPassword123!"},
        )
        assert r1.status_code == 401
        assert r2.status_code == 401
        assert r3.status_code == 429

        ex1 = await client.get("/api/v1/exports/backup.json")
        ex2 = await client.get("/api/v1/exports/backup.json")
        ex3 = await client.get("/api/v1/exports/backup.json")
        assert ex1.status_code == 200
        assert ex2.status_code == 200
        assert ex3.status_code == 429


@pytest.mark.asyncio
async def test_multifernet_secret_rotation_and_encrypted_backup_restore() -> None:
    k1 = Fernet.generate_key().decode("utf-8")
    k2 = Fernet.generate_key().decode("utf-8")

    box_old = SecretBox(k1)
    cipher_v1 = box_old.encrypt_secret("provider-secret-123")

    box_rotated = SecretBox(f"{k2},{k1}")
    assert box_rotated.decrypt_secret(cipher_v1) == "provider-secret-123"
    cipher_v2 = box_rotated.rotate_secret(cipher_v1)

    with pytest.raises(ValueError, match="Unable to decrypt"):
        box_old.decrypt_secret(cipher_v2)
    assert SecretBox(k2).decrypt_secret(cipher_v2) == "provider-secret-123"

    raw_json = json.dumps({"export_version": "1.0.0", "user_id": "u-1", "trading_rules": []})
    enc_v1 = encrypt_backup_json(raw_json, fernet_key=k1)
    parsed, verification = decrypt_and_verify_backup(enc_v1, fernet_key=f"{k2},{k1}")
    assert verification.valid is True
    assert parsed["user_id"] == "u-1"

    async with create_test_client(credentials_encryption_key=k1) as (client, mongo_mgr, _s):
        await _setup_owner_and_account(client, email="backup-rot@example.com")
        rule_res = await client.post(
            "/api/v1/rules",
            json={
                "name": "Funded Account Rules",
                "effective_from": "2026-11-30T00:00:00Z",
                "max_total_drawdown": "1500",
                "max_trailing_drawdown": "800",
                "max_best_day_profit_share_pct": "35",
            },
        )
        assert rule_res.status_code == 201
        rule_id = rule_res.json()["id"]

        enc_dl = await client.get("/api/v1/exports/backup.enc")
        assert enc_dl.status_code == 200
        assert enc_dl.headers.get("x-backup-sha256")
        enc_bytes = enc_dl.content

        await mongo_mgr.db["trading_rules"].delete_one({"_id": ObjectId(rule_id)})
        rest = await client.post(
            "/api/v1/exports/backup/restore",
            files={"file": ("backup.json.gz.enc", enc_bytes, "application/octet-stream")},
        )
        assert rest.status_code == 200
        restored_doc = await mongo_mgr.db["trading_rules"].find_one({"_id": ObjectId(rule_id)})
        assert restored_doc is not None
        assert to_decimal(restored_doc["max_total_drawdown"]) == Decimal("1500")
        assert to_decimal(restored_doc["max_trailing_drawdown"]) == Decimal("800")
        assert to_decimal(restored_doc["max_best_day_profit_share_pct"]) == Decimal("35")


@pytest.mark.asyncio
async def test_exness_atomic_sync_lock_blocks_and_clears() -> None:
    async with create_test_client() as (client, mongo_mgr, _settings):
        await _setup_owner_and_account(client, email="exness-lock@example.com")
        acct_res = await client.post(
            "/api/v1/accounts",
            json={
                "account_name": "Exness Live",
                "broker": "exness",
                "account_type": "live",
                "account_currency": "USD",
            },
        )
        assert acct_res.status_code == 201
        acct_id = acct_res.json()["id"]
        now = datetime.now(UTC)

        await mongo_mgr.db["broker_accounts"].update_one(
            {"_id": ObjectId(acct_id)},
            {
                "$set": {
                    "external_account_id": "ex-1",
                    "sync_lock_until": now + timedelta(minutes=5),
                }
            },
        )
        blocked = await client.post(f"/api/v1/connectors/exness/{acct_id}/sync")
        assert blocked.status_code == 409

        await mongo_mgr.db["broker_accounts"].update_one(
            {"_id": ObjectId(acct_id)},
            {"$set": {"sync_lock_until": now - timedelta(seconds=10)}},
        )
        missing_creds = await client.post(f"/api/v1/connectors/exness/{acct_id}/sync")
        assert missing_creds.status_code == 400
        acct_after = await mongo_mgr.db["broker_accounts"].find_one({"_id": ObjectId(acct_id)})
        assert acct_after is not None
        assert acct_after["sync_lock_until"] is None


@pytest.mark.asyncio
async def test_dot_mode_strict_thousands_and_import_rollback_cleans_refs() -> None:
    assert parse_decimal_cell("1,234", "dot") == Decimal("1234")
    with pytest.raises(ValueError, match="decimal_format"):
        parse_decimal_cell("12,34", "dot")

    async with create_test_client() as (client, mongo_mgr, _settings):
        acct_id = await _setup_owner_and_account(
            client, email="rollback-clean@example.com", accounting_mode="netting"
        )
        xau = await _find_instrument(client, "XAUUSD")
        csv_body = (
            b"event_time,symbol,side,qty,price,commission\n"
            b"2026-12-01T09:00:00Z,XAUUSD,buy,0.10,2600.00,1.00\n"
            b"2026-12-01T10:00:00Z,XAUUSD,sell,0.10,2610.00,1.00\n"
        )
        commit_res = await client.post(
            "/api/v1/imports/commit",
            data={
                "account_id": acct_id,
                "preset": "generic_executions",
                "source_timezone": "UTC",
                "decimal_format": "dot",
            },
            files={"file": ("trades.csv", csv_body, "text/csv")},
        )
        assert commit_res.status_code == 201
        batch_id = commit_res.json()["id"]

        trades_res = await client.get("/api/v1/trades")
        assert trades_res.status_code == 200
        csv_trade_id = trades_res.json()["items"][0]["id"]

        manual_res = await client.post(
            "/api/v1/trades/manual",
            json={
                "account_id": acct_id,
                "instrument_id": xau["id"],
                "direction": "long",
                "qty": "0.10",
                "entry_price": "2610",
                "exit_price": "2620",
                "open_time": "2026-12-01T11:00:00Z",
                "close_time": "2026-12-01T12:00:00Z",
            },
        )
        assert manual_res.status_code == 201
        manual_trade_id = manual_res.json()["id"]

        plan_res = await client.post(
            "/api/v1/plans",
            json={
                "account_id": acct_id,
                "instrument_id": xau["id"],
                "side": "long",
                "thesis": "Linked plan",
            },
        )
        assert plan_res.status_code == 201
        plan_id = plan_res.json()["id"]
        await mongo_mgr.db["trade_plans"].update_one(
            {"_id": ObjectId(plan_id)}, {"$set": {"trade_id": ObjectId(csv_trade_id)}}
        )

        media_res = await client.post(
            "/api/v1/media/upload",
            data={"stage": "post_trade", "trade_id": csv_trade_id},
            files={
                "file": (
                    "tiny.png",
                    (
                        lambda b: (
                            Image.new("RGB", (8, 8), "black").save(b, format="PNG") or b.getvalue()
                        )
                    )(io.BytesIO()),
                    "image/png",
                )
            },
        )
        assert media_res.status_code == 201
        media_id = media_res.json()["id"]

        grp_res = await client.post(
            "/api/v1/trades/groups",
            json={"name": "Two Leg", "trade_ids": [csv_trade_id, manual_trade_id]},
        )
        assert grp_res.status_code == 201

        rb_res = await client.post(f"/api/v1/imports/batches/{batch_id}/rollback")
        assert rb_res.status_code == 200

        plan_after = await mongo_mgr.db["trade_plans"].find_one({"_id": ObjectId(plan_id)})
        assert plan_after is not None and plan_after["trade_id"] is None
        media_after = await mongo_mgr.db["media_assets"].find_one({"_id": ObjectId(media_id)})
        assert media_after is not None and media_after["trade_id"] is None
        groups_after = await client.get("/api/v1/trades/groups")
        assert groups_after.status_code == 200 and groups_after.json() == []


def test_hedging_opening_zero_broker_pnl_falls_back_to_price_calc() -> None:
    exec_docs = [
        {
            "_id": ObjectId(),
            "side": "buy",
            "deal_entry_type": "in",
            "qty": "1",
            "price": "100",
            "commission": "0",
            "swap": "0",
            "other_fees": "0",
            "taxes": "0",
            "broker_reported_pnl": "0",
            "position_key": "pos-1",
            "event_time": datetime(2026, 12, 1, 9, 0, tzinfo=UTC),
        },
        {
            "_id": ObjectId(),
            "side": "sell",
            "deal_entry_type": "out",
            "qty": "1",
            "price": "105",
            "commission": "0",
            "swap": "0",
            "other_fees": "0",
            "taxes": "0",
            "broker_reported_pnl": None,
            "position_key": "pos-1",
            "event_time": datetime(2026, 12, 1, 10, 0, tzinfo=UTC),
        },
    ]
    rts = reconstruct_roundtrips(
        exec_docs,
        contract_size=Decimal("100"),
        accounting_mode="hedging",
        cost_basis_method="weighted_avg",
        profit_calc_mode="cfd",
        quote_to_account_rate=Decimal("1"),
    )
    assert len(rts) == 1
    assert rts[0].gross_pnl == Decimal("500")
    assert rts[0].broker_reported_pnl is None


@pytest.mark.asyncio
async def test_replay_cross_currency_forex_and_no_out_of_window_fallback() -> None:
    async with create_test_client() as (client, _mongo, _settings):
        acct_id = await _setup_owner_and_account(client, email="replay-fx@example.com")
        usdjpy = await _find_instrument(client, "USDJPY")

        fx_res = await client.post(
            "/api/v1/fx-rates/manual",
            json={
                "base_currency": "JPY",
                "quote_currency": "USD",
                "rate": "0.01",
                "rate_time": "2026-12-01T10:00:00Z",
            },
        )
        assert fx_res.status_code == 201

        tr_res = await client.post(
            "/api/v1/trades/manual",
            json={
                "account_id": acct_id,
                "instrument_id": usdjpy["id"],
                "direction": "long",
                "qty": "1",
                "entry_price": "150.00",
                "exit_price": "151.00",
                "open_time": "2026-12-01T09:00:00Z",
                "close_time": "2026-12-01T10:00:00Z",
                "commission": "0",
            },
        )
        assert tr_res.status_code == 201
        trade_id = tr_res.json()["id"]

        old_csv = (
            b"timestamp,open,high,low,close,volume\n"
            b"2026-01-01T09:00:00Z,140.0,141.0,139.0,140.5,100\n"
        )
        imp_old = await client.post(
            "/api/v1/replay/candles/import",
            data={"symbol": "USDJPY", "timeframe": "15m"},
            files={"file": ("old.csv", old_csv, "text/csv")},
        )
        assert imp_old.status_code == 200

        sim_empty = await client.post(
            f"/api/v1/replay/trades/{trade_id}/simulate",
            json={"timeframe": "15m"},
        )
        assert sim_empty.status_code == 200
        body_empty = sim_empty.json()
        assert body_empty["candles"] == []
        assert any("outside" in lim and "window" in lim for lim in body_empty["limitations"])

        win_csv = (
            b"timestamp,open,high,low,close,volume\n"
            b"2026-12-01T09:00:00Z,150.0,152.5,149.8,152.0,100\n"
        )
        imp_win = await client.post(
            "/api/v1/replay/candles/import",
            data={"symbol": "USDJPY", "timeframe": "15m"},
            files={"file": ("win.csv", win_csv, "text/csv")},
        )
        assert imp_win.status_code == 200

        sim_fx = await client.post(
            f"/api/v1/replay/trades/{trade_id}/simulate",
            json={"timeframe": "15m", "hypothetical_target_price": "152.00"},
        )
        assert sim_fx.status_code == 200
        comp = sim_fx.json()["comparison"]
        assert comp["simulated_exit_reason"] == "target"
        assert to_decimal(comp["simulated_gross_pnl"]) == Decimal("2000")


@pytest.mark.asyncio
async def test_consistency_rule_recomputes_day_adherence_and_clean_streaks() -> None:
    async with create_test_client() as (client, _mongo, _settings):
        acct_id = await _setup_owner_and_account(client, email="cons-streak@example.com")
        eur = await _find_instrument(client, "EURUSD")

        for day_num, exit_p in [(1, "1.1002"), (2, "1.1008")]:
            res = await client.post(
                "/api/v1/trades/manual",
                json={
                    "account_id": acct_id,
                    "instrument_id": eur["id"],
                    "direction": "long",
                    "qty": "1",
                    "entry_price": "1.1000",
                    "exit_price": exit_p,
                    "open_time": f"2026-12-0{day_num}T09:00:00Z",
                    "close_time": f"2026-12-0{day_num}T10:00:00Z",
                    "commission": "0",
                },
            )
            assert res.status_code == 201

        r_res = await client.post(
            "/api/v1/rules",
            json={
                "name": "Consistency Check",
                "effective_from": "2026-11-30T00:00:00Z",
                "max_best_day_profit_share_pct": "50",
            },
        )
        assert r_res.status_code == 201

        ev_res = await client.get(
            "/api/v1/rules/evaluate",
            params={"date_from": "2026-12-01", "date_to": "2026-12-02"},
        )
        assert ev_res.status_code == 200
        ev = ev_res.json()
        assert ev["green_days_no_breach"] == 1
        assert ev["current_clean_day_streak"] == 0
        assert ev["best_clean_day_streak"] == 1
        day2 = next(d for d in ev["day_evaluations"] if d["date"] == "2026-12-02")
        assert to_decimal(day2["adherence_score_pct"]) == Decimal("0")


@pytest.mark.asyncio
async def test_ai_ping_spend_cap_and_qa_multicurrency_open_count() -> None:
    captured_prompts: list[str] = []

    def qa_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        sys_text = body["systemInstruction"]["parts"][0]["text"]
        usr_text = body["contents"][0]["parts"][0]["text"]
        captured_prompts.append(usr_text)
        if "Verify structured JSON readiness" in usr_text:
            payload: dict[str, object] = {"status": "ok", "note": "Ping ready"}
        elif "JournalQaQueryPlan" in sys_text:
            payload = {
                "symbol": None,
                "direction": None,
                "weekday": None,
                "session": None,
                "strategy_name": None,
                "tag": None,
                "provenance": None,
                "focus_dimension": "overall",
            }
        else:
            payload = {
                "schema_version": "1.0.0",
                "question": "Summary",
                "query_filters_used": {},
                "answer": "Normalized portfolio check.",
                "key_findings": [],
                "sample_size": 2,
                "sample_warnings": [],
                "uncertainty": [],
                "evidence": [],
            }
        return httpx.Response(
            200,
            json={
                "candidates": [{"content": {"parts": [{"text": json.dumps(payload)}]}}],
                "usageMetadata": {"promptTokenCount": 100, "candidatesTokenCount": 50},
            },
        )

    gw = ToolFreeHttpAiGateway(transport=httpx.MockTransport(qa_handler), retry_delays=(0.0,))
    async with create_test_client(
        ai_gateway_override=gw,
        gemini_api_key="AIzaFakeGeminiTestKey99999",
    ) as (client, mongo_mgr, _settings):
        acct_usd = await _setup_owner_and_account(client, email="ai-budget@example.com")
        acct_eur_res = await client.post(
            "/api/v1/accounts",
            json={
                "account_name": "EUR Acct",
                "broker": "manual",
                "account_type": "manual",
                "account_currency": "EUR",
            },
        )
        assert acct_eur_res.status_code == 201
        acct_eur = acct_eur_res.json()["id"]

        fx_res = await client.post(
            "/api/v1/fx-rates/manual",
            json={
                "base_currency": "EUR",
                "quote_currency": "USD",
                "rate": "1.10",
                "rate_time": "2026-12-01T10:00:00Z",
            },
        )
        assert fx_res.status_code == 201

        eurusd = await _find_instrument(client, "EURUSD")
        for acct_target, close_t in [
            (acct_usd, "2026-12-01T10:00:00Z"),
            (acct_eur, "2026-12-01T10:05:00Z"),
            (acct_usd, None),
            (acct_usd, None),
        ]:
            t_res = await client.post(
                "/api/v1/trades/manual",
                json={
                    "account_id": acct_target,
                    "instrument_id": eurusd["id"],
                    "direction": "long",
                    "qty": "0.10",
                    "entry_price": "1.1000",
                    "exit_price": "1.1050" if close_t else None,
                    "open_time": "2026-12-01T09:00:00Z",
                    "close_time": close_t,
                },
            )
            assert t_res.status_code == 201

        patch_cap = await client.patch(
            "/api/v1/ai/settings",
            json={"daily_cost_cap_usd": "0.0001", "monthly_cost_cap_usd": "10.0"},
        )
        assert patch_cap.status_code == 200
        user_doc = await mongo_mgr.db["users"].find_one({"email": "ai-budget@example.com"})
        assert user_doc is not None
        await mongo_mgr.db["ai_usage_events"].insert_one(
            {
                "user_id": user_doc["_id"],
                "provider": "gemini",
                "model": "gemini-3.8-flash",
                "event_type": "connection_test",
                "token_usage": {
                    "input_tokens": 100,
                    "output_tokens": 50,
                    "total_tokens": 150,
                    "estimated_cost_usd": "0.0001",
                },
                "created_at": datetime.now(UTC),
            }
        )
        blocked_ping = await client.post("/api/v1/ai/settings/test")
        assert blocked_ping.status_code == 429

        await client.patch(
            "/api/v1/ai/settings",
            json={"daily_cost_cap_usd": "2.00", "monthly_cost_cap_usd": "25.00"},
        )
        ok_ping = await client.post("/api/v1/ai/settings/test")
        assert ok_ping.status_code == 200
        usage_res = await client.get("/api/v1/ai/usage")
        assert usage_res.status_code == 200
        assert usage_res.json()["total_reviews"] == 0
        assert to_decimal(usage_res.json()["daily_spend_usd"]) > Decimal("0")

        qa_res = await client.post(
            "/api/v1/ai/qa",
            json={"question": "How am I doing overall including open trades?"},
        )
        assert qa_res.status_code == 200
        answer_prompt = captured_prompts[-1]
        assert '"open_trades_count": 2' in answer_prompt
        assert '"fx_conversion_applied": true' in answer_prompt


@pytest.mark.asyncio
async def test_risk_execution_analytics_includes_psychology_and_mistake_slices() -> None:
    async with create_test_client() as (client, _mongo, _settings):
        acct_id = await _setup_owner_and_account(client, email="psych-slices@example.com")
        eur = await _find_instrument(client, "EURUSD")
        tr_res = await client.post(
            "/api/v1/trades/manual",
            json={
                "account_id": acct_id,
                "instrument_id": eur["id"],
                "direction": "long",
                "qty": "0.10",
                "entry_price": "1.1000",
                "exit_price": "1.1020",
                "open_time": "2026-12-01T09:00:00Z",
                "close_time": "2026-12-01T10:00:00Z",
            },
        )
        assert tr_res.status_code == 201
        trade_id = tr_res.json()["id"]

        up_res = await client.patch(
            f"/api/v1/trades/{trade_id}",
            json={
                "tags": [{"tag_type": "mistake", "value": "chasing", "source": "user"}],
                "psychology": {
                    "emotion_pre": "Calm",
                    "emotion_during": "Focused",
                    "emotion_post": "Satisfied",
                    "confidence_score": 4,
                    "fatigue_level": 2,
                    "rule_followed": True,
                    "psychology_notes": "Clean plan follow",
                },
            },
        )
        assert up_res.status_code == 200

        rk_res = await client.get("/api/v1/analytics/risk-execution")
        assert rk_res.status_code == 200
        rk = rk_res.json()
        assert any(s["label"] == "Calm" for s in rk["by_emotion"])
        assert any(s["label"] == "4/5" for s in rk["by_confidence"])
        assert any("mistake:chasing" in s["label"] for s in rk["by_mistake_tag"])


@pytest.mark.asyncio
async def test_ensure_indexes_migrates_legacy_conflicting_fx_rates_index() -> None:
    db = InMemoryDatabase()
    legacy_fx_index = IndexModel(
        [
            ("base_currency", ASCENDING),
            ("quote_currency", ASCENDING),
            ("rate_time", DESCENDING),
            ("source", ASCENDING),
        ],
        unique=True,
        name="uq_fx_rates_pair_time",
    )
    await db["fx_rates"].create_indexes([legacy_fx_index])

    # Recreates conflicting index cleanly without throwing IndexKeySpecsConflict (code 86)
    verified = await ensure_indexes(db)
    assert verified > 0

    info = await db["fx_rates"].index_information()
    assert "uq_fx_rates_pair_time" in info
    assert info["uq_fx_rates_pair_time"]["key"] == [
        ("user_id", ASCENDING),
        ("base_currency", ASCENDING),
        ("quote_currency", ASCENDING),
        ("rate_time", DESCENDING),
        ("source", ASCENDING),
    ]

    # Second run remains cleanly idempotent
    assert await ensure_indexes(db) == verified
