import asyncio, os, re, html, random
from aiohttp import web
from pathlib import Path
import asyncpg
from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton, FSInputFile
from aiogram.utils.keyboard import InlineKeyboardBuilder
from dotenv import load_dotenv

load_dotenv()
OWNERS={1579265441,1228899924,810823857}
SERVICES={"whatsapp":"WhatsApp","vk":"VK","max":"MAX"}
TOKEN=os.getenv("BOT_TOKEN","")
DATABASE_URL=os.getenv("DATABASE_URL","")
NEWS_URL=os.getenv("NEWS_CHANNEL_URL","")
dp=Dispatcher(); pool=None

async def button_config():
    async with pool.acquire() as c:
        rows=await c.fetch("SELECT key,label,custom_emoji_id FROM button_settings")
    return {r['key']:r for r in rows}

async def premium_decor(count=1):
    """Pick random owner-configured Telegram custom emoji IDs for message decoration."""
    try:
        async with pool.acquire() as c:
            ids=await c.fetch("SELECT custom_emoji_id FROM button_settings WHERE custom_emoji_id IS NOT NULL AND custom_emoji_id <> ''")
        ids=[str(x['custom_emoji_id']) for x in ids if str(x['custom_emoji_id']).isdigit()]
        if ids:
            return " ".join(f'<tg-emoji emoji-id="{html.escape(random.choice(ids))}">✨</tg-emoji>' for _ in range(count))
    except Exception:
        pass
    return "✨" * count

def menu(config=None):
    b=InlineKeyboardBuilder(); config=config or {}
    symbols={"whatsapp":"🟢","vk":"🔵","max":"🟣"}
    for key,label in SERVICES.items():
        row=config.get(key); title=(row['label'] if row else f"Сдать {label}")
        b.button(text=f"{symbols[key]}  {title.upper()}",callback_data=f"submit:{key}")
    b.button(text="👤 МОЙ ПРОФИЛЬ",callback_data="profile")
    if NEWS_URL.startswith("https://t.me/"): b.button(text="📰 НОВОСТИ",url=NEWS_URL)
    else: b.button(text="📰 НОВОСТИ",callback_data="news")
    # Balanced compact grid: 2 services, 2 services/profile, news full width.
    b.adjust(2,2,1); return b.as_markup()
def request_actions(rid):
    b=InlineKeyboardBuilder(); b.button(text="✅ Принять",callback_data=f"claim:{rid}"); b.button(text="⏭ Пропустить",callback_data=f"skip:{rid}"); b.adjust(2); return b.as_markup()

async def ensure_user(tg):
    async with pool.acquire() as c:
        await c.execute("""INSERT INTO users(telegram_id,username,full_name,role) VALUES($1,$2,$3,$4)
        ON CONFLICT(telegram_id) DO UPDATE SET username=EXCLUDED.username,full_name=EXCLUDED.full_name""",
        tg.id,tg.username,tg.full_name,"owner" if tg.id in OWNERS else "user")
async def get_role(uid):
    if uid in OWNERS: return "owner"
    async with pool.acquire() as c: return await c.fetchval("SELECT role FROM users WHERE telegram_id=$1",uid) or "user"
async def permitted(uid): return await get_role(uid) in {"owner","deputy","admin","buyer"}
async def can_manage(uid): return await get_role(uid) in {"owner","deputy","admin"}
async def log_event(c,rid,actor,event_name,details=None):
    await c.execute("INSERT INTO number_events(request_id,actor_id,event,details) VALUES($1,$2,$3,$4)",rid,actor,event_name,details)

@dp.message(CommandStart())
async def start(m:Message):
    await ensure_user(m.from_user); cfg=await button_config()
    caption=(f"{await premium_decor(3)}\n"
    "<b><i>♛ WORK TEAM LAFENIX</i></b>\n"
    "<i>Добро пожаловать в рабочее пространство проекта.</i>\n\n"
    "Здесь вы можете оформить заявку на учёт номера <b>WhatsApp · VK · MAX</b>, "
    "открыть личный профиль и читать новости проекта.\n\n"
    f"{await premium_decor(2)} <b><i>Выберите нужный раздел ниже.</i></b>\n\n"
    "<i>Принимаются только номера, которыми вы владеете или вправе распоряжаться. "
    "SMS-коды, OTP и пароли не запрашиваются.</i>")
    photo=Path(__file__).resolve().parent.parent/"assets"/"logo.png"
    if photo.exists():
        await m.answer_photo(FSInputFile(photo),caption=caption,reply_markup=menu(cfg),parse_mode="HTML")
    else:
        await m.answer(caption,reply_markup=menu(cfg),parse_mode="HTML")

