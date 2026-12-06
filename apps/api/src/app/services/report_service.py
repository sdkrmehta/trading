from __future__ import annotations

import html
import zlib
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from bson import ObjectId

from app.core.decimal_utils import decimal_to_str
from app.services.analytics_service import get_analytics_overview, get_analytics_strategies


def _escape_pdf_text(text: str) -> str:
    ascii_safe = text.encode("latin-1", "replace").decode("latin-1")
    return ascii_safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _fmt_opt(val: Decimal | None, suffix: str = "") -> str:
    return f"{decimal_to_str(val)}{suffix}" if val is not None else "N/A"


def render_simple_pdf(lines: list[str]) -> bytes:
    """Render a minimal valid PDF 1.4 multi-line document using Python stdlib only."""
    pages_lines = [lines[i : i + 45] for i in range(0, max(1, len(lines)), 45)]
    objects: list[bytes] = []

    font_obj_num = 3
    page_obj_nums: list[int] = []
    content_entries: list[tuple[int, int, bytes]] = []
    next_num = 4
    for chunk in pages_lines:
        page_num = next_num
        content_num = next_num + 1
        next_num += 2
        page_obj_nums.append(page_num)

        cmds = ["BT", "/F1 10 Tf", "48 760 Td", "14 TL"]
        for idx, line in enumerate(chunk):
            if idx == 0:
                cmds.append(f"({_escape_pdf_text(line)}) Tj")
            else:
                cmds.append(f"T* ({_escape_pdf_text(line)}) Tj")
        cmds.append("ET")
        compressed = zlib.compress("\n".join(cmds).encode("latin-1"))
        content_entries.append((page_num, content_num, compressed))

    objects.append(b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")
    kids = " ".join(f"{n} 0 R" for n in page_obj_nums)
    objects.append(
        f"2 0 obj\n<< /Type /Pages /Kids [{kids}] /Count {len(page_obj_nums)} >>\nendobj\n".encode(
            "ascii"
        )
    )
    objects.append(
        b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n"
    )

    for page_num, content_num, compressed in content_entries:
        page_obj = (
            f"{page_num} 0 obj\n"
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 {font_obj_num} 0 R >> >> "
            f"/Contents {content_num} 0 R >>\nendobj\n"
        ).encode("ascii")
        stream_hdr = (
            f"{content_num} 0 obj\n"
            f"<< /Length {len(compressed)} /Filter /FlateDecode >>\nstream\n"
        ).encode("ascii")
        objects.append(page_obj)
        objects.append(stream_hdr + compressed + b"\nendstream\nendobj\n")

    buf = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = [0]
    for obj in objects:
        offsets.append(len(buf))
        buf.extend(obj)

    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(offsets)}\n".encode("ascii"))
    buf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.extend(
        (
            f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\n"
            f"startxref\n{xref_pos}\n%%EOF\n"
        ).encode("ascii")
    )
    return bytes(buf)


