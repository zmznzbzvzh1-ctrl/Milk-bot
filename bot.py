import os, asyncio, sqlite3, threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from aiogram import Bot, Dispatcher, F
from aiogram.types import (
    Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton,
    LabeledPrice, PreCheckoutQuery, ContentType
)
from aiogram.filters import Command, CommandObject
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.context import FSMContext

BOT_TOKEN = os.environ["BOT_TOKEN"]
ADMIN_ID = int(os.environ["ADMIN_ID"])
CHANNEL_URL = "https://t.me/milkshaker11"
STARS_PER_TICKET = 1
REF_BONUS = 20      # пригласившему
REF_NEW = 5         # новому

bot = Bot(BOT_TOKEN)
dp = Dispatcher()

conn = sqlite3.connect("bot.db", check_same_thread=False)
cur = conn.cursor()
cur.execute("""CREATE TABLE IF NOT EXISTS users(
    user_id INTEGER PRIMARY KEY,
    username TEXT,
    tickets INTEGER DEFAULT 0,
    referred_by INTEGER DEFAULT NULL,
    ref_paid INTEGER DEFAULT 0
)""")
cur.execute("""CREATE TABLE IF NOT EXISTS media(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT, file_id TEXT, caption TEXT, added_by INTEGER
)""")
cur.execute("""CREATE TABLE IF NOT EXISTS offers(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER, username TEXT, kind TEXT,
    file_id TEXT, note TEXT, status TEXT DEFAULT 'pending'
)""")
conn.commit()

def ensure_user(uid, username=None):
    cur.execute("INSERT OR IGNORE INTO users(user_id,username) VALUES(?,?)", (uid, username))
    if username:
        cur.execute("UPDATE users SET username=? WHERE user_id=? AND (username IS NULL OR username='')", (username, uid))
    conn.commit()

def get_tickets(uid):
    cur.execute("SELECT tickets FROM users WHERE user_id=?", (uid,))
    r = cur.fetchone()
    return r[0] if r else 0

def add_tickets(uid, n):
    cur.execute("INSERT INTO users(user_id,tickets) VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET tickets=tickets+?", (uid, n, n))
    conn.commit()

def get_ref(uid):
    cur.execute("SELECT referred_by, ref_paid FROM users WHERE user_id=?", (uid,))
    r = cur.fetchone()
    return (r[0], r[1]) if r else (None, 0)

def main_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📤 Предложка", callback_data="offer")],
        [InlineKeyboardButton(text="🎟 Купить билеты", callback_data="buy")],
        [InlineKeyboardButton(text="🤖 Создать бота", callback_data="create_bot")],
        [InlineKeyboardButton(text="🎬 Смотреть видео", callback_data="watch_video")],
        [InlineKeyboardButton(text="🖼 Смотреть фото", callback_data="watch_photo")],
        [InlineKeyboardButton(text="👥 Рефералка", callback_data="ref")],
        [InlineKeyboardButton(text="📢 Канал", url=CHANNEL_URL)],
    ])

def back_kb():
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data="menu")]])

class OfferStates(StatesGroup):
    waiting_username = State()
    waiting_media = State()

class CommentStates(StatesGroup):
    waiting_screenshot = State()
    waiting_text = State()

class AdminStates(StatesGroup):
    waiting_sum = State()

# ---------- СТАРТ / РЕФЕРАЛКА ----------
@dp.message(Command("start"))
async def start(m: Message, command: CommandObject):
    uid = m.from_user.id
    ensure_user(uid, m.from_user.username)
    arg = command.args
    ref, paid = get_ref(uid)
    if arg and arg.isdigit():
        ref_id = int(arg)
        if ref_id != uid and ref is None and paid == 0:
            cur.execute("SELECT 1 FROM users WHERE user_id=?", (ref_id,))
            if cur.fetchone():
                cur.execute("UPDATE users SET referred_by=? WHERE user_id=?", (ref_id, uid))
                cur.execute("UPDATE users SET ref_paid=1 WHERE user_id=?", (uid,))
                add_tickets(ref_id, REF_BONUS)
                add_tickets(uid, REF_NEW)
                conn.commit()
                try:
                    await bot.send_message(ref_id, f"По твоей ссылке зашёл новый юзер. +{REF_BONUS} билетов.")
                except Exception:
                    pass
    await m.answer(
        f"Drop DALBAEB. Билетов у тебя: {get_tickets(uid)}.\n"
        f"Твоя реф-ссылка: https://t.me/{(await bot.me()).username}?start={uid}\n"
        f"За каждого приведённого: +{REF_BONUS} тебе, +{REF_NEW} ему.",
        reply_markup=main_kb()
    )

@dp.callback_query(F.data == "menu")
async def menu(c: CallbackQuery):
    await c.message.edit_text(f"Drop DALBAEB. Билетов: {get_tickets(c.from_user.id)}. Выбирай:", reply_markup=main_kb())

