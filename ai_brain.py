# -*- coding: utf-8 -*-
"""Lightroom preset sales assistant: এআই অংশ শুধু Google Gemini (GEMINI_API_KEY) ব্যবহার করে; key না থাকলে লোকাল উত্তর।"""
from __future__ import annotations

import logging
import os
import re
import time
import threading
from pathlib import Path

from filters import contains_word

BASE_DIR = Path(__file__).resolve().parent
MAX_INPUT_CHARS = 1000
REACTION_COOLDOWN = 60
ADMIN_WHATSAPP = (os.getenv("ADMIN_WHATSAPP") or "01752734229").strip()
_history: dict[int, list[tuple[str, str]]] = {}
_last_reaction: dict[int, float] = {}
_lock = threading.Lock()

_PRICE_RE = re.compile(
    r"দাম|দর(?!কার)|মূল্য|মুল্য|টাকা|প্রাইস|রেট|কত\s*(পড়|লাগ|হবে|করে)|"
    r"price|cost|how much|\brate\b|\bdam\b|\bdaam\b|\btaka\b|\bkoto\b|\bpricing\b|discount|payment",
    re.IGNORECASE,
)


def _wa_number() -> str:
    """অ্যাডমিনের নম্বরটি কাস্টমারকে দেখানোর উপযোগী করে ফেরত দেয়।"""
    digits = re.sub(r"\D", "", ADMIN_WHATSAPP)
    if digits.startswith("880"):
        return "0" + digits[3:]
    return digits


def _wa_link() -> str:
    digits = re.sub(r"\D", "", ADMIN_WHATSAPP)
    if digits.startswith("0"):
        digits = "880" + digits[1:]
    return "https://wa.me/" + digits if digits else ""


_CONTACT_RE = re.compile(
    r"নিজের?\s*(?:ফোন|মোবাইল|হোয়াটসঅ্যাপ|হোয়াটসঅ্যাপ)|"
    r"(?:ফোন|মোবাইল|হোয়াটসঅ্যাপ|হোয়াটসঅ্যাপ|whatsapp|যোগাযোগ|contact)\s*(?:নম্বর|নাম্বার|number|করব|করতে)|"
    r"(?:নম্বর|নাম্বার)\s*(?:দিন|দাও|দিবেন|পাব|কী|কি|টা|number)|"
    r"\b(?:phone number|mobile number|whatsapp number|contact number|your number)\b|"
    r"\b(?:phone|mobile|whatsapp|contact)\b|"
    # SMS / কল / নাম্বার চাইলেও একই WhatsApp নম্বর দেওয়া হবে
    r"\b(?:sms|text me|call me|call)\b|এস\s?এম\s?এস|টেক্সট|ফোন|কল\s*(?:করব|করতে|দিব|দিতে|করি)|"
    r"(?:আপনার|তোমার|তোমাদের|আপনাদের|ওনার|উনার|অ্যাডমিনের|এডমিনের|মালিকের|ম্যাক্সের|admin|owner|apnar|tomar|apnader)\s*(?:নম্বর|নাম্বার|নাম্বারটা|নম্বরটা|number|nombor|nambar|no\b)|"
    r"(?:নম্বর|নাম্বার|nambar|number)\s*(?:টা)?\s*(?:দাও|দেন|দেও|পাঠান|পাঠাও|লাগবে|চাই|dao|den|din|chai)|"
    r"^\s*(?:নম্বর|নাম্বার|number|nambar)\s*[?؟]?\s*$", re.IGNORECASE,
)


_IDENTITY_TERMS = r"(?:মানুষ|মানুষ|manush|human|person|robot|রোবট|বট|bot|এআই|এ\s?আই|ai|chatgpt|real)"
_IDENTITY_RE = re.compile(
    r"(?:আপনি|তুমি|আপনারা|তুই|apni|tumi|you|u|r u|are you|this is)\s*(?:কি|কী|ki|a|an|just a)?\s*(?:একজন|একটা|একটি|কোনো|কোন)?\s*" + _IDENTITY_TERMS + r"|"
    + _IDENTITY_TERMS + r"\s*(?:নাকি|না কি|naki|or)\s*" + _IDENTITY_TERMS + r"|"
    r"(?:মানুষ|মানুষ|human|real person)\s*(?:নাকি|না কি|naki|or|কি|কী)\s*(?:বট|রোবট|এআই|bot|ai|robot|machine)|"
    r"talking to a (?:bot|human|person|robot)|মানুষের সাথে কথা|সত্যিকারের মানুষ|আসল মানুষ|আসলেই মানুষ", re.IGNORECASE,
)


