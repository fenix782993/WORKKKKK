import asyncio
import html
import os
import random
from pathlib import Path

import asyncpg
from aiohttp import web
from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandStart
from aiogram.types import Message, CallbackQuery, FSInputFile
from aiogram.dispatcher.event.bases import SkipHandler
from aiogram.utils.keyboard import InlineKeyboardBuilder
from dotenv import load_dotenv

load_dotenv()
OWNERS = {1579265441, 1228899924, 810823857}
TOKEN = os.getenv("BOT_TOKEN", "")
DATABASE_URL = os.getenv("DATABASE_URL", "")
NEWS_URL = os.getenv("NEWS_CHANNEL_URL", "")
dp = Dispatcher()
pool = None
EMOJI_SETUP = {}
TASK_DRAFTS = {}
PROOF_UPLOADS = {}
WITHDRAW_DRAFTS = set()
ROLES = {"owner": "Владелец", "deputy": "Заместитель", "admin": "Администратор", "buyer": "Проверяющий", "user": "Пользователь"}

async def audit(c, actor, action, target=None, details=None):
    await c.execute("INSERT INTO audit_log(actor_id,action,target_id,details) VALUES($1,$2,$3,$4)", actor, action, str(target) if target is not None else None, details)

async def ensure_user(tg, ref=None):
    async with pool.acquire() as c:
        await c.execute("""INSERT INTO users(telegram_id,username,full_name,role)
        VALUES($1,$2,$3,$4) ON CONFLICT(telegram_id) DO UPDATE
        SET username=EXCLUDED.username,full_name=EXCLUDED.full_name""",
        tg.id, tg.username, tg.full_name, "owner" if tg.id in OWNERS else "user")
        if ref and ref != tg.id:
            await c.execute("""INSERT INTO referrals(invited_id,inviter_id)
            VALUES($1,$2) ON CONFLICT(invited_id) DO NOTHING""", tg.id, ref)

async def role(uid):
    if uid in OWNERS:
        return "owner"
    async with pool.acquire() as c:
        return await c.fetchval("SELECT role FROM users WHERE telegram_id=$1", uid) or "user"

async def manager(uid):
    return await role(uid) in {"owner", "deputy", "admin"}

async def reviewer(uid):
    return await role(uid) in {"owner", "deputy", "admin", "buyer"}

async def setting(key, default=""):
    async with pool.acquire() as c:
        return await c.fetchval("SELECT value FROM app_settings WHERE key=$1", key) or default

async def set_setting(key, value, actor):
    async with pool.acquire() as c:
        await c.execute("""INSERT INTO app_settings(key,value,updated_by) VALUES($1,$2,$3)
        ON CONFLICT(key) DO UPDATE SET value=EXCLUDED.value,updated_by=EXCLUDED.updated_by,updated_at=NOW()""", key, value, actor)
        await audit(c, actor, "setting_changed", key, value)

async def decoration(n=1):
    try:
        async with pool.acquire() as c:
            ids = await c.fetch("SELECT custom_emoji_id FROM button_settings WHERE custom_emoji_id ~ '^[0-9]+$'")
        choices = [x["custom_emoji_id"] for x in ids]
        if choices:
            return " ".join(f'<tg-emoji emoji-id="{html.escape(random.choice(choices))}">✨</tg-emoji>' for _ in range(n))
    except Exception:
        pass
    return "✨" * n

def home_keyboard():
    b = InlineKeyboardBuilder()
    b.button(text="📲 СДАТЬ НОМЕРА", callback_data="number:submit")
    b.button(text="📂 МОИ НОМЕРА", callback_data="number:history")
    b.button(text="👤 ПРОФИЛЬ", callback_data="profile")
    b.button(text="💸 ВЫВЕСТИ", callback_data="payout:info")
    b.button(text="🧾 ВЫПЛАТЫ", callback_data="payout:history")
    if NEWS_URL.startswith("https://t.me/"):
        b.button(text="📰 НОВОСТИ", url=NEWS_URL)
    b.adjust(2, 2, 1, 1)
    return b.as_markup()

def work_keyboard():
    b = InlineKeyboardBuilder()
    b.button(text="📲 СДАТЬ НОМЕРА", callback_data="number:submit")
    b.button(text="📂 МОИ НОМЕРА", callback_data="number:history")
    b.button(text="👤 ПРОФИЛЬ", callback_data="profile")
    b.button(text="💸 ВЫВЕСТИ", callback_data="payout:info")
    b.button(text="🧾 ВЫПЛАТЫ", callback_data="payout:history")
    b.button(text="🏠 ГЛАВНОЕ МЕНЮ", callback_data="home:show")
    b.adjust(2, 2, 1, 1)
    return b.as_markup()

def task_actions(task_id):
    b = InlineKeyboardBuilder()
    b.button(text="✅ ВЗЯТЬ", callback_data=f"task:claim:{task_id}")
    b.button(text="⏭ СКИП", callback_data=f"task:skip:{task_id}")
    b.adjust(2)
    return b.as_markup()

def proof_review_keyboard(task_id):
    b = InlineKeyboardBuilder()
    b.button(text="✅ ПРИНЯТЬ РЕЗУЛЬТАТ", callback_data=f"proof:accept:{task_id}")
    b.button(text="❌ ОТКЛОНИТЬ", callback_data=f"proof:reject:{task_id}")
    b.adjust(1)
    return b.as_markup()

@dp.message(CommandStart())
async def start(m: Message):
    ref = None
    parts = (m.text or "").split(maxsplit=1)
    if len(parts) == 2 and parts[1].startswith("ref") and parts[1][3:].isdigit():
        ref = int(parts[1][3:])
    await ensure_user(m.from_user, ref)
    kb = home_keyboard()
    if await manager(m.from_user.id):
        kb = admin_home_keyboard(kb)
    async with pool.acquire() as db:
        user = await db.fetchrow("SELECT balance_cents FROM users WHERE telegram_id=$1", m.from_user.id)
        stats = await db.fetchrow("""SELECT COUNT(*) total,
            COUNT(*) FILTER(WHERE status='pending') pending
            FROM task_submissions WHERE user_id=$1""", m.from_user.id)
    status = "🟢 Приём заявок открыт" if await setting("work_status", "off") == "on" else "🔴 Приём заявок закрыт"
    caption = (
        "💚 <b>Привет, LaFenix Rent!</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"💰 Баланс: <b>{user['balance_cents']/100:.2f} USDT</b>\n"
        f"📥 Ваших заявок: <b>{stats['total']}</b> · в очереди: <b>{stats['pending']}</b>\n"
        f"📊 Всего заявок: <b>{stats['total']}</b>\n"
        f"{status}\n"
        "🕒 График приёма уточняется в объявлениях.\n\n"
        "<i>Выберите действие 👇</i>"
    )
    banner = Path(__file__).resolve().parent.parent / "assets" / "logo.png"
    if banner.is_file():
        await m.answer_photo(FSInputFile(banner), caption=caption, reply_markup=kb, parse_mode="HTML")
    else:
        await m.answer(caption, reply_markup=kb, parse_mode="HTML")

