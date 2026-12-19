import asyncio, os, re
import asyncpg
from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command
from aiogram.types import Message, ReplyKeyboardMarkup, KeyboardButton
from dotenv import load_dotenv
load_dotenv()
OWNERS={1579265441,1228899924,810823857}
dp=Dispatcher(); pool=None
menu=ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text="Сдать WhatsApp"),KeyboardButton(text="Сдать VK")],[KeyboardButton(text="Сдать MAX"),KeyboardButton(text="Профиль")],[KeyboardButton(text="Новости")]],resize_keyboard=True)
@dp.message(CommandStart())
async def start(m:Message):
 async with pool.acquire() as c:
  await c.execute("INSERT INTO users(telegram_id,username,full_name,role) VALUES($1,$2,$3,$4) ON CONFLICT(telegram_id) DO UPDATE SET username=$2,full_name=$3",m.from_user.id,m.from_user.username,m.from_user.full_name,"owner" if m.from_user.id in OWNERS else "user")
 await m.answer("Вас приветствует WORK team LaFenix. Учёт только собственных номеров или номеров с явным разрешением владельца. Не отправляйте коды входа и пароли.",reply_markup=menu)
@dp.message(Command("submit"))
async def submit(m:Message):
 p=m.text.split()
 if len(p)!=4 or p[1] not in ("whatsapp","vk","max") or not re.fullmatch(r"\+\d{10,15}",p[2]) or p[3].lower() not in ("yes","да"):
  return await m.answer("Формат: /submit whatsapp +79991234567 yes")
 async with pool.acquire() as c:
  await c.execute("INSERT INTO users(telegram_id,username,full_name) VALUES($1,$2,$3) ON CONFLICT DO NOTHING",m.from_user.id,m.from_user.username,m.from_user.full_name)
  rid=await c.fetchval("INSERT INTO number_requests(user_id,service,phone,ownership_confirmed) VALUES($1,$2,$3,TRUE) RETURNING id",m.from_user.id,p[1],p[2])
 await m.answer(f"Заявка #{rid} добавлена. Коды подтверждения не требуются и не принимаются.")
@dp.message(F.text.in_({"Сдать WhatsApp","Сдать VK","Сдать MAX"}))
async def help_submit(m:Message):
 s={"Сдать WhatsApp":"whatsapp","Сдать VK":"vk","Сдать MAX":"max"}[m.text]
 await m.answer(f"Подтвердите право использования номера и отправьте: /submit {s} +79991234567 yes")
@dp.message(F.text=="Профиль")
async def profile(m:Message):
 async with pool.acquire() as c:
  row=await c.fetchrow("SELECT balance_cents,joined_at FROM users WHERE telegram_id=$1",m.from_user.id)
  n=await c.fetchval("SELECT count(*) FROM number_requests WHERE user_id=$1",m.from_user.id)
 if not row: return await m.answer("Нажмите /start.")
 await m.answer(f"ID: {m.from_user.id}\nБаланс: {row['balance_cents']/100:.2f}\nРегистрация: {row['joined_at']:%d.%m.%Y}\nЗаявок: {n}")
@dp.message(Command("queue"))
async def queue(m:Message):
 async with pool.acquire() as c:
  role=await c.fetchval("SELECT role FROM users WHERE telegram_id=$1",m.from_user.id)
  if m.from_user.id not in OWNERS and role not in ("deputy","admin","buyer"): return await m.answer("Нет доступа.")
  rows=await c.fetch("SELECT id,service,phone FROM number_requests WHERE status='pending' ORDER BY id LIMIT 25")
 await m.answer("\n".join(f"#{r['id']} {r['service']} {r['phone']} /claim_{r['id']}" for r in rows) or "Очередь пуста.")
@dp.message(F.text.regexp(r"^/claim_\d+$"))
async def claim(m:Message):
 async with pool.acquire() as c:
  role=await c.fetchval("SELECT role FROM users WHERE telegram_id=$1",m.from_user.id)
  if m.from_user.id not in OWNERS and role not in ("deputy","admin","buyer"): return await m.answer("Нет доступа.")
  row=await c.fetchrow("UPDATE number_requests SET status='claimed',buyer_id=$2,claimed_at=NOW(),expires_at=NOW()+INTERVAL '5 minutes' WHERE id=$1 AND status='pending' RETURNING id",int(m.text.split("_")[1]),m.from_user.id)
 await m.answer("Принято на 5 минут." if row else "Заявка уже недоступна.")
@dp.message(Command("done"))
async def done(m:Message):
 p=m.text.split()
 if len(p)!=2 or not p[1].isdigit(): return await m.answer("Формат: /done ID")
 async with pool.acquire() as c:
  row=await c.fetchrow("UPDATE number_requests SET status='completed',finished_at=NOW() WHERE id=$1 AND buyer_id=$2 AND status='claimed' RETURNING id",int(p[1]),m.from_user.id)
 await m.answer("Закрыто." if row else "Не найдена или не назначена вам.")
async def expire():
 while True:
  await asyncio.sleep(10)
  async with pool.acquire() as c: await c.execute("UPDATE number_requests SET status='expired',buyer_id=NULL,expires_at=NULL WHERE status='claimed' AND expires_at<NOW()")
async def main():
 global pool
 pool=await asyncpg.create_pool(os.environ["DATABASE_URL"])
 async with pool.acquire() as c:
  await c.execute("""CREATE TABLE IF NOT EXISTS users(telegram_id BIGINT PRIMARY KEY,username TEXT,full_name TEXT NOT NULL DEFAULT '',role TEXT NOT NULL DEFAULT 'user',balance_cents BIGINT NOT NULL DEFAULT 0,joined_at TIMESTAMPTZ DEFAULT NOW()); CREATE TABLE IF NOT EXISTS number_requests(id BIGSERIAL PRIMARY KEY,user_id BIGINT REFERENCES users(telegram_id),service TEXT,phone TEXT,ownership_confirmed BOOLEAN DEFAULT FALSE,status TEXT DEFAULT 'pending',buyer_id BIGINT REFERENCES users(telegram_id),created_at TIMESTAMPTZ DEFAULT NOW(),claimed_at TIMESTAMPTZ,expires_at TIMESTAMPTZ,finished_at TIMESTAMPTZ);""")
  for uid in OWNERS: await c.execute("INSERT INTO users(telegram_id,role) VALUES($1,'owner') ON CONFLICT(telegram_id) DO UPDATE SET role='owner'",uid)
 asyncio.create_task(expire())
 await dp.start_polling(Bot(os.environ["BOT_TOKEN"]))
if __name__=="__main__": asyncio.run(main())
