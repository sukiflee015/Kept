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


def merchant_key(name):
    """Comparison key for Merchant memory: no branch suffix, case or spaces."""
    name = name or ""
    head = name.split("สาขา")[0]
    return "".join((head if head.strip() else name).split()).casefold()


def remembered_category(merchant, memory_rows, categories):
    """Category the owner chose before for this Merchant (MerchantMap rows), if still a Category."""
    key = merchant_key(merchant)
    if not key:
        return None
    for row in memory_rows:
        name, category = (list(row) + ["", ""])[:2]
        if merchant_key(name) == key and category in categories:
            return category
    return None


def learn_category(memory_rows, merchant, *, proposed, chosen, now):
    """What to write to MerchantMap after a confirm, if the owner changed the Category.

    None, ("append", None, row) or ("update", index into memory_rows, row).
    """
    key = merchant_key(merchant)
    if chosen == proposed or not key:
        return None
    stamp = now.astimezone(BANGKOK).isoformat()
    for i, row in enumerate(memory_rows):
        name = (list(row) + [""])[0]
        if merchant_key(name) == key:
            return ("update", i, [name, chosen, stamp])
    return ("append", None, [merchant.strip(), chosen, stamp])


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


IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".heic")


def split_attachments(attachments):
    """(images to read, unsupported files) from message attachments, keeping their order."""
    images, unsupported = [], []
    for a in attachments:
        is_image = (a.content_type or "").startswith("image/") or a.filename.lower().endswith(IMAGE_EXTENSIONS)
        (images if is_image else unsupported).append(a)
    return images, unsupported


class NotAReceipt(ValueError):
    """The image is not a slip or receipt at all (the AI said doc_type "not_receipt")."""


def parse_ai_reply(text):
    """Turn the AI's JSON reply for one image into a Draft.

    NotAReceipt if the image is no slip at all; ValueError if the reply is unusable.
    """
    try:
        r = json.loads(text)
        if isinstance(r, dict) and r.get("doc_type") == "not_receipt":
            raise NotAReceipt("not a slip or receipt")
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


def confirm(draft, sheet, *, user_id, image_path, now, image_hash=""):
    """Write a confirmed Draft to the sheet as one Transaction row."""
    row = _row(
        draft, id=uuid.uuid4().hex[:8], user_id=user_id, image_path=image_path, image_hash=image_hash,
        created_at=now.astimezone(BANGKOK).isoformat(),
    )
    sheet.append(row)
    return row


def merge_into_row(recorded, draft, image_path, image_hash):
    """The recorded row (dict by COLUMNS) rewritten as the merge of itself and a new Draft's document."""
    merged = merge_pair(row_to_draft(recorded), draft)
    return _row(
        merged, id=recorded["id"], user_id=recorded["user_id"], created_at=recorded["created_at"],
        ai_cost_usd=recorded["ai_cost_usd"],
        image_path=join_images(recorded["image_path"], image_path),
        image_hash=join_images(recorded["image_hash"], image_hash),
    )


def _row(draft, **extra):
    """A Draft as a sheet row in COLUMNS order; extra fills id, user_id, images, created_at…"""
    values = {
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
        **extra,
    }
    return [values.get(c, "") for c in COLUMNS]


@dataclass
class Transaction:
    date: date
    amount: Decimal
    category: str


def _tlv(s):
    """Parse an EMV-style tag(2)-length(2)-value string into {tag: value}. ValueError if malformed."""
    out, i = {}, 0
    while i < len(s):
        tag, n = s[i:i + 2], int(s[i + 2:i + 4])
        value = s[i + 4:i + 4 + n]
        if len(value) != n:
            raise ValueError("truncated TLV")
        out[tag], i = value, i + 4 + n
    return out


def ref_from_qr(payloads):
    """Transaction ref from a Thai bank slip-verification QR (tag 00 → subtag 02), else None."""
    for p in payloads:
        try:
            ref = _tlv(_tlv(p).get("00", "")).get("02")
        except ValueError:
            continue
        if ref:
            return ref
    return None