@dp.callback_query(F.data == "work:start")
async def begin_work(q: CallbackQuery):
    await ensure_user(q.from_user)
    if await setting("work_status", "off") != "on":
        await q.message.answer(
            "📤 <b>Новая заявка</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "🔴 Приём заявок временно закрыт. Попробуйте позже.",
            reply_markup=home_keyboard(), parse_mode="HTML"
        )
        return await q.answer()
    await q.message.answer(
        "📤 <b>Новая заявка</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "Опишите ваш запрос. Не отправляйте телефонные номера, "
        "коды подтверждения, пароли или данные для входа.\n\n"
        "<i>Нажмите кнопку ниже, чтобы начать:</i>",
        reply_markup=work_keyboard(), parse_mode="HTML"
    )
    await q.answer()

@dp.callback_query(F.data == "task:new")
async def new_task(q: CallbackQuery):
    if await setting("work_status", "off") != "on":
        await q.answer("Приём заявок сейчас закрыт.", show_alert=True)
        return
    TASK_DRAFTS[q.from_user.id] = "awaiting_text"
    await q.message.answer(
        "<b>📤 НОВАЯ ЗАЯВКА</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "Опишите ваш запрос и добавьте необходимые детали.\n\n"
        "После отправки вы сможете проверить текст и подтвердить заявку.\n"
        "<i>Не указывайте личные данные, пароли или коды доступа.</i>",
        parse_mode="HTML"
    )
    await q.answer()

@dp.message(F.text & ~F.text.startswith("/"))
async def submit_task(m: Message):
    if m.from_user.id in WITHDRAW_DRAFTS:
        WITHDRAW_DRAFTS.discard(m.from_user.id)
        if await setting("payout_status", "closed") != "open":
            return await m.answer("🔴 Приём заявок на выплату сейчас закрыт.")
        try:
            cents = round(float((m.text or "").strip().replace(",", ".")) * 100)
        except ValueError:
            return await m.answer("Введите сумму числом, например: 12.50")
        if cents <= 0:
            return await m.answer("Сумма должна быть больше нуля.")
        async with pool.acquire() as c:
            async with c.transaction():
                balance = await c.fetchval("SELECT balance_cents FROM users WHERE telegram_id=$1 FOR UPDATE", m.from_user.id)
                if balance is None or cents > balance:
                    return await m.answer("Недостаточно средств на балансе.")
                await c.execute("UPDATE users SET balance_cents=balance_cents-$1 WHERE telegram_id=$2", cents, m.from_user.id)
                row = await c.fetchrow("INSERT INTO payout_requests(user_id,amount_cents) VALUES($1,$2) RETURNING id", m.from_user.id, cents)
                await audit(c, m.from_user.id, "payout_requested", row["id"], str(cents))
        return await m.answer(
            f"💸 <b>Заявка на выплату №{row['id']} создана</b>\n"
            f"Сумма: <b>{cents/100:.2f} USDT</b>\n"
            "Статус: 🟡 На рассмотрении.",
            parse_mode="HTML", reply_markup=home_keyboard()
        )
    state = TASK_DRAFTS.get(m.from_user.id)
    if isinstance(state, str) and state.startswith("awaiting_failure:"):
        task_id = int(state.split(":", 1)[1])
        raw = (m.text or "").strip()
        import re
        match = re.search(r"(\d+)", raw)
        if not match:
            return await m.answer("Укажите длительность в минутах и кратко опишите ситуацию.")
        minutes = max(0, min(int(match.group(1)), 100000))
        async with pool.acquire() as db:
            task = await db.fetchrow("""UPDATE task_submissions SET status='expired',finished_at=NOW(),work_minutes=$1,outcome_note=$2
            WHERE id=$3 AND user_id=$4 AND status='claimed'
            RETURNING id,reviewer_id""", minutes, raw[:1000], task_id, m.from_user.id)
        TASK_DRAFTS.pop(m.from_user.id, None)
        if not task:
            return await m.answer("Активная заявка не найдена.")
        await m.answer(f"Срыв по заявке №{task['id']} записан. Время: {minutes} мин.")
        if task["reviewer_id"]:
            try:
                await m.bot.send_message(task["reviewer_id"], f"⚠️ Срыв заявки №{task['id']}. Время: {minutes} мин.\n{html.escape(raw[:900])}", parse_mode="HTML")
            except Exception:
                pass
        return
    if state != "awaiting_text":
        raise SkipHandler
    report = (m.text or "").strip()[:4000]
    if len(report) < 10:
        return await m.answer("Добавьте подробности (минимум 10 символов).")
    TASK_DRAFTS[m.from_user.id] = report
    b = InlineKeyboardBuilder()
    b.button(text="✅ ПОДТВЕРДИТЬ ОТПРАВКУ", callback_data="task:confirm")
    b.button(text="✏️ ИЗМЕНИТЬ", callback_data="task:edit")
    b.button(text="❌ ОТМЕНА", callback_data="task:cancel")
    b.adjust(1)
    await m.answer(f"<b>Проверьте заявку:</b>\n{html.escape(report)}\n\nОтправить её проверяющим?", reply_markup=b.as_markup(), parse_mode="HTML")

@dp.callback_query(F.data == "task:edit")
async def task_edit(q: CallbackQuery):
    if q.from_user.id not in TASK_DRAFTS:
        return await q.answer("Черновик не найден", show_alert=True)
    TASK_DRAFTS[q.from_user.id] = "awaiting_text"
    await q.message.answer("Отправьте исправленный текст заявки.")
    await q.answer()

@dp.callback_query(F.data == "task:cancel")
async def task_cancel(q: CallbackQuery):
    TASK_DRAFTS.pop(q.from_user.id, None)
    await q.message.answer("Отправка отменена.", reply_markup=work_keyboard())
    await q.answer()

@dp.callback_query(F.data == "task:confirm")
async def task_confirm(q: CallbackQuery):
    report = TASK_DRAFTS.pop(q.from_user.id, None)
    if not report or report == "awaiting_text" or (isinstance(report, str) and report.startswith("awaiting_failure:")):
        return await q.answer("Черновик не найден. Начните отправку заново.", show_alert=True)
    await ensure_user(q.from_user)
    async with pool.acquire() as c:
        row = await c.fetchrow("INSERT INTO task_submissions(user_id,title,report) VALUES($1,$2,$3) RETURNING id", q.from_user.id, "Заявка пользователя", report)
        await audit(c, q.from_user.id, "task_submitted", row["id"])
    await q.message.answer(f"📨 <b>Заявка №{row['id']} отправлена</b>\nСтатус: <b>ОЖИДАЕТ НАЗНАЧЕНИЯ</b>\nПроверяющий появится после взятия заявки из очереди.", parse_mode="HTML")
    await q.answer("Заявка отправлена")

