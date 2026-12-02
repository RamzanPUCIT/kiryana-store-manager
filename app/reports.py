"""Daily report: SQL aggregations → PDF, cached per day, rebuilt nightly by cron."""

import os
from datetime import date
from html import escape

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse

from . import db, pdf
from .auth import current_user
from .errors import ApiError

router = APIRouter(prefix="/reports", tags=["reports"], dependencies=[Depends(current_user)])


def summary(day: str) -> dict:
    t = db.one(
        """SELECT COUNT(*) AS sales, COALESCE(SUM(total), 0) AS total,
                  COALESCE(SUM(CASE WHEN payment = 'cash' THEN total END), 0) AS cash,
                  COALESCE(SUM(CASE WHEN payment = 'udhaar' THEN total END), 0) AS udhaar
           FROM sales WHERE day = ?""",
        (day,),
    )
    paid = db.one("SELECT COALESCE(-SUM(amount), 0) AS p FROM ledger WHERE kind = 'payment' AND day = ?", (day,))
    top = db.rows(
        """SELECT p.name, p.urdu_name, p.unit, SUM(si.qty) AS qty, SUM(si.line_total) AS amount
           FROM sale_items si JOIN sales s ON s.id = si.sale_id JOIN products p ON p.id = si.product_id
           WHERE s.day = ? GROUP BY p.id ORDER BY amount DESC LIMIT 5""",
        (day,),
    )
    low = db.rows("SELECT name, urdu_name, unit, stock, min_stock FROM products WHERE stock <= min_stock ORDER BY name")
    owed = db.rows(
        """SELECT c.name, SUM(l.amount) AS balance FROM ledger l JOIN customers c ON c.id = l.customer_id
           GROUP BY c.id HAVING balance > 0 ORDER BY balance DESC LIMIT 10"""
    )
    owed_total = db.one("SELECT COALESCE(SUM(amount), 0) AS b FROM ledger")["b"]
    return {**t, "udhaar_received": paid["p"], "top_items": top, "low_stock": low, "top_udhaar": owed,
            "udhaar_outstanding": owed_total, "day": day}


def fingerprint(day: str) -> str:
    """Changes whenever anything the report shows changes → cache invalidation."""
    s = db.one("SELECT COUNT(*) AS n, COALESCE(MAX(id), 0) AS m FROM sales WHERE day = ?", (day,))
    l = db.one("SELECT COUNT(*) AS n, COALESCE(MAX(id), 0) AS m FROM ledger")
    p = db.one("SELECT COALESCE(MAX(updated_at), '') AS u, COUNT(*) AS n FROM products")
    return f"s{s['n']}.{s['m']}|l{l['n']}.{l['m']}|p{p['n']}.{p['u']}"


def report_html(s: dict) -> str:
    def table(head: str, body: str) -> str:
        return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"

    top = "".join(
        f"<tr><td>{escape(r['name'])} <span class=ur>{escape(r['urdu_name'])}</span></td>"
        f"<td class=n>{pdf._qty(r['qty'])} {escape(r['unit'])}</td><td class=n>{pdf.rs(r['amount'])}</td></tr>"
        for r in s["top_items"]
    ) or "<tr><td colspan=3 class=muted>No sales this day</td></tr>"
    low = "".join(
        f"<tr><td>{escape(r['name'])} <span class=ur>{escape(r['urdu_name'])}</span></td>"
        f"<td class=n>{pdf._qty(r['stock'])} {escape(r['unit'])}</td><td class=n>{pdf._qty(r['min_stock'])}</td></tr>"
        for r in s["low_stock"]
    ) or "<tr><td colspan=3 class=muted>Nothing below its minimum</td></tr>"
    owed = "".join(
        f"<tr><td>{escape(r['name'])}</td><td class=n>{pdf.rs(r['balance'])}</td></tr>" for r in s["top_udhaar"]
    ) or "<tr><td colspan=2 class=muted>No udhaar outstanding</td></tr>"
    return f"""<div class=report>
    <div class=head><div><h1>Daily report · {s['day']}</h1><div class=muted>{pdf.SHOP}</div></div>
    <div class=ur style='font-size:15pt'>{pdf.SHOP_UR} · روزانہ رپورٹ</div></div>
    <div class=kpis>
      <div class=kpi>Sales<b>{pdf.rs(s['total'])}</b><span class=muted>{s['sales']} bills</span></div>
      <div class=kpi>Cash<b>{pdf.rs(s['cash'])}</b></div>
      <div class=kpi>Udhaar given<b>{pdf.rs(s['udhaar'])}</b></div>
      <div class=kpi>Udhaar received<b>{pdf.rs(s['udhaar_received'])}</b></div>
    </div>
    <h2>Top 5 items</h2>{table("<th>Item</th><th class=n>Qty</th><th class=n>Amount</th>", top)}
    <h2>Restock list (at or below minimum)</h2>{table("<th>Item</th><th class=n>In stock</th><th class=n>Minimum</th>", low)}
    <h2>Udhaar khata — outstanding {pdf.rs(s['udhaar_outstanding'])}</h2>{table("<th>Customer</th><th class=n>Owes</th>", owed)}
    </div>"""


def get_report(day: str) -> tuple[str, bool]:
    """Path to the day's PDF and whether it came from the cache."""
    fp = fingerprint(day)
    cached = db.one("SELECT * FROM report_cache WHERE day = ?", (day,))
    if cached and cached["fingerprint"] == fp and os.path.exists(cached["path"]):
        return cached["path"], True
    out = pdf.reports_dir() / f"daily-{day}.pdf"
    pdf.render(report_html(summary(day)), out)
    with db.connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO report_cache (day, fingerprint, path, created_at) VALUES (?, ?, ?, ?)",
            (day, fp, str(out), db.now_local().isoformat(timespec="seconds")),
        )
    return str(out), False


def _day(day: str | None) -> str:
    if day is None:
        return db.now_local().date().isoformat()
    try:
        return date.fromisoformat(day).isoformat()
    except ValueError:
        raise ApiError(400, "day must be YYYY-MM-DD")


@router.get("/daily")
def daily_pdf(day: str | None = None):
    path, hit = get_report(_day(day))
    return FileResponse(path, media_type="application/pdf", headers={"X-Cache": "HIT" if hit else "MISS"})


@router.get("/daily/summary")
def daily_summary(day: str | None = None):
    return summary(_day(day))


@router.get("/jobs", tags=["jobs"])
def jobs():
    return db.rows("SELECT * FROM job_log ORDER BY id DESC LIMIT 20")


# ---------- cron ----------
def nightly_report() -> None:
    day = db.now_local().date().isoformat()
    try:
        path, hit = get_report(day)
        db.log_job("nightly-report", "done", f"{path} ({'cache' if hit else 'built'})")
    except Exception as exc:  # the next night tries again; the failure is visible in /reports/jobs
        db.log_job("nightly-report", "failed", str(exc))


def start_scheduler() -> BackgroundScheduler | None:
    if os.environ.get("DISABLE_SCHEDULER") == "1":
        return None
    sched = BackgroundScheduler(timezone=os.environ.get("TZ_NAME", "Asia/Karachi"))
    hour = int(os.environ.get("REPORT_HOUR", "22"))
    sched.add_job(nightly_report, CronTrigger(hour=hour, minute=0), id="nightly-report", replace_existing=True)
    sched.start()
    return sched
