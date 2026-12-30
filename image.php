<?php
require_once __DIR__ . '/auth.php';
init_app_session();

if (!is_logged_in()) {
    http_response_code(403);
    exit('Forbidden');
}
session_write_close();

$type = isset($_GET['type']) ? (string)$_GET['type'] : 'magazine';
$raw = isset($_GET['path']) ? (string)$_GET['path'] : (isset($_GET['file']) ? (string)$_GET['file'] : '');
$rel = ltrim(str_replace('\\', '/', $raw), '/');

if ($rel === '' || strpos($rel, '..') !== false) {
    http_response_code(400);
    exit('Invalid image path');
}

if ($type === 'magazine') {
    $baseDir = PRIVATE_DIR . '/source_pdfs/extracted_visuals';
    $candidate = $baseDir . '/' . basename($rel);
} elseif ($type === 'custom') {
    $baseDir = PRIVATE_DIR . '/custom_uploads';
    $candidate = $baseDir . '/' . basename($rel);
} elseif ($type === 'render') {
    $baseDir = PRIVATE_DIR . '/data/renders';
    $candidate = $baseDir . '/' . $rel;
} elseif ($type === 'visual') {
    $baseDir = PRIVATE_DIR . '/output';
    $candidate = $baseDir . '/' . $rel;
} else {
    http_response_code(400);
    exit('Invalid image type');
}

$realBase = realpath($baseDir);
$realFile = realpath($candidate);
if ($realBase === false || $realFile === false || strpos($realFile, $realBase . DIRECTORY_SEPARATOR) !== 0 || !is_file($realFile)) {
    http_response_code(404);
    exit('Image not found');
}

$ext = strtolower(pathinfo($realFile, PATHINFO_EXTENSION));
if (!in_array($ext, array('png', 'jpg', 'jpeg'), true)) {
    http_response_code(400);
    exit('Unsupported file type');
}

$mime = ($ext === 'jpg' || $ext === 'jpeg') ? 'image/jpeg' : 'image/png';
header('Content-Type: ' . $mime);
header('Content-Length: ' . filesize($realFile));
header('Cache-Control: private, no-cache');
if (!empty($_GET['download'])) {
    header('Content-Disposition: attachment; filename="' . basename($realFile) . '"');
}
readfile($realFile);
