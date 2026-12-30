"""BRAINROT ARENA — Telegram-бот. Запуск: python bot.py"""
import asyncio
import logging
import os
import sys
from html import escape
from pathlib import Path

from aiogram import BaseMiddleware, Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ChatType, ParseMode
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import BotCommand, CallbackQuery, Message
from dotenv import load_dotenv

import admin
import battle
import game
import social
import ui
from db import DB, NotEnoughCoins
from ui import BACK, LINE, bar, btn, coins, kb, notify, send, show

ROOT = Path(__file__).parent
PAGE = 6

root = Router()  # спільні фільтр і реєстрація гравця для всіх розділів
router = Router()
opening: set[int] = set()  # гравці, у яких зараз крутиться кейс


class Register(BaseMiddleware):
    """Гарантує, що гравець є в базі ще до обробника."""

    async def __call__(self, handler, event, data):
        user = event.from_user
        data["is_new"] = data["db"].touch(user.id, user.full_name)
        return await handler(event, data)


root.message.filter(F.chat.type == ChatType.PRIVATE)
root.message.middleware(Register())
root.callback_query.middleware(Register())


# ---------- екрани: кожен повертає (картинка, текст, клавіатура) ----------

def menu_screen(db: DB, uid: int):
    u = db.user(uid)
    text = (
        f"🧠 <b>BRAINROT ARENA</b> 🧠\n{LINE}\n"
        f"Привіт, <b>{escape(u['name'])}</b>!\n"
        "Відкривай кейси, збирай Brainrot-персонажів, бийся на арені й піднімайся в топ.\n\n"
        f"💰 Баланс: <b>{coins(u['balance'])}</b>\n"
        f"⭐ Рівень: <b>{game.level(u['xp'])[0]}</b>"
    )
    return "menu", text, kb(
        [btn("🎁 Відкрити кейс", "cases", "success"), btn("⚔️ Арена", "battle", "danger")],
        [btn("🎒 Інвентар", "inv:0"), btn("👤 Профіль", "profile")],
        [btn("💵 Баланс", "balance"), btn("🏆 Топ гравців", "top:wealth")],
        [btn("📅 Щоденне", "daily"), btn("🔄 Обмін", "trades"), btn("👥 Друзі", "friends")],
        [btn("🎉 Забрати бонус", "bonus", "primary")],
    )


def profile_screen(db: DB, uid: int):
    u, inv = db.user(uid), db.inventory(uid)
    lvl, xp = game.level(u["xp"])
    place = next(i for i, r in enumerate(db.ranking("wealth"), 1) if r[0] == uid)
    best = f"{inv[0][0].emoji} {inv[0][0].name}" if inv else "поки немає"
    text = (
        f"👤 <b>{escape(u['name'])}</b>\n<code>ID {uid}</code>\n{LINE}\n"
        f"⭐ Рівень <b>{lvl}</b>\n{bar(xp, game.XP_PER_LEVEL)} {xp}/{game.XP_PER_LEVEL} XP\n\n"
        f"💰 Баланс: <b>{coins(u['balance'])}</b>\n"
        f"🎁 Відкрито кейсів: <b>{u['opened']}</b>\n"
        f"⚔️ Перемог: <b>{u['wins']}</b> із {u['fights']}\n"
        f"📚 Колекція: <b>{len(inv)}/{len(game.ITEMS)}</b>\n"
        f"💎 Найцінніший: <b>{best}</b>\n"
        f"🏆 Місце в топі: <b>#{place}</b>"
    )
    return "profile", text, kb([btn("🎒 Інвентар", "inv:0"), btn("🏆 Топ", "top:wealth")], BACK)


def balance_screen(db: DB, uid: int):
    u = db.user(uid)
    worth = sum(i.price * q for i, q in db.inventory(uid))
    text = (
        f"💵 <b>БАЛАНС</b>\n{LINE}\n"
        f"💰 Монети: <b>{coins(u['balance'])}</b>\n"
        f"🎒 Вартість інвентарю: <b>{coins(worth)}</b>\n"
        f"💼 Разом: <b>{coins(u['balance'] + worth)}</b>\n\n"
        "<b>Як заробити:</b>\n"
        f"• 🎉 бонус {coins(game.BONUS_AMOUNT)} кожні {game.BONUS_COOLDOWN // 3600} год\n"
        "• 📅 щоденний подарунок і завдання\n"
        "• ⚔️ перемоги на арені\n"
        f"• 👥 запрошення друзів: {coins(game.REFERRAL_BONUS)}\n"
        "• 💸 продаж предметів з інвентарю"
    )
    return "balance", text, kb([btn("🎉 Забрати бонус", "bonus", "primary")], BACK)


