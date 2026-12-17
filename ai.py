"""সেলস সহকারী। এআই উত্তর শুধু Google Gemini (GEMINI_API_KEY) দিয়ে হয়; key না থাকলে লোকাল উত্তর যায়।"""
import logging
from datetime import datetime

from aiogram import F, Router
from aiogram.filters import Command, CommandObject
from aiogram.exceptions import TelegramAPIError
from aiogram.types import Message, MessageReactionUpdated, ReactionTypeEmoji

from ai_brain import get_ai_reply_async, get_reaction_reply
from config import config
from db import db

PRIORITY = 95
router = Router()


def use_quota(message: Message) -> bool:
    """দৈনিক সীমা কেবল স্প্যাম ঠেকানোর জন্য; এটি কোনো পেইড লিমিট নয়।"""
    uid = message.from_user.id
    day = f"{datetime.now(config.tz):%Y-%m-%d}"
    row = db.execute("SELECT n FROM ai_usage WHERE user_id=? AND day=?", (uid, day)).fetchone()
    if row and row[0] >= config.ai_limit:
        return False
    db.execute(
        "INSERT INTO ai_usage VALUES(?,?,1) ON CONFLICT(user_id,day) DO UPDATE SET n=n+1",
        (uid, day),
    )
    return True


async def reply_local(message: Message, question: str):
    try:
        await message.react([ReactionTypeEmoji(emoji="👍")])
    except TelegramAPIError as e:
        logging.warning("রিঅ্যাকশন দেওয়া যায়নি: %s", e)
    if not use_quota(message):
        return await message.reply("আজকের প্রশ্নের সীমা শেষ। আগামীকাল আবার প্রশ্ন করতে পারবেন।")
    try:
        answer = await get_ai_reply_async(message.chat.id, question)
        if answer:
            await message.reply(answer[:4000])
    except Exception:
        logging.exception("Local sales assistant error")
        await message.reply("দুঃখিত, এই মুহূর্তে উত্তর দেওয়া যাচ্ছে না। পরে আবার চেষ্টা করুন।")


@router.message(Command("ask"))
async def ask(message: Message, command: CommandObject):
    if not command.args:
        return await message.reply("ব্যবহার: /ask আপনার প্রশ্ন")
    await reply_local(message, command.args)


@router.message(F.chat.type == "private", F.text, ~F.text.startswith("/"))
async def chat(message: Message):
    await reply_local(message, message.text)


@router.message_reaction()
async def sales_reaction(event: MessageReactionUpdated, bot):
    if event.chat.type != "private" or not event.new_reaction:
        return
    reply = get_reaction_reply(event.chat.id)
    if reply:
        await bot.send_message(event.chat.id, reply)
