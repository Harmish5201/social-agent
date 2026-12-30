<?php
define('PRIVATE_DIR', __DIR__ . '/_private');

function resolve_social_env_path() {
    $explicit = getenv('SOCIAL_AGENT_ENV_PATH');
    if ($explicit && is_readable($explicit)) {
        return $explicit;
    }
    $candidates = array(
        __DIR__ . '/.env',
        dirname(__DIR__) . '/.env',
    );
    foreach ($candidates as $path) {
        if (is_readable($path)) {
            return $path;
        }
    }
    return $candidates[0];
}

function resolve_python_bin() {
    $env = load_private_env();
    if (!empty($env['PYTHON_BIN'])) {
        return $env['PYTHON_BIN'];
    }
    $candidates = array(
        __DIR__ . '/.venv/bin/python',
        __DIR__ . '/.venv/Scripts/python.exe',
        dirname(__DIR__) . '/venv/bin/python',
        dirname(__DIR__) . '/venv/Scripts/python.exe',
    );
    foreach ($candidates as $path) {
        if (is_file($path)) {
            return $path;
        }
    }
    return $candidates[0];
}

function load_private_env() {
    static $vars = null;
    if ($vars !== null) {
        return $vars;
    }
    $vars = array();
    $envPath = resolve_social_env_path();
    if (!is_readable($envPath)) {
        return $vars;
    }
    $lines = file($envPath, FILE_IGNORE_NEW_LINES | FILE_SKIP_EMPTY_LINES);
    if (!is_array($lines)) {
        return $vars;
    }
    foreach ($lines as $line) {
        $trimmed = trim($line);
        if ($trimmed === '' || substr($trimmed, 0, 1) === '#') {
            continue;
        }
        $pos = strpos($trimmed, '=');
        if ($pos === false) {
            continue;
        }
        $key = trim(substr($trimmed, 0, $pos));
        $val = trim(substr($trimmed, $pos + 1));
        if (strlen($val) >= 2) {
            $first = substr($val, 0, 1);
            $last = substr($val, -1);
            if (($first === '"' && $last === '"') || ($first === "'" && $last === "'")) {
                $val = substr($val, 1, -1);
            }
        }
        $vars[$key] = $val;
    }
    return $vars;
}

function init_app_session() {
    if (session_status() === PHP_SESSION_NONE) {
        $isHttps = (!empty($_SERVER['HTTPS']) && $_SERVER['HTTPS'] !== 'off')
            || (isset($_SERVER['SERVER_PORT']) && (int)$_SERVER['SERVER_PORT'] === 443);
        session_name('SOCIAL_AGENT_SID');
        session_set_cookie_params(0, '/', '', $isHttps, true);
        session_start();
    }
    if (empty($_SESSION['csrf_token'])) {
        $_SESSION['csrf_token'] = bin2hex(random_bytes(32));
    }
}

function is_logged_in() {
    return !empty($_SESSION['authenticated']) && $_SESSION['authenticated'] === true;
}

function verify_credentials($username, $password) {
    $env = load_private_env();
    $expectedUser = isset($env['APP_USER']) && $env['APP_USER'] !== '' ? $env['APP_USER'] : 'team';
    $expectedPass = isset($env['APP_PASSWORD']) ? $env['APP_PASSWORD'] : '';
    if ($expectedPass === '' || $expectedPass === 'CHANGE_ME') {
        return array(false, 'APP_PASSWORD fehlt oder ist noch nicht in .env gesetzt.');
    }
    if (hash_equals($expectedUser, (string)$username) && hash_equals($expectedPass, (string)$password)) {
        return array(true, '');
    }
    return array(false, 'Benutzername oder Passwort stimmt nicht.');
}