def cases_screen(db: DB, uid: int):
    text = (
        f"🎁 <b>КЕЙСИ</b>\n{LINE}\n"
        f"💰 Баланс: <b>{coins(db.user(uid)['balance'])}</b>\n\nОбери кейс:"
    )
    rows = [[btn(f"{c.emoji} {c.name} — {coins(c.price)}", f"case:{c.id}")]
            for c in game.CASES.values()]
    return "cases", text, kb(*rows, BACK)


def case_screen(db: DB, uid: int, case: game.Case):
    chances = []
    for rarity, pct in case.chances.items():
        icon, name = game.RARITIES[rarity]
        items = game.items_of(rarity)
        names = ", ".join(i.name for i in items[:3])
        if len(items) > 3:
            names += f" та ще {len(items) - 3}"
        chances.append(f"{icon} <b>{name} — {pct:g}%</b>\n<i>{names}</i>")
    text = (
        f"{case.emoji} <b>{case.name.upper()}</b>\n{LINE}\n"
        f"Ціна: <b>{coins(case.price)}</b>  •  +{case.xp} XP\n"
        f"Твій баланс: <b>{coins(db.user(uid)['balance'])}</b>\n\n" + "\n\n".join(chances)
    )
    return f"case_{case.id}", text, kb(
        [btn(f"🔓 Відкрити за {coins(case.price)}", f"open:{case.id}", "success")],
        [btn("⬅️ До кейсів", "cases")],
    )


def inventory_screen(db: DB, uid: int, page: int = 0):
    inv = db.inventory(uid)
    if not inv:
        return (
            "inventory",
            f"🎒 <b>ІНВЕНТАР</b>\n{LINE}\nТут поки порожньо. Відкрий свій перший кейс!",
            kb([btn("🎁 Відкрити кейс", "cases", "success")], BACK),
        )
    pages = (len(inv) + PAGE - 1) // PAGE
    page = max(0, min(page, pages - 1))
    text = (
        f"🎒 <b>ІНВЕНТАР</b>\n{LINE}\n"
        f"📚 Колекція: <b>{len(inv)}/{len(game.ITEMS)}</b>\n"
        f"📦 Предметів: <b>{sum(q for _, q in inv)}</b>\n"
        f"💰 Вартість: <b>{coins(sum(i.price * q for i, q in inv))}</b>\n\n"
        "Натисни на персонажа, щоб відкрити картку:"
    )
    rows = [[btn(f"{i.icon} {i.emoji} {i.name} ×{q}", f"item:{i.id}:{page}")]
            for i, q in inv[page * PAGE:(page + 1) * PAGE]]
    if pages > 1:
        rows.append([
            btn("◀️", f"inv:{(page - 1) % pages}"),
            btn(f"{page + 1}/{pages}", "noop"),
            btn("▶️", f"inv:{(page + 1) % pages}"),
        ])
    if any(q > 1 for _, q in inv):
        rows.append([btn("💸 Продати всі дублікати", "selldup", "danger")])
    return "inventory", text, kb(*rows, BACK)


def item_screen(db: DB, uid: int, item: game.Item, page: int):
    text = (
        f"{item.emoji} <b>{item.name}</b>\n{LINE}\n"
        f"Рідкість: {item.icon} <b>{item.rarity_name}</b>\n"
        f"Сила: ⚔️ <b>{item.power}</b>  •  ❤️ <b>{item.hp}</b>\n"
        f"Ціна продажу: <b>{coins(item.price)}</b>\n"
        f"У тебе: <b>{db.qty(uid, item.id)} шт.</b>"
    )
    return item.id, text, kb(
        [btn("⚔️ У бій", f"fighter:{item.id}", "primary"), btn("🔄 Обміняти", f"tnew:{item.id}")],
        [btn(f"💸 Продати 1 шт. за {coins(item.price)}", f"sell:{item.id}:{page}", "danger")],
        [btn("⬅️ До інвентарю", f"inv:{page}")],
    )


TOPS = {
    "wealth": ("💰", "Монети", "за багатством: монети + інвентар"),
    "opened": ("🎁", "Кейси", "за відкритими кейсами"),
    "wins": ("⚔️", "Бої", "за перемогами на арені"),
}


