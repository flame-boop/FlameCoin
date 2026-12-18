import asyncio
import os
import sqlite3
import time

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from aiohttp import web

TOKEN = os.environ["BOT_TOKEN"]
START_COINS = 1000
DAILY_COINS = 500
DAILY_COOLDOWN = 24 * 3600

bot = Bot(TOKEN)
dp = Dispatcher()

db = sqlite3.connect("bot.db")
db.execute(
    "CREATE TABLE IF NOT EXISTS users ("
    "id INTEGER PRIMARY KEY, name TEXT, coins INTEGER, last_daily REAL DEFAULT 0)"
)
db.commit()


def get_user(user):
    row = db.execute("SELECT coins, last_daily FROM users WHERE id=?", (user.id,)).fetchone()
    if row is None:
        db.execute(
            "INSERT INTO users (id, name, coins) VALUES (?, ?, ?)",
            (user.id, user.full_name, START_COINS),
        )
        db.commit()
        return START_COINS, 0.0
    db.execute("UPDATE users SET name=? WHERE id=?", (user.full_name, user.id))
    db.commit()
    return row


def coins(uid):
    row = db.execute("SELECT coins FROM users WHERE id=?", (uid,)).fetchone()
    return row[0] if row else 0


def add(uid, amount):
    db.execute("UPDATE users SET coins = coins + ? WHERE id=?", (amount, uid))
    db.commit()


def parse_bet(command: CommandObject, user):
    balance, _ = get_user(user)
    if not command.args or not command.args.split()[0].isdigit():
        return None, "Укажи ставку числом, например: /slots 100"
    bet = int(command.args.split()[0])
    if bet < 10:
        return None, "Минимальная ставка — 10 🪙"
    if bet > balance:
        return None, f"Не хватает монет. У тебя {balance} 🪙"
    return bet, None


@dp.message(Command("start", "help"))
async def start(m: Message):
    get_user(m.from_user)
    await m.answer(
        "🎮 <b>Игровой бот</b>\n\n"
        "/balance — твой баланс\n"
        "/daily — бонус раз в сутки\n"
        "/slots 100 — слоты 🎰 (джекпот x10)\n"
        "/dice 100 — кубики против бота 🎲\n"
        "/duel 100 — дуэль с другом (ответом на его сообщение) ⚔️\n"
        "/top — лучшие игроки чата",
        parse_mode="HTML",
    )


@dp.message(Command("balance"))
async def balance(m: Message):
    b, _ = get_user(m.from_user)
    await m.reply(f"💰 Твой баланс: {b} 🪙")