@dp.callback_query(F.data == "task:history")
async def task_history(q: CallbackQuery):
    async with pool.acquire() as db:
        rows = await db.fetch("""SELECT id,status,created_at,finished_at,work_minutes,outcome_note
            FROM task_submissions WHERE user_id=$1 ORDER BY created_at DESC LIMIT 15""", q.from_user.id)
    labels = {"pending":"🟡 Ожидает","claimed":"🔵 В работе","completed":"🟢 Принята","rejected":"🔴 Отклонена","expired":"⚪ Завершена"}
    if not rows:
        msg = (
            "📋 <b>Мои заявки</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "<i>Заявок пока нет — здесь появится история после первой отправки.</i>"
        )
    else:
        lines = ["📋 <b>Мои заявки</b>", "━━━━━━━━━━━━━━━━━━━━"]
        for row in rows:
            created = row["created_at"].strftime("%d.%m.%Y · %H:%M")
            lines.append(
                f"🧾 <b>Заявка №{row['id']}</b>\n"
                f"Статус: {labels.get(row['status'], row['status'])}\n"
                f"Создана: {created}"
            )
            if row["finished_at"]:
                lines.append(f"Завершена: {row['finished_at']:%d.%m.%Y · %H:%M}")
            if row["work_minutes"]:
                lines.append(f"Время: {row['work_minutes']} мин.")
            if row["outcome_note"]:
                lines.append(f"Комментарий: {html.escape(row['outcome_note'][:220])}")
            lines.append("────────────────")
        msg = "\n".join(lines)
    b = InlineKeyboardBuilder()
    b.button(text="📝 СОЗДАТЬ ЕЩЁ", callback_data="work:start")
    b.button(text="🔄 ОБНОВИТЬ", callback_data="task:history")
    b.button(text="🏠 ГЛАВНОЕ МЕНЮ", callback_data="home:show")
    b.adjust(2, 1)
    await q.message.answer(msg, reply_markup=b.as_markup(), parse_mode="HTML")
    await q.answer()

@dp.callback_query(F.data == "home:show")
async def show_home(q: CallbackQuery):
    await ensure_user(q.from_user)
    async with pool.acquire() as db:
        u = await db.fetchrow("SELECT balance_cents FROM users WHERE telegram_id=$1", q.from_user.id)
        stats = await db.fetchrow("""SELECT COUNT(*) total,
            COUNT(*) FILTER(WHERE status='pending') pending,
            COUNT(*) FILTER(WHERE status='completed') completed
            FROM task_submissions WHERE user_id=$1""", q.from_user.id)
    status = "🟢 Приём заявок открыт" if await setting("work_status", "off") == "on" else "🔴 Приём заявок закрыт"
    msg = (
        "💚 <b>LaFenix Rent · Главное меню</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"💰 Баланс: <b>{u['balance_cents']/100:.2f} USDT</b>\n"
        f"📥 Заявок в очереди: <b>{stats['pending']}</b>\n"
        f"📊 Всего заявок: <b>{stats['total']}</b>\n"
        f"✅ Принято: <b>{stats['completed']}</b>\n"
        f"{status}\n\n"
        "<i>Выберите действие 👇</i>"
    )
    await q.message.answer(msg, reply_markup=home_keyboard(), parse_mode="HTML")
    await q.answer()

@dp.callback_query(F.data == "payout:history")
async def payout_history(q: CallbackQuery):
    async with pool.acquire() as db:
        rows = await db.fetch("""SELECT id,amount_cents,status,created_at,processed_at,note
            FROM payout_requests WHERE user_id=$1 ORDER BY created_at DESC LIMIT 15""", q.from_user.id)
    labels = {"pending":"🟡 На рассмотрении","approved":"🔵 Одобрена","paid":"🟢 Выплачена","rejected":"🔴 Отклонена"}
    if not rows:
        msg = "🧾 <b>Мои выплаты</b>\n━━━━━━━━━━━━━━━━━━━━\n<i>Выплат пока не было.</i>"
    else:
        lines = ["🧾 <b>Мои выплаты</b>", "━━━━━━━━━━━━━━━━━━━━"]
        for row in rows:
            lines.append(
                f"💸 <b>Выплата №{row['id']}</b>\n"
                f"Сумма: <b>{row['amount_cents']/100:.2f} USDT</b>\n"
                f"Статус: {labels.get(row['status'], row['status'])}\n"
                f"Дата: {row['created_at']:%d.%m.%Y · %H:%M}"
            )
            if row["processed_at"]:
                lines.append(f"Обработана: {row['processed_at']:%d.%m.%Y · %H:%M}")
            if row["note"]:
                lines.append(f"Комментарий: {html.escape(row['note'][:200])}")
            lines.append("────────────────")
        msg = "\n".join(lines)
    b = InlineKeyboardBuilder()
    b.button(text="👤 ПРОФИЛЬ", callback_data="profile")
    b.button(text="🏠 ГЛАВНОЕ МЕНЮ", callback_data="home:show")
    b.adjust(2)
    await q.message.answer(msg, reply_markup=b.as_markup(), parse_mode="HTML")
    await q.answer()

@dp.callback_query(F.data == "number:submit")
async def number_submit_info(q: CallbackQuery):
    await q.message.answer(
        "📲 <b>Сдать номера</b>\n━━━━━━━━━━━━━━━━━━━━\n"
        "Раздел приёма сейчас неактивен. Бот не принимает телефонные номера, "
        "SMS-коды или коды подтверждения аккаунтов. Не отправляйте такие данные в чат.",
        reply_markup=work_keyboard(), parse_mode="HTML"
    )
    await q.answer()

@dp.callback_query(F.data == "number:history")
async def number_history(q: CallbackQuery):
    await ensure_user(q.from_user)
    async with pool.acquire() as db:
        stats = await db.fetchrow(
            """SELECT COUNT(*) total,
               COUNT(*) FILTER(WHERE status='pending') pending,
               COUNT(*) FILTER(WHERE status='completed') completed
               FROM number_requests WHERE user_id=$1""", q.from_user.id
        )
    await q.message.answer(
        "📂 <b>Мои номера</b>\n━━━━━━━━━━━━━━━━━━━━\n"
        f"Всего записей: <b>{stats['total']}</b>\n"
        f"В очереди: <b>{stats['pending']}</b>\n"
        f"Завершено: <b>{stats['completed']}</b>\n\n"
        "Телефонные номера в истории не отображаются.",
        reply_markup=work_keyboard(), parse_mode="HTML"
    )
    await q.answer()

