"""
Telegram গ্রুপ চালানোর দ্বিতীয় বট — শুধু ৫টা সেটিং:
১. ওয়েলকাম মেসেজ (মেনশনসহ, ২ মিনিট পর মুছে যায়, একবারে একটাই)
২. বট বন্ধ (অ্যাডমিন ছাড়া কেউ বট যোগ করলে সরিয়ে দেবে)
৩. ফরোয়ার্ড বন্ধ (শুধু অ্যাডমিনরা ফরোয়ার্ড করতে পারবে)
৪. লিংক বন্ধ (সাধারণ মেম্বারের সব লিংক ডিলিট)
৫. একই মেসেজ ১ ঘণ্টায় ৫ বার দিলে ৩০ মিনিট মিউট

ফ্রি হোস্টিং: Render (webhook)
টোকেন কোডে লিখবে না — Render-এর Environment-এ BOT_TOKEN হিসেবে বসাবে।
"""

import os
import re
import html
import time
import asyncio
import logging
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from telegram import Update, ChatPermissions
from telegram.constants import ParseMode
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    MessageHandler,
    ChatMemberHandler,
    ContextTypes,
    filters,
)

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
WEBHOOK_URL = os.environ.get("WEBHOOK_URL", "")  # যেমন: https://my-group-bot-2-xxxx.onrender.com
PORT = int(os.environ.get("PORT", "10000"))

WELCOME_DELETE_AFTER = 120  # ওয়েলকাম মেসেজ ২ মিনিট পর মুছে যাবে
NOTICE_DELETE_AFTER = 120   # বটের নোটিশ ২ মিনিট পর মুছে যাবে
REPEAT_LIMIT = 5            # একই মেসেজ ৫ বার দিলে মিউট
REPEAT_WINDOW = 3600        # ১ ঘণ্টার মধ্যে গুনবে
MUTE_MINUTES = 30           # ৩০ মিনিট মিউট

WELCOME_TEXT = (
    "👋 স্বাগতম {name}!\n\n"
    "🔥 প্রিমিয়াম ভিডিও গ্রুপ কিনতে ইনবক্স করুন! 🔥\n\n"
    "💎 Premium Video Group Available ⚡ Exclusive Collection "
    "📩 যোগাযোগ: @gurupsells\n\n"
    "🔥 Interested Buyers Only!"
)

LINK_RE = re.compile(
    r"(https?://|www\.|t\.me/|telegram\.me/|bit\.ly|tinyurl\.com)",
    re.IGNORECASE,
)

# @username দিয়ে প্রমোশন বন্ধ (যেমন @somechannel)
USERNAME_RE = re.compile(r"@[A-Za-z][A-Za-z0-9_]{4,}")

# খারাপ ভাষা বন্ধ: এই শব্দগুলো থাকলেই মেসেজ ডিলিট
BAD_WORDS = [
    "মাগি", "খানকি", "বেশ্যা", "চোদ", "বাল", "শালা", "শালি",
    "হারামি", "হারামজাদা", "কুত্তা", "শুয়োর", "মাদারচোদ",
    "বাইনচোদ", "খানকির", "পতিতা", "নটি", "চুদি", "চুদা",
    "fuck", "fucking", "bitch", "bastard", "shit", "asshole",
    "motherfucker", "dick", "pussy", "whore", "slut",
    "magi", "khanki", "baler", "chod", "chudi", "madarchod",
    "bainchod", "harami", "kutta",
]

# গ্রুপে একবারে শুধু একটা ওয়েলকাম মেসেজ থাকবে
last_welcome: dict[int, object] = {}

