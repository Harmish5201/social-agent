<?php
require_once __DIR__ . '/auth.php';
init_app_session();

$loginError = '';
if ($_SERVER['REQUEST_METHOD'] === 'POST') {
    $postAction = isset($_POST['form_action']) ? (string)$_POST['form_action'] : '';
    $postedCsrf = isset($_POST['csrf_token']) ? (string)$_POST['csrf_token'] : '';
    if (!hash_equals($_SESSION['csrf_token'], $postedCsrf)) {
        $loginError = 'Sitzung abgelaufen. Bitte versuche es erneut.';
    } elseif ($postAction === 'logout') {
        $_SESSION = array();
        if (ini_get('session.use_cookies')) {
            $params = session_get_cookie_params();
            setcookie(session_name(), '', time() - 42000, $params['path'], $params['domain'], $params['secure'], $params['httponly']);
        }
        session_destroy();
        header('Location: ./');
        exit;
    } elseif ($postAction === 'login') {
        $user = isset($_POST['username']) ? trim((string)$_POST['username']) : '';
        $pass = isset($_POST['password']) ? (string)$_POST['password'] : '';
        list($ok, $err) = verify_credentials($user, $pass);
        if ($ok) {
            session_regenerate_id(true);
            $_SESSION['authenticated'] = true;
            $_SESSION['username'] = $user;
            $_SESSION['csrf_token'] = bin2hex(random_bytes(32));
            header('Location: ./');
            exit;
        } else {
            $loginError = $err;
        }
    }
}

$loggedIn = is_logged_in();
$csrfToken = $_SESSION['csrf_token'];
?>
<!DOCTYPE html>
<html lang="de">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Social Agent</title>
<link rel="stylesheet" href="assets/style.css?v=1.1">
</head>
<body class="<?php echo $loggedIn ? 'app-body' : 'login-body'; ?>">
<?php if (!$loggedIn): ?>
<div class="login-wrap">
    <form class="login-card" method="post" action="./">
        <div class="login-brand">
            <div class="brand-mark" aria-hidden="true">
                <svg width="28" height="28" viewBox="0 0 28 28" fill="none">
                    <rect x="2" y="2" width="10" height="10" rx="3" fill="#00589C"/>
                    <rect x="16" y="2" width="10" height="10" rx="3" fill="#3B8AD9"/>
                    <rect x="9" y="16" width="10" height="10" rx="3" fill="#0A3D6B"/>
                    <path d="M7 12V14.5C7 15.3 7.7 16 8.5 16H14M21 12V14.5C21 15.3 20.3 16 19.5 16H14" stroke="#00589C" stroke-width="1.8" stroke-linecap="round"/>
                </svg>
            </div>
            <div class="brand-title">Social Agent</div>
            <div class="brand-sub">Melde Dich an, um Deinen Workflow zu starten</div>
        </div>
        <?php if ($loginError !== ''): ?>
            <div class="alert alert-error"><?php echo htmlspecialchars($loginError, ENT_QUOTES, 'UTF-8'); ?></div>
        <?php endif; ?>
        <input type="hidden" name="form_action" value="login">
        <input type="hidden" name="csrf_token" value="<?php echo htmlspecialchars($csrfToken, ENT_QUOTES, 'UTF-8'); ?>">
        <div class="field">
            <label for="username">Benutzername</label>
            <input type="text" id="username" name="username" required autofocus autocomplete="username" placeholder="Dein Benutzername">
        </div>
        <div class="field">
            <label for="password">Passwort</label>
            <input type="password" id="password" name="password" required autocomplete="current-password" placeholder="Dein Passwort">
        </div>
        <button type="submit" class="btn btn-primary btn-full">Anmelden</button>
    </form>
</div>
<?php else: ?>
<header class="top-bar">
    <div class="top-left">
        <div class="brand-inline">
            <span class="brand-icon" aria-hidden="true">
                <svg width="20" height="20" viewBox="0 0 28 28" fill="none">
                    <rect x="2" y="2" width="10" height="10" rx="3" fill="#00589C"/>
                    <rect x="16" y="2" width="10" height="10" rx="3" fill="#3B8AD9"/>
                    <rect x="9" y="16" width="10" height="10" rx="3" fill="#0A3D6B"/>
                    <path d="M7 12V14.5C7 15.3 7.7 16 8.5 16H14M21 12V14.5C21 15.3 20.3 16 19.5 16H14" stroke="#00589C" stroke-width="2" stroke-linecap="round"/>
                </svg>
            </span>
            <span class="top-title">Social Agent</span>
        </div>
        <span id="socialbuPill" class="status-pill status-neutral">
            <span class="dot"></span>
            <span id="socialbuText">SocialBu</span>
        </span>
    </div>

    <div id="thinkingBar" class="thinking-bar" role="status" aria-live="polite">
        <div class="thinking-shimmer"></div>
        <div class="thinking-inner">
            <span class="thinking-orb" aria-hidden="true">
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none">
                    <path d="M12 2L14.6 9.4L22 12L14.6 14.6L12 22L9.4 14.6L2 12L9.4 9.4L12 2Z" fill="currentColor"/>
                </svg>
            </span>
            <span id="thinkingLabel" class="thinking-label">Bereit</span>
            <span id="thinkingStepMeta" class="thinking-meta"></span>
        </div>
        <div class="thinking-track">
            <div id="thinkingFill" class="thinking-fill"></div>
        </div>
    </div>

    <div class="top-right">
        <button type="button" id="resetFlowBtn" class="btn btn-ghost btn-sm" title="Workflow neu starten">Neu starten</button>
        <form method="post" action="./" class="inline-form">
            <input type="hidden" name="form_action" value="logout">
            <input type="hidden" name="csrf_token" value="<?php echo htmlspecialchars($csrfToken, ENT_QUOTES, 'UTF-8'); ?>">
            <button type="submit" class="btn btn-outline btn-sm">Abmelden</button>
        </form>
    </div>
