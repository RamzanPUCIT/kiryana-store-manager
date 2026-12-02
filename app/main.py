"""Kiryana Store Manager — FastAPI entry point."""

from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import FastAPI

load_dotenv()

from . import ai_orders, auth, db, errors, reports, sales, shop  # noqa: E402


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()
    auth.ensure_owner()
    scheduler = reports.start_scheduler()
    yield
    if scheduler:
        scheduler.shutdown(wait=False)


app = FastAPI(
    title="Kiryana Store Manager",
    version="1.0",
    description="Stock, sales with Urdu receipts, udhaar khata, nightly PDF report and AI order entry "
    "for a Pakistani kiryana store.",
    lifespan=lifespan,
    swagger_ui_parameters={"persistAuthorization": True},
)
errors.install(app)


@app.get("/health", tags=["public"])
def health():
    return {"status": "ok"}


app.include_router(auth.router)
app.include_router(shop.router)
app.include_router(sales.router)
app.include_router(reports.router)
app.include_router(ai_orders.router)
