"""AI order entry: a Roman-Urdu / Urdu / English shopping list → a draft bill.

One narrow LLM job behind one endpoint: the model only extracts (name, qty) pairs.
Prices, stock and product matching stay in our own code, so the model can't invent
a price or sell something we don't have. Every call is written to llm_log."""

import difflib
import json
import os
import re
import time

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, ValidationError

from . import db
from .auth import current_user
from .errors import ApiError

router = APIRouter(prefix="/ai", tags=["ai order entry"], dependencies=[Depends(current_user)])

SYSTEM = (
    "You turn a Pakistani grocery shopping list into JSON. The list may be in Roman Urdu, Urdu or English. "
    'Reply with JSON only, shaped {"items": [{"name": string, "qty": number}]}. '
    "name = the product as written (e.g. cheeni, ghee, surf), qty = the number (default 1). "
    "Use digits for Urdu number words: ek=1, do=2, teen=3, char=4, panch=5, aadha=0.5. No other keys, no comments."
)


class AiItem(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    qty: float = Field(gt=0, le=1000)


class AiReply(BaseModel):
    items: list[AiItem] = Field(max_length=30)


class OrderText(BaseModel):
    text: str = Field(min_length=2, max_length=500)


# ---------- model call ----------
_model_cache: str | None = None


def _client():
    from openai import OpenAI

    return OpenAI(api_key=os.environ.get("OPENAI_API_KEY"), base_url=os.environ.get("OPENAI_BASE_URL") or None)


def _pick_model(client) -> str:
    global _model_cache
    if os.environ.get("LLM_MODEL"):
        return os.environ["LLM_MODEL"]
    if _model_cache:
        return _model_cache
    not_chat = re.compile(r"guard|whisper|orpheus|tts|embed|moderation", re.I)
    ids = [m.id for m in client.models.list().data if not not_chat.search(m.id)]
    for pattern in (r"gpt-oss-20b", r"gpt-oss-120b", r"gpt-4o-mini", r"llama-3\.3-70b", r"qwen", r"llama"):
        match = next((i for i in ids if re.search(pattern, i)), None)
        if match:
            _model_cache = match
            return match
    if not ids:
        raise ApiError(502, "The AI provider lists no chat model")
    _model_cache = ids[0]
    return _model_cache


_NUM = {"ek": 1, "do": 2, "teen": 3, "char": 4, "chaar": 4, "panch": 5, "paanch": 5, "aadha": 0.5}


def _mock_extract(text: str) -> AiReply:
    """Offline stand-in (LLM_MODE=mock): '2 kilo cheeni, do surf' → items. Not AI — for tests/demo."""
    items = []
    for part in re.split(r"[,\n،]|\band\b|\baur\b", text):
        words = part.strip().lower().split()
        if not words:
            continue
        qty = 1.0
        if re.fullmatch(r"\d+(\.\d+)?", words[0]):
            qty = float(words.pop(0))
        elif words[0] in _NUM:
            qty = float(_NUM[words.pop(0)])
        words = [w for w in words if w not in {"kilo", "kg", "packet", "dabba", "litre", "liter", "pao"}]
        if words:
            items.append(AiItem(name=" ".join(words), qty=qty))
    return AiReply(items=items)


def extract(text: str) -> tuple[AiReply, str]:
    if os.environ.get("LLM_MODE") == "mock":
        reply = _mock_extract(text)
        _log("mock", 0, 0, 0, True)
        return reply, "mock"
    client = _client()
    model = _pick_model(client)
    extra = {"reasoning_effort": "low"} if "gpt-oss" in model else {}
    last_error = ""
    for _attempt in range(2):  # one retry if the JSON is invalid
        started = time.monotonic()
        res = client.chat.completions.create(
            model=model,
            temperature=0,
            max_tokens=800,
            response_format={"type": "json_object"},
            messages=[{"role": "system", "content": SYSTEM}, {"role": "user", "content": text}],
            **extra,
        )
        ms = int((time.monotonic() - started) * 1000)
        usage = res.usage
        raw = res.choices[0].message.content or ""
        try:
            reply = AiReply.model_validate(json.loads(raw))
            _log(model, usage.prompt_tokens if usage else 0, usage.completion_tokens if usage else 0, ms, True)
            return reply, model
        except (json.JSONDecodeError, ValidationError) as exc:
            last_error = str(exc)[:200]
            _log(model, usage.prompt_tokens if usage else 0, usage.completion_tokens if usage else 0, ms, False)
    raise ApiError(502, "The AI reply was not valid JSON twice", detail=last_error)


def _log(model: str, p_tok: int, c_tok: int, ms: int, ok: bool) -> None:
    price_in = float(os.environ.get("LLM_PRICE_IN", "0"))
    price_out = float(os.environ.get("LLM_PRICE_OUT", "0"))
    cost = (p_tok * price_in + c_tok * price_out) / 1_000_000
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO llm_log (at, model, prompt_tokens, completion_tokens, latency_ms, cost_usd, ok) VALUES (?,?,?,?,?,?,?)",
            (db.now_local().isoformat(timespec="seconds"), model, p_tok, c_tok, ms, cost, int(ok)),
        )


# ---------- matching against our own catalog ----------
def _norm(s: str) -> str:
    return re.sub(r"[^\w؀-ۿ ]", " ", s.lower()).strip()


def match(name: str, products: list[dict]) -> dict | None:
    keys: dict[str, dict] = {}
    for p in products:
        for k in [p["name"], p["urdu_name"], *p["aliases"].split(","), *re.findall(r"\((.*?)\)", p["name"])]:
            if k.strip():
                keys[_norm(k)] = p
    n = _norm(name)
    if n in keys:
        return keys[n]
    for k, p in keys.items():  # "desi ghee" vs alias "ghee"
        if k and (k in n.split() or n in k.split()):
            return p
    close = difflib.get_close_matches(n, list(keys), n=1, cutoff=0.75)
    return keys[close[0]] if close else None


@router.post("/parse-order")
def parse_order(body: OrderText):
    reply, model = extract(body.text)
    products = db.rows("SELECT * FROM products")
    lines, unmatched, total = [], [], 0
    for item in reply.items:
        p = match(item.name, products)
        if not p:
            unmatched.append(item.name)
            continue
        line_total = round(p["price"] * item.qty)
        total += line_total
        lines.append({
            "product_id": p["id"], "name": p["name"], "urdu_name": p["urdu_name"], "asked_as": item.name,
            "qty": item.qty, "unit": p["unit"], "unit_price": p["price"], "line_total": line_total,
            "in_stock": p["stock"] >= item.qty,
        })
    return {
        "items": lines,
        "unmatched": unmatched,
        "total": total,
        "model": model,
        "next": "Check the lines, then POST /sales with these product_id and qty values.",
    }


@router.get("/usage")
def usage():
    return {
        "totals": db.one(
            """SELECT COUNT(*) AS calls, COALESCE(SUM(ok), 0) AS ok, COALESCE(SUM(prompt_tokens), 0) AS prompt_tokens,
                      COALESCE(SUM(completion_tokens), 0) AS completion_tokens, COALESCE(SUM(cost_usd), 0) AS cost_usd
               FROM llm_log"""
        ),
        "recent": db.rows("SELECT * FROM llm_log ORDER BY id DESC LIMIT 10"),
    }
