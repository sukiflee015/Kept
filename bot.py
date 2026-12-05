"""Discord bot: thin adapters around slipbot.ledger (Discord, OpenRouter, Google Sheets)."""

import asyncio
import base64
import json
import os
from datetime import datetime, timezone
from pathlib import Path

import discord
import gspread
from discord import app_commands
from dotenv import load_dotenv
from gspread.utils import DateTimeOption, ValueRenderOption
from openai import OpenAI

from slipbot.ledger import COLUMNS, bangkok_today, confirm, parse_ai_reply, summarize, transactions_from_rows

load_dotenv()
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
        gc = gspread.service_account_from_dict(json.loads(os.environ["GOOGLE_SERVICE_ACCOUNT_JSON"]))
        book = gc.open_by_key(os.environ["SHEET_ID"])
        self.tx = self._tab(book, "Transactions", COLUMNS)
        self.cat = self._tab(book, "Categories", ["name", "is_expense"])
        if len(self.cat.get_all_values()) <= 1:
            self.cat.append_rows([[n, e] for n, e in DEFAULT_CATEGORIES], value_input_option="USER_ENTERED")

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


def draft_embed(d):
    e = discord.Embed(title=f"{d.merchant or '(ไม่ทราบร้าน)'} · {d.amount:,.2f} บาท", color=discord.Color.blurple())
    e.add_field(name="วันที่", value=f"{d.date:%Y-%m-%d} {d.time or ''}".strip())
    e.add_field(name="หมวด", value=d.category or "-")
    e.add_field(name="ช่องทาง", value=d.payment_method or "-")
    e.set_footer(text=f"{d.doc_type} · confidence {d.confidence:.2f} · ref {d.ref_no or '-'}")
    return e


class DraftView(discord.ui.View):
    def __init__(self, draft, image_path):
        super().__init__(timeout=None)  # a Draft lives until confirmed or the bot restarts
        self.draft, self.image_path = draft, image_path

    @discord.ui.button(label="ยืนยัน", style=discord.ButtonStyle.success)
    async def confirm_button(self, interaction: discord.Interaction, _):
        await interaction.response.defer()
        await asyncio.to_thread(
            confirm, self.draft, sheet, user_id=str(interaction.user.id),
            image_path=str(self.image_path), now=datetime.now(timezone.utc),
        )
        self.stop()
        await interaction.edit_original_response(content="✅ บันทึกแล้ว", view=None)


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
    async with message.channel.typing():
        cats = list((await asyncio.to_thread(sheet.categories)).keys())
        try:
            draft = await asyncio.to_thread(read_slip, data, att.content_type, cats)
        except ValueError:
            await message.reply("อ่านสลิปไม่ได้ ลองส่งใหม่อีกครั้ง")
            return
    await message.reply(embed=draft_embed(draft), view=DraftView(draft, path))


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