# অটো পোস্ট: প্রতি ঘণ্টায় এই মেসেজগুলো ঘুরিয়ে ঘুরিয়ে পোস্ট হবে।
# কোন ঘণ্টায় কোনটা যাবে তা ঘণ্টার হিসাবেই ঠিক হয়, তাই সার্ভার
# রিস্টার্ট হলেও ক্রম নষ্ট হয় না।
AUTO_POSTS = [
    "https://t.me/+En-El1axSaE4NDY1",
    "https://t.me/+Skf5Uczw3FtlOWJl",
    "https://t.me/+NSVmzTa7g_gzMWE9",
    (
        "🔥 কম দামে আমাদের নিজস্ব গ্রুপ কিনুন!\n\n"
        "💎 সরাসরি এডমিনের কাছ থেকে।\n"
        "🛡️ সাথে পাচ্ছেন লাইফটাইম সার্ভিস।\n\n"
        "📩 নিতে ইনবক্স করুন 👇\n"
        "✨ @noyon_groupp"
    ),
]
# অটো পোস্ট যেসব গ্রুপে যাবে। বট নিজে গ্রুপ চিনে রাখবে, তবে
# রিস্টার্ট হলে তালিকা মুছে যাবে। স্থায়ী করতে Render-এ GROUP_IDS
# হিসেবে কমা দিয়ে গ্রুপের ID বসিয়ে রাখো (/groups দিয়ে ID জানা যাবে)।
known_groups: set[int] = {
    int(g) for g in os.environ.get("GROUP_IDS", "").split(",") if g.strip()
}
_last_post_hour: int | None = None
DHAKA = timezone(timedelta(hours=6))
# একই মেসেজের হিসাব: (chat_id, user_id, লেখা) -> [সময়ের তালিকা]
repeat_history: dict[tuple, list] = defaultdict(list)
# স্প্যাম/ফ্লাডের হিসাব: (chat_id, user_id) -> [সময়ের তালিকা]
flood_history: dict[tuple, list] = defaultdict(list)
# দিনে নিয়ম ভাঙার হিসাব: (chat_id, user_id, তারিখ) -> সংখ্যা
# লিংক/ফরোয়ার্ড/বট অ্যাড মিলিয়ে দিনে ৫ বারের বেশি হলে ৩০ মিনিট মিউট
violation_count: dict[tuple, int] = defaultdict(int)


async def _delete_later(message, delay: int):
    await asyncio.sleep(delay)
    try:
        await message.delete()
    except Exception:
        pass


# গ্রুপে একবারে শুধু একটা নোটিশ থাকবে, নতুন এলে আগেরটা মুছে যাবে
last_notice: dict[int, object] = {}


async def _send_notice(context, chat_id, text):
    """নোটিশ পাঠাবে; আগের নোটিশ মুছে যাবে, এটা ৩০ সেকেন্ড পর মুছবে।"""
    try:
        sent = await context.bot.send_message(
            chat_id=chat_id, text=text, parse_mode=ParseMode.HTML
        )
        prev = last_notice.get(chat_id)
        if prev is not None:
            try:
                await prev.delete()
            except Exception:
                pass
        last_notice[chat_id] = sent
        asyncio.create_task(_delete_later(sent, 30))
    except Exception as e:
        logger.warning("notice send failed: %s", e)


def _mention(user) -> str:
    name = html.escape(user.first_name or "বন্ধু")
    return f'<a href="tg://user?id={user.id}">{name}</a>'


async def _count_violation(context, chat, user) -> bool:
    """লিংক/ফরোয়ার্ড/বট অ্যাড: দিনে প্রথম ৩ বার মাফ (শুধু ডিলিট),
    ৪র্থ বার থেকে ৩০ মিনিট মিউট।"""
    today = datetime.now(DHAKA).date().isoformat()
    key = (chat.id, user.id, today)
    violation_count[key] += 1
    if violation_count[key] > 3:
        violation_count[key] = 0
        until = datetime.now(timezone.utc) + timedelta(minutes=30)
        try:
            await chat.restrict_member(
                user.id,
                permissions=ChatPermissions(can_send_messages=False),
                until_date=until,
            )
        except Exception as e:
            logger.warning("violation mute failed: %s", e)
            return False
        await _send_notice(
            context, chat.id,
            f"🔇 {_mention(user)}, লিংক/ফরোয়ার্ড/বট অ্যাড নিষেধ। "
            f"৩০ মিনিটের জন্য মিউট করা হলো।",
        )
        return True
    return False


async def is_admin(update: Update, user_id: int) -> bool:
    try:
        member = await update.effective_chat.get_member(user_id)
        return member.status in ("administrator", "creator")
    except Exception:
        return False


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "👋 হ্যালো! আমি গ্রুপ চালানোর বট। আমাকে গ্রুপে অ্যাডমিন বানালেই কাজ শুরু করবো।"
    )