@dp.callback_query(F.data == "ref")
async def ref_menu(c: CallbackQuery):
    me = await bot.me()
    uid = c.from_user.id
    await c.message.edit_text(
        f"Твоя реф-ссылка:\nhttps://t.me/{me.username}?start={uid}\n\n"
        f"За каждого, кто активирует бота по ней: +{REF_BONUS} тебе, +{REF_NEW} ему.",
        reply_markup=back_kb()
    )

# ---------- ПРЕДЛОЖКА ФОТО/ВИДЕО ----------
@dp.callback_query(F.data == "offer")
async def offer_start(c: CallbackQuery, state: FSMContext):
    await c.message.edit_text("Укажи свой юзернейм (без @):", reply_markup=back_kb())
    await state.set_state(OfferStates.waiting_username)

@dp.message(OfferStates.waiting_username)
async def offer_username(m: Message, state: FSMContext):
    await state.update_data(username=m.text.strip().lstrip("@"))
    await m.answer("Кинь фото (1 билет) или видео (2 билета).")
    await state.set_state(OfferStates.waiting_media)

@dp.message(OfferStates.waiting_media, F.photo | F.video)
async def offer_media(m: Message, state: FSMContext):
    data = await state.get_data()
    uname = data.get("username", "unknown")
    if m.photo:
        kind, file_id, reward = "photo", m.photo[-1].file_id, 1
    else:
        kind, file_id, reward = "video", m.video.file_id, 2
    cur.execute("INSERT INTO offers(user_id,username,kind,file_id) VALUES(?,?,?,?)",
                (m.from_user.id, uname, kind, file_id))
    conn.commit()
    add_tickets(m.from_user.id, reward)
    await m.answer(f"Принято. Начислено {reward} билет(ов). Всего: {get_tickets(m.from_user.id)}.", reply_markup=main_kb())
    await state.clear()
    try:
        await bot.send_message(ADMIN_ID, f"Новая предложка: @{uname}, {kind}, начислено {reward}.")
    except Exception:
        pass

# ---------- КОММЕНТАРИЙ С ХЕШТЕГОМ -> СКРИН В ПРЕДЛОЖКУ -> АДМИН ВЫБИРАЕТ СУММУ ----------
@dp.message(F.text.lower().contains("milkshaker11"))
async def comment_trigger(m: Message, state: FSMContext):
    if m.from_user.id == ADMIN_ID:
        return
    await state.set_state(CommentStates.waiting_screenshot)
    await m.answer("Вижу упоминание milkshaker11. Пришли скрин комментария, админ начислит билеты.")

@dp.message(CommentStates.waiting_screenshot, F.photo | F.video)
async def comment_screenshot(m: Message, state: FSMContext):
    if m.photo:
        kind, file_id = "photo", m.photo[-1].file_id
    else:
        kind, file_id = "video", m.video.file_id
    await state.update_data(comment_kind=kind, comment_file=file_id)
    await m.answer("Теперь напиши текст комментария (что именно ты написал).")
    await state.set_state(CommentStates.waiting_text)

@dp.message(CommentStates.waiting_text)
async def comment_text(m: Message, state: FSMContext):
    data = await state.get_data()
    cur.execute("INSERT INTO offers(user_id,username,kind,file_id,note) VALUES(?,?,?,?,?)",
                (m.from_user.id, m.from_user.username or "unknown",
                 data.get("comment_kind","photo"), data.get("comment_file",""), m.text))
    conn.commit()
    oid = cur.lastrowid
    await m.answer("Скрин отправлен на проверку админу.")
    await state.clear()

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="+5", callback_data=f"award:{oid}:5"),
         InlineKeyboardButton(text="+10", callback_data=f"award:{oid}:10")],
        [InlineKeyboardButton(text="+20", callback_data=f"award:{oid}:20"),
         InlineKeyboardButton(text="+50", callback_data=f"award:{oid}:50")],
        [InlineKeyboardButton(text="✏️ Своя сумма", callback_data=f"award_custom:{oid}")],
    ])
    caption = f"Скрин от @{m.from_user.username or m.from_user.id}:\n{m.text}"
    if data.get("comment_kind") == "photo":
        await bot.send_photo(ADMIN_ID, data["comment_file"], caption=caption, reply_markup=kb)
    else:
        await bot.send_video(ADMIN_ID, data["comment_file"], caption=caption, reply_markup=kb)

@dp.callback_query(F.data.startswith("award:"))
async def award_fixed(c: CallbackQuery):
    _, oid, n = c.data.split(":")
    oid, n = int(oid), int(n)
    cur.execute("SELECT user_id FROM offers WHERE id=?", (oid,))
    r = cur.fetchone()
    if r:
        add_tickets(r[0], n)
        cur.execute("UPDATE offers SET status='paid' WHERE id=?", (oid,))
        conn.commit()
        await c.message.edit_caption(caption=(c.message.caption or "") + f"\n\n✅ Начислено {n} билетов.")
    await c.answer(f"+{n}")