@dp.callback_query(F.data == "profile")
async def profile(q: CallbackQuery):
    await ensure_user(q.from_user)
    async with pool.acquire() as db:
        u = await db.fetchrow("SELECT * FROM users WHERE telegram_id=$1", q.from_user.id)
        stats = await db.fetchrow("""SELECT COUNT(*) total,
            COUNT(*) FILTER(WHERE status='pending') pending,
            COUNT(*) FILTER(WHERE status='completed') completed,
            COALESCE(SUM(reward_cents) FILTER(WHERE status='completed'),0) earned
            FROM task_submissions WHERE user_id=$1""", q.from_user.id)
        ref_count = await db.fetchval("SELECT COUNT(*) FROM referrals WHERE inviter_id=$1", q.from_user.id)
        paid = await db.fetchval("SELECT COALESCE(SUM(amount_cents),0) FROM payout_requests WHERE user_id=$1 AND status='paid'", q.from_user.id)
    username = f"@{html.escape(q.from_user.username)}" if q.from_user.username else "не указан"
    body = (
        "👤 <b>Профиль</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"🏅 {username}\n"
        f"🆔 ID: <code>{q.from_user.id}</code>\n\n"
        f"💰 Баланс: <b>{u['balance_cents']/100:.2f} USDT</b>\n"
        f"📈 Заработано: <b>{stats['earned']/100:.2f} USDT</b>\n"
        f"💸 Выплачено: <b>{paid/100:.2f} USDT</b>\n\n"
        f"📋 Всего заявок: <b>{stats['total']}</b>\n"
        f"⏳ В очереди: <b>{stats['pending']}</b>\n"
        f"✅ Принято: <b>{stats['completed']}</b>\n"
        f"👥 Приглашено: <b>{ref_count}</b>"
    )
    b = InlineKeyboardBuilder()
    b.button(text="💸 ВЫВЕСТИ", callback_data="payout:info")
    b.button(text="🧾 МОИ ВЫПЛАТЫ", callback_data="payout:history")
    b.button(text="🏠 ГЛАВНОЕ МЕНЮ", callback_data="home:show")
    b.adjust(2, 1)
    await q.message.answer(body, reply_markup=b.as_markup(), parse_mode="HTML")
    await q.answer()

@dp.callback_query(F.data == "referral")
async def referral(q: CallbackQuery):
    me = await q.bot.get_me()
    await q.message.answer(f"Ваша ссылка для приглашения:\n<code>https://t.me/{me.username}?start=ref{q.from_user.id}</code>\n"
                           "Приглашайте друзей по своей ссылке.", parse_mode="HTML")
    await q.answer()

@dp.callback_query(F.data == "payout:info")
async def payout_info(q: CallbackQuery):
    status = await setting("payout_status", "closed")
    async with pool.acquire() as db:
        balance = await db.fetchval("SELECT balance_cents FROM users WHERE telegram_id=$1", q.from_user.id) or 0
    state = "🟢 Приём заявок на выплату открыт" if status == "open" else "🔴 Приём заявок на выплату закрыт"
    body = (
        "💸 <b>Вывод средств</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"💰 Доступно: <b>{balance/100:.2f} USDT</b>\n"
        f"{state}\n\n"
        "Выберите оформление выплаты. Запрос проверяется администрацией вручную.\n"
        "CryptoBot и xRocket пока не подключены — автоматическая отправка средств недоступна."
    )
    b = InlineKeyboardBuilder()
    if status == "open" and balance > 0:
        b.button(text="💸 ОФОРМИТЬ ВЫПЛАТУ", callback_data="payout:request")
    b.button(text="🧾 МОИ ВЫПЛАТЫ", callback_data="payout:history")
    b.button(text="👤 ПРОФИЛЬ", callback_data="profile")
    b.button(text="🏠 ГЛАВНОЕ МЕНЮ", callback_data="home:show")
    b.adjust(1, 2, 1)
    await q.message.answer(body, reply_markup=b.as_markup(), parse_mode="HTML")
    await q.answer()

@dp.callback_query(F.data == "payout:request")
async def payout_request_start(q: CallbackQuery):
    if await setting("payout_status", "closed") != "open":
        return await q.answer("Приём заявок на выплату закрыт.", show_alert=True)
    async with pool.acquire() as db:
        balance = await db.fetchval("SELECT balance_cents FROM users WHERE telegram_id=$1", q.from_user.id) or 0
    if balance <= 0:
        return await q.answer("На балансе пока нет средств.", show_alert=True)
    WITHDRAW_DRAFTS.add(q.from_user.id)
    await q.message.answer(
        f"💸 <b>Новая заявка на выплату</b>\n"
        f"Доступно: <b>{balance/100:.2f} USDT</b>\n\n"
        "Введите сумму в USDT, например <code>12.50</code>.\n"
        "Запрос будет отправлен администрации на ручную проверку.",
        parse_mode="HTML"
    )
    await q.answer()

@dp.callback_query(F.data == "payout:cancel")
async def payout_request_cancel(q: CallbackQuery):
    WITHDRAW_DRAFTS.discard(q.from_user.id)
    await q.message.answer("Оформление выплаты отменено.", reply_markup=home_keyboard())
    await q.answer()

@dp.message(Command("withdraw"))
async def withdraw(m: Message):
    if await setting("payout_status", "closed") != "open":
        return await m.answer("Сейчас оформление недоступно. Вывод открыт каждый день с 22:00 до 23:00.")
    p = (m.text or "").split()
    if len(p) != 2:
        return await m.answer("Формат: /withdraw СУММА")
    try:
        cents = round(float(p[1].replace(",", ".")) * 100)
    except ValueError:
        return await m.answer("Укажите корректную сумму.")
    if cents <= 0:
        return await m.answer("Сумма должна быть больше нуля.")
    async with pool.acquire() as c:
        async with c.transaction():
            balance = await c.fetchval("SELECT balance_cents FROM users WHERE telegram_id=$1 FOR UPDATE", m.from_user.id)
            if balance is None or cents > balance:
                return await m.answer("Недостаточно средств на балансе.")
            await c.execute("UPDATE users SET balance_cents=balance_cents-$1 WHERE telegram_id=$2", cents, m.from_user.id)
            row = await c.fetchrow("INSERT INTO payout_requests(user_id,amount_cents) VALUES($1,$2) RETURNING id", m.from_user.id, cents)
            await audit(c, m.from_user.id, "payout_requested", row["id"], str(cents))
    await m.answer(f"💸 Заявка на выплату №{row['id']} создана. Сумма: {cents/100:.2f}")

