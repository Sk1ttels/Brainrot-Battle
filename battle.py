"""Арена: бої з ботом і з іншими гравцями."""
import asyncio
from html import escape

from aiogram import F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.types import CallbackQuery

import game
import ui
from db import DB, NotEnoughCoins
from ui import BACK, LINE, bar, btn, coins, grid, kb, notify, paged, show

router = Router()
fighting: set[int] = set()


def arena_screen(db: DB, uid: int, page: int = 0):
    u, inv, waiting = db.user(uid), db.inventory(uid), db.in_arena(uid)
    left = game.FIGHTS_PER_DAY - db.daily(uid).get("fights", 0)
    text = (
        f"⚔️ <b>АРЕНА</b>\n{LINE}\n"
        f"🏅 Перемог: <b>{u['wins']}</b> із {u['fights']}\n"
        f"🤖 Боїв із ботом сьогодні: <b>{left}/{game.FIGHTS_PER_DAY}</b>\n\n"
    )
    rows = []
    if waiting:
        text += f"⏳ {waiting.emoji} <b>{waiting.name}</b> чекає на суперника.\n\n"
        rows.append([btn("❌ Зняти заявку", "leave", "danger")])
    if not inv:
        return "battle", text + "Щоб битися, потрібен персонаж. Відкрий кейс!", kb(
            *rows, [btn("🎁 Відкрити кейс", "cases", "success")], BACK)
    visible, nav = paged(inv, page, lambda n: f"arena:{n}")
    rows += grid([(i.name, btn(f"{i.emoji} {i.name} ⚔️{i.power}", f"fighter:{i.id}")) for i, _ in visible]) + nav
    return "battle", text + "Обери бійця:", kb(*rows, BACK)


def fighter_screen(item: game.Item):
    text = (
        f"{item.emoji} <b>{item.name}</b>\n{LINE}\n"
        f"⚔️ Сила: <b>{item.power}</b>  •  ❤️ Здоров'я: <b>{item.hp}</b>\n\n"
        "🤖 <b>Проти бота:</b> нагорода за перемогу, без ризику.\n"
        f"👥 <b>Проти гравця:</b> ставка {coins(game.PVP_STAKE)}, переможець забирає обидві."
    )
    return item.id, text, kb(
        [btn("🤖 Проти бота", f"pve:{item.id}", "success"),
         btn("👥 Проти гравця", f"pvp:{item.id}", "danger")],
        [btn("⬅️ До арени", "battle")],
    )