def top_screen(db: DB, uid: int, kind: str):
    ranking = db.ranking(kind)
    medals = {1: "🥇", 2: "🥈", 3: "🥉"}

    def line(place, row):
        name = escape(row[1][:24])
        value = coins(row[2]) if kind == "wealth" else f"{row[2]} {TOPS[kind][0]}"
        text = f"{medals.get(place, f'{place}.')} {name} — {value}"
        return f"<b>{text} ← ти</b>" if row[0] == uid else text

    lines = [line(p, r) for p, r in enumerate(ranking[:10], 1)]
    place = next(p for p, r in enumerate(ranking, 1) if r[0] == uid)
    if place > 10:
        lines += ["…", line(place, ranking[place - 1])]
    text = f"🏆 <b>ТОП ГРАВЦІВ</b>\n<i>{TOPS[kind][2]}</i>\n{LINE}\n" + "\n".join(lines)
    return "top", text, kb(
        [btn(("• " if kind == k else "") + f"{icon} {name}", f"top:{k}")
         for k, (icon, name, _) in TOPS.items()],
        BACK,
    )


# ---------- команди ----------

SCREENS = {
    "menu": menu_screen, "profile": profile_screen, "balance": balance_screen,
    "cases": cases_screen, "inventory": inventory_screen,
    "top": lambda db, uid: top_screen(db, uid, "wealth"),
    "battle": battle.arena_screen, "daily": social.daily_screen,
}


@router.message(CommandStart())
async def cmd_start(m: Message, command: CommandObject, db: DB, is_new: bool):
    uid, arg = m.from_user.id, command.args or ""
    if is_new and arg.startswith("ref_") and arg[4:].isdecimal() and len(arg) < 24:
        if db.invite(uid, int(arg[4:])):
            await m.answer(f"🎉 Тебе запросив друг: лови <b>{coins(game.REFERRAL_BONUS)}</b>!")
    if arg.startswith("trade_"):
        await send(m.bot, uid, *social.trade_screen(db, uid, arg[6:]))
        return
    await send(m.bot, uid, *menu_screen(db, uid))


@router.message(Command(*SCREENS))
async def cmd_screen(m: Message, command: CommandObject, db: DB):
    await send(m.bot, m.from_user.id, *SCREENS[command.command](db, m.from_user.id))


@router.message()
async def cmd_other(m: Message, db: DB):
    await send(m.bot, m.from_user.id, *menu_screen(db, m.from_user.id))


# ---------- кнопки ----------

@router.callback_query(F.data.in_({"menu", "profile", "balance", "cases", "battle", "daily"}))
async def cb_screen(cq: CallbackQuery, db: DB):
    await cq.answer()
    await show(cq, *SCREENS[cq.data](db, cq.from_user.id))


@router.callback_query(F.data.startswith("top:"))
async def cb_top(cq: CallbackQuery, db: DB):
    await cq.answer()
    await show(cq, *top_screen(db, cq.from_user.id, cq.data.split(":")[1]))


@router.callback_query(F.data == "bonus")
async def cb_bonus(cq: CallbackQuery, db: DB):
    wait = db.claim_bonus(cq.from_user.id)
    if wait:
        minutes = (wait + 59) // 60
        await cq.answer(f"⏳ Наступний бонус через {minutes // 60} год {minutes % 60} хв",
                        show_alert=True)
        return
    await cq.answer(f"🎉 Ти отримав {coins(game.BONUS_AMOUNT)}!", show_alert=True)
    await show(cq, *menu_screen(db, cq.from_user.id))


@router.callback_query(F.data.startswith("case:"))
async def cb_case(cq: CallbackQuery, db: DB):
    await cq.answer()
    await show(cq, *case_screen(db, cq.from_user.id, game.CASES[cq.data.split(":")[1]]))