@dp.message(Command("queue"))
async def queue(m: Message):
    if not await reviewer(m.from_user.id):
        return await m.answer("Нет доступа.")
    async with pool.acquire() as c:
        rows = await c.fetch("SELECT id,user_id,title,report,created_at FROM task_submissions WHERE status='pending' ORDER BY created_at LIMIT 20")
    if not rows:
        return await m.answer("📭 Очередь заявок пуста.")
    for r in rows:
        await m.answer(f"<b>Заявка №{r['id']}</b> · пользователь <code>{r['user_id']}</code>\n{html.escape(r['report'][:2500])}",
                        reply_markup=task_actions(r["id"]), parse_mode="HTML")

@dp.callback_query(F.data.startswith("task:claim:"))
async def claim_task(q: CallbackQuery):
    if not await reviewer(q.from_user.id):
        return await q.answer("Нет доступа", show_alert=True)
    tid = int(q.data.rsplit(":", 1)[1])
    async with pool.acquire() as c:
        r = await c.fetchrow("""UPDATE task_submissions SET status='claimed',reviewer_id=$2,claimed_at=NOW()
        WHERE id=$1 AND status='pending' RETURNING id""", tid, q.from_user.id)
        if r:
            await audit(c, q.from_user.id, "task_claimed", tid)
    if not r:
        return await q.answer("Заявка уже взята или недоступна.", show_alert=True)
    await q.message.edit_reply_markup(reply_markup=None)
    async with pool.acquire() as db:
        user_id = await db.fetchval("SELECT user_id FROM task_submissions WHERE id=$1", tid)
    try:
        b = InlineKeyboardBuilder()
        b.button(text="⏭ СКИП / СРЫВ", callback_data=f"task:user_skip:{tid}")
        b.button(text="✅ ПОСТАВИЛ", callback_data=f"task:placed:{tid}")
        b.adjust(2)
        await q.bot.send_message(user_id, f"Заявка №{tid} назначена проверяющему. После завершения нажмите «ПОСТАВИЛ» и прикрепите скриншот. Если произошёл срыв — нажмите «СКИП / СРЫВ».", reply_markup=b.as_markup())
    except Exception:
        pass
    await q.message.answer(f"Заявка №{tid} закреплена за вами. Ожидайте фото результата от пользователя.")
    await q.answer("Взято в работу")

@dp.callback_query(F.data.startswith("task:placed:"))
async def task_placed(q: CallbackQuery):
    tid = int(q.data.rsplit(":", 1)[1])
    async with pool.acquire() as db:
        ok = await db.fetchval("SELECT EXISTS(SELECT 1 FROM task_submissions WHERE id=$1 AND user_id=$2 AND status='claimed')", tid, q.from_user.id)
    if not ok:
        return await q.answer("Активная заявка не найдена.", show_alert=True)
    PROOF_UPLOADS[q.from_user.id] = tid
    await q.message.answer(f"📸 <b>Заявка №{tid}</b>\nПрикрепите фотографию результата. Она будет отправлена назначенному проверяющему.", parse_mode="HTML")
    await q.answer("Ожидаю фотографию")

@dp.callback_query(F.data.startswith("task:user_skip:"))
async def task_user_skip(q: CallbackQuery):
    tid = int(q.data.rsplit(":", 1)[1])
    async with pool.acquire() as db:
        ok = await db.fetchval("SELECT EXISTS(SELECT 1 FROM task_submissions WHERE id=$1 AND user_id=$2 AND status='claimed')", tid, q.from_user.id)
    if not ok:
        return await q.answer("Активная заявка не найдена.", show_alert=True)
    TASK_DRAFTS[q.from_user.id] = f"awaiting_failure:{tid}"
    await q.message.answer("Укажите длительность в минутах и кратко опишите ситуацию.")
    await q.answer()

@dp.message(F.photo)
async def receive_task_proof(m: Message):
    task_id = PROOF_UPLOADS.get(m.from_user.id)
    if not task_id:
        return await m.answer("Сначала откройте назначенную заявку и нажмите «ПОСТАВИЛ».")
    async with pool.acquire() as db:
        task = await db.fetchrow(
            "SELECT id,reviewer_id,proof_file_id FROM task_submissions WHERE id=$1 AND user_id=$2 AND status='claimed'",
            task_id, m.from_user.id
        )
        if not task:
            return await m.answer("У вас нет назначенной заявки, ожидающей скриншот.")
        if not task["reviewer_id"]:
            return await m.answer("У заявки пока нет назначенного проверяющего. Напишите администратору.")
        if task["proof_file_id"]:
            return await m.answer("Фото по этой заявке уже отправлено. Дождитесь решения проверяющего.")
        file_id = m.photo[-1].file_id
        await db.execute("UPDATE task_submissions SET proof_file_id=$1 WHERE id=$2", file_id, task["id"])
        await audit(db, m.from_user.id, "task_proof_uploaded", task["id"])
    try:
        await m.bot.send_photo(
            chat_id=task["reviewer_id"],
            photo=file_id,
            caption=f"СКРИНШОТ ПО ЗАЯВКЕ №{task['id']}\nПользователь: {m.from_user.id}",
            reply_markup=proof_review_keyboard(task["id"])
        )
    except Exception as e:
        await m.answer(f"Фото сохранено в заявке №{task['id']}, но Telegram не доставил его проверяющему. Ошибка: {str(e)[:250]}")
        return
    PROOF_UPLOADS.pop(m.from_user.id, None)
    await m.answer(f"Фото по заявке №{task['id']} отправлено проверяющему. Ожидайте решения.")

@dp.callback_query(F.data.startswith("proof:"))
async def review_task_proof(q: CallbackQuery):
    if not await reviewer(q.from_user.id):
        return await q.answer("Нет доступа", show_alert=True)
    _, action, task_id = q.data.split(":")
    tid = int(task_id)
    status = "completed" if action == "accept" else "rejected"
    async with pool.acquire() as db:
        task = await db.fetchrow("UPDATE task_submissions SET status=$1,finished_at=NOW(),reviewer_id=$2 WHERE id=$3 AND status='claimed' AND reviewer_id=$2 AND proof_file_id IS NOT NULL RETURNING user_id", status, q.from_user.id, tid)
        if task:
            await audit(db, q.from_user.id, "task_proof_"+action, tid)
    if not task:
        return await q.answer("Заявка уже обработана или не закреплена за вами.", show_alert=True)
    try:
        await q.bot.send_message(task["user_id"], "✅ Результат принят." if action == "accept" else "❌ Результат отклонён. Свяжитесь с проверяющим для уточнения.")
    except Exception:
        pass
    await q.message.edit_reply_markup(reply_markup=None)
    await q.answer("Результат принят" if action == "accept" else "Отклонено", show_alert=True)

@dp.callback_query(F.data.startswith("task:skip:"))
async def skip_task(q: CallbackQuery):
    if not await reviewer(q.from_user.id):
        return await q.answer("Нет доступа", show_alert=True)
    tid = int(q.data.rsplit(":", 1)[1])
    await q.answer("Пропущено. Заявка остаётся в общей очереди.")