@dp.message(Command("daily"))
async def daily(m: Message):
    _, last = get_user(m.from_user)
    left = DAILY_COOLDOWN - (time.time() - last)
    if left > 0:
        h, mi = int(left // 3600), int(left % 3600 // 60)
        return await m.reply(f"⏳ Бонус будет через {h} ч {mi} мин")
    add(m.from_user.id, DAILY_COINS)
    db.execute("UPDATE users SET last_daily=? WHERE id=?", (time.time(), m.from_user.id))
    db.commit()
    await m.reply(f"🎁 +{DAILY_COINS} 🪙! Баланс: {coins(m.from_user.id)}")


@dp.message(Command("top"))
async def top(m: Message):
    rows = db.execute("SELECT name, coins FROM users ORDER BY coins DESC LIMIT 10").fetchall()
    medals = ["🥇", "🥈", "🥉"] + ["▫️"] * 7
    text = "🏆 <b>Топ игроков</b>\n\n" + "\n".join(
        f"{medals[i]} {n} — {c} 🪙" for i, (n, c) in enumerate(rows)
    )
    await m.answer(text, parse_mode="HTML")


@dp.message(Command("slots"))
async def slots(m: Message, command: CommandObject):
    bet, err = parse_bet(command, m.from_user)
    if err:
        return await m.reply(err)
    add(m.from_user.id, -bet)
    d = await m.answer_dice(emoji="🎰")
    await asyncio.sleep(3)
    v = d.dice.value
    if v == 64:
        win, text = bet * 10, "🎉 ДЖЕКПОТ 777! x10"
    elif v in (1, 22, 43):
        win, text = bet * 5, "🔥 Три в ряд! x5"
    else:
        win, text = 0, "😔 Не повезло"
    add(m.from_user.id, win)
    await m.reply(f"{text}\nБаланс: {coins(m.from_user.id)} 🪙")


@dp.message(Command("dice"))
async def dice(m: Message, command: CommandObject):
    bet, err = parse_bet(command, m.from_user)
    if err:
        return await m.reply(err)
    add(m.from_user.id, -bet)
    me = await m.answer_dice(emoji="🎲")
    bot_roll = await m.answer_dice(emoji="🎲")
    await asyncio.sleep(3.5)
    a, b = me.dice.value, bot_roll.dice.value
    if a > b:
        add(m.from_user.id, bet * 2)
        text = f"🎉 Ты выиграл +{bet} 🪙"
    elif a == b:
        add(m.from_user.id, bet)
        text = "🤝 Ничья, ставка возвращена"
    else:
        text = f"😔 Проиграл −{bet} 🪙"
    await m.reply(f"Ты: {a} | Бот: {b}\n{text}\nБаланс: {coins(m.from_user.id)} 🪙")


@dp.message(Command("duel"))
async def duel(m: Message, command: CommandObject):
    if not m.reply_to_message or m.reply_to_message.from_user.is_bot:
        return await m.reply("Ответь командой /duel 100 на сообщение друга ⚔️")
    target = m.reply_to_message.from_user
    if target.id == m.from_user.id:
        return await m.reply("Нельзя драться с самим собой 🙃")
    bet, err = parse_bet(command, m.from_user)
    if err:
        return await m.reply(err)
    kb = InlineKeyboardMarkup(
        inline_keyboard=[[
            InlineKeyboardButton(
                text="⚔️ Принять",
                callback_data=f"duel:{m.from_user.id}:{target.id}:{bet}",
            )
        ]]
    )
    await m.answer(
        f"⚔️ {m.from_user.full_name} вызывает {target.full_name} на дуэль!\nСтавка: {bet} 🪙",
        reply_markup=kb,
    )


@dp.callback_query(F.data.startswith("duel:"))
async def duel_accept(c: CallbackQuery):
    _, a_id, b_id, bet = c.data.split(":")
    a_id, b_id, bet = int(a_id), int(b_id), int(bet)
    if c.from_user.id != b_id:
        return await c.answer("Эта дуэль не для тебя", show_alert=True)
    get_user(c.from_user)
    if coins(a_id) < bet or coins(b_id) < bet:
        await c.message.edit_text("Дуэль отменена: не хватает монет 😢")
        return await c.answer()
    await c.message.edit_reply_markup(reply_markup=None)
    add(a_id, -bet)
    add(b_id, -bet)
    d1 = await c.message.answer_dice(emoji="🎲")
    d2 = await c.message.answer_dice(emoji="🎲")
    await asyncio.sleep(3.5)
    v1, v2 = d1.dice.value, d2.dice.value
    if v1 == v2:
        add(a_id, bet)
        add(b_id, bet)
        text = "🤝 Ничья, ставки возвращены"
    else:
        winner = a_id if v1 > v2 else b_id
        add(winner, bet * 2)
        name = db.execute("SELECT name FROM users WHERE id=?", (winner,)).fetchone()[0]
        text = f"🏆 Победил {name}! +{bet} 🪙"
    await c.message.answer(f"Кубики: {v1} vs {v2}\n{text}")
    await c.answer()


async def health(request):
    return web.Response(text="ok")


async def main():
    # Мини-сервер, чтобы бесплатный хостинг видел, что сервис жив
    app = web.Application()
    app.router.add_get("/", health)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", int(os.environ.get("PORT", 8080))).start()
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