async def generate_performance_report(
    db: Any,
    *,
    user_id: ObjectId,
    display_timezone: str,
    account_id: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    reporting_currency: str | None = None,
    group_multi_leg: bool = False,
) -> tuple[bytes, str]:
    """Build deterministic PDF bytes and print-friendly HTML performance report."""
    overview = await get_analytics_overview(
        db,
        user_id=user_id,
        display_timezone=display_timezone,
        account_id=account_id,
        date_from=date_from,
        date_to=date_to,
        reporting_currency=reporting_currency,
        group_multi_leg=group_multi_leg,
    )
    strategies = await get_analytics_strategies(
        db,
        user_id=user_id,
        display_timezone=display_timezone,
        account_id=account_id,
        date_from=date_from,
        date_to=date_to,
        reporting_currency=reporting_currency,
        group_multi_leg=group_multi_leg,
    )

    k = overview.kpis
    a = overview.assumptions
    ccy_label = a.reporting_currency or (", ".join(k.currencies_present) or "USD")
    generated_at = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    fx_label = ", ".join(a.fx_sources_used) or "Native"
    grouped_label = "Yes" if a.multi_leg_grouping_applied else "No"

    wr_str = _fmt_opt(k.win_rate_pct, "%")
    pf_str = _fmt_opt(k.profit_factor)
    exp_str = _fmt_opt(k.expectancy)
    exp_r_str = _fmt_opt(k.expectancy_r, "R")
    sharpe_str = _fmt_opt(k.sharpe_ratio)
    sqn_str = _fmt_opt(k.sqn)
    mae_str = _fmt_opt(k.avg_mae_r, "R")
    mfe_str = _fmt_opt(k.avg_mfe_r, "R")
    cap_str = _fmt_opt(k.avg_capture_efficiency_pct, "%")

    lines = [
        f"TRADING JOURNAL PERFORMANCE REPORT ({ccy_label})",
        f"Generated: {generated_at} | TZ: {a.display_timezone} | v{a.calculation_version}",
        f"Multi-Leg Grouped: {grouped_label} | FX Sources: {fx_label}",
        "-" * 78,
        (
            f"Trades: {k.total_closed_trades} "
            f"(W:{k.win_count} L:{k.loss_count} BE:{k.breakeven_count})"
        ),
        f"Win Rate: {wr_str} | Profit Factor: {pf_str}",
        (
            f"Net: {decimal_to_str(k.net_pnl)} | Gross: {decimal_to_str(k.gross_pnl)} "
            f"| Fees: {decimal_to_str(k.total_fees)}"
        ),
        f"Expectancy: {exp_str} | Avg R: {exp_r_str}",
        f"Max Drawdown: {decimal_to_str(k.max_drawdown)} | Sharpe: {sharpe_str} | SQN: {sqn_str}",
        f"MAE: {mae_str} | MFE: {mfe_str} | Capture: {cap_str}",
        "-" * 78,
        "PLAYBOOK BREAKDOWN:",
    ]
    for s in strategies.by_strategy[:12]:
        s_wr = _fmt_opt(s.win_rate_pct, "%")
        lines.append(f"  {s.label}: {s.trade_count}T | WR {s_wr} | Net {decimal_to_str(s.net_pnl)}")

    if a.multi_currency_warning or a.sample_warnings:
        lines.append("-" * 78)
        lines.append("WARNINGS:")
        if a.multi_currency_warning:
            lines.append(f"  * {a.multi_currency_warning}")
        for w in a.sample_warnings:
            lines.append(f"  * {w}")

    pdf_bytes = render_simple_pdf(lines)

    strat_rows = "".join(
        f"<tr><td>{html.escape(s.label)}</td><td>{s.trade_count}</td>"
        f"<td>{html.escape(_fmt_opt(s.win_rate_pct, '%'))}</td>"
        f"<td>{html.escape(decimal_to_str(s.net_pnl))}</td></tr>"
        for s in strategies.by_strategy[:20]
    )
    html_text = "\n".join(
        [
            "<!DOCTYPE html>",
            '<html lang="en"><head><meta charset="utf-8">',
            "<title>Trading Performance Report</title>",
            "<style>",
            "body{font-family:system-ui,sans-serif;color:#0f172a;margin:24px;}",
            "h1{font-size:20px;margin-bottom:4px;}.meta{color:#475569;font-size:12px;}",
            ".grid{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin:16px 0;}",
            ".card{border:1px solid #cbd5e1;border-radius:6px;padding:10px;}",
            ".label{font-size:11px;color:#64748b;text-transform:uppercase;}",
            ".val{font-family:monospace;font-size:16px;font-weight:700;margin-top:4px;}",
            "table{width:100%;border-collapse:collapse;font-size:12px;margin-top:10px;}",
            "th,td{border-bottom:1px solid #e2e8f0;text-align:left;padding:6px 8px;}",
            "@media print{.print-hint{display:none;}}",
            "</style></head><body>",
            (
                '<p class="print-hint" style="font-size:12px;color:#475569;margin-bottom:12px;">'
                "<strong>Print / Save as PDF:</strong> Use Ctrl+P / Cmd+P or download the direct "
                "PDF export.</p>"
            ),
            f"<h1>Trading Journal Performance Report ({html.escape(ccy_label)})</h1>",
            (
                f'<div class="meta">Generated {html.escape(generated_at)} &middot; '
                f"TZ: {html.escape(a.display_timezone)} &middot; FX: {html.escape(fx_label)}</div>"
            ),
            '<div class="grid">',
            (
                f'<div class="card"><div class="label">Net P&amp;L</div>'
                f'<div class="val">{html.escape(decimal_to_str(k.net_pnl))}</div></div>'
            ),
            (
                f'<div class="card"><div class="label">Closed Trades</div>'
                f'<div class="val">{k.total_closed_trades}</div></div>'
            ),
            (
                f'<div class="card"><div class="label">Win Rate</div>'
                f'<div class="val">{html.escape(wr_str)}</div></div>'
            ),
            (
                f'<div class="card"><div class="label">Max Drawdown</div>'
                f'<div class="val">{html.escape(decimal_to_str(k.max_drawdown))}</div></div>'
            ),
            "</div>",
            "<h2>Playbook Breakdown</h2>",
            "<table><thead><tr><th>Playbook</th><th>Trades</th>",
            f"<th>Win %</th><th>Net P&amp;L</th></tr></thead><tbody>{strat_rows}</tbody></table>",
            "</body></html>",
        ]
    )
    return pdf_bytes, html_text