@dp.callback_query(F.data.startswith("submit:"))
async def choose_service(q:CallbackQuery):
    await ensure_user(q.from_user); service=q.data.split(":",1)[1]
    if service not in SERVICES: return await q.answer("Неизвестная услуга",show_alert=True)
    await q.message.answer(f"<b>Заявка · {SERVICES[service]}</b>\nОтправьте номер командой:\n<code>/phone_{service} +79991234567</code>\n\n<i>Только собственный номер или номер с явным разрешением владельца. Коды подтверждения не нужны.</i>",parse_mode="HTML")
    await q.answer()
@dp.callback_query(F.data=="news")
async def news(q:CallbackQuery): await q.answer("Новостной канал пока не настроен.",show_alert=True)

@dp.message(F.text.regexp(r"^/phone_(whatsapp|vk|max)"))
async def phone(m:Message):
    await ensure_user(m.from_user); match=re.fullmatch(r"/phone_(whatsapp|vk|max)\s+(\+\d{10,15})",(m.text or "").strip())
    if not match: return await m.answer("Формат: /phone_whatsapp +79991234567")
    service,number=match.groups(); kb=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="☑️ Подтверждаю владение / разрешение",callback_data=f"consent:{service}:{number}")]])
    await m.answer(f"<b>Заявка: {SERVICES[service]} · {html.escape(number)}</b>\nПодтвердите, что номер принадлежит вам или владелец явно разрешил его использование. Не отправляйте коды доступа.",reply_markup=kb,parse_mode="HTML")

@dp.callback_query(F.data.startswith("consent:"))
async def consent(q:CallbackQuery):
    await ensure_user(q.from_user); _,service,number=q.data.split(":",2)
    if service not in SERVICES or not re.fullmatch(r"\+\d{10,15}",number): return await q.answer("Некорректная заявка",show_alert=True)
    async with pool.acquire() as c:
        r=await c.fetchrow("INSERT INTO number_requests(user_id,service,phone,ownership_confirmed) VALUES($1,$2,$3,TRUE) RETURNING id",q.from_user.id,service,number)
        await log_event(c,r['id'],q.from_user.id,"submitted","Submitter confirmed ownership/permission")
        await c.execute("INSERT INTO audit_log(actor_id,action,target_id) VALUES($1,'request_submitted',$2)",q.from_user.id,str(r['id']))
    await q.message.edit_text(f"✅ Заявка №{r['id']} добавлена в очередь."); await q.answer("Готово")

@dp.callback_query(F.data=="profile")
async def profile(q:CallbackQuery):
    await ensure_user(q.from_user)
    async with pool.acquire() as c:
        u=await c.fetchrow("SELECT * FROM users WHERE telegram_id=$1",q.from_user.id)
        stats=await c.fetchrow("SELECT COUNT(*) total,COUNT(*) FILTER(WHERE status='completed') completed FROM number_requests WHERE user_id=$1",q.from_user.id)
        by=await c.fetch("SELECT service,COUNT(*) n FROM number_requests WHERE user_id=$1 GROUP BY service",q.from_user.id)
        hours=await c.fetchrow("SELECT COALESCE(SUM(EXTRACT(EPOCH FROM (COALESCE(finished_at,NOW())-claimed_at))/3600),0) h FROM number_requests WHERE user_id=$1 AND claimed_at IS NOT NULL",q.from_user.id)
    role={'owner':'Владелец','deputy':'Заместитель','admin':'Администратор','buyer':'Скупщик','user':'Пользователь'}.get(u['role'],u['role'])
    lines=[f"{await premium_decor(2)} <b>ПРОФИЛЬ WORK TEAM LAFENIX</b>",f"🆔 ID: <code>{q.from_user.id}</code>",f"🎭 Роль: <b>{role}</b>",f"💰 Баланс: <b>{u['balance_cents']/100:.2f}</b>",f"📅 С нами с: {u['joined_at']:%d.%m.%Y}",f"📦 Всего заявок: <b>{stats['total']}</b>",f"✅ Завершено: <b>{stats['completed']}</b>",f"⏱ Учтённое время обработки: <b>{hours['h']:.1f} ч.</b>","<b>По ресурсам:</b>"]
    lines += [f"• {SERVICES[x['service']]}: {x['n']}" for x in by] or ["Пока нет заявок."]
    await q.message.answer("\n".join(lines),parse_mode="HTML"); await q.answer()

