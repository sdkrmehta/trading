from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx
import pytest

from app.services.fx_service import FxRateResolver
from tests.conftest import create_test_client


def test_fx_resolver_direct_inverse_and_cross_triangulation() -> None:
    t1 = datetime(2026, 12, 1, 0, 0, tzinfo=UTC)
    t2 = datetime(2026, 12, 2, 0, 0, tzinfo=UTC)
    resolver = FxRateResolver(
        [
            {
                "base_currency": "EUR",
                "quote_currency": "USD",
                "rate": "1.10",
                "rate_time": t1,
                "source": "frankfurter_ecb",
            },
            {
                "base_currency": "EUR",
                "quote_currency": "USD",
                "rate": "1.12",
                "rate_time": t2,
                "source": "frankfurter_ecb",
            },
            {
                "base_currency": "USD",
                "quote_currency": "INR",
                "rate": "85",
                "rate_time": t1,
                "source": "frankfurter_ecb",
            },
        ]
    )

    # Prior timestamp chooses t1 rate (1.10), not future t2 rate (1.12)
    r_eur_usd, src1, _ts1 = resolver.resolve_rate(
        from_currency="EUR",
        to_currency="USD",
        at_utc=datetime(2026, 12, 1, 15, 0, tzinfo=UTC),
    )
    assert r_eur_usd == Decimal("1.10")
    assert src1 == "frankfurter_ecb"

    # Cross triangulation EUR -> USD -> INR at t2: 1.12 * 85 = 95.20
    r_eur_inr, src_cross, _ts2 = resolver.resolve_rate(
        from_currency="EUR",
        to_currency="INR",
        at_utc=datetime(2026, 12, 2, 12, 0, tzinfo=UTC),
    )
    assert r_eur_inr == Decimal("95.20000000")
    assert src_cross is not None and "via_USD" in src_cross

    # Missing currency returns None
    r_miss, _s, _t = resolver.resolve_rate(
        from_currency="JPY", to_currency="CHF", at_utc=t1
    )
    assert r_miss is None


