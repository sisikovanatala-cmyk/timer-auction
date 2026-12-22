import asyncio
import logging
import math
import re
import sqlite3
from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import Command
from aiogram.types import (
    Message,
    LabeledPrice,
    PreCheckoutQuery,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    WebAppInfo,
)

# ================= НАСТРОЙКИ =================
BOT_TOKEN = "9179934240:AAHLAAz1gM-fOvObAG_sQrhbRqsy8grh6J0"
ADMIN_ID = 58324324
WEBAPP_URL = "https://github.io"
# =============================================

logging.basicConfig(level=logging.INFO)
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()
router = Router()
dp.include_router(router)

conn = sqlite3.connect("timer_auction.db")
cur = conn.cursor()
cur.execute("""
CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    username TEXT,
    notify INTEGER DEFAULT 1
)
""")
cur.execute("""
CREATE TABLE IF NOT EXISTS lots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT,
    seller_id INTEGER,
    is_official INTEGER,
    current_price INTEGER,
    has_first_bid INTEGER DEFAULT 0,
    leader_id INTEGER DEFAULT 0,
    leader_username TEXT DEFAULT '',
    last_charge_id TEXT DEFAULT '',
    status TEXT DEFAULT 'waiting'
)
""")
conn.commit()

active_timers = {}


def get_min_next_bid(current_price: int, has_first_bid: int) -> int:
    if not has_first_bid:
        return current_price
    return math.ceil(current_price * 1.2)


async def broadcast_start(lot_id: int, title: str, price: int):
    cur.execute("SELECT user_id FROM users WHERE notify = 1")
    users = cur.fetchall()
    text = (
        f"🔥 <b>Начался аукцион в TIMER!</b>\n\n"
        f"Лот: <b>{title}</b>\n"
        f"Первая ставка: <b>{price} ⭐</b>\n"
        f"⏳ До конца стартового отсчёта: <b>5 минут</b>!\n\n"
        f"Успей перебить ставку (+20%)!"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⏱ Открыть Timer", web_app=WebAppInfo(url=WEBAPP_URL))]
    ])
    for (uid,) in users:
        try:
            await bot.send_message(uid, text, parse_mode="HTML", reply_markup=kb)
        except Exception:
            pass


async def auction_timer_worker(lot_id: int, seconds: int):
    try:
        await asyncio.sleep(seconds)
        cur.execute(
            "SELECT title, seller_id, is_official, current_price, leader_id, leader_username, status FROM lots WHERE id = ?",
            (lot_id,),
        )
        lot = cur.fetchone()
        if not lot or lot[6] == "finished":
            return

        title, seller_id, is_official, final_price, leader_id, leader_username, _ = lot
        cur.execute("UPDATE lots SET status = 'finished' WHERE id = ?", (lot_id,))
        conn.commit()

        if is_official:
            fee = 0
            seller_payout = final_price
        else:
            fee = math.ceil(final_price * 0.05)
            seller_payout = final_price - fee

        if leader_id:
            try:
                await bot.send_message(
                    leader_id,
                    f"🏆 <b>Поздравляем! Ты выиграл лот {title}!</b>\n"
                    f"Финальная ставка: <b>{final_price} ⭐</b>.\n"
                    f"Гарант скоро свяжется с тобой для передачи!",
                    parse_mode="HTML",
                )
            except Exception:
                pass

        await bot.send_message(
            ADMIN_ID,
            f"🏁 <b>Аукцион #{lot_id} ({title}) завершён!</b>\n"
            f"🏆 Победитель: @{leader_username} (ID: <code>{leader_id}</code>)\n"
            f"💰 Финальная ставка: <b>{final_price} ⭐</b>\n"
            f"🛡 Комиссия площадки (5%): <b>{fee} ⭐</b>\n"
            f"📤 К выплате продавцу (ID <code>{seller_id}</code>): <b>{seller_payout} ⭐</b>",
            parse_mode="HTML",
        )
    except asyncio.CancelledError:
        pass


@router.message(Command("start"))
async def cmd_start(message: Message):
    cur.execute(
        "INSERT OR IGNORE INTO users (user_id, username) VALUES (?, ?)",
        (message.from_user.id, message.from_user.username or ""),
    )
    conn.commit()

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⏱ Запустить аукцион TIMER", web_app=WebAppInfo(url=WEBAPP_URL))],
        [InlineKeyboardButton(text="📋 Список активных лотов", callback_data="list_lots")],
    ])
    await message.answer(
        "⏱ <b>Добро пожаловать в TIMER!</b>\n\n"
        "• Короткие юзернеймы (4–5 букв) и NFT-подарки\n"
        "• После 1-й ставки — <b>5 минут</b> и рассылка\n"
        "• После перебития (+20%) — быстрый таймер <b>45 секунд</b>\n"
        "• Перебитые Stars <b>моментально возвращаются</b>!\n"
        "• Комиссия гаранта на чужие лоты — всего <b>5%</b>",
        parse_mode="HTML",
        reply_markup=kb,
    )


