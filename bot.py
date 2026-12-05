"""Discord bot: thin adapters around slipbot.ledger (Discord, OpenRouter, Supabase)."""

import asyncio
import base64
import hashlib
import io
import mimetypes
import os
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

import discord
from discord import app_commands
from dotenv import load_dotenv
from openai import OpenAI
from PIL import Image
from postgrest.exceptions import APIError
from supabase import create_client

from slipbot.ledger import (
    COLUMNS, RECEIPT_TYPES, SLIP_TYPES, DuplicateRef, NotAReceipt, bangkok_today, confirm, db_to_row, edit_draft, find_duplicate,
    find_pair, insert_outcome, join_images, learn_category, merge_into_row, merge_pair, read_with_retry, ref_from_qr,
    remembered_category, resolve_category, row_to_db, sheet_date, shrink_image, split_attachments, summarize,
    transactions_from_rows,
)

load_dotenv()  # before pyzbar: on Apple Silicon it finds Homebrew's zbar only via DYLD_LIBRARY_PATH from .env
try:
    from pyzbar.pyzbar import decode as zbar_decode
except ImportError:  # zbar system library missing (e.g. `brew install zbar` not run): fall back to the AI's ref_no
    zbar_decode = None
    print("warning: zbar not found, QR refs disabled")

OWNER_ID = int(os.environ["OWNER_ID"])
EXPENSE_CHANNEL = os.getenv("EXPENSE_CHANNEL", "รายจ่าย")
DATA_DIR = Path(os.getenv("DATA_DIR", "data"))
MODEL = os.getenv("OPENROUTER_MODEL", "google/gemini-2.5-flash-lite")

DB_DOWN = "เชื่อมต่อฐานข้อมูลไม่ได้ ถ้า Supabase พักโปรเจกต์ไว้ (ไม่มีการใช้งาน 7 วัน) ให้เข้า dashboard แล้วกด Restore"

ai = OpenAI(base_url="https://openrouter.ai/api/v1", api_key=os.environ["OPENROUTER_API_KEY"])


class Store:
    """Transactions, Categories and Merchant memory in Supabase Postgres, as rows the core reads."""

    PAGE = 1000  # PostgREST returns at most this many rows per request

    def __init__(self):
        self.db = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_SERVICE_ROLE_KEY"])

    def append(self, row):
        try:
            self.db.table("transactions").insert(row_to_db(row)).execute()
        except APIError as e:
            outcome = insert_outcome(e.code, e.message or "")
            if outcome == "saved":  # an earlier attempt got through before its reply was lost
                return
            if outcome == "duplicate":
                raise DuplicateRef(row[COLUMNS.index("ref_no")]) from e
            raise

    def rows(self):
        out, start = [], 0
        while True:
            page = (self.db.table("transactions").select("*").order("created_at").order("id")
                    .range(start, start + self.PAGE - 1).execute().data)
            out += [db_to_row(r) for r in page]
            if len(page) < self.PAGE:
                return out
            start += self.PAGE

    def has_row(self, tx_id):
        return bool(self.db.table("transactions").select("id").eq("id", tx_id).execute().data)

    def update_tx(self, tx_id, row):
        """Overwrite the transaction tx_id. ValueError if it was deleted meanwhile."""
        if not self.db.table("transactions").update(row_to_db(row)).eq("id", tx_id).execute().data:
            raise ValueError(f"transaction {tx_id} not found")

    def categories(self):
        return {r["name"]: r["is_expense"] for r in self.db.table("categories").select("*").execute().data}

    def memory_rows(self):
        data = self.db.table("merchant_map").select("*").order("merchant").execute().data
        return [[r["merchant"], r["category"], r["updated_at"]] for r in data]

    def remember(self, action):
        """Carry out a learn_category() result on merchant_map."""
        if action is None:
            return
        kind, index, (merchant, category, stamp) = action
        record = {"merchant": merchant, "category": category, "updated_at": stamp}
        if kind == "append":
            self.db.table("merchant_map").insert(record).execute()
        else:  # index is into memory_rows(), read just before; its merchant is the key
            self.db.table("merchant_map").update(record).eq("merchant", merchant).execute()


