"""Щоденний подарунок і завдання, запрошення друзів, обмін."""
from html import escape
from urllib.parse import quote

from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery, InlineKeyboardButton

import game
from db import DB
from ui import BACK, LINE, bar, btn, coins, grid, kb, notify, paged, show

router = Router()


async def share_button(bot: Bot, payload: str, text: str) -> tuple[str, InlineKeyboardButton]:
    link = f"https://t.me/{(await bot.me()).username}?start={payload}"
    url = f"https://t.me/share/url?url={quote(link, safe='')}&text={quote(text)}"
    return link, InlineKeyboardButton(text="📤 Надіслати другу", url=url, style="success")


# ---------- щоденне ----------

def daily_screen(db: DB, uid: int):
    available, streak = db.gift(uid)
    done = db.daily(uid)
    rows = []
    amount = game.DAILY_STEP * min(streak, game.DAILY_MAX)
    text = f"📅 <b>ЩОДЕННЕ</b>\n{LINE}\n🔥 Серія: <b>{streak} дн.</b>\n"
    if available:
        text += f"Сьогоднішній подарунок: <b>{coins(amount)}</b>\n"
        rows.append([btn(f"🎁 Забрати {coins(amount)}", "gift", "success")])
    else:
        tomorrow = game.DAILY_STEP * min(streak + 1, game.DAILY_MAX)
        text += f"✅ Подарунок отримано. Завтра: <b>{coins(tomorrow)}</b>\n"
    text += "\n<b>Завдання на сьогодні:</b>\n"
    for key, (title, goal, reward) in game.QUESTS.items():
        n = min(done.get(key, 0), goal)
        claimed = f"claim:{key}" in done
        text += f"\n{'✅ ' if claimed else ''}{title}: {bar(n, goal, goal)} {n}/{goal} — {coins(reward)}"
        if n == goal and not claimed:
            rows.append([btn(f"💰 Нагорода: {title}", f"quest:{key}", "primary")])
    text += "\n\n<i>Оновлюється опівночі за Києвом. Пропустиш день — серія почнеться спочатку.</i>"
    return "daily", text, kb(*rows, BACK)


@router.callback_query(F.data == "gift")
async def cb_gift(cq: CallbackQuery, db: DB):
    got = db.claim_gift(cq.from_user.id)
    await cq.answer(f"🎁 +{coins(got)}" if got else "Сьогодні подарунок уже отримано")
    await show(cq, *daily_screen(db, cq.from_user.id))


@router.callback_query(F.data.startswith("quest:"))
async def cb_quest(cq: CallbackQuery, db: DB):
    got = db.claim_quest(cq.from_user.id, cq.data.split(":")[1])
    await cq.answer(f"💰 +{coins(got)}" if got else "Нагорода недоступна")
    await show(cq, *daily_screen(db, cq.from_user.id))


# ---------- друзі ----------

@router.callback_query(F.data == "friends")
async def cb_friends(cq: CallbackQuery, db: DB):
    uid = cq.from_user.id
    await cq.answer()
    link, share = await share_button(cq.bot, f"ref_{uid}",
                                     "Заходь у BRAINROT ARENA і отримай бонус!")
    invited, paid = db.friends(uid)
    text = (
        f"👥 <b>ДРУЗІ</b>\n{LINE}\n"
        f"Запроси друга, і ви обоє отримаєте <b>{coins(game.REFERRAL_BONUS)}</b>.\n"
        "Друг отримує бонус одразу, а ти — коли він відкриє перший кейс.\n\n"
        f"Запрошено: <b>{invited}</b>\nЗароблено: <b>{coins(paid * game.REFERRAL_BONUS)}</b>\n\n"
        f"Твоє посилання:\n<code>{link}</code>"
    )
    await show(cq, "friends", text, kb([share], BACK))


# ---------- обмін ----------

def label(item_id: str) -> str:
    i = game.ITEMS[item_id]
    return f"{i.icon} {i.emoji} <b>{i.name}</b> ({coins(i.price)})"


