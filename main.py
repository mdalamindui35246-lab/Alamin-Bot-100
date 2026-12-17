import asyncio
import importlib
import logging
import os

from aiohttp import web
from aiogram import Bot, Dispatcher
from aiogram.types import BotCommand, BotCommandScopeChat, ErrorEvent

from config import config
from admin import admin_log
from db import db, rename_old_combos, seed_default_products


MODULES = (
    "moderation", "service", "publisher", "autopost", "promo", "footer", "panel", "welcome", "tools",
    "upload_wizard", "catalog", "feedback", "about", "faq", "commerce", "ai", "admin_menu", "shop_extra", "autopay",
)


async def health(request):
    try:
        db.execute("SELECT 1 FROM settings LIMIT 1")
    except Exception:
        return web.Response(status=503, text="DB ERROR")
    return web.Response(text="OK")


async def start_web_server(bot):
    # কিছু হোস্টিং Web Service-এর জন্য HTTP port চায়; এটি ২৪/৭ uptime নিশ্চিত করে না।
    app = web.Application()
    app.router.add_get("/", lambda request: web.Response(text="OK"))
    app.router.add_get("/health", health)
    from autopay import webhook
    app.router.add_post("/sms/{key}", webhook(bot))
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", int(os.getenv("PORT") or 10000)).start()
    return runner


async def supervise(name: str, job, bot: Bot):
    """ব্যাকগ্রাউন্ড কাজ কোনো কারণে থেমে গেলে লগ করে আবার চালু করে।"""
    while True:
        try:
            await job(bot)
            return
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logging.exception("ব্যাকগ্রাউন্ড কাজ থেমে গেছে: %s", name)
            await admin_log(bot, f"⚠️ {name}: {type(e).__name__}: {e}\n৩০ সেকেন্ড পর আবার চালু হবে।")
            await asyncio.sleep(30)


async def main():
    logging.basicConfig(level=logging.INFO)
    seed_default_products()  # প্রথমবার: ৩টি কম্বো প্যাক নিজে থেকে যোগ হয়
    rename_old_combos()
    bot, dp = Bot(config.bot_token), Dispatcher()
    runner = await start_web_server(bot)
    modules = [importlib.import_module(name) for name in MODULES]
    modules.sort(key=lambda m: getattr(m, "PRIORITY", 50))
    tasks = []
    for module in modules:
        dp.include_router(module.router)
        if hasattr(module, "background"):  # ঐচ্ছিক ব্যাকগ্রাউন্ড কাজ
            tasks.append(asyncio.create_task(supervise(module.__name__, module.background, bot)))

    @dp.errors()
    async def on_error(event: ErrorEvent):
        logging.error("হ্যান্ডলার ত্রুটি", exc_info=event.exception)
        await admin_log(bot, f"⚠️ ত্রুটি: {type(event.exception).__name__}: {event.exception}")

    try:
        me = await bot.get_me()  # টোকেন ভুল হলে এখানেই পরিষ্কার ত্রুটি
        logging.info("বট চালু: @%s", me.username)
        await bot.delete_webhook(drop_pending_updates=False)  # আগে ওয়েবহুক থাকলে পোলিং আটকায়
        await bot.set_my_commands([BotCommand(command=c, description=d) for c, d in (
            ("start", "Max / মেনু"), ("max", "Max Shop"), ("contact", "WhatsApp যোগাযোগ"), ("shop_help", "Admin Shop Help"), ("search", "কন্টেন্ট খুঁজুন"), ("feedback", "মতামত পাঠান"),
            ("ask", "এআইকে প্রশ্ন"), ("faq", "প্রশ্নোত্তর"), ("rules", "নিয়ম"),
            ("preset_search", "Preset খুঁজুন"), ("txid", "Transaction ID জমা"),
            ("download", "কেনা Preset ডাউনলোড"), ("password", "ZIP পাসওয়ার্ড আবার"), ("support", "Support Ticket"),
            ("referral", "Referral Link"), ("promotions", "Promotion Settings"),
            ("about", "বট সম্পর্কে"), ("myid", "আমার আইডি"))])
        try:  # অ্যাডমিনের মেনু: সাধারণ কমান্ডের ওপরে অ্যাডমিন ফাইল
            await bot.set_my_commands(
                [BotCommand(command=c, description=d) for c, d in (
                    ("admin", "বোতাম মেনু"), ("files", "📁 প্রিসেট ফাইল দেখুন/মুছুন"), ("panel", "অ্যাডমিন প্যানেল"),
                    ("presets", "সব পণ্য"), ("shop_payments", "অপেক্ষমাণ পেমেন্ট"),
                    ("shop_help", "Admin কমান্ড"), ("max", "Max Shop"), ("start", "মেনু"))],
                scope=BotCommandScopeChat(chat_id=config.admin_id))
        except Exception:
            logging.warning("অ্যাডমিন মেনু বসানো যায়নি; আগে বটে /start দিন")
        await admin_log(bot, f"✅ বট চালু হয়েছে (@{me.username})। মেনু: /panel · পরীক্ষা: /check")
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        for task in tasks:
            task.cancel()
        await runner.cleanup()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