@dp.message(Command("approve"))
async def approve(m: Message):
    if not await reviewer(m.from_user.id):
        return await m.answer("Нет доступа.")
    p = (m.text or "").split()
    if len(p) != 3 or not p[1].isdigit():
        return await m.answer("Формат: /approve ID СУММА")
    tid = int(p[1])
    try:
        reward = round(float(p[2].replace(",", ".")) * 100)
    except ValueError:
        return await m.answer("Некорректная сумма.")
    if reward < 0:
        return await m.answer("Сумма не может быть отрицательной.")
    async with pool.acquire() as c:
        async with c.transaction():
            task = await c.fetchrow("""UPDATE task_submissions SET status='completed',finished_at=NOW(),
            work_minutes=GREATEST(0,FLOOR(EXTRACT(EPOCH FROM (NOW()-created_at))/60)::int),
            reward_cents=$2,reviewer_id=$3 WHERE id=$1 AND status='claimed' AND reviewer_id=$3 RETURNING user_id""",
            tid, reward, m.from_user.id)
            if not task:
                return await m.answer("Заявка не найдена или не закреплена за вами.")
            uid = task["user_id"]
            await c.execute("UPDATE users SET balance_cents=balance_cents+$1 WHERE telegram_id=$2", reward, uid)
            ref = await c.fetchval("SELECT inviter_id FROM referrals WHERE invited_id=$1", uid)
            if ref and reward:
                bonus = reward // 10
                await c.execute("UPDATE users SET balance_cents=balance_cents+$1 WHERE telegram_id=$2", bonus, ref)
                await c.execute("INSERT INTO audit_log(actor_id,action,target_id,details) VALUES($1,'referral_bonus',$2,$3)", m.from_user.id, str(ref), f"task={tid};cents={bonus}")
            await audit(c, m.from_user.id, "task_approved", tid, f"reward_cents={reward}")
    await m.answer(f"✅ Заявка №{tid} подтверждён. Начислено {reward/100:.2f}.")
    try:
        await m.bot.send_message(uid, f"✅ Ваша заявка №{tid} подтверждён. Начислено: {reward/100:.2f}.")
    except Exception:
        pass

@dp.message(Command("reject"))
async def reject(m: Message):
    if not await reviewer(m.from_user.id):
        return await m.answer("Нет доступа.")
    p = (m.text or "").split()
    if len(p) != 2 or not p[1].isdigit():
        return await m.answer("Формат: /reject ID")
    async with pool.acquire() as c:
        r = await c.fetchrow("""UPDATE task_submissions SET status='rejected',finished_at=NOW(),reviewer_id=$2
        WHERE id=$1 AND status='claimed' AND reviewer_id=$2 RETURNING user_id""", int(p[1]), m.from_user.id)
        if r:
            await audit(c, m.from_user.id, "task_rejected", p[1])
    await m.answer("Заявка отклонена." if r else "Заявка не найдена или не закреплена за вами.")

@dp.message(Command("work"))
async def work_status(m: Message):
    if not await manager(m.from_user.id):
        return await m.answer("Нет доступа.")
    p = (m.text or "").split()
    if len(p) != 2 or p[1] not in {"on", "off"}:
        return await m.answer("Формат: /work on или /work off")
    await set_setting("work_status", p[1], m.from_user.id)
    await m.answer("🟢 Приём заявок открыт." if p[1] == "on" else "🔴 NOT WORK — приём заявок закрыт.")

@dp.message(Command("payouts"))
async def payout_status(m: Message):
    if not await manager(m.from_user.id):
        return await m.answer("Нет доступа.")
    p = (m.text or "").split()
    if len(p) != 2 or p[1] not in {"on", "off"}:
        return await m.answer("Формат: /payouts on или /payouts off")
    await set_setting("payout_status", "open" if p[1] == "on" else "closed", m.from_user.id)
    await m.answer("Оформление выплат открыто." if p[1] == "on" else "Оформление выплат закрыто.")

@dp.message(Command("role"))
async def set_role(m: Message):
    if m.from_user.id not in OWNERS:
        return await m.answer("Только владельцы могут менять роли.")
    p = (m.text or "").split()
    if len(p) != 3 or not p[1].isdigit() or p[2] not in {"deputy", "admin", "buyer", "user"}:
        return await m.answer("Формат: /role TELEGRAM_ID deputy|admin|buyer|user")
    async with pool.acquire() as c:
        await c.execute("""INSERT INTO users(telegram_id,role) VALUES($1,$2)
        ON CONFLICT(telegram_id) DO UPDATE SET role=$2""", int(p[1]), p[2])
        await audit(c, m.from_user.id, "role_changed", p[1], p[2])
    await m.answer("Роль обновлена.")

@dp.message(Command("admin"))
async def admin(m: Message):
    if not await manager(m.from_user.id):
        return await m.answer("Нет доступа.")
    async with pool.acquire() as c:
        stats = await c.fetchrow("""SELECT COUNT(*) total,
        COUNT(*) FILTER(WHERE status='pending') pending,
        COUNT(*) FILTER(WHERE status='completed') completed,
        COALESCE(SUM(reward_cents),0) rewards FROM task_submissions""")
        users = await c.fetchval("SELECT COUNT(*) FROM users")
        audit_rows = await c.fetch("SELECT actor_id,action,target_id,created_at FROM audit_log ORDER BY id DESC LIMIT 10")
    log = "\n".join(f"{x['created_at']:%d.%m %H:%M} · {x['actor_id']} · {x['action']} · {x['target_id'] or '—'}" for x in audit_rows)
    await m.answer(f"<b>♛ OWNER CONTROL</b>\n👥 Пользователи: {users}\n📨 Заявки: {stats['total']}\n⏳ Ожидают: {stats['pending']}\n✅ Подтверждены: {stats['completed']}\n💰 Начислено: {stats['rewards']/100:.2f}\n\n<b>Последние действия:</b>\n{html.escape(log or 'Нет записей')}\n\nКоманды: /work on|off · /payouts on|off · /queue", parse_mode="HTML")


def admin_home_keyboard(base=None):
    b = InlineKeyboardBuilder()
    b.button(text="📲 СДАТЬ НОМЕРА", callback_data="number:submit")
    b.button(text="📂 МОИ НОМЕРА", callback_data="number:history")
    b.button(text="👤 ПРОФИЛЬ", callback_data="profile")
    b.button(text="💸 ВЫВЕСТИ", callback_data="payout:info")
    b.button(text="🧾 ВЫПЛАТЫ", callback_data="payout:history")
    if NEWS_URL.startswith("https://t.me/"):
        b.button(text="📰 НОВОСТИ", url=NEWS_URL)
    b.button(text="⚙️ ПАНЕЛЬ УПРАВЛЕНИЯ", callback_data="admin:home")
    b.adjust(2, 2, 1, 1, 1)
    return b.as_markup()