def ask_ai(image: bytes, mime: str, categories: list[str]):
    """One AI call for an image: (reply text, cost in USD as OpenRouter reports it)."""
    prompt = (
        "อ่านสลิป/ใบเสร็จในรูป แล้วตอบเป็น JSON เท่านั้น มีคีย์: "
        f"doc_type (หนึ่งใน: {', '.join(sorted(SLIP_TYPES | RECEIPT_TYPES))}), date (YYYY-MM-DD ตามที่พิมพ์บนสลิป), "
        "time (HH:MM), merchant (ชื่อร้านมาตรฐาน ตัดชื่อสาขา; สลิปโอนใช้ชื่อผู้รับ), amount (ตัวเลข), "
        f"category (เลือกจาก: {', '.join(categories)}), ref_no, payment_method, confidence (0-1). "
        "โอนเข้าบัญชีตัวเองหรือเติมเงิน e-Wallet ให้ category เป็น โอนภายใน; เงินเข้าจากคนอื่นให้เป็น รายรับ. "
        'ถ้ารูปไม่ใช่สลิปหรือใบเสร็จเลย ให้ตอบ {"doc_type": "not_receipt"} เท่านั้น'
    )
    url = f"data:{mime};base64,{base64.b64encode(image).decode()}"
    r = ai.chat.completions.create(
        model=MODEL,
        response_format={"type": "json_object"},
        messages=[{"role": "user", "content": [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": url}},
        ]}],
        extra_body={"usage": {"include": True}},  # OpenRouter then reports usage.cost in USD
    )
    cost = float(getattr(r.usage, "cost", 0) or 0) if r.usage else 0.0
    return r.choices[0].message.content or "", cost


def read_qr_codes(image: bytes) -> list[str]:
    if zbar_decode is None:
        return []
    try:
        with Image.open(io.BytesIO(image)) as img:
            return [c.data.decode("utf-8", "ignore") for c in zbar_decode(img)]
    except Exception as e:  # an unreadable image just means no QR ref; the AI still reads it
        print(f"warning: QR read failed: {e}")
        return []


def duplicate_text(row):
    try:
        when = sheet_date(row.get("date"))
    except (ValueError, TypeError):  # a hand-edited date cell
        when = row.get("date") or "?"
    return (f"🚫 รายการซ้ำ ไม่ได้บันทึก: บันทึกไปแล้วเมื่อ {when} · {row.get('merchant') or '-'} · "
            f"{row.get('amount')} บาท (ref {row.get('ref_no') or '-'})")


def draft_embed(d):
    color = discord.Color.gold() if d.needs_review else discord.Color.blurple()
    e = discord.Embed(title=f"{d.merchant or '(ไม่ทราบร้าน)'} · {d.amount:,.2f} บาท", color=color)
    if d.doc_type == "unread":
        e.description = "⚠️ AI อ่านรูปนี้ไม่ออก กด แก้ไข เพื่อกรอกยอด ร้าน และวันที่เอง"
    elif d.needs_review:
        e.description = "⚠️ AI ไม่ค่อยมั่นใจ ตรวจยอดและวันที่ให้ดีก่อนยืนยัน"
    e.add_field(name="วันที่", value=f"{d.date:%Y-%m-%d} {d.time.strftime('%H:%M') if d.time else ''}".strip())
    e.add_field(name="หมวด", value=d.category or "-")
    e.add_field(name="ช่องทาง", value=d.payment_method or "-")
    if d.note:
        e.add_field(name="โน้ต", value=d.note, inline=False)
    e.set_footer(text=f"{d.doc_type} · confidence {d.confidence:.2f} · ref {d.ref_no or '-'}")
    return e


# Message ids of Drafts still held in memory; buttons on any other Draft message are stale.
LIVE_DRAFTS: set[int] = set()


class EditModal(discord.ui.Modal, title="แก้ไขรายการ"):
    def __init__(self, view):
        super().__init__()
        self.view, d = view, view.draft
        self.amount = discord.ui.TextInput(label="ยอด (ติดลบได้ ถ้าเป็นคืนเงิน)", default=str(d.amount))
        self.merchant = discord.ui.TextInput(label="ร้าน", default=d.merchant, required=False)
        self.date = discord.ui.TextInput(label="วันที่ (YYYY-MM-DD)", default=d.date.isoformat())
        self.time = discord.ui.TextInput(label="เวลา (HH:MM)", default=d.time.strftime("%H:%M") if d.time else "", required=False)
        self.note = discord.ui.TextInput(label="โน้ต", default=d.note, required=False, style=discord.TextStyle.paragraph)
        for item in (self.amount, self.merchant, self.date, self.time, self.note):
            self.add_item(item)

    async def on_submit(self, interaction: discord.Interaction):
        try:
            self.view.draft = edit_draft(
                self.view.draft, amount=self.amount.value, merchant=self.merchant.value,
                date=self.date.value, time=self.time.value, note=self.note.value,
            )
        except ValueError:
            await interaction.response.send_message(
                "รูปแบบไม่ถูกต้อง: ยอดต้องเป็นตัวเลข วันที่ YYYY-MM-DD เวลา HH:MM ลองกดแก้ไขอีกครั้ง", ephemeral=True)
            return
        await interaction.response.edit_message(embed=draft_embed(self.view.draft), view=self.view)


