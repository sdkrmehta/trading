from __future__ import annotations

import io
import json

import openpyxl
import pytest

from tests.conftest import create_test_client


def _make_xlsx_bytes() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Executions"
    ws.append(
        [
            "Time",
            "Deal",
            "Order",
            "Symbol",
            "Type",
            "Direction",
            "Volume",
            "Price",
            "Commission",
            "Swap",
            "Profit",
            "Comment",
        ]
    )
    ws.append(
        [
            "2026.12.01 07:00:00",
            "D-100",
            "ORD-1",
            "EURUSDm",
            "balance",
            "",
            0,
            0,
            0,
            0,
            "5000.00",
            "Initial deposit",
        ]
    )
    ws.append(
        [
            "2026.12.01 09:00:00",
            "D-101",
            "POS-1",
            "EURUSDm",
            "buy",
            "in",
            "0.50",
            "1.0800",
            "-3.50",
            "0.00",
            "0.00",
            "Entry",
        ]
    )
    ws.append(
        [
            "2026.12.01 11:30:00",
            "D-102",
            "POS-1",
            "EURUSDm",
            "sell",
            "out",
            "0.50",
            "1.0860",
            "-3.50",
            "-1.25",
            "300.00",
            "TP hit",
        ]
    )
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


@pytest.mark.asyncio
async def test_exness_mt5_xlsx_import_dedupe_reconciliation_and_rollback() -> None:
    async with create_test_client() as (client, _mongo, _settings):
        await client.post(
            "/api/v1/auth/setup",
            json={"email": "imp@example.com", "password": "ImportPassword123!"},
        )
        acct = (
            await client.post(
                "/api/v1/accounts",
                json={"account_name": "Exness MT5", "broker": "exness"},
            )
        ).json()

        xlsx_bytes = _make_xlsx_bytes()

        # Preview with wrong expected net PnL triggers reconciliation warning
        preview_res = await client.post(
            "/api/v1/imports/preview",
            data={
                "account_id": acct["id"],
                "preset": "auto",
                "source_timezone": "UTC",
                "decimal_format": "dot",
                "expected_totals_json": json.dumps({"expected_net_pnl": "999.00"}),
            },
            files={
                "file": (
                    "exness_deals.xlsx",
                    xlsx_bytes,
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
        )
        assert preview_res.status_code == 200
        preview = preview_res.json()
        assert preview["detected_preset"] == "exness_mt5_deals"
        assert preview["computed_totals"]["execution_rows"] == 2
        assert preview["computed_totals"]["cash_movement_rows"] == 1
        assert preview["computed_totals"]["total_commission"] == "7"
        assert preview["computed_totals"]["total_swap"] == "1.25"
        assert any("Net P&L discrepancy" in w for w in preview["reconciliation_warnings"])

        # Commit batch
        commit_res = await client.post(
            "/api/v1/imports/commit",
            data={
                "account_id": acct["id"],
                "preset": "auto",
                "source_timezone": "UTC",
                "decimal_format": "dot",
                "expected_totals_json": json.dumps(
                    {
                        "expected_net_pnl": "291.75",
                        "expected_commission": "7.00",
                        "expected_swap": "1.25",
                        "expected_cash_flow": "5000.00",
                    }
                ),
            },
            files={
                "file": (
                    "exness_deals.xlsx",
                    xlsx_bytes,
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
        )
        assert commit_res.status_code == 201
        batch = commit_res.json()
        assert batch["status"] == "committed"
        assert batch["imported_executions_count"] == 2
        assert batch["imported_cash_count"] == 1
        assert batch["reconstructed_trades_count"] == 1
        assert batch["reconciliation_warnings"] == []

        trades = (await client.get("/api/v1/trades")).json()["items"]
        assert len(trades) == 1
        assert trades[0]["provenance"] == "csv"
        assert trades[0]["gross_pnl"] == "300"
        assert trades[0]["commission"] == "7"
        assert trades[0]["swap_financing"] == "1.25"
        assert trades[0]["net_pnl"] == "291.75"

        cash = (await client.get("/api/v1/cash-movements")).json()
        assert len(cash) == 1
        assert cash[0]["amount"] == "5000"
        assert cash[0]["movement_type"] == "deposit"

        # Re-importing the exact same file must be 100% idempotent
        reimport_res = await client.post(
            "/api/v1/imports/commit",
            data={"account_id": acct["id"], "preset": "auto"},
            files={
                "file": (
                    "exness_deals.xlsx",
                    xlsx_bytes,
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
        )
        assert reimport_res.status_code == 201
        re_batch = reimport_res.json()
        assert re_batch["imported_executions_count"] == 0
        assert re_batch["imported_cash_count"] == 0
        assert re_batch["skipped_duplicate_count"] == 3
        assert len((await client.get("/api/v1/trades")).json()["items"]) == 1

        # Rollback original batch removes trades and cash movements cleanly
        rb_res = await client.post(f"/api/v1/imports/batches/{batch['id']}/rollback")
        assert rb_res.status_code == 200
        assert rb_res.json()["status"] == "rolled_back"
        assert len((await client.get("/api/v1/trades")).json()["items"]) == 0
        assert len((await client.get("/api/v1/cash-movements")).json()) == 0


@pytest.mark.asyncio
async def test_generic_csv_comma_decimals_custom_mapping_unknown_symbols_and_errors() -> None:
    async with create_test_client() as (client, _mongo, _settings):
        await client.post(
            "/api/v1/auth/setup",
            json={"email": "csv2@example.com", "password": "CsvPassword123!"},
        )
        acct = (
            await client.post(
                "/api/v1/accounts",
                json={"account_name": "EU CSV", "accounting_mode": "netting"},
            )
        ).json()

        csv_body = (
            b"Timestamp;Ticker;Action;Lots;FillPrice;Comm;Note\n"
            b"01/12/2026 09:00:00;XAUUSD;buy;0,10;2.000,50;1,50;Valid open\n"
            b"01/12/2026 10:00:00;XAUUSD;sell;0,10;2.010,50;1,50;Valid close\n"
            b"01/12/2026 11:00:00;UNKNOWN_SYM;buy;1,00;100,00;0,00;Should skip unknown\n"
            b"bad-date;XAUUSD;buy;1,00;100,00;0,00;Malformed date\n"
        )

        mapping = json.dumps(
            {
                "event_time": "Timestamp",
                "symbol": "Ticker",
                "side": "Action",
                "qty": "Lots",
                "price": "FillPrice",
                "commission": "Comm",
                "note": "Note",
            }
        )

        res = await client.post(
            "/api/v1/imports/commit",
            data={
                "account_id": acct["id"],
                "preset": "generic_executions",
                "source_timezone": "Europe/Berlin",
                "decimal_format": "comma",
                "mapping_json": mapping,
            },
            files={"file": ("eu_trades.csv", csv_body, "text/csv")},
        )
        assert res.status_code == 201
        batch = res.json()
        assert batch["imported_executions_count"] == 2
        assert batch["error_row_count"] == 1
        assert batch["unknown_symbols"] == ["UNKNOWN_SYM"]
        assert batch["reconstructed_trades_count"] == 1

        trades = (await client.get("/api/v1/trades")).json()["items"]
        assert len(trades) == 1
        assert trades[0]["symbol"] == "XAUUSD"
        # 0.10 * (2010.50 - 2000.50) * 100 = 100.00 gross; comm = 3.00 -> net = 97
        assert trades[0]["gross_pnl"] == "100"
        assert trades[0]["net_pnl"] == "97"
