<?php
require __DIR__ . '/config.php';
try {
    $db = db();
    $users = $db->query('SELECT COUNT(*) FROM users')->fetchColumn();
    $requests = $db->query('SELECT COUNT(*) FROM number_requests')->fetchColumn();
} catch (Throwable $e) {
    http_response_code(503);
    exit('Database connection unavailable. Check hosting environment variables.');
}
?>
<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>WORK team LaFenix</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#090511;color:#f5eaff;font:16px Arial}
main{max-width:900px;margin:8vh auto;padding:28px}
.panel{background:#160d24;border:1px solid #6730a5;border-radius:20px;padding:28px;box-shadow:0 0 35px #6d28d933}
h1{color:#c084fc}.stats{display:flex;gap:16px;flex-wrap:wrap}
.stat{padding:18px;background:#241235;border-radius:14px;min-width:160px}
small{color:#c4a8df}
</style>
</head>
<body><main><section class="panel">
<h1>WORK team LaFenix</h1><p>Панель состояния проекта</p>
<div class="stats">
<div class="stat"><small>Пользователи</small><h2><?=htmlspecialchars((string)$users)?></h2></div>
<div class="stat"><small>Заявки</small><h2><?=htmlspecialchars((string)$requests)?></h2></div>
</div><p><small>Стартовая страница мониторинга. Административные действия выполняются через Telegram-бота.</small></p>
</section></main></body></html>