def admin_keyboard():
    b = InlineKeyboardBuilder()
    b.button(text="👥 Пользователи и ID", callback_data="admin:users")
    b.button(text="📂 Очередь заявок", callback_data="admin:queue")
    b.button(text="📝 Приём заявок", callback_data="admin:toggle_work")
    b.button(text="💸 Выплаты", callback_data="admin:toggle_payout")
    b.button(text="📊 Статистика", callback_data="admin:stats")
    b.button(text="✨ Настроить Premium Emoji", callback_data="admin:emoji")
    b.button(text="⬅️ В меню", callback_data="admin:back")
    b.adjust(1, 2, 2, 1)
    return b.as_markup()

def user_admin_keyboard(uid):
    b = InlineKeyboardBuilder()
    for key,label in ROLES.items():
        if key == "owner":
            continue
        b.button(text=f"Назначить: {label}", callback_data=f"admin:setrole:{uid}:{key}")
    b.button(text="⬅️ К пользователям", callback_data="admin:users")
    b.adjust(2,2,1)
    return b.as_markup()


@dp.callback_query(F.data == "admin:emoji")
async def admin_emoji_menu(q: CallbackQuery):
    if not await manager(q.from_user.id):
        return await q.answer("Нет доступа", show_alert=True)
    b = InlineKeyboardBuilder()
    b.button(text="🧩 Vector Icons", callback_data="admin:emoji:vector")
    b.button(text="💳 FinanceEmoji", callback_data="admin:emoji:finance")
    b.button(text="📰 NewsEmoji", callback_data="admin:emoji:news")
    b.button(text="⬅️ Назад", callback_data="admin:home")
    b.adjust(1)
    await q.message.answer(
        "✨ <b>Настройка Premium Emoji</b>\n"
        "Выберите набор, затем отправьте боту одно сообщение с эмодзи из этого набора. "
        "Я сохраню настоящий custom_emoji_id и буду использовать его в сообщениях.",
        reply_markup=b.as_markup(), parse_mode="HTML")
    await q.answer()

@dp.callback_query(F.data.startswith("admin:emoji:"))
async def admin_emoji_pick(q: CallbackQuery):
    if not await manager(q.from_user.id):
        return await q.answer("Нет доступа", show_alert=True)
    pack = q.data.rsplit(":", 1)[1]
    labels = {"vector": "Vector Icons", "finance": "FinanceEmoji", "news": "NewsEmoji"}
    if pack not in labels:
        return await q.answer("Неизвестный набор", show_alert=True)
    EMOJI_SETUP[q.from_user.id] = pack
    await q.message.answer(
        f"Отправьте сейчас одно Premium Emoji из набора <b>{labels[pack]}</b> отдельным сообщением.",
        parse_mode="HTML")
    await q.answer()

@dp.message(F.entities)
async def capture_custom_emoji(m: Message):
    pack = EMOJI_SETUP.get(m.from_user.id)
    if not pack:
        return
    ids = [e.custom_emoji_id for e in (m.entities or []) if e.type == "custom_emoji" and e.custom_emoji_id]
    if not ids:
        await m.answer("В сообщении не найден Premium Emoji. Откройте выбранный набор и отправьте один эмодзи ещё раз.")
        return
    async with pool.acquire() as db:
        await db.execute(
            """INSERT INTO button_settings(key,label,custom_emoji_id,updated_by)
            VALUES($1,$2,$3,$4)
            ON CONFLICT(key) DO UPDATE SET label=EXCLUDED.label,
            custom_emoji_id=EXCLUDED.custom_emoji_id,updated_by=EXCLUDED.updated_by,updated_at=NOW()""",
            "premium_" + pack, pack, ids[0], m.from_user.id)
        await audit(db, m.from_user.id, "premium_emoji_saved", pack, ids[0])
    EMOJI_SETUP.pop(m.from_user.id, None)
    await m.answer("✨ Premium Emoji сохранён. Теперь он доступен для оформления сообщений.")

@dp.callback_query(F.data == "admin:home")
async def admin_home(q: CallbackQuery):
    if not await manager(q.from_user.id):
        return await q.answer("Нет доступа", show_alert=True)
    work = await setting("work_status","off")
    payouts = await setting("payout_status","closed")
    await q.message.answer(
        f"<b>⚙️ ПАНЕЛЬ УПРАВЛЕНИЯ</b>\nПриём работы: <b>{'ОТКРЫТ' if work == 'on' else 'ЗАКРЫТ'}</b>\n"
        f"Выплаты: <b>{'ОТКРЫТЫ' if payouts == 'open' else 'ЗАКРЫТЫ'}</b>\n\nВыберите действие:",
        reply_markup=admin_keyboard(), parse_mode="HTML")
    await q.answer()

@dp.callback_query(F.data == "admin:back")
async def admin_back(q: CallbackQuery):
    if not await manager(q.from_user.id):
        return await q.answer("Нет доступа", show_alert=True)
    kb=admin_home_keyboard()
    await q.message.answer("Главное меню:", reply_markup=kb)
    await q.answer()

@dp.callback_query(F.data == "admin:toggle_work")
async def admin_toggle_work(q: CallbackQuery):
    if not await manager(q.from_user.id):
        return await q.answer("Нет доступа", show_alert=True)
    value="off" if await setting("work_status","off")=="on" else "on"
    await set_setting("work_status",value,q.from_user.id)
    await q.answer("Приём работы открыт" if value=="on" else "Приём работы закрыт",show_alert=True)
    work=await setting("work_status","off")
    payouts=await setting("payout_status","closed")
    await q.message.answer(f"<b>⚙️ ПАНЕЛЬ УПРАВЛЕНИЯ</b>\nПриём работы: <b>{'ОТКРЫТ' if work=='on' else 'ЗАКРЫТ'}</b>\nВыплаты: <b>{'ОТКРЫТЫ' if payouts=='open' else 'ЗАКРЫТЫ'}</b>",reply_markup=admin_keyboard(),parse_mode="HTML")

@dp.callback_query(F.data == "admin:toggle_payout")
async def admin_toggle_payout(q: CallbackQuery):
    if not await manager(q.from_user.id):
        return await q.answer("Нет доступа", show_alert=True)
    value="closed" if await setting("payout_status","closed")=="open" else "open"
    await set_setting("payout_status",value,q.from_user.id)
    await q.answer("Выплаты открыты" if value=="open" else "Выплаты закрыты",show_alert=True)
    work=await setting("work_status","off")
    payouts=await setting("payout_status","closed")
    await q.message.answer(f"<b>⚙️ ПАНЕЛЬ УПРАВЛЕНИЯ</b>\nПриём работы: <b>{'ОТКРЫТ' if work=='on' else 'ЗАКРЫТ'}</b>\nВыплаты: <b>{'ОТКРЫТЫ' if payouts=='open' else 'ЗАКРЫТЫ'}</b>",reply_markup=admin_keyboard(),parse_mode="HTML")