_AI_LABEL_RE = re.compile(
    r"(আমি\s+Max|I(?:'|’)?m\s+Max|I\s+am\s+Max)\s*,?\s*(?:একটি|একজন|এক জন|an?)?\s*"
    r"(?:AI|A\.I\.|এআই|এ\s?আই|কৃত্রিম\s+বুদ্ধিমত্তা(?:র)?)\s*(?:সহকারী|অ্যাসিস্ট্যান্ট|assistant|বট|bot)?",
    re.IGNORECASE,
)


def strip_ai_label(answer: str) -> str:
    """Gemini নিজে থেকে 'আমি Max, একটি AI সহকারী' বললে ওই অংশ বাদ দেয় (কেউ সরাসরি জিজ্ঞেস করলে identity_message() আলাদাভাবে সত্যি বলে)।"""
    return _AI_LABEL_RE.sub(r"\1", answer or "")


def is_identity_question(text: str) -> bool:
    return bool(_IDENTITY_RE.search(text or ""))


def identity_message() -> str:
    link = _wa_link()
    return ("আমি Max, এই Lightroom Preset Shop-এর একটি এআই সহকারী, মানুষ নই। "
            "প্রিসেট নিয়ে প্রশ্নের উত্তর দিতে পারি। দাম বা অর্ডার নিশ্চিত করতে চাইলে সরাসরি অ্যাডমিনকে মেসেজ করুন"
            + (f": {link}" if link else "।"))


def is_contact_question(text: str) -> bool:
    return bool(_CONTACT_RE.search(text or ""))


def contact_message() -> str:
    number = _wa_number()
    link = _wa_link()
    if number:
        return f"অ্যাডমিনের নম্বর (WhatsApp): {number}\nSMS/কল নয়, WhatsApp-এ মেসেজ করলে দ্রুত উত্তর পাবেন।" + (f"\n{link}" if link else "")
    return "অ্যাডমিনের যোগাযোগের নম্বর এখনো সেট করা হয়নি।"


def _price_lines() -> str:
    from db import db
    """অ্যাডমিন যে দাম দিয়েছেন, শুধু সেটাই (ডাটাবেস থেকে)।"""
    rows = db.execute("SELECT name,price,is_free FROM shop_products WHERE active=1 AND (is_free=1 OR price>0) "
                      "ORDER BY id LIMIT 30").fetchall()
    return "\n".join(f"{n} — " + ("ফ্রি" if free else f"৳{p:,.0f}") for n, p, free in rows)


def price_redirect_message() -> str:
    number = _wa_number()
    link = _wa_link()
    prices = _price_lines()
    head = ("আমাদের প্যাকের দাম:\n" + prices + "\n\n") if prices else ""
    if number:
        return head + f"অর্ডার বা পেমেন্টের তথ্য জানতে অ্যাডমিনের WhatsApp নম্বর: {number}" + (f"\nমেসেজ করুন: {link}" if link else "")
    return head + "অর্ডার বা পেমেন্টের তথ্য জানতে অনুগ্রহ করে অ্যাডমিনের সঙ্গে যোগাযোগ করুন।"


def is_price_question(text: str) -> bool:
    return bool(_PRICE_RE.search(text or ""))


def _unfilled(line: str) -> bool:
    """'লেবেল: (উদাহরণ লেখা)' বা 'লেবেল:' ফাঁকা থাকলে সেই লাইন এখনও পূরণ করা হয়নি।"""
    _, sep, value = line.partition(":")
    value = value.strip()
    return bool(sep) and (not value or (value.startswith("(") and value.endswith(")")))


