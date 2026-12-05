"""Discord bot: thin adapters around slipbot.ledger (Discord, OpenRouter, Google Sheets)."""

import asyncio
import base64
import hashlib
import io
import json
import os
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

import discord
import gspread
from discord import app_commands
from dotenv import load_dotenv
from gspread.utils import DateTimeOption, ValueRenderOption
from openai import OpenAI
from PIL import Image

from slipbot.ledger import (
    COLUMNS, bangkok_today, confirm, edit_draft, find_duplicate, learn_category, parse_ai_reply, ref_from_qr,
    remembered_category, resolve_category, sheet_date, summarize, transactions_from_rows,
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
DEFAULT_CATEGORIES = [
    ("อาหาร", True), ("เดินทาง", True), ("ช้อปปิ้ง", True), ("บิล/ค่าน้ำไฟ", True),
    ("สุขภาพ", True), ("อื่น ๆ", True), ("โอนภายใน", False), ("รายรับ", False),
]
# Written with USER_ENTERED so amounts stay numbers for pivots; these columns must stay
# text or Sheets turns long digit strings (ref_no, Discord ids, hex ids like "1e234567") into numbers.
TEXT_COLUMNS = {"id", "ref_no", "user_id", "image_path", "image_hash"}

ai = OpenAI(base_url="https://openrouter.ai/api/v1", api_key=os.environ["OPENROUTER_API_KEY"])


class Sheet:
    def __init__(self):
        # Railway: the key's JSON text in the env var. Local: a path to the downloaded key file also works.
        key = os.environ["GOOGLE_SERVICE_ACCOUNT_JSON"].strip()
        info = json.loads(key if key.startswith("{") else Path(key).expanduser().read_text())
        gc = gspread.service_account_from_dict(info)
        book = gc.open_by_key(os.environ["SHEET_ID"])
        self.tx = self._tab(book, "Transactions", COLUMNS)
        self.cat = self._tab(book, "Categories", ["name", "is_expense"])
        if len(self.cat.get_all_values()) <= 1:
            self.cat.append_rows([[n, e] for n, e in DEFAULT_CATEGORIES], value_input_option="USER_ENTERED")
        self.memory = self._tab(book, "MerchantMap", ["merchant", "category", "updated_at"])

    @staticmethod
    def _tab(book, title, header):
        try:
            return book.worksheet(title)
        except gspread.WorksheetNotFound:
            ws = book.add_worksheet(title, rows=1000, cols=len(header))
            ws.append_row(header)
            return ws

    def append(self, row):
        cells = [f"'{v}" if c in TEXT_COLUMNS and v else v for c, v in zip(COLUMNS, row)]
        self.tx.append_row(cells, value_input_option="USER_ENTERED")

    def rows(self):
        return self.tx.get_all_values(
            value_render_option=ValueRenderOption.unformatted,
            date_time_render_option=DateTimeOption.serial_number,
        )[1:]

    def categories(self):
        return {r[0]: str(r[1]).upper() in ("TRUE", "1") for r in self.cat.get_all_values(
            value_render_option=ValueRenderOption.unformatted)[1:] if r and r[0]}

    def memory_rows(self):
        return self.memory.get_all_values()[1:]

    def remember(self, action):
        """Carry out a learn_category() result on the MerchantMap tab."""
        if action is None:
            return
        kind, index, row = action
        if kind == "append":
            self.memory.append_row(row, value_input_option="RAW")
        else:  # index counts data rows; +2 for the header row and 1-based sheet rows
            self.memory.update([row], f"A{index + 2}:C{index + 2}", value_input_option="RAW")


def read_slip(image: bytes, mime: str, categories: list[str]):
    prompt = (
        "อ่านสลิป/ใบเสร็จในรูป แล้วตอบเป็น JSON เท่านั้น มีคีย์: doc_type, date (YYYY-MM-DD ตามที่พิมพ์บนสลิป), "
        "time (HH:MM), merchant (ชื่อร้านมาตรฐาน ตัดชื่อสาขา; สลิปโอนใช้ชื่อผู้รับ), amount (ตัวเลข), "
        f"category (เลือกจาก: {', '.join(categories)}), ref_no, payment_method, confidence (0-1)"
    )
    url = f"data:{mime};base64,{base64.b64encode(image).decode()}"
    r = ai.chat.completions.create(
        model=MODEL,
        response_format={"type": "json_object"},
        messages=[{"role": "user", "content": [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": url}},
        ]}],
    )
    return parse_ai_reply(r.choices[0].message.content)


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
        when = sheet_date(row["date"])
    except (ValueError, TypeError):  # a hand-edited date cell
        when = row.get("date") or "?"
    return (f"🚫 รายการซ้ำ ไม่ได้บันทึก: บันทึกไปแล้วเมื่อ {when} · {row.get('merchant') or '-'} · "
            f"{row.get('amount')} บาท (ref {row.get('ref_no') or '-'})")


def draft_embed(d):
    color = discord.Color.gold() if d.needs_review else discord.Color.blurple()
    e = discord.Embed(title=f"{d.merchant or '(ไม่ทราบร้าน)'} · {d.amount:,.2f} บาท", color=color)
    if d.needs_review:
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

    @discord.ui.select(placeholder="เปลี่ยนหมวด", custom_id="draft:category", row=0)
    async def category_select(self, interaction: discord.Interaction, select: discord.ui.Select):
        self.draft = replace(self.draft, category=select.values[0])
        for o in select.options:
            o.default = o.label == self.draft.category
        await interaction.response.edit_message(embed=draft_embed(self.draft), view=self)

    @discord.ui.button(label="ยืนยัน", style=discord.ButtonStyle.success, custom_id="draft:confirm", row=1)
    async def confirm_button(self, interaction: discord.Interaction, _):
        await interaction.response.defer()
        # Check again at confirm time: the same slip may have been confirmed from another Draft meanwhile.
        dup = find_duplicate(self.draft.ref_no, self.image_hash, await asyncio.to_thread(sheet.rows))
        if dup:
            self._close(interaction)
            await interaction.edit_original_response(content=duplicate_text(dup), embed=None, view=None)
            return
        now = datetime.now(timezone.utc)
        await asyncio.to_thread(
            confirm, self.draft, sheet, user_id=str(interaction.user.id),
            image_path=str(self.image_path), image_hash=self.image_hash, now=now,
        )
        try:
            action = learn_category(await asyncio.to_thread(sheet.memory_rows), self.draft.merchant,
                                    proposed=self.proposed_category, chosen=self.draft.category, now=now)
            await asyncio.to_thread(sheet.remember, action)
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


intents = discord.Intents.default()
intents.message_content = True
client = discord.Client(intents=intents)
tree = app_commands.CommandTree(client)
sheet: Sheet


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
    images = [a for a in message.attachments if (a.content_type or "").startswith("image/")]
    if not images:
        return
    att = images[0]  # ponytail: first image only; one Draft per image is ticket 06
    data = await att.read()
    path = DATA_DIR / "images" / f"{message.id}_{att.filename}"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    image_hash = hashlib.sha256(data).hexdigest()
    qr_ref = ref_from_qr(read_qr_codes(data))
    async with message.channel.typing():
        rows, cats, memory = await asyncio.gather(
            asyncio.to_thread(sheet.rows), asyncio.to_thread(sheet.categories), asyncio.to_thread(sheet.memory_rows))
        # Duplicate by image or QR ref is known before the AI call, so it costs nothing.
        if dup := find_duplicate(qr_ref or "", image_hash, rows):
            await message.reply(duplicate_text(dup))
            return
        names = list(cats)  # read every time so new Categories apply at once
        try:
            draft = await asyncio.to_thread(read_slip, data, att.content_type, names)
        except ValueError:
            await message.reply("อ่านสลิปไม่ได้ ลองส่งใหม่อีกครั้ง")
            return
    category = remembered_category(draft.merchant, memory, cats) or resolve_category(draft.category, cats)
    draft = replace(draft, category=category, ref_no=qr_ref or draft.ref_no)
    if dup := find_duplicate(draft.ref_no, "", rows):
        await message.reply(duplicate_text(dup))
        return
    sent = await message.reply(embed=draft_embed(draft), view=DraftView(draft, path, image_hash, names))
    LIVE_DRAFTS.add(sent.id)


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
    rows, cats = await asyncio.gather(asyncio.to_thread(sheet.rows), asyncio.to_thread(sheet.categories))
    day = bangkok_today(datetime.now(timezone.utc))
    totals = summarize(transactions_from_rows(rows), cats, day, day)
    lines = [f"{c}: {v:,.2f}" for c, v in sorted(totals.items(), key=lambda kv: -kv[1])]
    total = sum(totals.values())
    await interaction.followup.send(
        f"**รายจ่าย {day:%Y-%m-%d}**\n" + ("\n".join(lines) or "ยังไม่มีรายการ") + f"\n**รวม {total:,.2f} บาท**"
    )


if __name__ == "__main__":
    sheet = Sheet()
    client.run(os.environ["DISCORD_TOKEN"])
