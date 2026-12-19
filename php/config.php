<?php
function db(): PDO {
    $dsn = getenv('PG_DSN');
    $url = getenv('DATABASE_URL');
    if ($dsn) {
        $user=getenv('PGUSER') ?: ''; $pass=getenv('PGPASSWORD') ?: '';
    } elseif ($url) {
        $p=parse_url($url);
        if (!$p || empty($p['host']) || empty($p['path'])) throw new RuntimeException('Invalid DATABASE_URL');
        $db=rawurldecode(ltrim($p['path'],'/'));
        $user=rawurldecode($p['user'] ?? ''); $pass=rawurldecode($p['pass'] ?? '');
        $dsn='pgsql:host='.$p['host'].';port='.($p['port'] ?? 5432).';dbname='.$db.';sslmode=require';
    } else {
        $host=getenv('PGHOST'); $name=getenv('PGDATABASE'); $user=getenv('PGUSER'); $pass=getenv('PGPASSWORD') ?: '';
        if (!$host || !$name || !$user) throw new RuntimeException('Database environment is not configured');
        $dsn='pgsql:host='.$host.';port='.(getenv('PGPORT') ?: '5432').';dbname='.$name.';sslmode=require';
    }
    return new PDO($dsn,$user,$pass,[PDO::ATTR_ERRMODE=>PDO::ERRMODE_EXCEPTION,PDO::ATTR_DEFAULT_FETCH_MODE=>PDO::FETCH_ASSOC]);
}
