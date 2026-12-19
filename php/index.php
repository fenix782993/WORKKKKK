<?php
declare(strict_types=1);
require __DIR__.'/config.php';
session_name('lafenix_admin');
session_set_cookie_params(['httponly'=>true,'secure'=>(!empty($_SERVER['HTTPS']) && $_SERVER['HTTPS']!=='off'),'samesite'=>'Strict']);
session_start();
$panelPassword=getenv('PANEL_PASSWORD') ?: '';
if ($panelPassword==='') { http_response_code(503); exit('Set PANEL_PASSWORD in hosting environment first.'); }
function esc($v): string { return htmlspecialchars((string)$v,ENT_QUOTES|ENT_SUBSTITUTE,'UTF-8'); }
function csrf(): string { if(empty($_SESSION['csrf'])) $_SESSION['csrf']=bin2hex(random_bytes(32)); return $_SESSION['csrf']; }
function requireCsrf(): void { if(!hash_equals($_SESSION['csrf']??'',$_POST['csrf']??'')) { http_response_code(403); exit('Invalid request token'); } }
$error='';
if(isset($_POST['login'])) {
  if(hash_equals($panelPassword,(string)($_POST['password']??''))) { session_regenerate_id(true); $_SESSION['logged']=true; $_SESSION['csrf']=bin2hex(random_bytes(32)); header('Location: ./'); exit; }
  $error='Неверный пароль.';
}
if(isset($_POST['logout'])) { requireCsrf(); $_SESSION=[]; session_destroy(); header('Location: ./'); exit; }
if(empty($_SESSION['logged'])):
?><!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>LaFenix · Вход</title><style>
*{box-sizing:border-box}body{margin:0;min-height:100vh;display:grid;place-items:center;background:radial-gradient(ellipse at 50% 0,#552080 0,#160b25 45%,#08050d 100%);color:#fff;font:16px Inter,Arial}.login{width:min(430px,92vw);padding:32px;border:1px solid #8b43ce;border-radius:24px;background:#160d24eF;box-shadow:0 0 55px #9b35ff33}h1{font-style:italic;font-weight:900;letter-spacing:.4px;color:#d8a5ff}p{color:#cdb9df}input,button{width:100%;padding:14px 16px;border-radius:13px;border:1px solid #67359a;background:#0d0716;color:#fff;font-size:16px}button{margin-top:14px;background:linear-gradient(100deg,#6b21a8,#a855f7);font-weight:900;font-style:italic;cursor:pointer}.err{color:#ff9cae}
</style></head><body><form class="login" method="post"><h1>♛ WORK team LaFenix</h1><p><b><i>Панель управления проектом</i></b></p><?php if($error):?><p class="err"><?=esc($error)?></p><?php endif?><input type="password" name="password" placeholder="Пароль панели" required autocomplete="current-password"><button name="login" value="1">ВОЙТИ В ПАНЕЛЬ</button></form></body></html><?php exit; endif;
try {
$db=db();
if($_SERVER['REQUEST_METHOD']==='POST' && !isset($_POST['login'])) {
 requireCsrf(); $action=$_POST['action']??'';
 if($action==='role' && preg_match('/^\\d+$/',(string)($_POST['telegram_id']??'')) && in_array($_POST['role']??'', ['owner','deputy','admin','buyer','user'],true)) {
  $st=$db->prepare("INSERT INTO users(telegram_id,role) VALUES(?,?) ON CONFLICT(telegram_id) DO UPDATE SET role=EXCLUDED.role"); $st->execute([$_POST['telegram_id'],$_POST['role']]);
 }
 if($action==='balance' && preg_match('/^\\d+$/',(string)($_POST['telegram_id']??'')) && is_numeric($_POST['amount']??null)) {
  $st=$db->prepare("UPDATE users SET balance_cents=balance_cents+? WHERE telegram_id=?"); $st->execute([(int)round((float)$_POST['amount']*100),$_POST['telegram_id']]);
 }
 if($action==='status' && ctype_digit((string)($_POST['request_id']??'')) && in_array($_POST['status']??'', ['pending','completed','rejected','skipped'],true)) {
  $st=$db->prepare("UPDATE number_requests SET status=?,finished_at=CASE WHEN ?='pending' THEN NULL ELSE NOW() END WHERE id=?"); $st->execute([$_POST['status'],$_POST['status'],$_POST['request_id']]);
 }
 if($action==='label' && in_array($_POST['key']??'', ['whatsapp','vk','max'],true)) {
  $st=$db->prepare("UPDATE button_settings SET label=?,custom_emoji_id=NULLIF(?,''),updated_at=NOW() WHERE key=?"); $st->execute([mb_substr(trim($_POST['label']??''),0,50),trim($_POST['emoji_id']??''),$_POST['key']]);
 }
 header('Location: ./'); exit;
}
$stats=$db->query("SELECT (SELECT COUNT(*) FROM users) users,(SELECT COUNT(*) FROM number_requests) requests,(SELECT COUNT(*) FROM number_requests WHERE status='pending') pending,(SELECT COUNT(*) FROM number_requests WHERE status='completed') completed,(SELECT COALESCE(SUM(balance_cents),0) FROM users) balances")->fetch();
$users=$db->query("SELECT telegram_id,username,full_name,role,balance_cents,joined_at FROM users ORDER BY joined_at DESC LIMIT 30")->fetchAll();
$requests=$db->query("SELECT r.id,r.user_id,r.service,r.phone,r.status,r.created_at,r.buyer_id,r.claimed_at,r.finished_at,COALESCE(u.username,u.full_name,'—') submitter FROM number_requests r LEFT JOIN users u ON u.telegram_id=r.user_id ORDER BY r.id DESC LIMIT 40")->fetchAll();
$buttons=$db->query("SELECT key,label,custom_emoji_id FROM button_settings ORDER BY key")->fetchAll();
$audit=$db->query("SELECT actor_id,action,target_id,details,created_at FROM audit_log ORDER BY id DESC LIMIT 20")->fetchAll();
} catch(Throwable $e) { http_response_code(503); exit('Database unavailable. Check DATABASE_URL or PGHOST/PGDATABASE/PGUSER/PGPASSWORD.'); }
$csrf=csrf();
?><!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>LaFenix · Control</title><style>
:root{color-scheme:dark}*{box-sizing:border-box}body{margin:0;background:radial-gradient(ellipse at 80% -10%,#552080 0,transparent 40%),#090511;color:#f8efff;font:14px Inter,Segoe UI,Arial}.wrap{max-width:1400px;margin:auto;padding:26px}.top{display:flex;align-items:center;justify-content:space-between;gap:15px;margin-bottom:24px}.brand{display:flex;gap:14px;align-items:center}.crown{font-size:36px;color:#d8a5ff;text-shadow:0 0 20px #a855f7}h1{font-size:25px;margin:0;color:#e4c4ff;font-weight:950;font-style:italic}.sub{color:#bda5d2;margin-top:5px}button,.btn{border:1px solid #713ca0;background:linear-gradient(110deg,#59218a,#8b35c9);color:#fff;border-radius:11px;padding:10px 13px;font-weight:850;font-style:italic;cursor:pointer}.grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px}.card{background:linear-gradient(145deg,#1d102b,#100a19);border:1px solid #4c2867;border-radius:17px;padding:18px;box-shadow:0 10px 35px #0005}.metric{font-size:28px;font-weight:950;color:#dfb5ff;margin-top:8px}.muted{color:#b99fce}.section{margin-top:18px}.section h2{font-size:17px;font-weight:950;font-style:italic;color:#e2c3ff;margin:0 0 13px}.scroll{overflow:auto}table{width:100%;border-collapse:collapse;min-width:680px}th,td{text-align:left;padding:11px 9px;border-bottom:1px solid #392248;vertical-align:middle}th{color:#cda5ed;font-style:italic}input,select{background:#0c0713;color:#fff;border:1px solid #583574;border-radius:9px;padding:9px;max-width:100%}.inline{display:flex;gap:7px;align-items:center;flex-wrap:wrap}.inline input{width:115px}.tag{padding:5px 8px;border-radius:99px;background:#39204d;color:#e6c9ff;font-weight:800}.status{color:#f3c8ff}.actions{display:flex;justify-content:flex-end}.forms{display:flex;gap:6px;flex-wrap:wrap}.forms input{width:100px}.small{font-size:12px}.danger{background:#5b1d3c;border-color:#9e3865}@media(max-width:850px){.grid{grid-template-columns:repeat(2,1fr)}.wrap{padding:14px}.top{align-items:flex-start}}@media(max-width:480px){.grid{grid-template-columns:1fr}.top{flex-direction:column}h1{font-size:21px}}
</style></head><body><div class="wrap"><header class="top"><div class="brand"><div class="crown">♛</div><div><h1>WORK team LaFenix</h1><div class="sub"><b><i>ЦЕНТР УПРАВЛЕНИЯ · OWNER CONTROL</i></b></div></div></div><form method="post"><input type="hidden" name="csrf" value="<?=esc($csrf)?>"><button class="danger" name="logout" value="1">Выйти</button></form></header>
<div class="grid">
<div class="card"><div class="muted">👥 Пользователи</div><div class="metric"><?=number_format((int)$stats['users'])?></div></div>
<div class="card"><div class="muted">📦 Всего заявок</div><div class="metric"><?=number_format((int)$stats['requests'])?></div></div>
<div class="card"><div class="muted">⏳ В очереди</div><div class="metric"><?=number_format((int)$stats['pending'])?></div></div>
<div class="card"><div class="muted">✅ Завершено</div><div class="metric"><?=number_format((int)$stats['completed'])?></div></div>
</div>
<section class="card section"><h2>♛ УПРАВЛЕНИЕ ПОЛЬЗОВАТЕЛЯМИ И РОЛЯМИ</h2><p class="muted">Владельцы Telegram ID: 1579265441 · 1228899924 · 810823857. Назначение роли через форму ниже.</p><div class="scroll"><table><thead><tr><th>Telegram ID</th><th>Пользователь</th><th>Роль</th><th>Баланс</th><th>С нами с</th><th>Изменить роль</th></tr></thead><tbody><?php foreach($users as $u):?><tr><td><code><?=esc($u['telegram_id'])?></code></td><td><?=esc($u['username'] ? '@'.$u['username'] : $u['full_name'])?></td><td><span class="tag"><?=esc($u['role'])?></span></td><td><?=number_format($u['balance_cents']/100,2)?></td><td><?=esc(date('d.m.Y',strtotime($u['joined_at'])))?></td><td><form class="inline" method="post"><input type="hidden" name="csrf" value="<?=esc($csrf)?>"><input type="hidden" name="action" value="role"><input type="hidden" name="telegram_id" value="<?=esc($u['telegram_id'])?>"><select name="role"><?php foreach(['owner','deputy','admin','buyer','user'] as $role):?><option <?=$role===$u['role']?'selected':''?>><?=$role?></option><?php endforeach?></select><button>Сохранить</button></form></td></tr><?php endforeach?></tbody></table></div>
<form class="inline section" method="post"><input type="hidden" name="csrf" value="<?=esc($csrf)?>"><input type="hidden" name="action" value="role"><input name="telegram_id" placeholder="Telegram ID" required><select name="role"><option>deputy</option><option>admin</option><option>buyer</option><option>user</option></select><button>Назначить роль</button></form>
<form class="inline section" method="post"><input type="hidden" name="csrf" value="<?=esc($csrf)?>"><input type="hidden" name="action" value="balance"><input name="telegram_id" placeholder="Telegram ID" required><input name="amount" placeholder="+/- сумма" required><button>Изменить баланс</button></form>
</section>
<section class="card section"><h2>📥 ЗАЯВКИ · ИСТОРИЯ И УПРАВЛЕНИЕ</h2><div class="scroll"><table><thead><tr><th>№</th><th>Ресурс</th><th>Номер</th><th>Пользователь</th><th>Статус</th><th>Дата</th><th>Изменить</th></tr></thead><tbody><?php foreach($requests as $r):?><tr><td>#<?=esc($r['id'])?></td><td><?=esc(strtoupper($r['service']))?></td><td><?=esc($r['phone'])?></td><td><?=esc($r['submitter'])?></td><td><span class="tag"><?=esc($r['status'])?></span></td><td><?=esc(date('d.m H:i',strtotime($r['created_at'])))?></td><td><form class="inline" method="post"><input type="hidden" name="csrf" value="<?=esc($csrf)?>"><input type="hidden" name="action" value="status"><input type="hidden" name="request_id" value="<?=esc($r['id'])?>"><select name="status"><?php foreach(['pending','completed','rejected','skipped'] as $s):?><option <?=$s===$r['status']?'selected':''?>><?=$s?></option><?php endforeach?></select><button>OK</button></form></td></tr><?php endforeach?></tbody></table></div></section>
<section class="card section"><h2>🎨 ОФОРМЛЕНИЕ КНОПОК И PREMIUM EMOJI</h2><p class="muted">ID custom emoji хранится отдельно для каждого ресурса. Telegram не показывает custom emoji внутри текста inline-кнопок; в сообщениях бота они используются как оформление.</p><?php foreach($buttons as $b):?><form class="inline section" method="post"><input type="hidden" name="csrf" value="<?=esc($csrf)?>"><input type="hidden" name="action" value="label"><input type="hidden" name="key" value="<?=esc($b['key'])?>"><span class="tag"><?=esc($b['key'])?></span><input name="label" value="<?=esc($b['label'])?>" placeholder="Название кнопки"><input name="emoji_id" value="<?=esc($b['custom_emoji_id'])?>" placeholder="Custom emoji ID"><button>Сохранить</button></form><?php endforeach?></section>
<section class="card section"><h2>🧾 ЖУРНАЛ ДЕЙСТВИЙ</h2><div class="scroll"><table><thead><tr><th>Дата</th><th>Кто</th><th>Действие</th><th>Объект</th><th>Детали</th></tr></thead><tbody><?php foreach($audit as $a):?><tr><td><?=esc(date('d.m H:i',strtotime($a['created_at'])))?></td><td><?=esc($a['actor_id'])?></td><td><?=esc($a['action'])?></td><td><?=esc($a['target_id'])?></td><td><?=esc($a['details'])?></td></tr><?php endforeach?></tbody></table></div></section>
<p class="muted small">WORK team LaFenix · Административная панель. Настройте HTTPS и PANEL_PASSWORD в окружении хостинга.</p></div></body></html>
