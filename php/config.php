<?php
function db(): PDO {
    $host = getenv('PGHOST');
    $port = getenv('PGPORT') ?: '5432';
    $name = getenv('PGDATABASE');
    $user = getenv('PGUSER');
    $pass = getenv('PGPASSWORD');
    if (!$host || !$name || !$user) {
        http_response_code(503);
        exit('Database environment is not configured.');
    }
    return new PDO(
        "pgsql:host=$host;port=$port;dbname=$name;sslmode=require",
        $user,
        $pass,
        [PDO::ATTR_ERRMODE => PDO::ERRMODE_EXCEPTION]
    );
}
