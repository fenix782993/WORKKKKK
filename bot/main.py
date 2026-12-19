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
from aiogram.utils.keyboard import InlineKeyboardBuilder
from dotenv import load_dotenv

load_dotenv()
OWNERS = {1579265441, 1228899924, 810823857}
TOKEN = os.getenv("BOT_TOKEN", "")
DATABASE_URL = os.getenv("DATABASE_URL", "")
NEWS_URL = os.getenv("NEWS_CHANNEL_URL", "")
dp = Dispatcher()
pool = None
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
    b.button(text="🚀 НАЧАТЬ РАБОТУ", callback_data="work:start")
    b.button(text="👤 МОЙ ПРОФИЛЬ", callback_data="profile")
    if NEWS_URL.startswith("https://t.me/"):
        b.button(text="📰 НОВОСТИ", url=NEWS_URL)
    b.adjust(1, 2)
    return b.as_markup()

def work_keyboard():
    b = InlineKeyboardBuilder()
    b.button(text="📨 СДАТЬ ОТЧЁТ", callback_data="task:new")
    b.button(text="💸 ВЫПЛАТЫ", callback_data="payout:info")
    b.button(text="👤 ПРОФИЛЬ", callback_data="profile")
    b.button(text="🔗 ПРИГЛАСИТЬ ДРУГА", callback_data="referral")
    b.adjust(2, 2)
    return b.as_markup()

def task_actions(task_id):
    b = InlineKeyboardBuilder()
    b.button(text="✅ Взять на проверку", callback_data=f"task:claim:{task_id}")
    b.button(text="⏭ Пропустить", callback_data=f"task:skip:{task_id}")
    b.adjust(2)
    return b.as_markup()

@dp.message(CommandStart())
async def start(m: Message):
    ref = None
    parts = (m.text or "").split(maxsplit=1)
    if len(parts) == 2 and parts[1].startswith("ref") and parts[1][3:].isdigit():
        ref = int(parts[1][3:])
    await ensure_user(m.from_user, ref)
    caption = (f"{await decoration(3)}\n<b><i>♛ WORK TEAM LAFENIX</i></b>\n"
               "<i>Рабочее пространство проекта</i>\n\n"
               "Выполняйте задания, отправляйте отчёты и следите за балансом.\n\n"
               f"{await decoration(2)} <b>Нажмите, чтобы начать.</b>")
    photo = Path(__file__).resolve().parent.parent / "assets" / "logo.png"
    if photo.exists():
        try:
            await m.answer_photo(FSInputFile(photo), caption=caption, reply_markup=home_keyboard(), parse_mode="HTML")
            return
        except Exception:
            pass
    await m.answer(caption, reply_markup=home_keyboard(), parse_mode="HTML")

@dp.callback_query(F.data == "work:start")
async def begin_work(q: CallbackQuery):
    await ensure_user(q.from_user)
    if await setting("work_status", "off") != "on":
        await q.answer("Сейчас задания недоступны. Бот работает ПН–ПТ.", show_alert=True)
        return
    await q.message.answer("<b>РАБОЧЕЕ МЕНЮ</b>\nВыберите нужный раздел:", reply_markup=work_keyboard(), parse_mode="HTML")
    await q.answer()

@dp.callback_query(F.data == "task:new")
async def new_task(q: CallbackQuery):
    if await setting("work_status", "off") != "on":
        await q.answer("Приём заданий сейчас закрыт.", show_alert=True)
        return
    async with pool.acquire() as db:
        await db.execute("INSERT INTO work_sessions(user_id,started_at) VALUES($1,NOW()) ON CONFLICT(user_id) DO UPDATE SET started_at=NOW()", q.from_user.id)
    await q.message.answer("Отправьте одним сообщением отчёт: название задания и описание выполненной работы. Не отправляйте пароли, коды подтверждения или доступы.")
    await q.answer()

@dp.message(F.text & ~F.text.startswith("/"))
async def submit_task(m: Message):
    if await setting("work_status", "off") != "on":
        return
    if len((m.text or "").strip()) < 10:
        return
    await ensure_user(m.from_user)
    report = (m.text or "").strip()[:4000]
    async with pool.acquire() as c:
        active = await c.fetchval("DELETE FROM work_sessions WHERE user_id=$1 RETURNING user_id", m.from_user.id)
        if not active:
            return
        row = await c.fetchrow("INSERT INTO task_submissions(user_id,title,report) VALUES($1,$2,$3) RETURNING id",
                               m.from_user.id, "Отчёт пользователя", report)
        await audit(c, m.from_user.id, "task_submitted", row["id"])
    await m.answer(f"✅ Отчёт №{row['id']} отправлен на проверку.")

@dp.callback_query(F.data == "profile")
async def profile(q: CallbackQuery):
    await ensure_user(q.from_user)
    async with pool.acquire() as c:
        u = await c.fetchrow("SELECT * FROM users WHERE telegram_id=$1", q.from_user.id)
        stats = await c.fetchrow("""SELECT COUNT(*) total,
        COUNT(*) FILTER(WHERE status='completed') completed,
        COALESCE(SUM(reward_cents) FILTER(WHERE status='completed'),0) earned
        FROM task_submissions WHERE user_id=$1""", q.from_user.id)
        ref_count = await c.fetchval("SELECT COUNT(*) FROM referrals WHERE inviter_id=$1", q.from_user.id)
        paid = await c.fetchval("SELECT COALESCE(SUM(amount_cents),0) FROM payout_requests WHERE user_id=$1 AND status='paid'", q.from_user.id)
    text = (f"{await decoration(2)} <b>МОЙ ПРОФИЛЬ</b>\n"
            f"🆔 ID: <code>{q.from_user.id}</code>\n"
            f"🎭 Роль: <b>{ROLES.get(u['role'], u['role'])}</b>\n"
            f"💰 Баланс: <b>{u['balance_cents']/100:.2f}</b>\n"
            f"📈 Начислено: <b>{stats['earned']/100:.2f}</b>\n"
            f"💸 Выплачено: <b>{paid/100:.2f}</b>\n"
            f"📨 Отчётов: <b>{stats['total']}</b> · выполнено: <b>{stats['completed']}</b>\n"
            f"👥 Приглашено: <b>{ref_count}</b>")
    await q.message.answer(text, parse_mode="HTML")
    await q.answer()