def _product_info(filled_only: bool = False) -> str:
    path = BASE_DIR / "product_info.txt"
    try:
        lines = [line.strip() for line in path.read_text(encoding="utf-8").splitlines()
                 if line.strip() and not line.lstrip().startswith("#")]
    except OSError:
        return ""
    return "\n".join(l for l in lines if not (filled_only and _unfilled(l)))


def _product_answer() -> str:
    info = _product_info()
    if not info:
        return "আমাদের Lightroom preset সম্পর্কে বিস্তারিত তথ্য এখনো যোগ করা হয়নি। অনুগ্রহ করে অ্যাডমিনের সঙ্গে যোগাযোগ করুন।"
    # Keep the answer grounded in the seller-provided product facts.
    facts = []
    for line in info.splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        value = value.strip()
        if not value or any(marker in value.lower() for marker in ("(যেমন", "(মোবাইল", "(সংখ্যা", "(পেমেন্ট", "(সংক্ষেপ", "(থাকলে", "লিখুন")):
            continue
        facts.append(f"{key.strip()}: {value}")
    if not facts:
        return "আমার কাছে থাকা Lightroom Preset-এর তথ্য এখনো সম্পূর্ণভাবে যোগ করা হয়নি। নির্দিষ্ট তথ্য অ্যাডমিন নিশ্চিত করবেন।"
    return "আমার কাছে যেসব Lightroom Preset পাওয়া যায়, তার তথ্য:\n" + "\n".join(facts[:6])


def _reply_for(text: str) -> str:
    q = (text or "").strip().lower()
    if not q:
        return "আপনার প্রশ্নটি লিখে পাঠান।"
    if is_identity_question(q):
        return identity_message()
    if is_contact_question(q):
        return contact_message()
    if is_price_question(q):
        return price_redirect_message()
    if contains_word(q, ("hello", "hi", "হ্যালো", "হাই", "আসসালামু", "সালাম", "আসসালামু আলাইকুম")):
        return "ওয়ালাইকুমুস সালাম! ❤️ আমি Max। Max Lightroom Preset Shop-এ স্বাগতম। কীভাবে সাহায্য করতে পারি?" if any(k in q for k in ("আসসালামু", "সালাম")) else "হ্যালো! ❤️ আমি Max। Max Lightroom Preset Shop-এ স্বাগতম। কীভাবে সাহায্য করতে পারি?"
    if any(k in q for k in ("কতগুলো", "কত গুলো", "কয়টা", "কয়টা", "কতটি", "how many", "number of presets")):
        for line in _product_info().splitlines():
            key, _, value = line.partition(":")
            value = value.strip()
            if "কয়টি প্রিসেট" in key and value and not value.startswith("("):
                return f"{key.strip()}: {value}"
        return "এক প্যাকে কয়টি প্রিসেট, সেই তথ্য এখনো যোগ করা হয়নি। অনুগ্রহ করে অ্যাডমিনের সঙ্গে যোগাযোগ করে নিশ্চিত হয়ে নিন।"
    if any(k in q for k in ("প্রিসেট কী", "preset ki", "what is a preset", "what are presets", "preset মানে")):
        return ("Lightroom preset হলো আগে থেকে তৈরি করা এডিটিং সেটিংসের সমষ্টি। এটি ছবিতে দ্রুত একটি নির্দিষ্ট রঙ ও টোনের লুক দিতে সাহায্য করে। "
                "ছবিভেদে Exposure ও White Balance সামান্য ঠিক করতে হতে পারে।")
    if any(k in q for k in ("ইনস্টল", "install", "ব্যবহার", "use kor", "কিভাবে লাগাব", "how to use", "apply preset")):
        return ("সাধারণভাবে Lightroom-এ প্রিসেট যোগ করার পর একটি ছবি খুলে Presets অংশ থেকে পছন্দের প্রিসেট বেছে নেওয়া যায়। "
                "তবে আপনার ফাইলের ধরন ও Lightroom সংস্করণ অনুযায়ী ধাপ আলাদা হতে পারে। নির্দিষ্ট নির্দেশনার জন্য অ্যাডমিনের দেওয়া প্যাকের তথ্য দেখুন।")
    if any(k in q for k in ("কী কী", "কি কি", "কোন ধরনের", "ধরন", "প্যাক", "কয়টা", "কয়টা", "কতগুলো", "কত গুলো", "mobile", "desktop", "মোবাইল", "ডেস্কটপ", "ডেলিভারি", "রিফান্ড", "refund", "delivery")):
        return _product_answer()
    if any(k in q for k in ("অর্ডার", "কিনতে", "কিনব", "নিতে চাই", "buy", "order", "purchase")):
        text = "অর্ডার করতে /start থেকে Preset Catalog খুলে পছন্দের Preset বেছে নিন।"
        return text + ("\nপ্রয়োজনে WhatsApp: " + _wa_link() if ADMIN_WHATSAPP else "")
    if any(k in q for k in ("ধন্যবাদ", "thanks", "thank you", "ভালো", "nice", "great")):
        return "আপনাকে স্বাগতম! 😊 Lightroom preset নিয়ে আর কোনো প্রশ্ন থাকলে লিখুন।"
    return ("আমি Max। Lightroom preset সম্পর্কে সাহায্য করতে পারি। প্রিসেট কী, কীভাবে ব্যবহার বা ইনস্টল করবেন, "
            "অথবা প্যাকের তথ্য জানতে প্রশ্ন করুন। নির্দিষ্ট পণ্যের তথ্য না থাকলে অ্যাডমিন নিশ্চিত করবেন।")


