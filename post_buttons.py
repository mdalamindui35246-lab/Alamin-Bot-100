"""চ্যানেল/গ্রুপের পোস্টের নিচের ৫টি বোতাম।"""
import logging
import os
import re

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from config import config
from db import get_setting


def whatsapp_link() -> str:
    digits = re.sub(r"\D", "", os.getenv("ADMIN_WHATSAPP") or "01752734229")
    if digits.startswith("0"):
        digits = "88" + digits[1:]
    return f"https://wa.me/{digits}" if digits else ""


async def _chat_link(bot, env: str, chat) -> str:
    link = (os.getenv(env) or "").strip()
    if not link and env == "TELEGRAM_GROUP_LINK":
        link = "https://t.me/Max_editor_group"
    if link.startswith("https://"):
        return link
    if not chat:
        return ""
    try:
        info = await bot.get_chat(chat)
        if info.username:
            return f"https://t.me/{info.username}"
        return info.invite_link or ""
    except Exception as exc:  # বট ওই চ্যাটে না থাকলে বোতামটি বাদ যায়
        logging.warning("%s লিংক পাওয়া যায়নি: %s", env, exc)
        return ""


async def markup(bot, custom: str = "", start: str = "shop"):
    """custom: 'নাম - https://লিংক' (থাকলে ওপরে আলাদা সারিতে বসে)।"""
    try:
        bot_link = f"https://t.me/{(await bot.get_me()).username}"
    except Exception as exc:
        logging.warning("বটের ইউজারনেম পাওয়া যায়নি: %s", exc)
        bot_link = ""
    wa = whatsapp_link()
    group = await _chat_link(bot, "TELEGRAM_GROUP_LINK", get_setting("group_id") or config.group_id)
    channel = await _chat_link(bot, "TELEGRAM_CHANNEL_LINK", config.channel_id)
    rows = []
    if custom and " - " in custom:
        name, url = (x.strip() for x in custom.split(" - ", 1))
        if url != wa:  # WhatsApp বোতাম আগেই আছে
            rows.append([InlineKeyboardButton(text=name, url=url)])

    def add(*pairs):
        row = [InlineKeyboardButton(text=t, url=u) for t, u in pairs if u]
        if row:
            rows.append(row)

    add(("🛒 ORDER NOW", f"{bot_link}?start={start}" if bot_link else wa))
    add(("🤖 TELEGRAM BOT", bot_link), ("📲 WHATSAPP", wa))
    add(("👥 TELEGRAM GROUP", group), ("📢 TELEGRAM CHANNEL", channel))
    return InlineKeyboardMarkup(inline_keyboard=rows) if rows else None
