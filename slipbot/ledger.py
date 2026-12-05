"""Domain core: Drafts, Transactions and Expense summaries. No I/O here."""

import json
import uuid
from collections import defaultdict
import datetime as dt
from dataclasses import dataclass, replace
from datetime import date, time, timedelta
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

BUDDHIST_ERA_OFFSET = 543


@dataclass
class Draft:
    doc_type: str
    date: date
    time: time | None
    merchant: str
    amount: Decimal
    category: str
    ref_no: str
    payment_method: str
    confidence: float
    note: str = ""

    @property
    def needs_review(self):
        return self.confidence < LOW_CONFIDENCE


FALLBACK_CATEGORY = "อื่น ๆ"
LOW_CONFIDENCE = 0.8


def resolve_category(name, categories):
    """The Category to use: name if it is in the Categories tab, else the fallback."""
    name = (name or "").strip()
    return name if name in categories else FALLBACK_CATEGORY


def parse_amount(value):
    """'1,250.00', 60 or '-120' to Decimal. ValueError if not a finite number."""
    try:
        amount = Decimal(str(value).replace(",", "").strip())
    except InvalidOperation as e:
        raise ValueError(f"not an amount: {value!r}") from e
    if not amount.is_finite():
        raise ValueError(f"not an amount: {value!r}")
    return amount


def edit_draft(draft, *, amount, merchant, date, time, note):
    """Apply the owner's Modal input to a Draft. ValueError on unreadable input."""
    return replace(
        draft,
        amount=parse_amount(amount),
        merchant=merchant.strip(),
        date=dt.date.fromisoformat(date.strip()),
        time=dt.time.fromisoformat(time.strip()) if time.strip() else None,
        note=note.strip(),
    )


def parse_ai_reply(text):
    """Turn the AI's JSON reply for one image into a Draft. ValueError if unusable."""
    try:
        r = json.loads(text)
        amount = parse_amount(r["amount"])
        y, m, dd = (int(p) for p in r["date"].split("-"))
        if y > 2400:  # Buddhist Era; convert before building the date (leap years differ)
            y -= BUDDHIST_ERA_OFFSET
        d = date(y, m, dd)
    except (json.JSONDecodeError, KeyError, TypeError, AttributeError, InvalidOperation) as e:
        raise ValueError(f"unusable AI reply: {e}") from e
    return Draft(
        doc_type=r.get("doc_type", ""),
        date=d,
        time=time.fromisoformat(r["time"]) if r.get("time") else None,
        merchant=r.get("merchant") or "",
        amount=amount,
        category=r.get("category") or "",
        ref_no=r.get("ref_no") or "",
        payment_method=r.get("payment_method") or "",
        confidence=float(r.get("confidence") or 0),
    )


BANGKOK = ZoneInfo("Asia/Bangkok")
SHEETS_EPOCH = date(1899, 12, 30)

COLUMNS = [
    "id", "date", "time", "doc_type", "merchant", "amount", "category",
    "ref_no", "payment_method", "note", "confidence", "user_id",
    "image_path", "image_hash", "ai_cost_usd", "created_at",
]


def confirm(draft, sheet, *, user_id, image_path, now):
    """Write a confirmed Draft to the sheet as one Transaction row."""
    values = {
        "id": uuid.uuid4().hex[:8],
        "date": draft.date.isoformat(),
        "time": draft.time.strftime("%H:%M") if draft.time else "",
        "doc_type": draft.doc_type,
        "merchant": draft.merchant,
        "amount": str(draft.amount),
        "category": draft.category,
        "ref_no": draft.ref_no,
        "payment_method": draft.payment_method,
        "note": draft.note,
        "confidence": str(draft.confidence),
        "user_id": user_id,
        "image_path": image_path,
        "created_at": now.astimezone(BANGKOK).isoformat(),
    }
    row = [values.get(c, "") for c in COLUMNS]
    sheet.append(row)
    return row


@dataclass
class Transaction:
    date: date
    amount: Decimal
    category: str


def bangkok_today(now):
    return now.astimezone(BANGKOK).date()


def transactions_from_rows(rows):
    """Sheet rows (lists in COLUMNS order) to Transactions; skips blank rows."""
    out = []
    for r in rows:
        v = dict(zip(COLUMNS, r))
        if not v.get("date") or not v.get("amount"):
            continue
        d = v["date"]
        out.append(Transaction(
            # Sheets returns real dates as serial days since 1899-12-30; hand-typed text stays ISO
            date=SHEETS_EPOCH + timedelta(days=int(d)) if isinstance(d, (int, float)) else date.fromisoformat(d),
            amount=parse_amount(v["amount"]),
            category=v.get("category", ""),
        ))
    return out


def summarize(transactions, categories, start, end):
    """Expense totals per category for Transaction dates in [start, end]."""
    totals = defaultdict(Decimal)
    for t in transactions:
        if categories.get(t.category) and start <= t.date <= end:
            totals[t.category] += t.amount
    return dict(totals)
