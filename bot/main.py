import asyncio, os, re
from pathlib import Path
import asyncpg
from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.utils.keyboard import InlineKeyboardBuilder
from dotenv import load_dotenv

load_dotenv()
OWNERS={1579265441,1228899924,810823857}
SERVICES={"whatsapp":"WhatsApp","vk":"VK","max":"MAX"}
TOKEN=os.getenv("BOT_TOKEN","")
DATABASE_URL=os.getenv("DATABASE_URL","")
NEWS_URL=os.getenv("NEWS_CHANNEL_URL","")
dp=Dispatcher()
pool=None

def menu():
    b=InlineKeyboardBuilder()
    for key,label in SERVICES.items():
        b.button(text=f"Сдать {label}",callback_data=f"submit:{key}")
    b.button(text="Профиль",callback_data="profile")
    if NEWS_URL.startswith("https://t.me/"):
        b.button(text="Новости",url=NEWS_URL)
    else:
        b.button(text="Новости",callback_data="news")
    b.adjust(1)
    return b.as_markup()

def request_actions(rid):
    b=InlineKeyboardBuilder()
    b.button(text="Принять",callback_data=f"claim:{rid}")
    b.button(text="Пропустить",callback_data=f"skip:{rid}")
    b.adjust(2)
    return b.as_markup()

async def ensure_user(tg):
    async with pool.acquire() as c:
        await c.execute("""INSERT INTO users(telegram_id,username,full_name,role)
        VALUES($1,$2,$3,$4) ON CONFLICT(telegram_id) DO UPDATE SET
        username=EXCLUDED.username,full_name=EXCLUDED.full_name""",
        tg.id,tg.username,tg.full_name,"owner" if tg.id in OWNERS else "user")

async def get_role(uid):
    if uid in OWNERS:
        return "owner"
    async with pool.acquire() as c:
        return await c.fetchval("SELECT role FROM users WHERE telegram_id=$1",uid) or "user"

async def permitted(uid):
    return await get_role(uid) in {"owner","deputy","admin","buyer"}

async def log_event(c,rid,actor,event_name,details=None):
    await c.execute("INSERT INTO number_events(request_id,actor_id,event,details) VALUES($1,$2,$3,$4)",rid,actor,event_name,details)

@dp.message(CommandStart())
async def start(m:Message):
    await ensure_user(m.from_user)
    await m.answer(
        "Вас приветствует WORK team LaFenix\n\n"
        "Вы можете подать заявку на учёт собственного номера WhatsApp, VK или MAX. "
        "Принимаются только номера, которыми вы владеете или которыми вправе распоряжаться.\n\n"
        "Бот никогда не запрашивает SMS-коды, пароли или коды входа.",
        reply_markup=menu()
    )

@dp.callback_query(F.data.startswith("submit:"))
async def choose_service(q:CallbackQuery):
    await ensure_user(q.from_user)
    service=q.data.split(":",1)[1]
    if service not in SERVICES:
        return await q.answer("Неизвестная услуга",show_alert=True)
    await q.message.answer(
        f"Для подачи заявки на {SERVICES[service]} отправьте номер командой:\n"
        f"/phone_{service} +79991234567\n\n"
        "Затем подтвердите владение номером или разрешение владельца. "
        "Не отправляйте коды подтверждения и пароли."
    )
    await q.answer()

@dp.callback_query(F.data=="news")
async def news(q:CallbackQuery):
    await q.answer("Новостной канал пока не настроен.",show_alert=True)

@dp.message(F.text.regexp(r"^/phone_(whatsapp|vk|max)"))
async def phone(m:Message):
    await ensure_user(m.from_user)
    match=re.fullmatch(r"/phone_(whatsapp|vk|max)\s+(\+\d{10,15})",(m.text or "").strip())
    if not match:
        return await m.answer("Формат: /phone_whatsapp +79991234567")
    service,number=match.groups()
    kb=InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="Подтверждаю владение / разрешение",callback_data=f"consent:{service}:{number}")
    ]])
    await m.answer(
        f"Заявка: {SERVICES[service]} · {number}\n"
        "Подтвердите, что номер принадлежит вам или владелец явно разрешил его использование.",
        reply_markup=kb
    )