def get_ai_reply(chat_id: int, text: str) -> str:
    """Compatibility function retained from the supplied module; uses local rules only."""
    text = (text or "").strip()[:MAX_INPUT_CHARS]
    if not text:
        return ""
    answer = _reply_for(text)
    with _lock:
        history = _history.setdefault(int(chat_id), [])
        history.append((text, answer))
        del history[:-5]
    return answer


def _live_catalog() -> str:
    """ডাটাবেসের চালু পণ্য ও দাম, যাতে এআই পুরনো দাম না বলে।"""
    from db import db
    rows = db.execute("SELECT name,price FROM shop_products WHERE active=1 AND (is_free=1 OR price>0) ORDER BY id DESC LIMIT 30").fetchall()
    if not rows:
        return ""
    return "\nএখনকার পণ্য ও দাম (ওপরের তথ্যের সঙ্গে না মিললে এটাই সঠিক):\n" + "\n".join(
        f"- {name}: {'ফ্রি' if price <= 0 else f'{price:.0f} টাকা'}" for name, price in rows)


async def _gemini_generate(key: str, system: str, contents: list, temperature=None) -> str:
    import aiohttp

    model = os.getenv("GEMINI_MODEL") or "gemini-3.5-flash-lite"
    payload = {"system_instruction": {"parts": [{"text": system}]}, "contents": contents}
    if temperature is not None:
        payload["generationConfig"] = {"temperature": temperature}
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=40)) as session:
        async with session.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            headers={"x-goog-api-key": key},
            json=payload,
        ) as response:
            data = await response.json()
            if response.status != 200:
                raise RuntimeError(f"Gemini {response.status}: {data.get('error', {}).get('message', '')}")
    parts = data["candidates"][0]["content"]["parts"]
    return "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()


async def _ask_gemini(key: str, history, text: str) -> str:
    system = (
        "তোমার নাম Max। স্বাভাবিক, আন্তরিক ও সংক্ষিপ্তভাবে কথোপকথন চালাও; আগের কথার প্রসঙ্গ মনে রেখে উত্তর দাও। "
        "ব্যবহারকারী যে ভাষায় লেখে সেই ভাষায়। না জানলে বা নিশ্চিত না হলে সেটা বলো। "
        "আমার কাছে Lightroom Preset পাওয়া যায়। দাম, অফার, ডেলিভারি বা রিফান্ড নিয়ে "
        "নিচের তথ্যের বাইরে কিছু বানিয়ে বলবে না; প্রয়োজন হলে WhatsApp-এ যোগাযোগ করতে বলবে। "
"নিজের পরিচয় Max হিসেবে দেবে; নিজে থেকে কখনো 'AI সহকারী', 'এআই', 'বট' শব্দ ব্যবহার করবে না, নিজের পরিচয়ে শুধু 'আমি Max' বলবে। কিন্তু কেউ সরাসরি জিজ্ঞেস করলে (আপনি কি মানুষ নাকি এআই/বট) সত্যি বলবে যে তুমি একটি এআই সহকারী, মানুষ নও। কখনো নিজেকে মানুষ বলে দাবি করবে না। কেউ সালাম দিলে ওয়ালাইকুমুস সালাম বলবে; নতুন কথোপকথনে ভদ্রভাবে সালাম/স্বাগত জানাবে।\n\n"
        + _product_info() + _live_catalog() + (("\nWhatsApp contact: " + _wa_link()) if _wa_link() else ""))
    contents = []
    for question, answer in history:
        contents.append({"role": "user", "parts": [{"text": question}]})
        contents.append({"role": "model", "parts": [{"text": answer}]})
    contents.append({"role": "user", "parts": [{"text": text}]})
    return await _gemini_generate(key, system, contents)


