<?php
require_once __DIR__ . '/auth.php';
init_app_session();
header('Content-Type: application/json; charset=utf-8');

if (!is_logged_in()) {
    http_response_code(401);
    echo json_encode(array('ok' => false, 'error' => 'Nicht angemeldet.'));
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
    echo json_encode(array('ok' => false, 'error' => 'Ungültiges Sitzungs-Token. Bitte lade die Seite neu.'));
    exit;
}
session_write_close();

$filesList = array();
if (!empty($_FILES['images']) && is_array($_FILES['images']['name'])) {
    $cnt = count($_FILES['images']['name']);
    for ($i = 0; $i < $cnt; $i++) {
        $filesList[] = array(
            'name' => $_FILES['images']['name'][$i],
            'tmp_name' => $_FILES['images']['tmp_name'][$i],
            'error' => $_FILES['images']['error'][$i],
            'size' => $_FILES['images']['size'][$i],
        );
    }
} elseif (!empty($_FILES['image']) && isset($_FILES['image']['error'])) {
    $filesList[] = $_FILES['image'];
}

if (empty($filesList)) {
    http_response_code(400);
    echo json_encode(array('ok' => false, 'error' => 'Keine Bilddatei empfangen.'));
    exit;
}

$uploadDir = PRIVATE_DIR . '/custom_uploads';
if (!is_dir($uploadDir)) {
    @mkdir($uploadDir, 0755, true);
}

$maxBytes = 10 * 1024 * 1024;
$saved = array();

foreach ($filesList as $f) {
    if ((int)$f['error'] !== UPLOAD_ERR_OK) {
        http_response_code(400);
        echo json_encode(array('ok' => false, 'error' => 'Upload fehlgeschlagen (Code ' . (int)$f['error'] . ').'));
        exit;
    }
    if ((int)$f['size'] > $maxBytes) {
        http_response_code(400);
        echo json_encode(array('ok' => false, 'error' => 'Bild ist zu groß (max. 10 MB pro Bild).'));
        exit;
    }
    $info = @getimagesize($f['tmp_name']);
    if ($info === false || !in_array($info[2], array(IMAGETYPE_JPEG, IMAGETYPE_PNG), true)) {
        http_response_code(400);
        echo json_encode(array('ok' => false, 'error' => 'Nur gültige JPG- und PNG-Bilder sind erlaubt.'));
        exit;
    }
    $ext = ($info[2] === IMAGETYPE_JPEG) ? 'jpg' : 'png';
    $fileName = 'custom_' . date('Ymd_His') . '_' . bin2hex(random_bytes(4)) . '.' . $ext;
    $destPath = $uploadDir . '/' . $fileName;
    if (!move_uploaded_file($f['tmp_name'], $destPath)) {
        http_response_code(500);
        echo json_encode(array('ok' => false, 'error' => 'Hochgeladenes Bild konnte nicht gespeichert werden.'));
        exit;
    }
    $saved[] = $fileName;
}

echo json_encode(array('ok' => true, 'files' => $saved, 'file' => $saved[0]));