async def welcome(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """নতুন মেম্বার এলে ওয়েলকাম; অ্যাডমিন ছাড়া কেউ বট যোগ করলে সরিয়ে দেবে।"""
    adder = update.message.from_user
    for member in update.message.new_chat_members:
        if member.is_bot:
            if member.id == context.bot.id:
                continue
            if adder and await is_admin(update, adder.id):
                continue
            try:
                await update.effective_chat.ban_member(member.id)
                await update.effective_chat.unban_member(
                    member.id, only_if_banned=True
                )
            except Exception as e:
                logger.warning("bot kick failed: %s", e)
                continue
            if adder:
                if not await _count_violation(
                    context, update.effective_chat, adder
                ):
                    await _send_notice(
                        context,
                        update.effective_chat.id,
                        f"🤖 {_mention(adder)}, অ্যাডমিন ছাড়া গ্রুপে বট যোগ করা "
                        f"যাবে না। বটটা সরিয়ে দেওয়া হলো।",
                    )
            continue
        sent = await update.message.reply_text(
            WELCOME_TEXT.format(name=_mention(member)),
            parse_mode=ParseMode.HTML,
        )
        chat_id = update.effective_chat.id
        prev = last_welcome.get(chat_id)
        if prev is not None:
            try:
                await prev.delete()
            except Exception:
                pass
        last_welcome[chat_id] = sent
        asyncio.create_task(_delete_later(sent, WELCOME_DELETE_AFTER))
    # "অমুক জয়েন করেছে" সার্ভিস মেসেজটা লুকিয়ে দাও
    try:
        await update.message.delete()
    except Exception:
        pass


async def hide_left(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """\"অমুক গ্রুপ ছেড়েছে\" সার্ভিস মেসেজটা লুকিয়ে দাও।"""
    try:
        await update.message.delete()
    except Exception:
        pass


def _has_link(msg) -> bool:
    text = msg.text or msg.caption or ""
    if LINK_RE.search(text):
        return True
    entities = list(msg.entities or []) + list(msg.caption_entities or [])
    return any(e.type in ("url", "text_link") for e in entities)


async def check_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.message or update.edited_message
    if not msg or not msg.from_user or msg.from_user.is_bot:
        return
    if msg.chat.type not in ("group", "supergroup"):
        return
    known_groups.add(msg.chat.id)
    user = msg.from_user

    # অ্যাডমিনদের মেসেজে হাত দেবে না
    if await is_admin(update, user.id):
        return

    # স্প্যাম বন্ধ: ১০ সেকেন্ডে ৫টার বেশি মেসেজ দিলে ১০ মিনিট মিউট
    fkey = (msg.chat.id, user.id)
    now_f = time.time()
    ftimes = [t for t in flood_history[fkey] if now_f - t < 10]
    ftimes.append(now_f)
    flood_history[fkey] = ftimes
    if len(ftimes) > 5:
        flood_history[fkey] = []
        try:
            await msg.delete()
        except Exception:
            pass
        until = datetime.now(timezone.utc) + timedelta(minutes=10)
        try:
            await msg.chat.restrict_member(
                user.id,
                permissions=ChatPermissions(can_send_messages=False),
                until_date=until,
            )
        except Exception as e:
            logger.warning("flood mute failed: %s", e)
            return
        await _send_notice(
            context, msg.chat.id,
            f"🔇 {_mention(user)}, স্প্যাম করার কারণে ১০ মিনিটের জন্য "
            f"মিউট করা হলো।",
        )
        return

    # ফরোয়ার্ড বন্ধ: শুধু অ্যাডমিনরা ফরোয়ার্ড করতে পারবে
    if msg.forward_origin is not None:
        try:
            await msg.delete()
        except Exception:
            return
        if not await _count_violation(context, msg.chat, user):
            await _send_notice(
                context, msg.chat.id,
                f"🚫 {_mention(user)}, গ্রুপে ফরোয়ার্ড মেসেজ দেওয়া যাবে না।",
            )
        return

    # লিংক বন্ধ: সাধারণ মেম্বারের সব লিংক ডিলিট
    if _has_link(msg):
        try:
            await msg.delete()
        except Exception:
            return
        if not await _count_violation(context, msg.chat, user):
            await _send_notice(
                context, msg.chat.id,
                f"🔗 {_mention(user)}, গ্রুপে লিংক দেওয়া যাবে না।",
            )
        return

    # @username দিয়ে প্রমোশন বন্ধ: সাধারণ মেম্বারের এমন মেসেজ ডিলিট
    text_all = msg.text or msg.caption or ""
    entities = list(msg.entities or []) + list(msg.caption_entities or [])
    if USERNAME_RE.search(text_all) or any(
        e.type == "mention" for e in entities
    ):
        try:
            await msg.delete()
        except Exception:
            return
        await _send_notice(
            context, msg.chat.id,
            f"🚫 {_mention(user)}, গ্রুপে @username দিয়ে প্রমোশন করা যাবে না।",
        )
        return

    # খারাপ ভাষা বন্ধ
    lowered = text_all.lower()
    if any(w in lowered for w in BAD_WORDS):
        try:
            await msg.delete()
        except Exception:
            return
        await _send_notice(
            context, msg.chat.id,
            f"🚫 {_mention(user)}, গ্রুপে খারাপ ভাষা ব্যবহার করা যাবে না।",
        )
        return

    # ১৫০ অক্ষরের বেশি লেখা যাবে না
    if len(text_all) > 150:
        try:
            await msg.delete()
        except Exception:
            return
        await _send_notice(
            context, msg.chat.id,
            f"✂️ {_mention(user)}, ১৫০ অক্ষরের বেশি লেখা যাবে না। "
            f"ছোট করে লেখো।",
        )
        return

    # একই মেসেজ ১ ঘণ্টায় ৫ বার দিলে ৩০ মিনিট মিউট
    text = (msg.text or "").strip().lower()
    if text:
        key = (msg.chat.id, user.id, text)
        now = time.time()
        history = [t for t in repeat_history[key] if now - t < REPEAT_WINDOW]
        history.append(now)
        repeat_history[key] = history
        if len(history) >= REPEAT_LIMIT:
            repeat_history[key] = []
            try:
                await msg.delete()
            except Exception:
                pass
            until = datetime.now(timezone.utc) + timedelta(minutes=MUTE_MINUTES)
            try:
                await msg.chat.restrict_member(
                    user.id,
                    permissions=ChatPermissions(can_send_messages=False),
                    until_date=until,
                )
            except Exception as e:
                logger.warning("mute failed: %s", e)
                return
            await _send_notice(
                context, msg.chat.id,
                f"🔇 {_mention(user)}, একই মেসেজ বারবার দেওয়ায় "
                f"৩০ মিনিটের জন্য মিউট করা হলো।",
            )
            return


async def track_my_chat_member(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """বটকে কোনো গ্রুপে যোগ/অ্যাডমিন করলে গ্রুপটা মনে রাখো।"""
    chat = update.effective_chat
    if chat and chat.type in ("group", "supergroup"):
        known_groups.add(chat.id)


async def _send_auto_post(context: ContextTypes.DEFAULT_TYPE):
    """এই ঘণ্টার মেসেজটা সব পরিচিত গ্রুপে পোস্ট করো।"""
    hour = datetime.now(DHAKA).hour
    text = AUTO_POSTS[hour % len(AUTO_POSTS)]
    for chat_id in list(known_groups):
        try:
            await context.bot.send_message(chat_id=chat_id, text=text)
        except Exception as e:
            logger.warning("auto post failed for %s: %s", chat_id, e)


async def auto_post_job(context: ContextTypes.DEFAULT_TYPE):
    """প্রতি ঘণ্টায় একবার অটো পোস্ট (৫ মিনিট পর পর যাচাই করে)।"""
    global _last_post_hour
    now = datetime.now(DHAKA)
    hour = now.hour
    if _last_post_hour is None:
        # সার্ভার ঘুম থেকে উঠলেই এই যাচাই চলে। ঘণ্টার শুরুর দিকে
        # (প্রথম ১০ মিনিটে) উঠলে এই ঘণ্টার পোস্টটা এখনই পাঠাও,
        # নাহলে ঘুমের কারণে পোস্ট মিস হয়ে যাবে।
        _last_post_hour = hour
        if now.minute <= 10 and known_groups:
            await _send_auto_post(context)
        return
    if hour != _last_post_hour:
        _last_post_hour = hour
        if known_groups:
            await _send_auto_post(context)


async def groups_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """গ্রুপের ID দেখাও, যাতে GROUP_IDS-এ বসানো যায়।"""
    chat = update.effective_chat
    if chat.type in ("group", "supergroup"):
        known_groups.add(chat.id)
        await update.message.reply_text(
            f"এই গ্রুপের ID: {chat.id}\n"
            f"Render-এর Environment-এ GROUP_IDS হিসেবে এই ID বসালে "
            f"অটো পোস্ট সবসময় এই গ্রুপে যাবে।"
        )
    else:
        ids = ", ".join(str(g) for g in sorted(known_groups)) or "এখনো কোনো গ্রুপ চেনে না"
        await update.message.reply_text(f"পরিচিত গ্রুপ: {ids}")


async def autopost_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """অ্যাডমিন চাইলে এখনই একটা অটো পোস্ট পাঠাও (টেস্টের জন্য)।"""
    chat = update.effective_chat
    if chat.type not in ("group", "supergroup"):
        return
    if not await is_admin(update, update.effective_user.id):
        return
    known_groups.add(chat.id)
    hour = datetime.now(DHAKA).hour
    await context.bot.send_message(
        chat_id=chat.id, text=AUTO_POSTS[hour % len(AUTO_POSTS)]
    )



async def unmute_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """অ্যাডমিন কারো মেসেজে রিপ্লাই দিয়ে /unmute দিলে মিউট খুলে যাবে।"""
    msg = update.message
    chat = update.effective_chat
    if chat.type not in ("group", "supergroup"):
        return
    if not await is_admin(update, update.effective_user.id):
        return
    if not msg.reply_to_message or not msg.reply_to_message.from_user:
        await _send_notice(
            context, chat.id,
            "যাকে আনমিউট করবে, তার মেসেজে রিপ্লাই দিয়ে /unmute দাও।",
        )
        return
    target = msg.reply_to_message.from_user
    try:
        await chat.restrict_member(
            target.id,
            permissions=ChatPermissions(
                can_send_messages=True,
                can_send_audios=True,
                can_send_documents=True,
                can_send_photos=True,
                can_send_videos=True,
                can_send_video_notes=True,
                can_send_voice_notes=True,
                can_send_polls=True,
                can_send_other_messages=True,
                can_add_web_page_previews=True,
            ),
        )
    except Exception as e:
        logger.warning("unmute failed: %s", e)
        return
    # দিনের নিয়ম-ভাঙার হিসাবও মুছে দাও, যাতে সাথে সাথে আবার মিউট না হয়
    today = datetime.now(DHAKA).date().isoformat()
    violation_count.pop((chat.id, target.id, today), None)
    await _send_notice(
        context, chat.id,
        f"🔊 {_mention(target)}, তোমার মিউট খুলে দেওয়া হলো।",
    )


async def delete_command_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """গ্রুপে কমান্ড লেখা মেসেজ মুছে দাও, যাতে পরিবেশ নষ্ট না হয়।

    কমান্ডের কাজ আগে হয়ে যায় (আলাদা হ্যান্ডলার গ্রুপে চলে),
    তারপর লেখাটা মুছে যায়। প্রাইভেট চ্যাটে হাত দেবে না।
    """
    msg = update.message
    if not msg or msg.chat.type not in ("group", "supergroup"):
        return
    try:
        await msg.delete()
    except Exception:
        pass


def main():
    if not BOT_TOKEN:
        raise SystemExit("BOT_TOKEN দেওয়া হয়নি — Render-এর Environment-এ বসাও।")
    app = ApplicationBuilder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("groups", groups_cmd))
    app.add_handler(CommandHandler("autopost", autopost_cmd))
    app.add_handler(CommandHandler("unmute", unmute_cmd))
    app.add_handler(
        ChatMemberHandler(track_my_chat_member, ChatMemberHandler.MY_CHAT_MEMBER)
    )
    app.add_handler(
        MessageHandler(filters.StatusUpdate.NEW_CHAT_MEMBERS, welcome)
    )
    app.add_handler(
        MessageHandler(filters.StatusUpdate.LEFT_CHAT_MEMBER, hide_left)
    )
    app.add_handler(
        MessageHandler(
            filters.ALL & ~filters.COMMAND & ~filters.StatusUpdate.ALL,
            check_message,
        )
    )
    # মেসেজ এডিট করে লিংক/@username ঢোকালেও ধরা পড়বে
    app.add_handler(
        MessageHandler(
            filters.UpdateType.EDITED_MESSAGE
            & ~filters.COMMAND
            & ~filters.StatusUpdate.ALL,
            check_message,
        )
    )
    app.add_handler(
        MessageHandler(filters.COMMAND, delete_command_message), group=1
    )
    # অটো পোস্টের যাচাই: ৫ মিনিট পর পর দেখবে নতুন ঘণ্টা শুরু হলো কিনা
    if app.job_queue:
        app.job_queue.run_repeating(auto_post_job, interval=300, first=30)
    if WEBHOOK_URL:
        app.run_webhook(
            listen="0.0.0.0",
            port=PORT,
            url_path="webhook",
            webhook_url=f"{WEBHOOK_URL.rstrip('/')}/webhook",
        )
    else:
        app.run_polling()


if __name__ == "__main__":
    main()
