# WORK team LaFenix

Telegram bot + PostgreSQL + PHP status page + Render worker.

## Features
- Welcome menu: WhatsApp, VK, MAX, profile, news.
- Number submission only with explicit ownership/authorization confirmation.
- Buyer queue, claim/skip actions, five-minute claim timeout.
- User profile, request counts, role management for three owners.
- PostgreSQL schema, audit history, PHP status page.

## Security boundary
This application records number submissions only. It must not collect, forward, validate, or store SMS/OTP/login codes, passwords, or screenshots containing authentication secrets. Do not use it for third-party account access or platform verification bypass.

## Setup
1. Revoke any bot token previously exposed in chat through BotFather and create a new one.
2. Rotate the Neon database password because the previous connection URL was exposed.
3. Add BOT_TOKEN, DATABASE_URL and NEWS_CHANNEL_URL as Render environment variables.
4. Build: pip install -r requirements.txt
5. Start: python bot/main.py

For Meze, upload php/ and set PGHOST, PGPORT, PGDATABASE, PGUSER and PGPASSWORD in hosting environment variables. Enable pdo_pgsql.

Never commit .env or credentials.