class DraftView(discord.ui.View):
    def __init__(self, draft, image_path, image_hash, categories):
        super().__init__(timeout=None)  # a Draft lives until confirmed, cancelled or the bot restarts
        self.draft, self.image_path, self.image_hash = draft, image_path, image_hash
        self.proposed_category = draft.category  # what the Draft first showed; a change is worth remembering
        # ponytail: Discord selects hold 25 options; more Categories than that are cut off
        self.category_select.options = [
            discord.SelectOption(label=c, default=c == draft.category) for c in categories[:25]
        ]

    async def interaction_check(self, interaction: discord.Interaction):
        return interaction.user.id == OWNER_ID

    def _close(self, interaction):
        # Keep the id in LIVE_DRAFTS: on_interaction runs alongside this callback and would
        # otherwise answer the same click a second time. The closed message has no buttons left.
        self.stop()
        OPEN_DRAFTS.pop(interaction.message.id, None)

    @discord.ui.select(placeholder="เปลี่ยนหมวด", custom_id="draft:category", row=0)
    async def category_select(self, interaction: discord.Interaction, select: discord.ui.Select):
        self.draft = replace(self.draft, category=select.values[0])
        for o in select.options:
            o.default = o.label == self.draft.category
        await interaction.response.edit_message(embed=draft_embed(self.draft), view=self)

    @discord.ui.button(label="ยืนยัน", style=discord.ButtonStyle.success, custom_id="draft:confirm", row=1)
    async def confirm_button(self, interaction: discord.Interaction, _):
        await interaction.response.defer()
        now = datetime.now(timezone.utc)
        try:
            # Check again at confirm time: the same slip may have been confirmed from another Draft meanwhile.
            dup = find_duplicate(self.draft.ref_no, self.image_hash, await asyncio.to_thread(db.rows))
            if not dup:
                await asyncio.to_thread(
                    confirm, self.draft, db, user_id=str(interaction.user.id),
                    image_path=str(self.image_path), image_hash=self.image_hash, now=now,
                )
        except DuplicateRef:  # the ref_no index caught what the check above missed (a race)
            dup = find_duplicate(self.draft.ref_no, "", await asyncio.to_thread(db.rows)) or {"ref_no": self.draft.ref_no}
        except Exception as e:  # confirm already retried; keep the Draft open so the owner can press again
            print(f"error: saving to Supabase failed: {e}")
            await interaction.edit_original_response(
                content=f"❌ บันทึกไม่สำเร็จ (ลองแล้ว 3 ครั้ง) กดยืนยันอีกครั้งได้\n{DB_DOWN}",
                embed=draft_embed(self.draft), view=self)
            return
        if dup:
            self._close(interaction)
            await interaction.edit_original_response(content=duplicate_text(dup), embed=None, view=None)
            return
        try:
            action = learn_category(await asyncio.to_thread(db.memory_rows), self.draft.merchant,
                                    proposed=self.proposed_category, chosen=self.draft.category, now=now)
            await asyncio.to_thread(db.remember, action)
        except Exception as e:  # the Transaction is saved; a missed Merchant memory is not worth failing for
            print(f"warning: could not update MerchantMap: {e}")
        self._close(interaction)
        await interaction.edit_original_response(content="✅ บันทึกแล้ว", embed=draft_embed(self.draft), view=None)

    @discord.ui.button(label="แก้ไข", style=discord.ButtonStyle.primary, custom_id="draft:edit", row=1)
    async def edit_button(self, interaction: discord.Interaction, _):
        await interaction.response.send_modal(EditModal(self))

    @discord.ui.button(label="ยกเลิก", style=discord.ButtonStyle.secondary, custom_id="draft:cancel", row=1)
    async def cancel_button(self, interaction: discord.Interaction, _):
        self._close(interaction)
        await interaction.response.edit_message(content="ยกเลิกแล้ว ไม่ได้บันทึก", embed=None, view=None)


# Drafts waiting for confirm, by message id: a new document may pair with one of them.
OPEN_DRAFTS: dict[int, DraftView] = {}