# ---------- নিজে থেকে প্রিসেট-বিক্রির পোস্ট বানানো (কেউ প্রশ্ন লিখে দেয় না) ----------
PROMO_ANGLES = (
    "Lightroom প্রিসেট কী এবং এক ট্যাপে ছবির লুক কীভাবে বদলে দেয়",
    "মোবাইলে ছবি এডিট করতে প্রিসেট কেন সময় বাঁচায়",
    "পোর্ট্রেট ছবির জন্য প্রিসেটের সুবিধা",
    "ট্র্যাভেল ও প্রকৃতির ছবির রঙ সুন্দর করতে প্রিসেট",
    "ওয়েডিং ও ইভেন্টের ছবিতে প্রিসেটের ব্যবহার",
    "মুডি ও সিনেমাটিক লুক পেতে প্রিসেট",
    "ইনস্টাগ্রাম ফিড গোছানো ও একই স্টাইলে রাখতে প্রিসেট",
    "প্রিসেট ইনস্টল ও ব্যবহার কতটা সহজ",
    "প্রিসেট বসানোর পর ছোট অ্যাডজাস্টমেন্টের একটি কাজের টিপস",
    "শুরুতে ছবি এডিট করতে যাদের কষ্ট হয় তাদের জন্য প্রিসেট",
    "প্রিসেট কিনতে চাইলে বটে বা অ্যাডমিনকে মেসেজ করার আমন্ত্রণ",
    "ক্রেতাদের মতামত জানাতে /feedback ব্যবহারের আমন্ত্রণ",
    "প্রশ্ন থাকলে বটকে জিজ্ঞেস করার (/ask) আমন্ত্রণ",
    "কীভাবে নিজের ছবির সাথে মানানসই প্রিসেট বেছে নেবেন",
)
_BAD_PROMO = re.compile(
    r"৳|টাকা|\btk\b|%|শতাংশ|ডিসকাউন্ট|discount|অফার|offer|ফ্রি|free|সেল\b|\bsale\b|"
    r"গ্যারান্টি|guarantee|১০০\s*%|সীমিত\s*সময়|limited",
    re.IGNORECASE,
)


def promo_angle(index: int) -> str:
    return PROMO_ANGLES[index % len(PROMO_ANGLES)]


def clean_promo(text: str) -> str:
    """মার্কডাউন চিহ্ন ও অতিরিক্ত কোট সরায়; টেলিগ্রামে সাধারণ লেখা হিসেবে যাবে।"""
    text = re.sub(r"[*_`]{1,3}", "", text or "").replace("ববিকাশ", "বিকাশ")
    text = re.sub(r"(?m)^\s*#{1,6}\s*", "", text).strip().strip('"“”').strip()
    return re.sub(r"\n{3,}", "\n\n", text)


def valid_promo(text: str) -> bool:
    """দাম/অফার/ফ্রি/গ্যারান্টির বানানো দাবি বা ভুল আকারের লেখা বাদ।"""
    return 40 <= len(text) <= 900 and not _BAD_PROMO.search(text)


