"""পয়েন্ট ডিসকাউন্ট, অর্ডার অটো-এক্সপায়ার ও দৈনিক অটো-ব্যাকআপ।"""
import asyncio
import csv
import io
import logging
import sqlite3
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

from aiogram import F, Router, Bot
from aiogram.types import CallbackQuery, FSInputFile, BufferedInputFile

import order_rules
import commerce
from config import config
from db import db, get_setting, set_setting

router = Router()
router.callback_query.filter(F.message.chat.type == "private")


@router.callback_query(F.data.startswith("shop:points:"))
async def pay_with_points(query: CallbackQuery):
    await query.answer()
    try:
        oid = int(query.data.rsplit(":", 1)[1])
    except ValueError:
        return
    used = order_rules.use_points(db, oid, query.from_user.id)
    if not used:
        return await query.message.answer("এই অর্ডারে পয়েন্ট ব্যবহার করা যাবে না।")
    amount = db.execute("SELECT amount FROM shop_orders WHERE id=?", (oid,)).fetchone()[0]
    await query.message.answer(f"🏆 {used} পয়েন্ট ব্যবহার হয়েছে। এখন দিতে হবে ৳{amount:,.0f}।\n"
                               "ওপরের বোতাম থেকে পেমেন্ট মাধ্যম বেছে নিন।")


ADMIN = F.from_user.id == config.admin_id


@router.callback_query(F.data.startswith("pay:"), ADMIN)
async def decide_payment(query: CallbackQuery, bot: Bot):
    await query.answer()
    _, action, pay_id = query.data.split(":")
    shim = SimpleNamespace(from_user=query.from_user, answer=query.message.answer)
    handler = commerce.approve_payment if action == "ok" else commerce.reject_payment
    await handler(shim, SimpleNamespace(args=pay_id), bot)


@router.callback_query(F.data == "rep:show", ADMIN)
async def show_report(query: CallbackQuery):
    await query.answer()
    await query.message.answer(order_rules.report(db))


def _safe(value):
    """Excel-এ ফর্মুলা হিসেবে চালু হওয়া ঠেকায়।"""
    text = str(value)
    return "'" + text if text.startswith(("=", "+", "-", "@")) else text


@router.callback_query(F.data == "rep:csv", ADMIN)
async def export_csv(query: CallbackQuery):
    await query.answer()
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["order", "user_id", "product", "amount", "status", "payment", "created"])
    for row in db.execute("SELECT o.order_code,o.user_id,p.name,o.amount,o.status,o.payment_status,"
                          "datetime(o.created,'unixepoch','+6 hours') FROM shop_orders o "
                          "JOIN shop_products p ON p.id=o.product_id ORDER BY o.id"):
        writer.writerow([_safe(v) for v in row])
    await query.message.answer_document(BufferedInputFile(out.getvalue().encode("utf-8-sig"), "orders.csv"))


async def send_backup(bot: Bot):
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / f"backup-{time.strftime('%Y%m%d')}.db"
        copy = sqlite3.connect(path)
        try:
            db.backup(copy)
        finally:
            copy.close()
        await bot.send_document(config.admin_id, FSInputFile(path),
                                caption="💾 দৈনিক ব্যাকআপ। ফিরিয়ে আনতে ফাইলটি /restore ক্যাপশনে পাঠান।")


async def background(bot: Bot):
    while True:
        order_rules.expire(db)
        for oid, uid, code in order_rules.to_remind(db):
            db.execute("INSERT INTO shop_order_events(order_id,event,created) VALUES(?,'reminded',?)", (oid, time.time()))
            try:
                await bot.send_message(uid, f"⏳ Order {code}-এর পেমেন্ট বাকি আছে। টাকা পাঠিয়ে থাকলে /txid দিয়ে ID জমা দিন।")
            except Exception:
                logging.info("রিমাইন্ডার পাঠানো যায়নি: %s", code)
        if time.time() - float(get_setting("last_backup", 0)) >= 86400:
            try:
                await send_backup(bot)
                set_setting("last_backup", str(time.time()))
            except Exception:
                logging.exception("অটো-ব্যাকআপ পাঠানো যায়নি")
        await asyncio.sleep(600)