async def animate(cq: CallbackQuery, a: game.Item, b: game.Item, fight: game.Fight) -> None:
    """Показує старт і до трьох ключових моментів бою."""
    n = len(fight.rounds)
    picks = sorted({n // 3, 2 * n // 3, n - 1})
    frames = [(a.hp, b.hp, "🔔 Бій почався!")] + [fight.rounds[i] for i in picks]
    try:
        for hp_a, hp_b, event in frames:
            await show(
                cq, "battle",
                f"{a.emoji} <b>{a.name}</b>\n{bar(hp_a, a.hp)} ❤️ {hp_a}\n\n🆚\n\n"
                f"{b.emoji} <b>{b.name}</b>\n{bar(hp_b, b.hp)} ❤️ {hp_b}\n{LINE}\n{event}",
            )
            await asyncio.sleep(ui.STEP_DELAY)
    except TelegramAPIError:
        pass  # результат уже в базі, анімація необов'язкова


def result_text(won: bool, mine: game.Item, foe: game.Item, foe_name: str, money: str) -> str:
    return (
        ("🏆 <b>ПЕРЕМОГА!</b>" if won else "💀 <b>ПОРАЗКА</b>") + f"\n{LINE}\n"
        f"{mine.emoji} {mine.name}  🆚  {foe.emoji} {foe.name}\n"
        f"Суперник: <b>{foe_name}</b>\n\n{money}\n⭐ +{game.FIGHT_XP} XP"
    )


@router.callback_query(F.data.startswith("arena:"))
async def cb_arena(cq: CallbackQuery, db: DB):
    await cq.answer()
    await show(cq, *arena_screen(db, cq.from_user.id, int(cq.data.split(":")[1])))


@router.callback_query(F.data.startswith("fighter:"))
async def cb_fighter(cq: CallbackQuery, db: DB):
    item = game.ITEMS[cq.data.split(":")[1]]
    if not db.qty(cq.from_user.id, item.id):
        await cq.answer("Цього персонажа в тебе вже немає")
        await show(cq, *arena_screen(db, cq.from_user.id))
        return
    await cq.answer()
    await show(cq, *fighter_screen(item))


@router.callback_query(F.data == "leave")
async def cb_leave(cq: CallbackQuery, db: DB):
    left = db.leave_arena(cq.from_user.id)
    await cq.answer(f"Заявку знято, {coins(game.PVP_STAKE)} повернуто" if left
                    else "Заявки вже немає")
    await show(cq, *arena_screen(db, cq.from_user.id))


@router.callback_query(F.data.startswith(("pve:", "pvp:")))
async def cb_fight(cq: CallbackQuery, db: DB):
    mode, item_id = cq.data.split(":")
    uid, item = cq.from_user.id, game.ITEMS[item_id]
    if uid in fighting:
        await cq.answer("⏳ Бій уже триває…")
        return
    if not db.qty(uid, item_id):
        await cq.answer("Цього персонажа в тебе вже немає", show_alert=True)
        return
    fighting.add(uid)
    try:
        await (pve if mode == "pve" else pvp)(cq, db, uid, item)
    finally:
        fighting.discard(uid)


async def pve(cq: CallbackQuery, db: DB, uid: int, item: game.Item):
    res = db.fight_bot(uid, item)
    if not res:
        await cq.answer("Бої з ботом на сьогодні закінчились. Спробуй бій проти гравця!",
                        show_alert=True)
        return
    enemy, fight, reward = res
    await cq.answer()
    await animate(cq, item, enemy, fight)
    money = f"💰 +{coins(reward)}" if reward else "Нагороди немає, але й втрат теж."
    await show(cq, item.id if fight.won else enemy.id,
               result_text(fight.won, item, enemy, "🤖 бот", money),
               kb([btn("🔄 Ще бій", f"pve:{item.id}", "success")],
                  [btn("⚔️ Арена", "battle"), BACK[0]]))


async def pvp(cq: CallbackQuery, db: DB, uid: int, item: game.Item):
    if db.in_arena(uid):
        await cq.answer("Ти вже чекаєш на суперника. Заявку можна зняти на арені.", show_alert=True)
        return
    try:
        res = db.join_arena(uid, item)
    except NotEnoughCoins:
        await cq.answer(f"Для бою потрібно {coins(game.PVP_STAKE)}", show_alert=True)
        return
    if not res:
        await cq.answer("⏳ Суперника схожої сили поки немає. Заявку подано: "
                        "коли хтось знайдеться, прийде повідомлення.", show_alert=True)
        await show(cq, *arena_screen(db, uid))
        return
    foe, foe_item, fight = res
    win, lose = f"💰 +{coins(game.PVP_STAKE)}", f"💸 −{coins(game.PVP_STAKE)}"
    markup = kb([btn("⚔️ Арена", "battle"), BACK[0]])
    await cq.answer()
    await animate(cq, item, foe_item, fight)
    await show(cq, item.id if fight.won else foe_item.id,
               result_text(fight.won, item, foe_item, escape(db.user(foe)["name"]),
                           win if fight.won else lose), markup)
    await notify(cq.bot, db, foe,
                 result_text(not fight.won, foe_item, item, escape(cq.from_user.full_name),
                             lose if fight.won else win),
                 markup, image=item.id if fight.won else foe_item.id)