@dp.callback_query(F.data == "referral")
async def referral(q: CallbackQuery):
    me = await q.bot.get_me()
    await q.message.answer(f"Ваша ссылка для приглашения:\n<code>https://t.me/{me.username}?start=ref{q.from_user.id}</code>\n"
                           "Бонус 10% начисляется только с вознаграждения за подтверждённые задания приглашённого.", parse_mode="HTML")
    await q.answer()

@dp.callback_query(F.data == "payout:info")
async def payout_info(q: CallbackQuery):
    status = await setting("payout_status", "closed")
    if status != "open":
        await q.answer("Сейчас оформление недоступно. Вывод открыт каждый день с 22:00 до 23:00.", show_alert=True)
    else:
        await q.message.answer("Вывод доступен. Отправьте /withdraw СУММА, например /withdraw 10")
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
        return await m.answer("📭 Очередь отчётов пуста.")
    for r in rows:
        await m.answer(f"<b>Отчёт №{r['id']}</b> · пользователь <code>{r['user_id']}</code>\n{html.escape(r['report'][:2500])}",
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
        return await q.answer("Отчёт уже взят или недоступен.", show_alert=True)
    await q.message.edit_reply_markup(reply_markup=None)
    await q.message.answer(f"Отчёт №{tid} закреплён за вами. Для подтверждения: /approve {tid} СУММА. Для отказа: /reject {tid}")
    await q.answer("Взято на проверку")

@dp.callback_query(F.data.startswith("task:skip:"))
async def skip_task(q: CallbackQuery):
    if not await reviewer(q.from_user.id):
        return await q.answer("Нет доступа", show_alert=True)
    tid = int(q.data.rsplit(":", 1)[1])
    await q.answer("Пропущено. Отчёт остаётся в общей очереди.")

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
                return await m.answer("Отчёт не найден или не закреплён за вами.")
            uid = task["user_id"]
            await c.execute("UPDATE users SET balance_cents=balance_cents+$1 WHERE telegram_id=$2", reward, uid)
            ref = await c.fetchval("SELECT inviter_id FROM referrals WHERE invited_id=$1", uid)
            if ref and reward:
                bonus = reward // 10
                await c.execute("UPDATE users SET balance_cents=balance_cents+$1 WHERE telegram_id=$2", bonus, ref)
                await c.execute("INSERT INTO audit_log(actor_id,action,target_id,details) VALUES($1,'referral_bonus',$2,$3)", m.from_user.id, str(ref), f"task={tid};cents={bonus}")
            await audit(c, m.from_user.id, "task_approved", tid, f"reward_cents={reward}")
    await m.answer(f"✅ Отчёт №{tid} подтверждён. Начислено {reward/100:.2f}.")
    try:
        await m.bot.send_message(uid, f"✅ Ваш отчёт №{tid} подтверждён. Начислено: {reward/100:.2f}.")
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
    await m.answer("Отчёт отклонён." if r else "Отчёт не найден или не закреплён за вами.")

@dp.message(Command("work"))
async def work_status(m: Message):
    if not await manager(m.from_user.id):
        return await m.answer("Нет доступа.")
    p = (m.text or "").split()
    if len(p) != 2 or p[1] not in {"on", "off"}:
        return await m.answer("Формат: /work on или /work off")
    await set_setting("work_status", p[1], m.from_user.id)
    await m.answer("🟢 WORK — приём отчётов открыт." if p[1] == "on" else "🔴 NOT WORK — приём отчётов закрыт.")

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
    await m.answer(f"<b>♛ OWNER CONTROL</b>\n👥 Пользователи: {users}\n📨 Отчёты: {stats['total']}\n⏳ Ожидают: {stats['pending']}\n✅ Подтверждены: {stats['completed']}\n💰 Начислено: {stats['rewards']/100:.2f}\n\n<b>Последние действия:</b>\n{html.escape(log or 'Нет записей')}\n\nКоманды: /work on|off · /payouts on|off · /queue", parse_mode="HTML")

async def main():
    global pool
    if not TOKEN or not DATABASE_URL:
        raise RuntimeError("Set BOT_TOKEN and DATABASE_URL in Render environment variables.")
    pool = await asyncpg.create_pool(DATABASE_URL, min_size=1, max_size=5)
    schema = Path(__file__).resolve().parent.parent / "schema.sql"
    async with pool.acquire() as c:
        await c.execute(schema.read_text(encoding="utf-8"))
        for owner in OWNERS:
            await c.execute("""INSERT INTO users(telegram_id,role,full_name) VALUES($1,'owner','Owner')
            ON CONFLICT(telegram_id) DO UPDATE SET role='owner'""", owner)
    bot = Bot(TOKEN)
    async def health(request):
        return web.json_response({"status": "ok", "service": "WORK team LaFenix"})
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
