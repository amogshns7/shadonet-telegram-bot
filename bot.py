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

PACKAGES = {
    "10": (10, 60500), "20": (20, 121000), "30": (30, 181500),
    "50": (50, 302500), "100": (100, 605000), "200": (200, 1210000),
}

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("shadonet")
telegram_app = Application.builder().token(TOKEN).build()


def connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
            username TEXT, package_gb INTEGER NOT NULL, price INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending', created_at TEXT NOT NULL
        )""")
        db.execute("""CREATE TABLE IF NOT EXISTS configs (
            id INTEGER PRIMARY KEY AUTOINCREMENT, package_gb INTEGER NOT NULL,
            config TEXT NOT NULL, used INTEGER NOT NULL DEFAULT 0, order_id INTEGER
        )""")


def toman(value):
    return f"{value:,}".replace(",", "،")


def home_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("⚡ خرید کانفیگ", callback_data="buy"),
         InlineKeyboardButton("🎁 سرور تستی", callback_data="test")],
        [InlineKeyboardButton("⚙️ مدیریت کانفیگ‌ها", callback_data="stock"),
         InlineKeyboardButton("👤 حساب کاربری", callback_data="account")],
        [InlineKeyboardButton("📚 راهنما", callback_data="help"),
         InlineKeyboardButton("☎️ ارتباط با پشتیبانی", callback_data="support")],
    ])


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(
        "به فروشگاه شادونت خوش آمدید 🌐\nاز منوی زیر انتخاب کنید:",
        reply_markup=home_keyboard())


async def show_packages(query):
    buttons = [[InlineKeyboardButton(
        f"{gb} گیگابایت — {toman(price)} تومان", callback_data=f"order:{key}")]
        for key, (gb, price) in PACKAGES.items()]
    buttons.append([InlineKeyboardButton("⬅️ بازگشت", callback_data="home")])
    await query.edit_message_text("حجم موردنظر را انتخاب کنید:",
                                  reply_markup=InlineKeyboardMarkup(buttons))


async def callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data or ""
    back = InlineKeyboardMarkup([[InlineKeyboardButton("بازگشت به منو", callback_data="home")]])

    if data == "home":
        await query.edit_message_text("منوی اصلی شادونت:", reply_markup=home_keyboard())
    elif data == "buy":
        await show_packages(query)
    elif data.startswith("order:"):
        key = data.split(":", 1)[1]
        if key not in PACKAGES:
            await query.edit_message_text("بسته انتخاب‌شده معتبر نیست.")
            return
        gb, price = PACKAGES[key]
        user = query.from_user
        with connect() as db:
            cur = db.execute(
                "INSERT INTO orders(user_id, username, package_gb, price, created_at) VALUES(?,?,?,?,?)",
                (user.id, user.username or "", gb, price, datetime.now(timezone.utc).isoformat()))
            order_id = cur.lastrowid
        await query.edit_message_text(
            f"سفارش شما ثبت شد.\nشماره سفارش: #{order_id}\nبسته: {gb} گیگابایت"
            f"\nمبلغ: {toman(price)} تومان\n\n"
            "درگاه پرداخت هنوز متصل نیست؛ این سفارش پرداخت‌شده محسوب نمی‌شود "
            "و کانفیگی به‌صورت خودکار تحویل داده نخواهد شد.", reply_markup=back)
        if ADMIN_ID:
            try:
                await context.bot.send_message(
                    ADMIN_ID, f"سفارش جدید #{order_id}\nکاربر: {user.id}\n"
                    f"بسته: {gb}GB\nمبلغ: {toman(price)} تومان")
            except Exception:
                log.exception("Admin notification failed")
    elif data == "test":
        await query.edit_message_text("فعلاً سرور تستی در سیستم ثبت نشده است.", reply_markup=back)
    elif data == "account":
        with connect() as db:
            count = db.execute("SELECT COUNT(*) FROM orders WHERE user_id=?",
                               (query.from_user.id,)).fetchone()[0]
        await query.edit_message_text(
            f"شناسه کاربری: {query.from_user.id}\nتعداد سفارش‌ها: {count}", reply_markup=back)
    elif data == "stock":
        await query.edit_message_text("مدیریت موجودی فقط برای مدیر فعال است. از دستور /stock استفاده کنید.",
                                      reply_markup=back)
    elif data == "help":
        await query.edit_message_text(
            "برای ثبت سفارش، خرید کانفیگ را انتخاب کنید. پرداخت آنلاین و تحویل خودکار هنوز راه‌اندازی نشده است.",
            reply_markup=back)
    elif data == "support":
        msg = f"پشتیبانی: @{SUPPORT_USERNAME}" if SUPPORT_USERNAME else "شناسه پشتیبانی تنظیم نشده است."
        await query.edit_message_text(msg, reply_markup=back)


def admin_only(update):
    return bool(ADMIN_ID and update.effective_user and update.effective_user.id == ADMIN_ID)


async def addconfig(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not admin_only(update):
        return
    if len(context.args) < 2 or context.args[0] not in PACKAGES:
        await update.effective_message.reply_text("فرمت: /addconfig 10 متن_کانفیگ")
        return
    gb = int(context.args[0])
    config = " ".join(context.args[1:]).strip()
    with connect() as db:
        db.execute("INSERT INTO configs(package_gb, config) VALUES(?,?)", (gb, config))
    await update.effective_message.reply_text(f"کانفیگ {gb}GB به موجودی اضافه شد.")


async def stock(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not admin_only(update):
        return
    with connect() as db:
        rows = db.execute(
            "SELECT package_gb, COUNT(*) AS count FROM configs WHERE used=0 "
            "GROUP BY package_gb ORDER BY package_gb").fetchall()
    report = "\n".join(f"{row['package_gb']}GB: {row['count']}" for row in rows) or "موجودی خالی است."
    await update.effective_message.reply_text("موجودی کانفیگ‌ها:\n" + report)


async def adminhelp(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if admin_only(update):
        await update.effective_message.reply_text(
            "دستورهای مدیر:\n/addconfig 10 متن_کانفیگ\n/stock\n"
            "پرداخت و تحویل خودکار هنوز پیاده‌سازی نشده‌اند.")


telegram_app.add_handler(CommandHandler("start", start))
telegram_app.add_handler(CommandHandler("addconfig", addconfig))
telegram_app.add_handler(CommandHandler("stock", stock))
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
async def telegram_webhook(request: Request, x_telegram_bot_api_secret_token: str | None = Header(default=None)):
    if x_telegram_bot_api_secret_token != WEBHOOK_SECRET:
        raise HTTPException(status_code=403, detail="Invalid webhook secret")
    payload = await request.json()
    update = Update.de_json(payload, telegram_app.bot)
    await telegram_app.update_queue.put(update)
    return {"ok": True}