@dp.message(Command("queue"))
async def queue(m:Message):
    await ensure_user(m.from_user)
    if not await permitted(m.from_user.id): return await m.answer("Нет доступа.")
    async with pool.acquire() as c: rows=await c.fetch("SELECT id,service,phone,created_at FROM number_requests WHERE status='pending' ORDER BY created_at LIMIT 25")
    if not rows: return await m.answer("📭 Очередь пуста.")
    for r in rows: await m.answer(f"{await premium_decor(1)} <b>Заявка №{r['id']}</b> · {SERVICES[r['service']]} · <code>{html.escape(r['phone'])}</code>",reply_markup=request_actions(r['id']),parse_mode="HTML")
@dp.callback_query(F.data.startswith("claim:"))
async def claim(q:CallbackQuery):
    await ensure_user(q.from_user)
    if not await permitted(q.from_user.id): return await q.answer("Нет доступа",show_alert=True)
    rid=int(q.data.split(":")[1])
    async with pool.acquire() as c:
        r=await c.fetchrow("UPDATE number_requests SET status='claimed',buyer_id=$2,claimed_at=NOW(),expires_at=NOW()+INTERVAL '5 minutes' WHERE id=$1 AND status='pending' RETURNING id,user_id",rid,q.from_user.id)
        if not r: return await q.answer("Заявка уже недоступна",show_alert=True)
        await log_event(c,rid,q.from_user.id,"claimed","Five-minute processing window")
        await c.execute("INSERT INTO audit_log(actor_id,action,target_id) VALUES($1,'request_claimed',$2)",q.from_user.id,str(rid))
    await q.message.edit_reply_markup(reply_markup=None); await q.message.answer(f"Заявка №{rid} закреплена за вами на 5 минут. Завершить: <code>/done {rid}</code> или пропустить: <code>/skip {rid}</code>",parse_mode="HTML"); await q.answer("Принято")
@dp.callback_query(F.data.startswith("skip:"))
async def skip(q:CallbackQuery):
    await ensure_user(q.from_user)
    if not await permitted(q.from_user.id): return await q.answer("Нет доступа",show_alert=True)
    rid=int(q.data.split(":")[1])
    async with pool.acquire() as c:
        r=await c.fetchrow("UPDATE number_requests SET status='skipped',buyer_id=$2,finished_at=NOW() WHERE id=$1 AND status='pending' RETURNING id",rid,q.from_user.id)
        if r: await log_event(c,rid,q.from_user.id,"skipped")
    await q.answer("Пропущено" if r else "Заявка уже недоступна",show_alert=not bool(r))
@dp.message(Command("done"))
async def done(m:Message):
    if not await permitted(m.from_user.id): return await m.answer("Нет доступа.")
    p=(m.text or "").split()
    if len(p)!=2 or not p[1].isdigit(): return await m.answer("Формат: /done ID")
    rid=int(p[1])
    async with pool.acquire() as c:
        r=await c.fetchrow("UPDATE number_requests SET status='completed',finished_at=NOW() WHERE id=$1 AND buyer_id=$2 AND status='claimed' RETURNING id",rid,m.from_user.id)
        if not r: return await m.answer("Заявка не найдена или не закреплена за вами.")
        await log_event(c,rid,m.from_user.id,"completed")
    await m.answer(f"✅ Заявка №{rid} завершена.")
@dp.message(Command("skip"))
async def skip_claimed(m:Message):
    if not await permitted(m.from_user.id): return await m.answer("Нет доступа.")
    p=(m.text or "").split()
    if len(p)!=2 or not p[1].isdigit(): return await m.answer("Формат: /skip ID")
    rid=int(p[1])
    async with pool.acquire() as c:
        r=await c.fetchrow("UPDATE number_requests SET status='skipped',buyer_id=NULL,finished_at=NOW() WHERE id=$1 AND buyer_id=$2 AND status='claimed' RETURNING id",rid,m.from_user.id)
        if r: await log_event(c,rid,m.from_user.id,"buyer_skipped")
    await m.answer("⏭ Заявка пропущена." if r else "Заявка не найдена или не закреплена за вами.")

@dp.message(Command("role"))
async def set_role(m:Message):
    if m.from_user.id not in OWNERS: return await m.answer("Только владельцы могут менять роли.")
    p=(m.text or "").split()
    if len(p)!=3 or not p[1].isdigit() or p[2] not in {"deputy","admin","buyer","user"}: return await m.answer("Формат: /role TELEGRAM_ID deputy|admin|buyer|user")
    target,role=int(p[1]),p[2]
    async with pool.acquire() as c:
        await c.execute("INSERT INTO users(telegram_id,role) VALUES($1,$2) ON CONFLICT(telegram_id) DO UPDATE SET role=$2",target,role)
        await c.execute("INSERT INTO audit_log(actor_id,action,target_id,details) VALUES($1,'role_changed',$2,$3)",m.from_user.id,str(target),role)
    await m.answer(f"Роль пользователя {target} изменена на {role}.")
