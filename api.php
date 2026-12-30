<?php
require_once __DIR__ . '/auth.php';
init_app_session();
header('Content-Type: application/json; charset=utf-8');

if (!is_logged_in()) {
    http_response_code(401);
    echo json_encode(array('ok' => false, 'error' => 'Nicht angemeldet. Bitte melde Dich neu an.'));
    exit;
}

if ($_SERVER['REQUEST_METHOD'] !== 'POST') {
    http_response_code(405);
    echo json_encode(array('ok' => false, 'error' => 'Methode nicht erlaubt.'));
    exit;
}

$csrfHeader = isset($_SERVER['HTTP_X_CSRF_TOKEN']) ? (string)$_SERVER['HTTP_X_CSRF_TOKEN'] : '';
if (!hash_equals($_SESSION['csrf_token'], $csrfHeader)) {
    http_response_code(403);
    echo json_encode(array('ok' => false, 'error' => 'Sitzung abgelaufen. Bitte lade die Seite neu.'));
    exit;
}

$currentUser = isset($_SESSION['username']) && $_SESSION['username'] !== '' ? (string)$_SESSION['username'] : 'team';
session_write_close();
@set_time_limit(420);

$rawBody = file_get_contents('php://input');
$req = json_decode($rawBody, true);
if (!is_array($req) || empty($req['action'])) {
    http_response_code(400);
    echo json_encode(array('ok' => false, 'error' => 'Ungültige JSON-Anfrage.'));
    exit;
}

$allowedActions = array(
    'list_state',
    'archivist_scan',
    'render_page',
    'prepare_source',
    'content_research',
    'content_core',
    'content_channel_draft',
    'content_proofread',
    'content_proofread_full',
    'content_feedback',
    'knowledge_scan',
    'knowledge_create_batch',
    'knowledge_edit_topic',
    'knowledge_rewrite_topic',
    'knowledge_more_of_this',
    'knowledge_delete_topic',
    'knowledge_approve_topic',
    'visual_generate',
    'visual_review',
    'socialbu_accounts',
    'socialbu_publish',
);

$action = (string)$req['action'];
if (!in_array($action, $allowedActions, true)) {
    http_response_code(400);
    echo json_encode(array('ok' => false, 'error' => 'Unbekannte Aktion: ' . $action));
    exit;
}

$payload = isset($req['payload']) && is_array($req['payload']) ? $req['payload'] : array();
$reviewerActions = array('knowledge_edit_topic', 'knowledge_rewrite_topic', 'knowledge_more_of_this', 'knowledge_approve_topic');
if (in_array($action, $reviewerActions, true) && empty($payload['reviewer'])) {
    $payload['reviewer'] = $currentUser;
}

$python = resolve_python_bin();
$cli = PRIVATE_DIR . '/cli.py';
if (!is_file($python) || !is_file($cli)) {
    http_response_code(500);
    echo json_encode(array('ok' => false, 'error' => 'Python-Venv oder cli.py nicht gefunden.'));
    exit;
}

$tmpFile = tempnam(sys_get_temp_dir(), 'sa_');
if ($tmpFile === false) {
    http_response_code(500);
    echo json_encode(array('ok' => false, 'error' => 'Temporäre Datei konnte nicht erstellt werden.'));
    exit;
}

try {
    $payloadToEncode = empty($payload) ? new stdClass() : $payload;
    file_put_contents($tmpFile, json_encode($payloadToEncode, JSON_UNESCAPED_UNICODE));

    $envPath = resolve_social_env_path();
    $cmd = 'PYTHONIOENCODING=utf-8 SOCIAL_AGENT_ENV_PATH=' . escapeshellarg($envPath) . ' '
        . escapeshellarg($python) . ' '
        . escapeshellarg($cli)
        . ' --action ' . escapeshellarg($action)
        . ' --input ' . escapeshellarg($tmpFile);

    $descriptors = array(
        0 => array('pipe', 'r'),
        1 => array('pipe', 'w'),
        2 => array('pipe', 'w'),
    );
    $process = proc_open($cmd, $descriptors, $pipes, PRIVATE_DIR);
    if (!is_resource($process)) {
        http_response_code(500);
        echo json_encode(array('ok' => false, 'error' => 'Python-Prozess konnte nicht gestartet werden.'));
        exit;
    }

    fclose($pipes[0]);
    $stdout = stream_get_contents($pipes[1]);
    $stderr = stream_get_contents($pipes[2]);
    fclose($pipes[1]);
    fclose($pipes[2]);
    $exitCode = proc_close($process);

    $decoded = json_decode(trim($stdout), true);
    if (is_array($decoded)) {
        if (empty($decoded['ok'])) {
            http_response_code(400);
        }
        echo json_encode($decoded, JSON_UNESCAPED_UNICODE);
    } else {
        http_response_code(500);
        echo json_encode(array(
            'ok' => false,
            'error' => 'Unerwartete Backend-Ausgabe (Exit ' . $exitCode . ').',
            'stdout' => substr($stdout, 0, 1000),
            'stderr' => substr($stderr, 0, 1000),
        ), JSON_UNESCAPED_UNICODE);
    }
} finally {
    if (is_file($tmpFile)) {
        @unlink($tmpFile);
    }
}
