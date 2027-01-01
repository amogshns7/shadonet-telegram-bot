import logging
import os
import sqlite3
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import FastAPI, Header, HTTPException, Request
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes

TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_ID = int(os.getenv("ADMIN_ID", "0") or "0")
SUPPORT_USERNAME = os.getenv("SUPPORT_USERNAME", "").strip().lstrip("@")
DB_PATH = os.getenv("DATABASE_PATH", "/tmp/shadonet.sqlite3")
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "").strip()
PUBLIC_URL = os.getenv("RENDER_EXTERNAL_URL", "").rstrip("/")

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("shadonet")
telegram_app = Application.builder().token(TOKEN).build()


def connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS demo_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            username TEXT,
            option_name TEXT NOT NULL,
            created_at TEXT NOT NULL
        )""")


def home_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🧪 شروع آزمایش", callback_data="demo")],
        [InlineKeyboardButton("👤 حساب کاربری", callback_data="account")],
        [InlineKeyboardButton("📚 راهنما", callback_data="help"),
         InlineKeyboardButton("☎️ پشتیبانی", callback_data="support")],
    ])


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(
        "به ربات آزمایشی شادونت خوش آمدید 🌐\n"
        "این نسخه برای آزمایش منوها و ثبت درخواست نمایشی است؛ "
        "پرداخت یا ارائه سرویس واقعی انجام نمی‌شود.",
        reply_markup=home_keyboard())


async def callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data or ""
    back = InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ بازگشت به منو", callback_data="home")]])

    if data == "home":
        await query.edit_message_text("منوی اصلی شادونت:", reply_markup=home_keyboard())
    elif data == "demo":
        keyboard = InlineKeyboardMarkup([
            [InlineKeyboardButton("گزینه آزمایشی A", callback_data="demo:A")],
            [InlineKeyboardButton("گزینه آزمایشی B", callback_data="demo:B")],
            [InlineKeyboardButton("گزینه آزمایشی C", callback_data="demo:C")],
            [InlineKeyboardButton("⬅️ بازگشت", callback_data="home")],
        ])
        await query.edit_message_text("یکی از گزینه‌های نمایشی را انتخاب کن:", reply_markup=keyboard)
    elif data.startswith("demo:"):
        option = data.split(":", 1)[1]
        if option not in {"A", "B", "C"}:
            await query.edit_message_text("گزینه معتبر نیست.", reply_markup=back)
            return
        user = query.from_user
        with connect() as db:
            cur = db.execute(
                "INSERT INTO demo_requests(user_id, username, option_name, created_at) VALUES(?,?,?,?)",
                (user.id, user.username or "", option,
                 datetime.now(timezone.utc).isoformat()))
            request_id = cur.lastrowid
        await query.edit_message_text(
            f"درخواست آزمایشی ثبت شد: #{request_id}\n"
            f"گزینه: {option}\n\n"
            "این فقط یک ثبت نمایشی است؛ پرداخت و تحویل هیچ سرویسی انجام نشده است.",
            reply_markup=back)
        if ADMIN_ID:
            try:
                await context.bot.send_message(
                    ADMIN_ID, f"درخواست آزمایشی #{request_id}\nکاربر: {user.id}\nگزینه: {option}")
            except Exception:
                log.exception("Admin notification failed")
    elif data == "account":
        with connect() as db:
            count = db.execute(
                "SELECT COUNT(*) FROM demo_requests WHERE user_id=?",
                (query.from_user.id,)).fetchone()[0]
        await query.edit_message_text(
            f"شناسه کاربری: {query.from_user.id}\nتعداد درخواست‌های آزمایشی: {count}",
            reply_markup=back)
    elif data == "help":
        await query.edit_message_text(
            "راهنما:\n۱) شروع آزمایش را بزن.\n"
            "۲) یک گزینه نمایشی انتخاب کن.\n"
            "۳) شماره درخواست آزمایشی را دریافت می‌کنی.\n\n"
            "این نسخه پرداخت، فروش یا تحویل سرویس واقعی ندارد.",
            reply_markup=back)
    elif data == "support":
        msg = f"پشتیبانی: @{SUPPORT_USERNAME}" if SUPPORT_USERNAME else "شناسه پشتیبانی تنظیم نشده است."
        await query.edit_message_text(msg, reply_markup=back)


async def adminhelp(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not ADMIN_ID or not update.effective_user or update.effective_user.id != ADMIN_ID:
        return
    with connect() as db:
        count = db.execute("SELECT COUNT(*) FROM demo_requests").fetchone()[0]
        rows = db.execute(
            "SELECT option_name, COUNT(*) AS n FROM demo_requests GROUP BY option_name ORDER BY option_name"
        ).fetchall()
    summary = "\n".join(f"{r['option_name']}: {r['n']}" for r in rows) or "هنوز درخواستی ثبت نشده."
    await update.effective_message.reply_text(
        f"آمار ربات آزمایشی\nکل درخواست‌ها: {count}\n{summary}\n\n"
        "این نسخه فقط درخواست‌های نمایشی را ثبت می‌کند.")


telegram_app.add_handler(CommandHandler("start", start))
telegram_app.add_handler(CommandHandler("adminhelp", adminhelp))
telegram_app.add_handler(CallbackQueryHandler(callback))


@asynccontextmanager
async def lifespan(_: FastAPI):
    if not TOKEN:
        raise RuntimeError("BOT_TOKEN environment variable is required")
    if not WEBHOOK_SECRET:
        raise RuntimeError("WEBHOOK_SECRET environment variable is required")
    if not PUBLIC_URL:
        raise RuntimeError("Render must provide RENDER_EXTERNAL_URL")
    init_db()
    await telegram_app.initialize()
    await telegram_app.start()
    await telegram_app.bot.set_webhook(
        url=f"{PUBLIC_URL}/telegram", secret_token=WEBHOOK_SECRET,
        allowed_updates=Update.ALL_TYPES)
    try:
        yield
    finally:
        await telegram_app.bot.delete_webhook()
        await telegram_app.stop()
        await telegram_app.shutdown()


api = FastAPI(title="Shadonet Telegram Bot", lifespan=lifespan)


@api.get("/health")
async def health():
    return {"status": "ok"}


@api.post("/telegram")
async def telegram_webhook(
    request: Request,
    x_telegram_bot_api_secret_token: str | None = Header(default=None),
):
    if x_telegram_bot_api_secret_token != WEBHOOK_SECRET:
        raise HTTPException(status_code=403, detail="Invalid webhook secret")
    payload = await request.json()
    update = Update.de_json(payload, telegram_app.bot)
    await telegram_app.update_queue.put(update)
    return {"ok": True}