@dp.message(Command("emoji"))
async def set_emoji(m:Message):
    if not await can_manage(m.from_user.id): return await m.answer("Нет доступа.")
    p=(m.text or "").split(maxsplit=2)
    if len(p)!=3 or p[1] not in SERVICES or not p[2].isdigit(): return await m.answer("Формат: /emoji whatsapp|vk|max CUSTOM_EMOJI_ID\nID сохраняется для оформления подписей. Telegram не поддерживает premium custom emoji непосредственно внутри текста inline-кнопок.")
    async with pool.acquire() as c:
        await c.execute("UPDATE button_settings SET custom_emoji_id=$2,updated_by=$3,updated_at=NOW() WHERE key=$1",p[1],p[2],m.from_user.id)
    await m.answer(f"{await premium_decor(2)} ID сохранён. Эмодзи теперь случайно используются в сообщениях и профиле. В inline-кнопках Telegram custom emoji не поддерживаются.",parse_mode="HTML")
@dp.message(Command("history"))
async def history(m:Message):
    if not await permitted(m.from_user.id): return await m.answer("Нет доступа.")
    async with pool.acquire() as c: rows=await c.fetch("SELECT id,service,phone,status,created_at FROM number_requests ORDER BY id DESC LIMIT 15")
    if not rows: return await m.answer("История пока пуста.")
    await m.answer("<b>Последние заявки</b>\n"+"\n".join(f"№{r['id']} · {SERVICES[r['service']]} · {html.escape(r['phone'])} · {r['status']}" for r in rows),parse_mode="HTML")

async def expire_claims():
    while True:
        try:
            async with pool.acquire() as c:
                rows=await c.fetch("UPDATE number_requests SET status='expired',buyer_id=NULL,finished_at=NOW() WHERE status='claimed' AND expires_at<NOW() RETURNING id,user_id")
                for r in rows: await log_event(c,r['id'],r['user_id'],"claim_expired","Automatically expired after five minutes")
        except Exception as e: print("expiry worker error:",repr(e))
        await asyncio.sleep(15)

@dp.message(Command("admin"))
async def admin_panel(m:Message):
    await ensure_user(m.from_user)
    if not await can_manage(m.from_user.id): return await m.answer("⛔ Нет доступа к панели управления.")
    kb=InlineKeyboardBuilder()
    kb.button(text="📊 Статистика",callback_data="adm:stats")
    kb.button(text="👥 Пользователи",callback_data="adm:users")
    kb.button(text="📥 Очередь заявок",callback_data="adm:queue")
    kb.button(text="🧾 Последние действия",callback_data="adm:audit")
    kb.button(text="🎨 Настройка кнопок",callback_data="adm:buttons")
    kb.adjust(2)
    await m.answer(f"{await premium_decor(3)}\n<b>ПАНЕЛЬ УПРАВЛЕНИЯ · LAFENIX</b>\n<i>Управление проектом и контроль работы</i>",reply_markup=kb.as_markup(),parse_mode="HTML")