@dp.callback_query(F.data == "admin:stats")
async def admin_stats(q: CallbackQuery):
    if not await manager(q.from_user.id):
        return await q.answer("Нет доступа",show_alert=True)
    async with pool.acquire() as db:
        users=await db.fetchval("SELECT COUNT(*) FROM users")
        reports=await db.fetchval("SELECT COUNT(*) FROM task_submissions")
        pending=await db.fetchval("SELECT COUNT(*) FROM task_submissions WHERE status='pending'")
        payouts=await db.fetchval("SELECT COUNT(*) FROM payout_requests WHERE status='pending'")
    await q.message.answer(f"<b>📊 Статистика</b>\nПользователи: {users}\nЗаявки: {reports} (ожидают: {pending})\nЗаявки на выплату: {payouts}",parse_mode="HTML",reply_markup=admin_keyboard())
    await q.answer()

@dp.callback_query(F.data == "admin:users")
async def admin_users(q: CallbackQuery):
    if not await manager(q.from_user.id):
        return await q.answer("Нет доступа",show_alert=True)
    async with pool.acquire() as db:
        rows=await db.fetch("SELECT telegram_id,username,full_name,role,balance_cents FROM users ORDER BY joined_at DESC LIMIT 30")
    b=InlineKeyboardBuilder()
    for u in rows:
        name=(u["full_name"] or u["username"] or "Без имени")[:24]
        b.button(text=f"{name} · ID {u['telegram_id']}",callback_data=f"admin:user:{u['telegram_id']}")
    b.button(text="⬅️ В панель",callback_data="admin:home")
    b.adjust(1)
    await q.message.answer("<b>👥 Пользователи</b>\nВыберите пользователя, чтобы посмотреть ID, баланс и назначить роль:",reply_markup=b.as_markup(),parse_mode="HTML")
    await q.answer()

@dp.callback_query(F.data.startswith("admin:user:"))
async def admin_user_detail(q: CallbackQuery):
    if not await manager(q.from_user.id):
        return await q.answer("Нет доступа",show_alert=True)
    uid=int(q.data.rsplit(":",1)[1])
    async with pool.acquire() as db:
        u=await db.fetchrow("SELECT telegram_id,username,full_name,role,balance_cents FROM users WHERE telegram_id=$1",uid)
    if not u:
        return await q.answer("Пользователь не найден",show_alert=True)
    await q.message.answer(f"<b>Пользователь</b>\nИмя: {html.escape(u['full_name'] or '—')}\nUsername: @{html.escape(u['username'] or '—')}\nID: <code>{uid}</code>\nРоль: {ROLES.get(u['role'],u['role'])}\nБаланс: {u['balance_cents']/100:.2f}",reply_markup=user_admin_keyboard(uid),parse_mode="HTML")
    await q.answer()

@dp.callback_query(F.data.startswith("admin:setrole:"))
async def admin_set_role(q: CallbackQuery):
    if not await manager(q.from_user.id):
        return await q.answer("Нет доступа",show_alert=True)
    _,_,uid_s,new_role=q.data.split(":")
    uid=int(uid_s)
    if new_role not in {"deputy","admin","buyer","user"}:
        return await q.answer("Недопустимая роль",show_alert=True)
    async with pool.acquire() as db:
        await db.execute("UPDATE users SET role=$1 WHERE telegram_id=$2",new_role,uid)
        await audit(db,q.from_user.id,"role_changed",uid,new_role)
    async with pool.acquire() as db:
        u=await db.fetchrow("SELECT telegram_id,username,full_name,role,balance_cents FROM users WHERE telegram_id=$1",uid)
    await q.answer("Роль обновлена",show_alert=True)
    await q.message.answer(
        f"<b>Пользователь</b>\nИмя: {html.escape(u['full_name'] or '—')}\n"
        f"Username: @{html.escape(u['username'] or '—')}\nID: <code>{uid}</code>\n"
        f"Роль: {ROLES.get(u['role'],u['role'])}\nБаланс: {u['balance_cents']/100:.2f}",
        reply_markup=user_admin_keyboard(uid),parse_mode="HTML")

@dp.callback_query(F.data == "admin:queue")
async def admin_queue(q: CallbackQuery):
    if not await reviewer(q.from_user.id):
        return await q.answer("Нет доступа",show_alert=True)
    async with pool.acquire() as db:
        rows=await db.fetch("SELECT id,user_id,report FROM task_submissions WHERE status='pending' ORDER BY created_at LIMIT 15")
    if not rows:
        await q.message.answer("📭 Очередь заявок пуста.",reply_markup=admin_keyboard())
    else:
        for r in rows:
            await q.message.answer(f"<b>Заявка №{r['id']}</b> · ID <code>{r['user_id']}</code>\n{html.escape(r['report'][:2000])}",reply_markup=task_actions(r['id']),parse_mode="HTML")
    await q.answer()


async def main():
    global pool
    if not TOKEN or not DATABASE_URL:
        raise RuntimeError("Set BOT_TOKEN and DATABASE_URL in Render environment variables.")
    pool = await asyncpg.create_pool(DATABASE_URL, min_size=1, max_size=5)
    schema = Path(__file__).resolve().parent.parent / "schema.sql"
    async with pool.acquire() as c:
        await c.execute(schema.read_text(encoding="utf-8"))
        await c.execute("ALTER TABLE task_submissions ADD COLUMN IF NOT EXISTS proof_file_id TEXT")
        await c.execute("ALTER TABLE task_submissions ADD COLUMN IF NOT EXISTS outcome_note TEXT")
        # Initialize work availability only once; preserve manager changes across restarts.
        await c.execute("""
            INSERT INTO app_settings(key,value) VALUES('work_status','on')
            ON CONFLICT(key) DO NOTHING
        """)
        for owner in OWNERS:
            await c.execute("""INSERT INTO users(telegram_id,role,full_name) VALUES($1,'owner','Owner')
            ON CONFLICT(telegram_id) DO UPDATE SET role='owner'""", owner)
    bot = Bot(TOKEN)
    async def health(request):
        return web.json_response({"status": "ok", "service": "LaFenix Rent"})
    app = web.Application()
    app.router.add_get("/", health)
    app.router.add_get("/healthz", health)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", int(os.getenv("PORT", "10000")))
    await site.start()
    try:
        await dp.start_polling(bot)
    finally:
        await runner.cleanup()
        await pool.close()
        await bot.session.close()

if __name__ == "__main__":
    asyncio.run(main())