@dp.callback_query(F.data.startswith("consent:"))
async def consent(q:CallbackQuery):
    await ensure_user(q.from_user)
    _,service,number=q.data.split(":",2)
    if service not in SERVICES or not re.fullmatch(r"\+\d{10,15}",number):
        return await q.answer("Некорректная заявка",show_alert=True)
    async with pool.acquire() as c:
        r=await c.fetchrow(
            "INSERT INTO number_requests(user_id,service,phone,ownership_confirmed) VALUES($1,$2,$3,TRUE) RETURNING id",
            q.from_user.id,service,number
        )
        await log_event(c,r["id"],q.from_user.id,"submitted","Ownership/permission confirmed by submitter")
        await c.execute("INSERT INTO audit_log(actor_id,action,target_id) VALUES($1,'request_submitted',$2)",q.from_user.id,str(r["id"]))
    await q.message.edit_text(f"Заявка №{r['id']} добавлена в очередь.")
    await q.answer("Готово")

@dp.callback_query(F.data=="profile")
async def profile(q:CallbackQuery):
    await ensure_user(q.from_user)
    async with pool.acquire() as c:
        u=await c.fetchrow("SELECT * FROM users WHERE telegram_id=$1",q.from_user.id)
        stats=await c.fetchrow("""SELECT COUNT(*) total,
        COUNT(*) FILTER(WHERE status='completed') completed
        FROM number_requests WHERE user_id=$1""",q.from_user.id)
        by_service=await c.fetch("SELECT service,COUNT(*) n FROM number_requests WHERE user_id=$1 GROUP BY service",q.from_user.id)
    lines=[
        "Профиль WORK team LaFenix",
        f"Telegram ID: {q.from_user.id}",
        f"Роль: {u['role']}",
        f"Баланс: {u['balance_cents']/100:.2f}",
        f"Регистрация: {u['joined_at']:%d.%m.%Y}",
        f"Заявок: {stats['total']} · Завершено: {stats['completed']}",
        "По ресурсам:"
    ]
    lines += [f"• {SERVICES[x['service']]}: {x['n']}" for x in by_service] or ["Пока нет заявок."]
    await q.message.answer("\n".join(lines))
    await q.answer()

@dp.message(Command("queue"))
async def queue(m:Message):
    await ensure_user(m.from_user)
    if not await permitted(m.from_user.id):
        return await m.answer("Нет доступа.")
    async with pool.acquire() as c:
        rows=await c.fetch("SELECT id,service,phone,created_at FROM number_requests WHERE status='pending' ORDER BY created_at LIMIT 25")
    if not rows:
        return await m.answer("Очередь пуста.")
    for r in rows:
        await m.answer(f"Заявка №{r['id']} · {SERVICES[r['service']]} · {r['phone']}",reply_markup=request_actions(r["id"]))

@dp.callback_query(F.data.startswith("claim:"))
async def claim(q:CallbackQuery):
    await ensure_user(q.from_user)
    if not await permitted(q.from_user.id):
        return await q.answer("Нет доступа",show_alert=True)
    rid=int(q.data.split(":")[1])
    async with pool.acquire() as c:
        r=await c.fetchrow("""UPDATE number_requests SET status='claimed',buyer_id=$2,claimed_at=NOW(),
        expires_at=NOW()+INTERVAL '5 minutes' WHERE id=$1 AND status='pending' RETURNING id""",rid,q.from_user.id)
        if not r:
            return await q.answer("Заявка уже недоступна",show_alert=True)
        await log_event(c,rid,q.from_user.id,"claimed","Claim expires after 5 minutes")
        await c.execute("INSERT INTO audit_log(actor_id,action,target_id) VALUES($1,'request_claimed',$2)",q.from_user.id,str(rid))
    await q.message.edit_reply_markup(reply_markup=None)
    await q.message.answer(f"Заявка №{rid} закреплена за вами на 5 минут.")
    await q.answer("Принято")

