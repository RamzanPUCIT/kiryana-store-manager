"""HTML → PDF with WeasyPrint, which shapes Urdu Nastaliq correctly."""

import os
from html import escape
from pathlib import Path

from weasyprint import HTML

FONT = Path(__file__).with_name("fonts") / "NotoNastaliqUrdu.ttf"
SHOP = "Shahbaz General & Grocery Store"
SHOP_UR = "شہباز کریانہ سٹور"

CSS = f"""
@font-face {{ font-family: Nastaliq; src: url('{FONT.resolve().as_uri()}'); }}
@page {{ size: A5; margin: 12mm; }}
@page report {{ size: A4; margin: 14mm; @bottom-right {{ content: "Page " counter(page) " of " counter(pages); font-size: 8pt; color: #777; }} }}
body {{ font-family: 'DejaVu Sans', sans-serif; font-size: 9.5pt; color: #111; }}
.report {{ page: report; }}
.ur {{ font-family: Nastaliq; direction: rtl; line-height: 2.1; }}
h1 {{ font-size: 15pt; margin: 0; }} h2 {{ font-size: 11pt; margin: 14px 0 4px; border-bottom: 1px solid #ccc; }}
.head {{ display: flex; justify-content: space-between; align-items: baseline; }}
.muted {{ color: #666; font-size: 8.5pt; }}
table {{ width: 100%; border-collapse: collapse; margin-top: 4px; }}
th, td {{ padding: 4px 5px; border-bottom: 1px solid #e3e3e3; text-align: left; vertical-align: top; }}
th {{ background: #f3f3f3; font-size: 8.5pt; }}
td.n, th.n {{ text-align: right; white-space: nowrap; }}
tr {{ break-inside: avoid; }} thead {{ display: table-header-group; }}
.total td {{ font-weight: bold; border-top: 2px solid #111; }}
.kpis {{ display: flex; gap: 8px; margin: 8px 0; }}
.kpi {{ flex: 1; border: 1px solid #ddd; border-radius: 6px; padding: 6px; }}
.kpi b {{ display: block; font-size: 13pt; }}
"""


def rs(v: float) -> str:
    return f"Rs {int(round(v)):,}"


def _qty(q: float) -> str:
    return str(int(q)) if float(q).is_integer() else f"{q:g}"


def render(html_body: str, out: Path) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    HTML(string=f"<html><head><meta charset='utf-8'><style>{CSS}</style></head><body>{html_body}</body></html>").write_pdf(out)
    return out


def receipt_html(sale: dict, items: list[dict], customer: dict | None, balance: int | None) -> str:
    lines = "".join(
        f"<tr><td>{escape(i['name'])}<div class='ur'>{escape(i['urdu_name'])}</div></td>"
        f"<td class=n>{_qty(i['qty'])} {escape(i['unit'])}</td><td class=n>{rs(i['unit_price'])}</td>"
        f"<td class=n>{rs(i['line_total'])}</td></tr>"
        for i in items
    )
    who = ""
    if customer:
        who = f"<p>Customer: <b>{escape(customer['name'])}</b>"
        if sale["payment"] == "udhaar" and balance is not None:
            who += f" · Udhaar balance now: <b>{rs(balance)}</b>"
        who += "</p>"
    return f"""
    <div class=head><div><h1>{SHOP}</h1><div class=muted>Receipt #{sale['id']} · {sale['created_at'][:16].replace('T', ' ')}</div></div>
    <div class=ur style='font-size:16pt; white-space:nowrap; margin-left:10px'>{SHOP_UR}</div></div>
    {who}
    <table><thead><tr><th>Item</th><th class=n>Qty</th><th class=n>Rate</th><th class=n>Amount</th></tr></thead>
    <tbody>{lines}<tr class=total><td colspan=3>Total ({'Udhaar' if sale['payment'] == 'udhaar' else 'Cash'})</td>
    <td class=n>{rs(sale['total'])}</td></tr></tbody></table>
    <p class='ur' style='text-align:center'>خریداری کا شکریہ</p>
    """


def receipts_dir() -> Path:
    return Path(os.environ.get("RECEIPTS_DIR", "receipts"))


def reports_dir() -> Path:
    return Path(os.environ.get("REPORTS_DIR", "reports"))
