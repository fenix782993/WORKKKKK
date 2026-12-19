CREATE TABLE IF NOT EXISTS users (
 telegram_id BIGINT PRIMARY KEY,
 username TEXT,
 full_name TEXT NOT NULL DEFAULT '',
 role TEXT NOT NULL DEFAULT 'user' CHECK(role IN ('owner','deputy','admin','buyer','user')),
 balance_cents BIGINT NOT NULL DEFAULT 0,
 joined_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
 is_blocked BOOLEAN NOT NULL DEFAULT FALSE
);
CREATE TABLE IF NOT EXISTS number_requests (
 id BIGSERIAL PRIMARY KEY,
 user_id BIGINT NOT NULL REFERENCES users(telegram_id),
 service TEXT NOT NULL CHECK(service IN ('whatsapp','vk','max')),
 phone TEXT NOT NULL,
 ownership_confirmed BOOLEAN NOT NULL DEFAULT FALSE,
 status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','claimed','completed','skipped','expired','rejected')),
 buyer_id BIGINT REFERENCES users(telegram_id),
 created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
 claimed_at TIMESTAMPTZ,
 expires_at TIMESTAMPTZ,
 finished_at TIMESTAMPTZ,
 note TEXT
);
CREATE TABLE IF NOT EXISTS number_events (
 id BIGSERIAL PRIMARY KEY,
 request_id BIGINT NOT NULL REFERENCES number_requests(id) ON DELETE CASCADE,
 actor_id BIGINT NOT NULL REFERENCES users(telegram_id),
 event TEXT NOT NULL,
 details TEXT,
 created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS button_settings (
 key TEXT PRIMARY KEY,
 label TEXT NOT NULL,
 custom_emoji_id TEXT,
 updated_by BIGINT REFERENCES users(telegram_id),
 updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS audit_log (
 id BIGSERIAL PRIMARY KEY,
 actor_id BIGINT NOT NULL REFERENCES users(telegram_id),
 action TEXT NOT NULL,
 target_id TEXT,
 details TEXT,
 created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
INSERT INTO button_settings(key,label) VALUES
 ('whatsapp','Сдать WhatsApp'),('vk','Сдать VK'),('max','Сдать MAX')
ON CONFLICT(key) DO NOTHING;

CREATE INDEX IF NOT EXISTS idx_requests_status_created ON number_requests(status,created_at);
CREATE INDEX IF NOT EXISTS idx_requests_user ON number_requests(user_id,created_at DESC);
CREATE INDEX IF NOT EXISTS idx_events_request ON number_events(request_id,created_at DESC);
CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_log(created_at DESC);


-- Safe task-workflow, referral and payout-request tables.
CREATE TABLE IF NOT EXISTS app_settings (
 key TEXT PRIMARY KEY,
 value TEXT NOT NULL,
 updated_by BIGINT REFERENCES users(telegram_id),
 updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
INSERT INTO app_settings(key,value) VALUES
 ('work_status','on'),
 ('payout_status','closed'),
 ('payout_window','22:00–23:00'),
 ('default_rate_cents','350'),
 ('rate_minutes','10')
ON CONFLICT(key) DO NOTHING;

CREATE TABLE IF NOT EXISTS referrals (
 invited_id BIGINT PRIMARY KEY REFERENCES users(telegram_id) ON DELETE CASCADE,
 inviter_id BIGINT NOT NULL REFERENCES users(telegram_id) ON DELETE CASCADE,
 created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
 CHECK(invited_id <> inviter_id)
);
CREATE TABLE IF NOT EXISTS task_submissions (
 id BIGSERIAL PRIMARY KEY,
 user_id BIGINT NOT NULL REFERENCES users(telegram_id),
 title TEXT NOT NULL,
 report TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','claimed','completed','rejected','expired')),
 reviewer_id BIGINT REFERENCES users(telegram_id),
 started_at TIMESTAMPTZ,
 claimed_at TIMESTAMPTZ,
 finished_at TIMESTAMPTZ,
 work_minutes INTEGER NOT NULL DEFAULT 0,
 outcome_note TEXT,
 proof_file_id TEXT,
 reward_cents BIGINT NOT NULL DEFAULT 0,
 created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS payout_requests (
 id BIGSERIAL PRIMARY KEY,
 user_id BIGINT NOT NULL REFERENCES users(telegram_id),
 amount_cents BIGINT NOT NULL CHECK(amount_cents > 0),
 status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','approved','paid','rejected')),
 created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
 processed_at TIMESTAMPTZ,
 processed_by BIGINT REFERENCES users(telegram_id),
 note TEXT
);
CREATE INDEX IF NOT EXISTS idx_task_submissions_status ON task_submissions(status,created_at);
CREATE INDEX IF NOT EXISTS idx_payout_requests_status ON payout_requests(status,created_at);

CREATE TABLE IF NOT EXISTS work_sessions (
 user_id BIGINT PRIMARY KEY REFERENCES users(telegram_id) ON DELETE CASCADE,
 started_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