@dp.callback_query(F.data.startswith("skip:"))
async def skip(q:CallbackQuery):
    await ensure_user(q.from_user)
    if not await permitted(q.from_user.id):
        return await q.answer("Нет доступа",show_alert=True)
    rid=int(q.data.split(":")[1])
    async with pool.acquire() as c:
        r=await c.fetchrow("UPDATE number_requests SET status='skipped',buyer_id=$2,finished_at=NOW() WHERE id=$1 AND status='pending' RETURNING id",rid,q.from_user.id)
        if r:
            await log_event(c,rid,q.from_user.id,"skipped")
    await q.answer("Пропущено" if r else "Заявка уже недоступна",show_alert=not bool(r))

@dp.message(Command("done"))
async def done(m:Message):
    if not await permitted(m.from_user.id):
        return await m.answer("Нет доступа.")
    p=(m.text or "").split()
    if len(p)!=2 or not p[1].isdigit():
        return await m.answer("Формат: /done ID")
    rid=int(p[1])
    async with pool.acquire() as c:
        r=await c.fetchrow("""UPDATE number_requests SET status='completed',finished_at=NOW()
        WHERE id=$1 AND buyer_id=$2 AND status='claimed' RETURNING id""",rid,m.from_user.id)
        if not r:
            return await m.answer("Заявка не найдена или не закреплена за вами.")
        await log_event(c,rid,m.from_user.id,"completed")
    await m.answer(f"Заявка №{rid} завершена.")

@dp.message(Command("role"))
async def set_role(m:Message):
    if m.from_user.id not in OWNERS:
        return await m.answer("Только владельцы могут менять роли.")
    p=(m.text or "").split()
    if len(p)!=3 or not p[1].isdigit() or p[2] not in {"deputy","admin","buyer","user"}:
        return await m.answer("Формат: /role TELEGRAM_ID deputy|admin|buyer|user")
    target,role_id=int(p[1]),p[2]
    async with pool.acquire() as c:
        await c.execute("INSERT INTO users(telegram_id,role) VALUES($1,$2) ON CONFLICT(telegram_id) DO UPDATE SET role=$2",target,role_id)
        await c.execute("INSERT INTO audit_log(actor_id,action,target_id,details) VALUES($1,'role_changed',$2,$3)",m.from_user.id,str(target),role_id)
    await m.answer(f"Роль пользователя {target} изменена на {role_id}.")

async def expire_claims():
    while True:
        try:
            async with pool.acquire() as c:
                rows=await c.fetch("""UPDATE number_requests SET status='expired',buyer_id=NULL,finished_at=NOW()
                WHERE status='claimed' AND expires_at<NOW() RETURNING id,user_id""")
                for r in rows:
                    await log_event(c,r["id"],r["user_id"],"claim_expired","Automatically expired after five minutes")
        except Exception as e:
            print("expiry worker error:",repr(e))
        await asyncio.sleep(15)

async def main():
    global pool
    if not TOKEN or not DATABASE_URL:
        raise RuntimeError("Set BOT_TOKEN and DATABASE_URL in Render environment variables.")
    pool=await asyncpg.create_pool(DATABASE_URL,min_size=1,max_size=5)
    schema=Path(__file__).resolve().parent.parent/"schema.sql"
    async with pool.acquire() as c:
        await c.execute(schema.read_text(encoding="utf-8"))
        for owner in OWNERS:
            await c.execute("""INSERT INTO users(telegram_id,role,full_name) VALUES($1,'owner','Owner')
            ON CONFLICT(telegram_id) DO UPDATE SET role='owner'""",owner)
    bot=Bot(TOKEN)
    asyncio.create_task(expire_claims())
    try:
        await dp.start_polling(bot)
    finally:
        await pool.close()
        await bot.session.close()

if __name__=="__main__":
    asyncio.run(main())