@router.callback_query(F.data.startswith("open:"))
async def cb_open(cq: CallbackQuery, db: DB):
    uid, case = cq.from_user.id, game.CASES[cq.data.split(":")[1]]
    if uid in opening:
        await cq.answer("⏳ Кейс уже відкривається…")
        return
    opening.add(uid)
    try:
        try:
            # Предмет уже в базі до анімації: якщо бот впаде, гравець нічого не втратить.
            item, is_new = db.open_case(uid, case)
        except NotEnoughCoins:
            need = case.price - db.user(uid)["balance"]
            await cq.answer(f"Не вистачає {coins(need)}\nЗабери бонус або продай предмети.",
                            show_alert=True)
            return
        try:
            await cq.answer()
            for step in range(1, 4):
                fake = game.roll(case)
                await show(
                    cq, f"case_{case.id}",
                    f"{case.emoji} <b>Відкриваємо {case.name.lower()}…</b>\n\n"
                    f"🎰 {fake.icon} {fake.emoji} {fake.name}\n\n{bar(step, 3, 9)}",
                )
                await asyncio.sleep(ui.STEP_DELAY)
        except TelegramAPIError:
            pass  # анімація необов'язкова, результат покажемо в будь-якому разі
        big = item.rarity in ("legendary", "secret")
        text = (
            ("🎊🎊🎊 <b>ДЖЕКПОТ!</b> 🎊🎊🎊\n\n" if big else "🎉 <b>Тобі випав:</b>\n\n")
            + f"{item.emoji} <b>{item.name}</b>{'  🆕' if is_new else ''}\n{LINE}\n"
            f"Рідкість: {item.icon} <b>{item.rarity_name}</b>\n"
            f"Вартість: <b>{coins(item.price)}</b>\n"
            f"Досвід: <b>+{case.xp} XP</b>\n\n"
            f"💰 Баланс: <b>{coins(db.user(uid)['balance'])}</b>"
        )
        await show(cq, item.id, text, kb(
            [btn(f"🔄 Ще раз за {coins(case.price)}", f"open:{case.id}", "success")],
            [btn("🎁 Кейси", "cases"), btn("🎒 Інвентар", "inv:0")],
            BACK,
        ))
        if inviter := db.pay_inviter(uid):
            await notify(cq.bot, db, inviter,
                         f"👥 Твій друг <b>{escape(cq.from_user.full_name)}</b> відкрив перший кейс!\n"
                         f"Тобі нараховано <b>{coins(game.REFERRAL_BONUS)}</b>")
    finally:
        opening.discard(uid)


@router.callback_query(F.data.startswith("inv:"))
async def cb_inventory(cq: CallbackQuery, db: DB):
    await cq.answer()
    await show(cq, *inventory_screen(db, cq.from_user.id, int(cq.data.split(":")[1])))


@router.callback_query(F.data.startswith("item:"))
async def cb_item(cq: CallbackQuery, db: DB):
    _, item_id, page = cq.data.split(":")
    if not db.qty(cq.from_user.id, item_id):
        await cq.answer("Цього предмета в тебе вже немає")
        await show(cq, *inventory_screen(db, cq.from_user.id, int(page)))
        return
    await cq.answer()
    await show(cq, *item_screen(db, cq.from_user.id, game.ITEMS[item_id], int(page)))


@router.callback_query(F.data.startswith("sell:"))
async def cb_sell(cq: CallbackQuery, db: DB):
    _, item_id, page = cq.data.split(":")
    uid, item = cq.from_user.id, game.ITEMS[item_id]
    got = db.sell_one(uid, item)
    await cq.answer(f"💸 Продано: +{coins(got)}" if got else "Цього предмета в тебе вже немає")
    if db.qty(uid, item_id):
        await show(cq, *item_screen(db, uid, item, int(page)))
    else:
        await show(cq, *inventory_screen(db, uid, int(page)))


@router.callback_query(F.data == "selldup")
async def cb_sell_duplicates(cq: CallbackQuery, db: DB):
    count, total = db.sell_duplicates(cq.from_user.id)
    await cq.answer(f"💸 Продано {count} шт. за {coins(total)}" if count else "Дублікатів немає",
                    show_alert=bool(count))
    await show(cq, *inventory_screen(db, cq.from_user.id))


root.include_routers(admin.router, battle.router, social.router, router)


@router.callback_query()
async def cb_other(cq: CallbackQuery):
    await cq.answer()


# ---------- запуск ----------

async def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    load_dotenv(ROOT / ".env")
    token = os.getenv("BOT_TOKEN")
    if not token:
        sys.exit("Немає токена. Скопіюй .env.example у .env і встав BOT_TOKEN від @BotFather.")
    admins = {int(x) for x in os.getenv("ADMIN_IDS", "").replace(",", " ").split()}
    db = DB(str(ROOT / "brainrot.db"))
    bot = Bot(token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher(db=db, admins=admins)
    dp.include_router(root)
    try:
        await bot.set_my_commands([
            BotCommand(command="menu", description="🧠 Головне меню"),
            BotCommand(command="cases", description="🎁 Кейси"),
            BotCommand(command="battle", description="⚔️ Арена"),
            BotCommand(command="daily", description="📅 Подарунок і завдання"),
            BotCommand(command="inventory", description="🎒 Інвентар"),
            BotCommand(command="profile", description="👤 Профіль"),
            BotCommand(command="balance", description="💵 Баланс"),
            BotCommand(command="top", description="🏆 Топ гравців"),
        ])
        await dp.start_polling(bot)
    finally:
        await bot.session.close()
        db.close()


if __name__ == "__main__":
    asyncio.run(main())