</header>

<div id="globalError" class="floating-error" style="display:none;">
    <span id="globalErrorText"></span>
    <button type="button" id="closeErrorBtn" class="icon-btn" aria-label="Schließen">
        <svg width="14" height="14" viewBox="0 0 14 14" fill="none"><path d="M3 3L11 11M11 3L3 11" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>
    </button>
</div>

<main id="canvasViewport" class="canvas-viewport">
    <div id="canvasWorld" class="canvas-world">
        <svg id="connectorSvg" class="connector-svg" xmlns="http://www.w3.org/2000/svg">
            <defs>
                <marker id="arrowBlue" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
                    <path d="M 0 1 L 10 5 L 0 9 z" fill="#00589C"/>
                </marker>
                <marker id="arrowMuted" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
                    <path d="M 0 1 L 10 5 L 0 9 z" fill="#94A9C4"/>
                </marker>
                <marker id="arrowGreen" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
                    <path d="M 0 1 L 10 5 L 0 9 z" fill="#059669"/>
                </marker>
            </defs>
            <g id="connectorPaths"></g>
        </svg>

        <div id="flowRoot" class="flow-root">
            <!-- STEP 1: Center Source Selector -->
            <section class="flow-row flow-center">
                <div id="node-step1" class="flow-node node-md active-node" data-node="step1"></div>
            </section>

            <!-- SPLIT STAGE: Left (Knowledge & Visual Branches) | Right (Content & Channel Branches incl. 4a, 4b...) -->
            <section id="splitStage" class="flow-split" style="display:none;">
                <div id="colLeft" class="flow-col col-left">
                    <div class="branch-badge branch-left">
                        <svg width="14" height="14" viewBox="0 0 24 24" fill="none"><rect x="3" y="3" width="18" height="18" rx="3" stroke="currentColor" stroke-width="2"/><circle cx="8.5" cy="8.5" r="1.5" fill="currentColor"/><path d="M21 15L16 10L5 21" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>
                        <span>Bild-Pfad</span>
                    </div>
                    <div id="node-l1" class="flow-node node-md" data-node="l1" style="display:none;"></div>
                    <div id="node-l2" class="flow-node node-md" data-node="l2" style="display:none;"></div>
                    <div id="topicBranches" class="topic-branches" style="display:none;"></div>
                </div>

                <div id="colRight" class="flow-col col-right">
                    <div class="branch-badge branch-right">
                        <svg width="14" height="14" viewBox="0 0 24 24" fill="none"><path d="M4 6H20M4 12H20M4 18H13" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>
                        <span>Text-Pfad</span>
                    </div>
                    <div id="node-r1" class="flow-node node-md" data-node="r1" style="display:none;"></div>
                    <div id="channelBranches" class="channel-branches" style="display:none;"></div>
                </div>
            </section>

            <!-- CENTER MERGE STAGE: Step 5 (SocialBu Queue) -> Step 6 (Confirmed) -->
            <section id="mergeStage" class="flow-col flow-center-merge" style="display:none;">
                <div id="node-step5" class="flow-node node-lg" data-node="step5" style="display:none;"></div>
                <div id="node-step6" class="flow-node node-md" data-node="step6" style="display:none;"></div>
            </section>
        </div>
    </div>

    <div class="canvas-controls">
        <button type="button" id="zoomOutBtn" class="ctrl-btn" title="Verkleinern">
            <svg width="15" height="15" viewBox="0 0 16 16" fill="none"><path d="M3 8H13" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>
        </button>
        <span id="zoomLabel" class="zoom-label">100%</span>
        <button type="button" id="zoomInBtn" class="ctrl-btn" title="Vergrößern">
            <svg width="15" height="15" viewBox="0 0 16 16" fill="none"><path d="M8 3V13M3 8H13" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>
        </button>
        <div class="ctrl-sep"></div>
        <button type="button" id="zoomFitBtn" class="ctrl-btn ctrl-text" title="Ansicht einpassen">Einpassen</button>
        <button type="button" id="zoomCenterBtn" class="ctrl-btn ctrl-text" title="Auf 100% zurücksetzen">100%</button>
    </div>
</main>

<div id="imageModal" class="modal-backdrop" style="display:none;">
    <div class="modal-box">
        <button type="button" id="closeModalBtn" class="modal-close" aria-label="Schließen">
            <svg width="16" height="16" viewBox="0 0 16 16" fill="none"><path d="M3 3L13 13M13 3L3 13" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>
        </button>
        <img id="modalImg" src="" alt="Vorschau">
        <div class="modal-footer">
            <span id="modalCaption"></span>
            <a id="modalDownload" href="#" class="btn btn-primary btn-sm">Herunterladen</a>
        </div>
    </div>
</div>

<div id="toast" class="toast"></div>

<script>
window.SOCIAL_AGENT_CONFIG = {
    csrfToken: <?php echo json_encode($csrfToken); ?>
};
</script>
<script src="assets/app.js?v=1.1"></script>
<?php endif; ?>
</body>
</html>