@router.message(Command("add_official"))
async def cmd_add_official(message: Message):
    if message.from_user.id != ADMIN_ID:
        return
    parts = message.text.split()
    if len(parts) < 3:
        await message.answer("Формат: <code>/add_official rywyn 10</code>", parse_mode="HTML")
        return

    title = "@" + parts[1].lstrip("@").lower()
    price = int(parts[2])
    cur.execute(
        "INSERT INTO lots (title, seller_id, is_official, current_price) VALUES (?, ?, 1, ?)",
        (title, ADMIN_ID, price),
    )
    conn.commit()
    await message.answer(f"✅ Официальный лот <b>{title}</b> добавлен за <b>{price} ⭐</b>!", parse_mode="HTML")


@router.message(Command("sell"))
async def cmd_sell(message: Message):
    parts = message.text.split()
    if len(parts) < 3:
        await message.answer(
            "Чтобы выставить свой ник (4–5 букв), напиши:\n<code>/sell твойник 20</code>",
            parse_mode="HTML",
        )
        return

    raw_nick = parts[1].lstrip("@").lower()
    if not re.fullmatch(r"[a-z0-9]{4,5}", raw_nick):
        await message.answer("❌ Принимаются только юзернеймы длиной <b>строго 4 или 5 латинских букв/цифр</b>!", parse_mode="HTML")
        return

    try:
        price = int(parts[2])
        if price < 5:
            raise ValueError
    except ValueError:
        await message.answer("❌ Стартовая цена должна быть числом от 5 ⭐.")
        return

    title = f"@{raw_nick}"
    cur.execute(
        "INSERT INTO lots (title, seller_id, is_official, current_price) VALUES (?, ?, 0, ?)",
        (title, message.from_user.id, price),
    )
    lot_id = cur.lastrowid
    conn.commit()

    await message.answer(
        f"✅ Лот <b>{title}</b> (#{lot_id}) выставлен со стартовой ценой <b>{price} ⭐</b>!\n"
        f"После победы покупателя и передачи ника ты получишь <b>95%</b> в Stars (комиссия гаранта 5%).",
        parse_mode="HTML",
    )


@router.message(Command("bid"))
async def cmd_bid(message: Message):
    parts = message.text.split()
    if len(parts) < 3:
        await message.answer("Формат ставки: <code>/bid ID_лота сумма_звёзд</code>", parse_mode="HTML")
        return

    lot_id = int(parts[1])
    amount = int(parts[2])

    cur.execute("SELECT title, current_price, has_first_bid, status FROM lots WHERE id = ?", (lot_id,))
    lot = cur.fetchone()
    if not lot or lot[3] == "finished":
        await message.answer("❌ Лот не найден или аукцион уже завершён.")
        return

    title, current_price, has_first_bid, _ = lot
    min_bid = get_min_next_bid(current_price, has_first_bid)
    if amount < min_bid:
        await message.answer(f"❌ Минимальная ставка для <b>{title}</b> сейчас: <b>{min_bid} ⭐</b> (+20%).", parse_mode="HTML")
        return

    await bot.send_invoice(
        chat_id=message.chat.id,
        title=f"Ставка на {title}",
        description=f"Аукцион TIMER • Лот #{lot_id}. При перебитии звёзды вернутся автоматически!",
        payload=f"bid:{lot_id}:{amount}",
        currency="XTR",
        prices=[LabeledPrice(label=f"Ставка {amount} Stars", amount=amount)],
    )


@router.pre_checkout_query()
async def process_pre_checkout(query: PreCheckoutQuery):
    await query.answer(ok=True)


@router.message(F.successful_payment)
async def process_successful_payment(message: Message):
    payment = message.successful_payment
    _, lot_id_str, amount_str = payment.invoice_payload.split(":")
    lot_id = int(lot_id_str)
    amount = int(amount_str)
    charge_id = payment.telegram_payment_charge_id

    cur.execute(
        "SELECT title, current_price, has_first_bid, leader_id, last_charge_id, status FROM lots WHERE id = ?",
        (lot_id,),
    )
    lot = cur.fetchone()

    if not lot or lot[5] == "finished" or amount < get_min_next_bid(lot[1], lot[2]):
        await bot.refund_star_payment(user_id=message.from_user.id, telegram_payment_charge_id=charge_id)
        await message.answer("⚠️ Ставку успели перебить! Твои звёзды моментально возвращены на баланс.")
        return

    title, _, has_first_bid, prev_leader_id, prev_charge_id, _ = lot

    if has_first_bid and prev_leader_id and prev_charge_id:
        try:
            await bot.refund_star_payment(user_id=prev_leader_id, telegram_payment_charge_id=prev_charge_id)
            await bot.send_message(
                prev_leader_id,
                f"⚡ Твою ставку на <b>{title}</b> перебили! Предыдущие Stars моментально вернулись тебе на счёт.",
                parse_mode="HTML",
            )
        except Exception as e:
            logging.error(f"Ошибка возврата Stars: {e}")

    cur.execute(
        """
        UPDATE lots
        SET current_price = ?, has_first_bid = 1, leader_id = ?, leader_username = ?, last_charge_id = ?, status = 'active'
        WHERE id = ?
        """,
        (amount, message.from_user.id, message.from_user.username or str(message.from_user.id), charge_id, lot_id),
    )
    conn.commit()

    if lot_id in active_timers:
        active_timers[lot_id].cancel()

    if not has_first_bid:
        active_timers[lot_id] = asyncio.create_task(auction_timer_worker(lot_id, 300))