async def show_draft(message, draft, image_path, image_hash, categories, label=""):
    view = DraftView(draft, image_path, image_hash, categories)
    sent = await message.reply(content=label or None, embed=draft_embed(draft), view=view)
    LIVE_DRAFTS.add(sent.id)
    OPEN_DRAFTS[sent.id] = view


class PairView(discord.ui.View):
    """Asks whether a new document and its other half (a Draft or a recorded row) are one purchase."""

    def __init__(self, message, draft, image_path, image_hash, categories, match, label=""):
        super().__init__(timeout=None)
        self.args = (message, draft, image_path, image_hash, categories, label)
        self.kind, self.other = match
        # Track a Draft by its message: the owner may edit it (a new Draft object) while we ask.
        self.other_id = next((i for i, v in OPEN_DRAFTS.items() if v.draft is self.other), None)

    async def interaction_check(self, interaction: discord.Interaction):
        return interaction.user.id == OWNER_ID

    @discord.ui.button(label="รวมเป็นรายการเดียว", style=discord.ButtonStyle.success, custom_id="draft:pair-merge")
    async def merge_button(self, interaction: discord.Interaction, _):
        self.stop()
        message, draft, image_path, image_hash, _cats, _label = self.args
        if self.kind == "draft":
            other_id, other = self.other_id, OPEN_DRAFTS.get(self.other_id)
            if other is None:  # that Draft was confirmed or cancelled while we asked
                await interaction.response.edit_message(content="ร่างอีกใบปิดไปแล้ว บันทึกใบนี้แยก", view=None)
                await show_draft(*self.args)
                return
            other.draft = merge_pair(other.draft, draft)
            other.image_path = join_images(str(other.image_path), str(image_path))
            other.image_hash = join_images(other.image_hash, image_hash)
            other_msg = await message.channel.fetch_message(other_id)
            await other_msg.edit(content="🔗 รวมสลิปและใบเสร็จแล้ว", embed=draft_embed(other.draft))
            await interaction.response.edit_message(content="รวมเข้ากับร่างด้านบนแล้ว กดยืนยันที่ร่างนั้น", view=None)
        else:
            await interaction.response.defer()
            row = merge_into_row(self.other, draft, str(image_path), image_hash)
            try:
                await asyncio.to_thread(db.update_tx, self.other["id"], row)
            except ValueError:
                await interaction.edit_original_response(content="รายการเดิมถูกลบไปแล้ว บันทึกใบนี้แยก", view=None)
                await show_draft(*self.args)
                return
            except Exception as e:
                print(f"error: merging in Supabase failed: {e}")
                await interaction.edit_original_response(content=f"❌ รวมไม่สำเร็จ {DB_DOWN} บันทึกใบนี้แยกได้", view=None)
                await show_draft(*self.args)
                return
            await interaction.edit_original_response(
                content=f"🔗 รวมเข้ากับรายการที่บันทึกแล้ว ({row[COLUMNS.index('merchant')]} · {draft.amount:,.2f} บาท)",
                view=None)

    @discord.ui.button(label="ไม่รวม บันทึกแยก", style=discord.ButtonStyle.secondary, custom_id="draft:pair-keep")
    async def keep_button(self, interaction: discord.Interaction, _):
        self.stop()
        await interaction.response.edit_message(content="บันทึกแยก", view=None)
        await show_draft(*self.args)


intents = discord.Intents.default()
intents.message_content = True
client = discord.Client(intents=intents)
tree = app_commands.CommandTree(client)
db: Store


@client.event
async def on_ready():
    for g in client.guilds:
        tree.copy_global_to(guild=g)
        await tree.sync(guild=g)
    print(f"logged in as {client.user}")


@client.event
async def on_message(message: discord.Message):
    if message.author.id != OWNER_ID:
        return
    if message.guild and getattr(message.channel, "name", "") != EXPENSE_CHANNEL:
        return
    images, unsupported = split_attachments(message.attachments)
    if unsupported:
        names = ", ".join(a.filename for a in unsupported)
        await message.reply(f"รับเฉพาะไฟล์รูป ไม่ได้อ่าน: {names} (ถ้าเป็น PDF ให้แคปหน้าจอแล้วส่งเป็นรูป)")
    # One at a time, in order: a later image then sees an earlier one's Draft and can pair with it.
    for i, att in enumerate(images, 1):
        label = f"รูปที่ {i}/{len(images)}: " if len(images) > 1 else ""
        await handle_image(message, att, label)