def find_duplicate(ref_no, image_hash, rows):
    """The recorded row (as a dict) this slip duplicates by ref_no or image hash, else None."""
    def hashes(value):  # a merged Slip–receipt pair holds two, ';'-separated
        return {h.strip() for h in str(value).split(";")} - {""}

    ref_no, wanted = str(ref_no).strip(), hashes(image_hash)
    for r in rows:
        v = dict(zip(COLUMNS, r))
        if (ref_no and str(v["ref_no"]).strip() == ref_no) or (wanted & hashes(v["image_hash"])):
            return v
    return None


def bangkok_today(now):
    return now.astimezone(BANGKOK).date()


def sheet_date(value):
    """Sheets returns real dates as serial days since 1899-12-30; hand-typed text stays ISO."""
    if isinstance(value, (int, float)):
        return SHEETS_EPOCH + timedelta(days=int(value))
    return date.fromisoformat(value)


def sheet_time(value):
    """Sheets returns real times as a fraction of a day; hand-typed text stays HH:MM."""
    if value in ("", None):
        return None
    if isinstance(value, (int, float)):
        minutes = round(value * 24 * 60) % (24 * 60)
        return time(minutes // 60, minutes % 60)
    return time.fromisoformat(value)


def row_to_draft(v):
    """A recorded row (dict by COLUMNS) as a Draft, so it can be paired and merged."""
    return Draft(
        doc_type=str(v["doc_type"]), date=sheet_date(v["date"]), time=sheet_time(v["time"]),
        merchant=str(v["merchant"]), amount=parse_amount(v["amount"]), category=str(v["category"]),
        ref_no=str(v["ref_no"]), payment_method=str(v["payment_method"]),
        confidence=float(v["confidence"] or 0), note=str(v["note"]),
    )


SLIP_TYPES = {"slip_transfer", "bill_payment", "e_wallet", "card_slip"}  # proof of payment
RECEIPT_TYPES = {"receipt", "tax_invoice", "online_order", "handwritten_bill"}  # what was bought
PAIR_WINDOW = timedelta(minutes=10)


def _side(doc_type):
    return "slip" if doc_type in SLIP_TYPES else "receipt" if doc_type in RECEIPT_TYPES else None


def _is_pair(a, b):
    if not (a.time and b.time) or a.amount != b.amount:
        return False
    if {_side(a.doc_type), _side(b.doc_type)} != {"slip", "receipt"}:
        return False
    gap = dt.datetime.combine(a.date, a.time) - dt.datetime.combine(b.date, b.time)
    return abs(gap) <= PAIR_WINDOW


def merge_pair(a, b):
    """One Draft from a Slip–receipt pair: Merchant and Category from the receipt, the rest from the slip."""
    slip, receipt = (a, b) if _side(a.doc_type) == "slip" else (b, a)
    return replace(
        slip,
        doc_type=f"{slip.doc_type}+{receipt.doc_type}",  # no longer a single side, so never paired again
        merchant=receipt.merchant or slip.merchant,
        category=receipt.category,
        confidence=min(slip.confidence, receipt.confidence),
        note="; ".join(n for n in (slip.note, receipt.note) if n),
    )


def join_images(*values):
    """Image paths or hashes of a merged Transaction, ';'-separated."""
    return ";".join(v for v in values if v)


def find_pair(draft, *, drafts, rows):
    """The other half of a Slip–receipt pair: ("draft", Draft), ("row", row dict) or None."""
    for other in drafts:
        if _is_pair(draft, other):
            return ("draft", other)
    for r in rows:
        v = dict(zip(COLUMNS, r))
        try:
            other = row_to_draft(v)
        except (ValueError, TypeError):  # a hand-edited row we can't read is simply not a candidate
            continue
        if _is_pair(draft, other):
            return ("row", v)
    return None


def transactions_from_rows(rows):
    """Sheet rows (lists in COLUMNS order) to Transactions; skips blank rows."""
    out = []
    for r in rows:
        v = dict(zip(COLUMNS, r))
        if not v.get("date") or not v.get("amount"):
            continue
        out.append(Transaction(
            date=sheet_date(v["date"]),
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