def my_trades_screen(db: DB, uid: int):
    trades = db.trades_of(uid)
    text = (
        f"🔄 <b>ОБМІН</b>\n{LINE}\n"
        "Обери свого персонажа й надішли посилання другу. "
        "Він запропонує свого навзаєм, а ти погодишся або відмовишся.\n\n"
        f"Активні пропозиції: <b>{len(trades)}/{game.MAX_TRADES}</b>"
    )
    rows = [[btn(f"{'❗️' if t['to_id'] else '⏳'} {game.ITEMS[t['from_item']].name}", f"tview:{t['id']}")]
            for t in trades]
    if len(trades) < game.MAX_TRADES:
        rows.append([btn("➕ Нова пропозиція", "tpick:0", "success")])
    return "trade", text, kb(*rows, BACK)


def decision(t) -> tuple[str, list]:
    """Текст і кнопки для власника пропозиції, на яку відповіли."""
    text = f"Віддаєш: {label(t['from_item'])}\nОтримуєш: {label(t['to_item'])}"
    # У кнопці — кого й що саме приймаємо, щоб пропозицію не можна було підмінити.
    return text, [btn("✅ Обміняти", f"tyes:{t['id']}:{t['to_id']}:{t['to_item']}", "success"),
                  btn("❌ Відмовити", f"tno:{t['id']}:{t['to_id']}", "danger")]


def trade_screen(db: DB, uid: int, tid: str, page: int = 0):
    """Екран для того, хто відкрив посилання на обмін."""
    t = db.trade(tid)
    if not t:
        return "trade", "🔄 Ця пропозиція обміну вже неактуальна.", kb(BACK)
    if t["from_id"] == uid:
        return my_trades_screen(db, uid)
    if t["to_id"]:
        return "trade", "⏳ На цю пропозицію вже відповіли, власник ще думає.", kb(BACK)
    inv = db.inventory(uid)
    text = (
        f"🔄 <b>{escape(db.user(t['from_id'])['name'])}</b> пропонує обмін\n{LINE}\n"
        f"Ти отримаєш: {label(t['from_item'])}\n\n"
    )
    if not inv:
        return t["from_item"], text + "У тебе ще немає персонажів. Відкрий кейс і повертайся!", kb(
            [btn("🎁 Відкрити кейс", "cases", "success")], BACK)
    visible, nav = paged(inv, page, lambda n: f"tsee:{tid}:{n}")
    rows = grid([(i.name, btn(f"{i.icon} {i.name} ×{q}", f"toffer:{tid}:{i.id}")) for i, q in visible]) + nav
    return t["from_item"], text + "Що віддаси навзаєм?", kb(*rows, BACK)


@router.callback_query(F.data == "trades")
async def cb_trades(cq: CallbackQuery, db: DB):
    await cq.answer()
    await show(cq, *my_trades_screen(db, cq.from_user.id))


@router.callback_query(F.data.startswith("tsee:"))
async def cb_see(cq: CallbackQuery, db: DB):
    _, tid, page = cq.data.split(":")
    await cq.answer()
    await show(cq, *trade_screen(db, cq.from_user.id, tid, int(page)))


@router.callback_query(F.data.startswith("tpick"))
async def cb_pick(cq: CallbackQuery, db: DB):
    inv = db.inventory(cq.from_user.id)
    if not inv:
        await cq.answer("У тебе ще немає персонажів", show_alert=True)
        return
    await cq.answer()
    page = int(cq.data.partition(":")[2] or 0)
    visible, nav = paged(inv, page, lambda n: f"tpick:{n}")
    rows = grid([(i.name, btn(f"{i.icon} {i.name} ×{q}", f"tnew:{i.id}")) for i, q in visible]) + nav
    await show(cq, "trade", "🔄 <b>Кого хочеш обміняти?</b>",
               kb(*rows, [btn("⬅️ Назад", "trades")]))