async def generate_promo_post(angle: str, avoid=()) -> str:
    """Gemini দিয়ে নতুন একটি পোস্ট বানায়। key না থাকলে বা ব্যর্থ হলে/অগ্রহণযোগ্য হলে ''।"""
    key = (os.getenv("GEMINI_API_KEY") or "").strip()
    if not key:
        return ""
    system = (
        "তুমি একটি Lightroom প্রিসেট বিক্রির টেলিগ্রাম চ্যানেলের কপিরাইটার। "
        "বাংলায় একটি ছোট, আকর্ষণীয় ও বন্ধুত্বপূর্ণ প্রচারের পোস্ট লেখো (২–৫ লাইন, ২৫০–৫৫০ অক্ষর, ২–৪টি ইমোজি)। "
        "শুধু পোস্টের লেখাটুকু দাও; শিরোনাম, মার্কডাউন, কোট বা ব্যাখ্যা দেবে না। "
        "কঠোর নিয়ম: দাম, টাকা, ছাড়, ডিসকাউন্ট, অফার, ফ্রি, গ্যারান্টি, সীমিত সময় বা কোনো সংখ্যার দাবি লিখবে না; "
        "নিচের প্রিসেটের তথ্যে যা নেই তা বানিয়ে বলবে না; প্রতিযোগীর নাম বা বাড়াবাড়ির দাবি (সেরা, নম্বর ১) দেবে না। "
        "শেষে ছোট করে Max-এর কাছে বা WhatsApp-এ প্রিসেট জানতে/নিতে আমন্ত্রণ জানাও।\n\n"
        "আমার কাছে পাওয়া যায় এমন প্রিসেটের তথ্য:\n" + _product_info(filled_only=True))
    ask = f"পোস্টের বিষয়: {angle}"
    avoid = [a[:200] for a in avoid if a]
    if avoid:
        ask += "\n\nএই পোস্টগুলোর মতো করে লিখবে না, শুরু ও শব্দ ভিন্ন রাখবে:\n- " + "\n- ".join(avoid)
    text = clean_promo(await _gemini_generate(
        key, system, [{"role": "user", "parts": [{"text": ask}]}], temperature=1.0))
    return text if valid_promo(text) else ""


async def get_ai_reply_async(chat_id: int, text: str) -> str:
    text = (text or "").strip()[:MAX_INPUT_CHARS]
    key = (os.getenv("GEMINI_API_KEY") or "").strip()
    # দামের প্রশ্ন সবসময় অ্যাডমিনের কাছে; key না থাকলে লোকাল উত্তর
    is_greeting = len(text) <= 30 and contains_word(text.lower(), ("hello", "hi", "হ্যালো", "হাই", "আসসালামু", "সালাম", "আসসালামু আলাইকুম", "hey"))
    if not text or not key or is_greeting or is_identity_question(text) or is_price_question(text) or is_contact_question(text):
        return get_ai_reply(chat_id, text)
    with _lock:
        history = list(_history.get(int(chat_id), []))
    try:
        answer = await _ask_gemini(key, history, text)
    except Exception as e:  # সীমা শেষ বা নেটওয়ার্ক সমস্যা হলে বট থামবে না
        logging.warning("Gemini ব্যর্থ: %s", e)
        return get_ai_reply(chat_id, text)
    answer = strip_ai_label(answer)
    if not answer:
        return get_ai_reply(chat_id, text)
    with _lock:
        saved = _history.setdefault(int(chat_id), [])
        saved.append((text, answer))
        del saved[:-5]
    return answer


def get_reaction_reply(chat_id: int):
    now = time.monotonic()
    with _lock:
        last = _last_reaction.get(int(chat_id))
        # প্রথম রিঅ্যাকশন সবসময় অনুমোদিত; monotonic clock-এর শুরুতে
        # uptime ৬০ সেকেন্ডের কম হলেও ভুল করে cooldown লাগবে না।
        if last is not None and now - last < REACTION_COOLDOWN:
            return None
        _last_reaction[int(chat_id)] = now
    return "আপনার ভালোবাসার জন্য ধন্যবাদ ❤️ কোনো প্রিসেট নিয়ে জানতে চাইলে লিখুন, আমি সাহায্য করব।"


def reset_history(chat_id: int) -> None:
    with _lock:
        _history.pop(int(chat_id), None)