@dp.callback_query(F.data.startswith("adm:"))
async def admin_actions(q:CallbackQuery):
    if not await can_manage(q.from_user.id): return await q.answer("Нет доступа",show_alert=True)
    action=q.data.split(":")[1]
    async with pool.acquire() as c:
        if action=="stats":
            r=await c.fetchrow("""SELECT (SELECT COUNT(*) FROM users) users,
            (SELECT COUNT(*) FROM number_requests) requests,
            (SELECT COUNT(*) FROM number_requests WHERE status='pending') pending,
            (SELECT COUNT(*) FROM number_requests WHERE status='completed') completed,
            (SELECT COALESCE(SUM(balance_cents),0) FROM users) balance""")
            msg=(f"<b>📊 СТАТИСТИКА ПРОЕКТА</b>\n👥 Пользователи: <b>{r['users']}</b>\n📦 Заявки: <b>{r['requests']}</b>\n🕓 В очереди: <b>{r['pending']}</b>\n✅ Завершено: <b>{r['completed']}</b>\n💰 Балансы пользователей: <b>{r['balance']/100:.2f}</b>")
        elif action=="users":
            rows=await c.fetch("SELECT telegram_id,COALESCE(username,full_name,'—') label,role,balance_cents FROM users ORDER BY joined_at DESC LIMIT 15")
            msg="<b>👥 ПОСЛЕДНИЕ ПОЛЬЗОВАТЕЛИ</b>\n"+("\n".join(f"• <code>{r['telegram_id']}</code> · {html.escape(r['label'])} · {r['role']} · {r['balance_cents']/100:.2f}" for r in rows) or "Пользователей пока нет.")
            msg+="\n\nНазначение роли: <code>/role ID deputy|admin|buyer|user</code> (только владелец)."
        elif action=="queue":
            rows=await c.fetch("SELECT id,service,phone,status FROM number_requests WHERE status IN ('pending','claimed') ORDER BY created_at LIMIT 20")
            msg="<b>📥 АКТИВНЫЕ ЗАЯВКИ</b>\n"+("\n".join(f"№{r['id']} · {SERVICES[r['service']]} · <code>{html.escape(r['phone'])}</code> · {r['status']}" for r in rows) or "Активных заявок нет.")
        elif action=="audit":
            rows=await c.fetch("SELECT actor_id,action,target_id,created_at FROM audit_log ORDER BY id DESC LIMIT 15")
            msg="<b>🧾 ЖУРНАЛ ДЕЙСТВИЙ</b>\n"+("\n".join(f"{r['created_at']:%d.%m %H:%M} · {r['action']} · {r['actor_id']} → {r['target_id'] or '—'}" for r in rows) or "Записей пока нет.")
        elif action=="buttons":
            rows=await c.fetch("SELECT key,label,custom_emoji_id FROM button_settings ORDER BY key")
            msg="<b>🎨 ОФОРМЛЕНИЕ КНОПОК</b>\n"+("\n".join(f"• {r['key']}: <b>{html.escape(r['label'])}</b> · custom emoji: {'задан' if r['custom_emoji_id'] else 'не задан'}" for r in rows))
            msg+="\n\nИзменить ID: <code>/emoji whatsapp ID</code>, <code>/emoji vk ID</code>, <code>/emoji max ID</code>."
        else: return await q.answer()
    await q.message.answer(f"{await premium_decor(1)}\n{msg}",parse_mode="HTML")
    await q.answer()
@dp.message(Command("balance"))
async def balance_adjust(m:Message):
    if m.from_user.id not in OWNERS: return await m.answer("Только владельцы могут изменять баланс.")
    p=(m.text or "").split()
    if len(p)!=3 or not p[1].isdigit(): return await m.answer("Формат: /balance TELEGRAM_ID сумма_со_знаком\nНапример: /balance 123456789 +150.00")
    try: cents=round(float(p[2].replace(",","."))*100)
    except ValueError: return await m.answer("Некорректная сумма.")
    async with pool.acquire() as c:
        r=await c.execute("UPDATE users SET balance_cents=balance_cents+$2 WHERE telegram_id=$1",int(p[1]),cents)
        if r.endswith("0"): return await m.answer("Пользователь не найден.")
        await c.execute("INSERT INTO audit_log(actor_id,action,target_id,details) VALUES($1,'balance_adjusted',$2,$3)",m.from_user.id,p[1],str(cents))
    await m.answer("💰 Баланс обновлён.")

async def main():
    global pool
    if not TOKEN or not DATABASE_URL: raise RuntimeError("Set BOT_TOKEN and DATABASE_URL in Render environment variables.")
    pool=await asyncpg.create_pool(DATABASE_URL,min_size=1,max_size=5)
    schema=Path(__file__).resolve().parent.parent/"schema.sql"
    async with pool.acquire() as c:
        await c.execute(schema.read_text(encoding="utf-8"))
        for owner in OWNERS: await c.execute("INSERT INTO users(telegram_id,role,full_name) VALUES($1,'owner','Owner') ON CONFLICT(telegram_id) DO UPDATE SET role='owner'",owner)
    bot=Bot(TOKEN); asyncio.create_task(expire_claims())
    # Render Web Service health listener; Telegram updates still use polling.
    async def health(request):
        return web.json_response({"status":"ok","service":"WORK team LaFenix"})
    app=web.Application()
    app.router.add_get("/",health)
    app.router.add_get("/healthz",health)
    runner=web.AppRunner(app)
    await runner.setup()
    site=web.TCPSite(runner,"0.0.0.0",int(os.getenv("PORT","10000")))
    await site.start()
    try:
        await dp.start_polling(bot)
    finally:
        await runner.cleanup()
        await pool.close()
        await bot.session.close()
if __name__=="__main__": asyncio.run(main())