@dp.callback_query(F.data.startswith("award_custom:"))
async def award_custom(c: CallbackQuery, state: FSMContext):
    oid = int(c.data.split(":")[1])
    await state.update_data(oid=oid)
    await c.message.answer("Введи сумму билетов числом:")
    await state.set_state(AdminStates.waiting_sum)

@dp.message(AdminStates.waiting_sum)
async def award_sum(m: Message, state: FSMContext):
    if not m.text.isdigit():
        await m.answer("Только число.")
        return
    n = int(m.text)
    data = await state.get_data()
    oid = data["oid"]
    cur.execute("SELECT user_id FROM offers WHERE id=?", (oid,))
    r = cur.fetchone()
    if r:
        add_tickets(r[0], n)
        cur.execute("UPDATE offers SET status='paid' WHERE id=?", (oid,))
        conn.commit()
        await m.answer(f"Начислено {n} билетов.")
    await state.clear()

# ---------- ПОКУПКА БИЛЕТОВ (TELEGRAM STARS) ----------
@dp.callback_query(F.data == "buy")
async def buy(c: CallbackQuery):
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="1 билет = 1 ⭐", callback_data="buy_1")],
        [InlineKeyboardButton(text="5 билетов = 5 ⭐", callback_data="buy_5")],
        [InlineKeyboardButton(text="10 билетов = 10 ⭐", callback_data="buy_10")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="menu")],
    ])
    await c.message.edit_text("Выбери пакет:", reply_markup=kb)

@dp.callback_query(F.data.startswith("buy_"))
async def buy_pack(c: CallbackQuery):
    n = int(c.data.split("_")[1])
    await bot.send_invoice(
        chat_id=c.from_user.id,
        title=f"{n} билет(ов)",
        description=f"Покупка {n} билетов за {n} звёзд",
        payload=f"tickets:{n}",
        provider_token="",
        currency="XTR",
        prices=[LabeledPrice(label=f"{n} билет(ов)", amount=n)],
    )
    await c.answer()

@dp.pre_checkout_query()
async def pre_checkout(q: PreCheckoutQuery):
    await bot.answer_pre_checkout_query(q.id, ok=True)

@dp.message(F.successful_payment)
async def paid(m: Message):
    payload = m.successful_payment.invoice_payload
    n = int(payload.split(":")[1])
    add_tickets(m.from_user.id, n)
    await m.answer(f"Оплачено. +{n} билетов. Всего: {get_tickets(m.from_user.id)}.")

# ---------- СОЗДАТЬ БОТА ----------
@dp.callback_query(F.data == "create_bot")
async def create_bot(c: CallbackQuery):
    await c.message.edit_text(
        "Личный бот: на бесплатном хостинге это Render + отдельный токен от @BotFather.\n"
        "Напиши в чат свой юзернейм и токен — разверну копию с твоими данными.",
        reply_markup=back_kb()
    )

# ---------- СМОТРЕТЬ ВИДЕО / ФОТО ----------
@dp.callback_query(F.data == "watch_video")
async def watch_video(c: CallbackQuery):
    cur.execute("SELECT file_id, caption FROM media WHERE kind='video' ORDER BY id DESC LIMIT 1")
    r = cur.fetchone()
    if not r:
        await c.message.edit_text("Видео пока нет.", reply_markup=back_kb())
        return
    await bot.send_video(c.from_user.id, r[0], caption=r[1] or "")
    await c.message.edit_text("Видео отправлено.", reply_markup=back_kb())

@dp.callback_query(F.data == "watch_photo")
async def watch_photo(c: CallbackQuery):
    cur.execute("SELECT file_id, caption FROM media WHERE kind='photo' ORDER BY id DESC LIMIT 1")
    r = cur.fetchone()
    if not r:
        await c.message.edit_text("Фото пока нет.", reply_markup=back_kb())
        return
    await bot.send_photo(c.from_user.id, r[0], caption=r[1] or "")
    await c.message.edit_text("Фото отправлено.", reply_markup=back_kb())

# ---------- АДМИН: ДОБАВИТЬ МЕДИА ----------
@dp.message(F.from_user.id == ADMIN_ID, F.video | F.photo)
async def admin_add(m: Message):
    if m.photo:
        cur.execute("INSERT INTO media(kind,file_id,caption,added_by) VALUES('photo',?,?,?)",
                    (m.photo[-1].file_id, m.caption or "", m.from_user.id))
    else:
        cur.execute("INSERT INTO media(kind,file_id,caption,added_by) VALUES('video',?,?,?)",
                    (m.video.file_id, m.caption or "", m.from_user.id))
    conn.commit()
    await m.answer("Медиа добавлено в базу.")

# ---------- HTTP ДЛЯ RENDER ----------
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"ok")

def run_http():
    port = int(os.environ.get("PORT", 10000))
    HTTPServer(("0.0.0.0", port), H).serve_forever()

async def main():
    await dp.start_polling(bot)

if __name__ == "__main__":
    threading.Thread(target=run_http, daemon=True).start()
    asyncio.run(main())