@pytest.mark.asyncio
async def test_phase6_fx_sync_mae_mfe_multileg_grouping_and_pdf_report() -> None:
    def fx_handler(request: httpx.Request) -> httpx.Response:
        assert "frankfurter.dev" in str(request.url)
        return httpx.Response(
            200,
            json={
                "amount": 1.0,
                "base": "USD",
                "date": "2026-12-01",
                "rates": {"EUR": 0.8, "INR": 84.0},
            },
        )

    transport = httpx.MockTransport(fx_handler)
    async with create_test_client(
        allow_open_registration=True, fx_transport_override=transport
    ) as (client, _mongo, _settings):
        setup = await client.post(
            "/api/v1/auth/setup",
            json={
                "email": "multi@example.com",
                "password": "StrongPassword123!",
                "display_name": "MultiAsset Trader",
                "timezone": "UTC",
                "base_currency": "USD",
            },
        )
        assert setup.status_code == 201

        # Create USD & EUR accounts
        usd_acct = await client.post(
            "/api/v1/accounts",
            json={
                "account_name": "IBKR Options USD",
                "broker": "ibkr",
                "account_type": "live",
                "account_currency": "USD",
                "timezone": "America/New_York",
                "starting_balance": "20000",
            },
        )
        eur_acct = await client.post(
            "/api/v1/accounts",
            json={
                "account_name": "Exness EUR",
                "broker": "exness",
                "account_type": "live",
                "account_currency": "EUR",
                "timezone": "UTC",
                "starting_balance": "10000",
            },
        )
        assert usd_acct.status_code == 201 and eur_acct.status_code == 201
        usd_id = usd_acct.json()["id"]
        eur_id = eur_acct.json()["id"]

        # Look up AAPL (contract_size = 1)
        inst_res = await client.get("/api/v1/instruments", params={"q": "AAPL"})
        assert inst_res.status_code == 200
        aapl_id = inst_res.json()[0]["id"]

        # Two legs of a vertical spread on USD account: Leg 1 (+200), Leg 2 (-80) => net +120
        t0 = datetime(2026, 12, 1, 14, 0, tzinfo=UTC)
        leg1 = await client.post(
            "/api/v1/trades/manual",
            json={
                "account_id": usd_id,
                "instrument_id": aapl_id,
                "direction": "long",
                "qty": "10",
                "entry_price": "100",
                "exit_price": "120",
                "open_time": t0.isoformat(),
                "close_time": (t0 + timedelta(hours=2)).isoformat(),
                "initial_planned_risk": "100",
            },
        )
        leg2 = await client.post(
            "/api/v1/trades/manual",
            json={
                "account_id": usd_id,
                "instrument_id": aapl_id,
                "direction": "short",
                "qty": "10",
                "entry_price": "105",
                "exit_price": "113",
                "open_time": t0.isoformat(),
                "close_time": (t0 + timedelta(hours=2)).isoformat(),
                "initial_planned_risk": "100",
            },
        )
        assert leg1.status_code == 201 and leg2.status_code == 201
        leg1_id = leg1.json()["id"]
        leg2_id = leg2.json()["id"]

        # Update MAE / MFE prices on Leg 1 (adverse 95 => 50 MAE = 0.5R; fav 125 => 250 MFE = 2.5R)
        patch_exc = await client.patch(
            f"/api/v1/trades/{leg1_id}",
            json={"mae_price": "95", "mfe_price": "125"},
        )
        assert patch_exc.status_code == 200
        assert patch_exc.json()["mae_r"] == "0.5"
        assert patch_exc.json()["mfe_r"] == "2.5"

        # Group legs into a vertical spread
        grp = await client.post(
            "/api/v1/trades/groups",
            json={
                "name": "AAPL Dec Call Spread",
                "group_type": "vertical_spread",
                "trade_ids": [leg1_id, leg2_id],
            },
        )
        assert grp.status_code == 201
        grp_id = grp.json()["id"]
        assert grp.json()["combined_net_pnl"] == "120"

        # Add a EUR trade (+100 EUR => at EUR/USD = 1/0.8 = 1.25 => +125 USD!)
        eur_trade = await client.post(
            "/api/v1/trades/manual",
            json={
                "account_id": eur_id,
                "instrument_id": aapl_id,
                "direction": "long",
                "qty": "10",
                "entry_price": "100",
                "exit_price": "110",
                "open_time": (t0 + timedelta(hours=4)).isoformat(),
                "close_time": (t0 + timedelta(hours=5)).isoformat(),
            },
        )
        assert eur_trade.status_code == 201

        # Sync Frankfurter FX rates (USD -> EUR = 0.8 -> inverse EUR -> USD = 1.25)
        sync = await client.post("/api/v1/fx-rates/sync", params={"base_currency": "USD"})
        assert sync.status_code == 200
        assert sync.json()["synced_count"] == 2

        # 1. Without FX normalization -> multi_currency_warning present, raw MAE/MFE present
        ov_raw = await client.get("/api/v1/analytics/overview")
        assert ov_raw.status_code == 200
        raw_json = ov_raw.json()
        assert raw_json["assumptions"]["multi_currency_warning"] is not None
        assert raw_json["kpis"]["total_closed_trades"] == 3
        assert raw_json["kpis"]["avg_mae_r"] == "0.5"
        assert raw_json["kpis"]["avg_mfe_r"] == "2.5"
        assert raw_json["kpis"]["avg_capture_efficiency_pct"] == "80"

        # 2. With reporting_currency=USD & group_multi_leg=true:
        # Spread (+120 USD) + EUR trade (+125 USD) => 245 USD across 2 winning trades (100% WR!)
        ov_norm = await client.get(
            "/api/v1/analytics/overview",
            params={"reporting_currency": "USD", "group_multi_leg": True},
        )
        assert ov_norm.status_code == 200
        norm_json = ov_norm.json()
        assert norm_json["assumptions"]["fx_conversion_applied"] is True
        assert norm_json["assumptions"]["multi_leg_grouping_applied"] is True
        assert norm_json["assumptions"]["multi_currency_warning"] is None
        assert norm_json["kpis"]["total_closed_trades"] == 2
        assert norm_json["kpis"]["win_rate_pct"] == "100"
        assert norm_json["kpis"]["net_pnl"] == "245"

        # 3. Missing FX pair (JPY) surfaces warning cleanly
        ov_jpy = await client.get(
            "/api/v1/analytics/overview",
            params={"reporting_currency": "JPY"},
        )
        assert ov_jpy.status_code == 200
        assert len(ov_jpy.json()["assumptions"]["fx_missing_pairs"]) >= 1

        # 4. PDF & printable HTML performance reports
        pdf_res = await client.get(
            "/api/v1/exports/report.pdf",
            params={"reporting_currency": "USD", "group_multi_leg": True},
        )
        assert pdf_res.status_code == 200
        assert pdf_res.headers["content-type"] == "application/pdf"
        assert pdf_res.content.startswith(b"%PDF-1.4")

        html_res = await client.get(
            "/api/v1/exports/report.html",
            params={"reporting_currency": "USD", "group_multi_leg": True},
        )
        assert html_res.status_code == 200
        assert "Print / Save as PDF" in html_res.text

        # 5. Cross-user isolation on strategy_groups
        await client.post(
            "/api/v1/auth/register",
            json={
                "email": "other-multi@example.com",
                "password": "StrongPassword123!",
                "display_name": "Other Multi",
            },
        )
        grp_list_b = await client.get("/api/v1/trades/groups")
        assert grp_list_b.status_code == 200
        assert grp_list_b.json() == []
        del_b = await client.delete(f"/api/v1/trades/groups/{grp_id}")
        assert del_b.status_code == 404
        assert json.loads(json.dumps({"ok": True}))["ok"] is True
