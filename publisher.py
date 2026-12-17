"""যেকোনো মেসেজ (ছবি, ভিডিও, ফাইল, পোল) চ্যানেলে এখনই বা পরে পোস্ট। অটো-ফুটারসহ।"""
import asyncio
import json
import logging
import time
from datetime import datetime

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command, CommandObject
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message, MessageEntity

from admin import admin_log
from config import config
from db import db
from filters import add_footer
from footer import footer_text
import post_buttons

TEXT_LIMIT, CAPTION_LIMIT = 4096, 1024  # টেলিগ্রামের সীমা
router = Router()
router.message.filter(F.from_user.id == config.admin_id, F.chat.type == "private")


def keyboard(button: str):
    if not button:
        return None
    name, url = button.split(" - ", 1)
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text=name.strip(), url=url.strip())]])


def describe(message: Message):
    """মেসেজের ধরন, লেখা ও এন্টিটি (বোল্ড/লিংক) ফেরত দেয়, যাতে ফুটার বসানো যায়।"""
    def dump(entities):
        return json.dumps([e.model_dump(exclude_none=True) for e in entities or []])
    if message.text:
        return "text", message.text, dump(message.entities)
    if (message.photo or message.video or message.document or message.animation
            or message.audio or message.voice):
        return "media", message.caption or "", dump(message.caption_entities)
    return "plain", "", "[]"  # স্টিকার, পোল ইত্যাদিতে ক্যাপশন বসে না


def load_entities(raw: str):
    try:
        return [MessageEntity.model_validate(d) for d in json.loads(raw or "[]")] or None
    except (ValueError, TypeError):
        return None


async def send_item(bot: Bot, from_chat: int, msg_id: int, button: str, kind: str,
                    body: str, entities: str, use_footer: bool, chat=None) -> bool:
    """চ্যানেলে পাঠায়। ফুটার চাওয়া হলেও লেখা বেশি লম্বা হলে True ফেরত দেয় (ফুটার বসেনি)।"""
    chat = chat or config.channel_id  # ডিফল্ট চ্যানেল; প্রিসেট-পোস্ট গ্রুপেও পাঠায়
    markup = await post_buttons.markup(bot, button)
    footer = footer_text() if use_footer else ""
    ents = load_entities(entities)
    if kind == "text":
        text = add_footer(body, footer, TEXT_LIMIT)
        await bot.send_message(chat, text if text is not None else body,
                               entities=ents, parse_mode=None, reply_markup=markup)
        return bool(footer) and text is None
    if kind == "media" and footer:
        caption = add_footer(body, footer, CAPTION_LIMIT)
        if caption is not None:
            await bot.copy_message(chat, from_chat, msg_id, caption=caption,
                                   caption_entities=ents, parse_mode=None, reply_markup=markup)
            return False
        await bot.copy_message(chat, from_chat, msg_id, reply_markup=markup)
        return True
    await bot.copy_message(chat, from_chat, msg_id, reply_markup=markup)
    return False


@router.message(Command("post"), F.reply_to_message)
async def post(message: Message, command: CommandObject, bot: Bot):
    # /post [YYYY-MM-DD HH:MM [REPEAT_MINUTES]] [nofooter] [| বোতাম - https://link]
    head, _, button = (command.args or "").partition("|")
    button, tokens = button.strip(), head.split()
    use_footer = "nofooter" not in tokens
    parts = [t for t in tokens if t != "nofooter"]
    try:
        if button and not button.partition(" - ")[2].strip().startswith("https://"):
            raise ValueError
        if not config.channel_id or len(parts) not in (0, 2, 3):
            raise ValueError
        when, every = time.time(), 0
        if parts:
            when = datetime.strptime(" ".join(parts[:2]), "%Y-%m-%d %H:%M").replace(
                tzinfo=config.tz).timestamp()
            every = int(parts[2]) if len(parts) == 3 else 0
            if when <= time.time() or every < 0:
                raise ValueError
    except ValueError:
        return await message.answer(
            "ব্যবহার: /post [2026-12-20 18:00 [1440]] [nofooter] [| বোতাম - https://link]\n"
            "CHANNEL_ID সেট থাকতে হবে।")
    source = message.reply_to_message
    kind, body, entities = describe(source)
    if not parts:
        try:
            skipped = await send_item(bot, message.chat.id, source.message_id, button, kind,
                                      body, entities, use_footer)
        except TelegramAPIError as e:
            return await message.answer(f"❌ পোস্ট হয়নি: {e}")
        return await message.answer("✅ পোস্ট হয়েছে।" + (
            "\n⚠️ লেখা বেশি লম্বা, তাই ফুটার বসেনি।" if skipped else ""))
    cur = db.execute(
        "INSERT INTO queue(send_at,every_min,from_chat,msg_id,button,kind,body,entities,footer) "
        "VALUES(?,?,?,?,?,?,?,?,?)",
        (when, every, message.chat.id, source.message_id, button, kind, body, entities,
         int(use_footer)))
    await message.answer(f"শিডিউল হয়েছে, আইডি {cur.lastrowid}। মূল মেসেজটি মুছবেন না।")


@router.message(Command("queue"))
async def show_queue(message: Message):
    rows = db.execute("SELECT id,send_at,every_min,kind,footer FROM queue ORDER BY send_at LIMIT 20")
    await message.answer("\n".join(
        f"#{i} {datetime.fromtimestamp(t, config.tz):%m-%d %H:%M} /{e}m {k}"
        f"{'' if f else ' · ফুটার বন্ধ'}" for i, t, e, k, f in rows) or "খালি।")


@router.message(Command("cancel"))
async def cancel(message: Message, command: CommandObject):
    cur = db.execute("DELETE FROM queue WHERE id=?", (command.args,))
    await message.answer("বাতিল হয়েছে।" if cur.rowcount else "আইডি পাওয়া যায়নি।")


async def background(bot: Bot):
    while True:
        now = time.time()
        rows = db.execute(
            "SELECT id,send_at,every_min,from_chat,msg_id,button,kind,body,entities,footer "
            "FROM queue WHERE send_at<=?", (now,)).fetchall()
        for pid, send_at, every, chat, msg, button, kind, body, entities, use_footer in rows:
            try:
                if await send_item(bot, chat, msg, button, kind, body, entities, use_footer):
                    await admin_log(bot, f"ℹ️ পোস্ট #{pid}: লেখা বেশি লম্বা, ফুটার বসেনি।")
            except Exception as e:
                logging.exception("পোস্ট ব্যর্থ")
                await admin_log(bot, f"পোস্ট #{pid} ব্যর্থ, বাতিল করা হলো: {e}")
                every = 0
            if every:
                send_at += every * 60 * (int((now - send_at) // (every * 60)) + 1)
                db.execute("UPDATE queue SET send_at=? WHERE id=?", (send_at, pid))
            else:
                db.execute("DELETE FROM queue WHERE id=?", (pid,))
        await asyncio.sleep(20)
