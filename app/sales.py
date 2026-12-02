"""Sales: one transaction updates stock, the sale and (for udhaar) the khata.
The receipt PDF is rendered in a background task so the counter never waits."""

from fastapi import APIRouter, BackgroundTasks, Depends
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from . import db, pdf
from .auth import current_user
from .errors import ApiError
from .shop import balance

router = APIRouter(prefix="/sales", tags=["sales"], dependencies=[Depends(current_user)])


class Line(BaseModel):
    product_id: int
    qty: float = Field(gt=0)


class SaleIn(BaseModel):
    items: list[Line] = Field(min_length=1)
    payment: str = Field(default="cash", pattern="^(cash|udhaar)$")
    customer_id: int | None = None


def sale_items(sale_id: int) -> list[dict]:
    return db.rows(
        """SELECT si.*, p.name, p.urdu_name, p.unit FROM sale_items si
           JOIN products p ON p.id = si.product_id WHERE si.sale_id = ? ORDER BY si.id""",
        (sale_id,),
    )


def render_receipt(sale_id: int) -> None:
    """Background job: build receipts/<id>.pdf."""
    sale = db.one("SELECT * FROM sales WHERE id = ?", (sale_id,))
    customer = db.one("SELECT * FROM customers WHERE id = ?", (sale["customer_id"],)) if sale["customer_id"] else None
    bal = balance(customer["id"]) if customer else None
    out = pdf.receipts_dir() / f"{sale_id}.pdf"
    tmp = out.with_suffix(".tmp")
    pdf.render(pdf.receipt_html(sale, sale_items(sale_id), customer, bal), tmp)
    tmp.replace(out)  # atomic: a half-written receipt is never served
    db.log_job("receipt", "done", f"sale {sale_id}")


@router.post("", status_code=201)
def create_sale(body: SaleIn, background: BackgroundTasks):
    if body.payment == "udhaar" and body.customer_id is None:
        raise ApiError(400, "Udhaar sales need a customer_id")
    now = db.now_local()
    conn = db.connect()
    try:
        conn.execute("BEGIN IMMEDIATE")  # one writer: two counters can't oversell the last packet
        if body.customer_id is not None and not conn.execute(
            "SELECT 1 FROM customers WHERE id = ?", (body.customer_id,)
        ).fetchone():
            raise ApiError(404, "Customer not found")
        lines, total = [], 0
        for line in body.items:
            p = conn.execute("SELECT * FROM products WHERE id = ?", (line.product_id,)).fetchone()
            if not p:
                raise ApiError(404, f"Product {line.product_id} not found")
            if p["stock"] < line.qty:
                raise ApiError(409, f"Not enough stock for {p['name']}", available=p["stock"], product_id=p["id"])
            line_total = round(p["price"] * line.qty)
            lines.append((p, line.qty, line_total))
            total += line_total
        cur = conn.execute(
            "INSERT INTO sales (created_at, day, customer_id, payment, total) VALUES (?, ?, ?, ?, ?)",
            (now.isoformat(timespec="seconds"), now.date().isoformat(), body.customer_id, body.payment, total),
        )
        sale_id = cur.lastrowid
        for p, qty, line_total in lines:
            conn.execute(
                "INSERT INTO sale_items (sale_id, product_id, qty, unit_price, line_total) VALUES (?, ?, ?, ?, ?)",
                (sale_id, p["id"], qty, p["price"], line_total),
            )
            conn.execute("UPDATE products SET stock = stock - ?, updated_at = datetime('now') WHERE id = ?", (qty, p["id"]))
        if body.payment == "udhaar":
            conn.execute(
                "INSERT INTO ledger (customer_id, sale_id, amount, kind, created_at, day) VALUES (?, ?, ?, 'sale', ?, ?)",
                (body.customer_id, sale_id, total, now.isoformat(timespec="seconds"), now.date().isoformat()),
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    background.add_task(render_receipt, sale_id)
    return {
        **db.one("SELECT * FROM sales WHERE id = ?", (sale_id,)),
        "items": sale_items(sale_id),
        "receipt_url": f"/sales/{sale_id}/receipt",
    }


@router.get("")
def list_sales(day: str | None = None):
    day = day or db.now_local().date().isoformat()
    return db.rows("SELECT * FROM sales WHERE day = ? ORDER BY id DESC", (day,))


@router.get("/{sale_id}")
def read_sale(sale_id: int):
    sale = db.one("SELECT * FROM sales WHERE id = ?", (sale_id,))
    if not sale:
        raise ApiError(404, "Sale not found")
    return {**sale, "items": sale_items(sale_id)}


@router.get("/{sale_id}/receipt")
def receipt(sale_id: int, background: BackgroundTasks):
    if not db.one("SELECT id FROM sales WHERE id = ?", (sale_id,)):
        raise ApiError(404, "Sale not found")
    path = pdf.receipts_dir() / f"{sale_id}.pdf"
    if path.exists():
        return FileResponse(path, media_type="application/pdf", filename=f"receipt-{sale_id}.pdf")
    background.add_task(render_receipt, sale_id)  # e.g. after the receipts folder was cleared
    return JSONResponse(status_code=202, content={"status": "generating", "retry_after_seconds": 2})