async def handle_image(message, att, label):
    data = await att.read()
    path = DATA_DIR / "images" / f"{message.id}_{att.filename}"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    image_hash = hashlib.sha256(data).hexdigest()
    qr_ref = ref_from_qr(read_qr_codes(data))
    mime = att.content_type or mimetypes.guess_type(att.filename)[0] or "image/jpeg"
    async with message.channel.typing():
        try:
            rows, cats, memory = await asyncio.gather(
                asyncio.to_thread(db.rows), asyncio.to_thread(db.categories),
                asyncio.to_thread(db.memory_rows))
        except Exception as e:
            print(f"error: reading Supabase failed: {e}")
            await message.reply(label + f"❌ {DB_DOWN} แล้วส่งรูปใหม่อีกครั้ง")
            return
        # Duplicate by image or QR ref is known before the AI call, so it costs nothing.
        if dup := find_duplicate(qr_ref or "", image_hash, rows):
            await message.reply(label + duplicate_text(dup))
            return
        names = list(cats)  # read every time so new Categories apply at once
        try:
            small, small_mime = await asyncio.to_thread(shrink_image, data), "image/jpeg"
        except Exception:  # Pillow can't open it (e.g. HEIC without a plugin): send it as it came
            small, small_mime = data, mime
        today = bangkok_today(datetime.now(timezone.utc))
        try:
            draft = await asyncio.to_thread(read_with_retry, lambda: ask_ai(small, small_mime, names), today=today)
        except NotAReceipt:
            await message.reply(label + "ไม่พบสลิปในรูปนี้")
            return
    category = remembered_category(draft.merchant, memory, cats) or resolve_category(draft.category, cats)
    draft = replace(draft, category=category, ref_no=qr_ref or draft.ref_no)
    if dup := find_duplicate(draft.ref_no, "", rows):
        await message.reply(label + duplicate_text(dup))
        return
    if match := find_pair(draft, drafts=[v.draft for v in OPEN_DRAFTS.values()], rows=rows):
        kind, other = match
        where = "ร่างที่ยังไม่ยืนยัน" if kind == "draft" else "รายการที่บันทึกแล้ว"
        name = other.merchant if kind == "draft" else other["merchant"]
        sent = await message.reply(
            f"{label}รูปนี้น่าจะเป็นการซื้อครั้งเดียวกับ{where} ({name or '-'} · {draft.amount:,.2f} บาท) "
            "รวมเป็นรายการเดียวไหม?",
            view=PairView(message, draft, path, image_hash, names, match, label))
        LIVE_DRAFTS.add(sent.id)
        return
    await show_draft(message, draft, path, image_hash, names, label)


@client.event
async def on_interaction(interaction: discord.Interaction):
    # Draft buttons whose Draft was lost in a restart: nothing else answers them, so say so.
    custom_id = (interaction.data or {}).get("custom_id", "")
    if (interaction.type == discord.InteractionType.component and custom_id.startswith("draft:")
            and interaction.message and interaction.message.id not in LIVE_DRAFTS):
        await interaction.response.edit_message(content="ร่างนี้หมดอายุแล้ว (บอทรีสตาร์ต) ส่งรูปใหม่อีกครั้ง", view=None)


@tree.command(name="today", description="สรุปรายจ่ายวันนี้แยกตามหมวด")
async def today_cmd(interaction: discord.Interaction):
    if interaction.user.id != OWNER_ID:
        await interaction.response.send_message("ใช้ได้เฉพาะเจ้าของ", ephemeral=True)
        return
    await interaction.response.defer()
    try:
        rows, cats = await asyncio.gather(asyncio.to_thread(db.rows), asyncio.to_thread(db.categories))
    except Exception as e:
        print(f"error: reading Supabase failed: {e}")
        await interaction.followup.send(f"❌ {DB_DOWN}")
        return
    day = bangkok_today(datetime.now(timezone.utc))
    totals = summarize(transactions_from_rows(rows), cats, day, day)
    lines = [f"{c}: {v:,.2f}" for c, v in sorted(totals.items(), key=lambda kv: -kv[1])]
    total = sum(totals.values())
    await interaction.followup.send(
        f"**รายจ่าย {day:%Y-%m-%d}**\n" + ("\n".join(lines) or "ยังไม่มีรายการ") + f"\n**รวม {total:,.2f} บาท**"
    )


if __name__ == "__main__":
    db = Store()
    client.run(os.environ["DISCORD_TOKEN"])