async def show_trade(cq: CallbackQuery, db: DB, tid: str):
    t = db.trade(tid)
    if not t or t["from_id"] != cq.from_user.id:
        await show(cq, *my_trades_screen(db, cq.from_user.id))
        return
    rows = []
    if t["to_id"]:
        text, buttons = decision(t)
        text = f"🔄 <b>{escape(db.user(t['to_id'])['name'])}</b> відповідає на обмін\n{LINE}\n{text}"
        rows.append(buttons)
    else:
        link, share = await share_button(cq.bot, f"trade_{tid}", "Давай обміняємось у BRAINROT ARENA!")
        text = (f"🔄 <b>ПРОПОЗИЦІЯ ОБМІНУ</b>\n{LINE}\nВіддаєш: {label(t['from_item'])}\n\n"
                f"Надішли посилання другу:\n<code>{link}</code>")
        rows.append([share])
    rows.append([btn("🗑 Скасувати пропозицію", f"tdel:{tid}", "danger")])
    await show(cq, t["from_item"], text, kb(*rows, [btn("⬅️ До обмінів", "trades")]))


@router.callback_query(F.data.startswith("tnew:"))
async def cb_new(cq: CallbackQuery, db: DB):
    tid = db.new_trade(cq.from_user.id, game.ITEMS[cq.data.split(":")[1]])
    if not tid:
        await cq.answer(f"Не вийшло: персонажа вже немає або активних пропозицій уже {game.MAX_TRADES}",
                        show_alert=True)
        return
    await cq.answer()
    await show_trade(cq, db, tid)


@router.callback_query(F.data.startswith("tview:"))
async def cb_view(cq: CallbackQuery, db: DB):
    await cq.answer()
    await show_trade(cq, db, cq.data.split(":")[1])


@router.callback_query(F.data.startswith("tdel:"))
async def cb_delete(cq: CallbackQuery, db: DB):
    db.cancel_trade(cq.data.split(":")[1], cq.from_user.id)
    await cq.answer("Пропозицію скасовано")
    await show(cq, *my_trades_screen(db, cq.from_user.id))


@router.callback_query(F.data.startswith("toffer:"))
async def cb_offer(cq: CallbackQuery, db: DB):
    _, tid, item_id = cq.data.split(":")
    if not db.offer_trade(tid, cq.from_user.id, game.ITEMS[item_id]):
        await cq.answer("Ця пропозиція вже неактуальна", show_alert=True)
        return
    await cq.answer()
    t = db.trade(tid)
    await show(cq, "trade", f"✅ Відповідь надіслано.\nВіддаєш: {label(item_id)}\n"
               f"Отримаєш: {label(t['from_item'])}\n\nЧекаємо на рішення власника.", kb(BACK))
    text, buttons = decision(t)
    await notify(cq.bot, db, t["from_id"],
                 f"🔄 <b>{escape(cq.from_user.full_name)}</b> відповідає на обмін\n{LINE}\n{text}",
                 kb(buttons), image=item_id)


@router.callback_query(F.data.startswith("tyes:"))
async def cb_accept(cq: CallbackQuery, db: DB):
    _, tid, other, item_id = cq.data.split(":")
    t = db.trade(tid)
    if not db.accept_trade(tid, cq.from_user.id, int(other), item_id):
        await cq.answer("Обмін неможливий: пропозиція змінилась або в когось уже немає персонажа",
                        show_alert=True)
        await show(cq, *my_trades_screen(db, cq.from_user.id))
        return
    await cq.answer("🎉 Обмін відбувся!")
    markup = kb([btn("🎒 Інвентар", "inv:0"), BACK[0]])
    await show(cq, item_id, f"🎉 <b>Обмін відбувся!</b>\nТвій новий персонаж: {label(item_id)}", markup)
    await notify(cq.bot, db, int(other),
                 f"🎉 <b>Обмін відбувся!</b>\nТвій новий персонаж: {label(t['from_item'])}",
                 markup, image=t["from_item"])


@router.callback_query(F.data.startswith("tno:"))
async def cb_reject(cq: CallbackQuery, db: DB):
    _, tid, other = cq.data.split(":")
    t = db.trade(tid)
    if t and t["from_id"] == cq.from_user.id and t["to_id"] == int(other):
        db.reject_offer(tid, cq.from_user.id)
        await notify(cq.bot, db, int(other), "❌ Від твоєї відповіді на обмін відмовились.")
    await cq.answer("Відмовлено. Посилання на обмін ще діє.")
    await show(cq, *my_trades_screen(db, cq.from_user.id))
