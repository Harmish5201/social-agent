(function () {
    'use strict';

    const CSRF = (window.SOCIAL_AGENT_CONFIG && window.SOCIAL_AGENT_CONFIG.csrfToken) || '';

    const CHANNELS = [
        { key: 'linkedin_public', label: 'LinkedIn', keyword: 'linkedin' },
        { key: 'facebook_public', label: 'Facebook', keyword: 'facebook' },
        { key: 'instagram', label: 'Instagram', keyword: 'instagram' },
        { key: 'xing_personal', label: 'XING', keyword: null },
        { key: 'x_twitter', label: 'X (Twitter)', keyword: 'twitter,x.' },
        { key: 'threads', label: 'Threads', keyword: 'threads' },
        { key: 'reddit', label: 'Reddit', keyword: 'reddit' }
    ];

    const FORMATS = [
        { key: '1:1', label: '1:1', dim: '1080×1080', w: 22, h: 22 },
        { key: '4:5', label: '4:5', dim: '1080×1350', w: 20, h: 25 },
        { key: '2:3', label: '2:3', dim: '1000×1500', w: 18, h: 27 },
        { key: '16:9', label: '16:9', dim: '1200×675', w: 30, h: 17 },
        { key: '9:16', label: '9:16', dim: '1080×1920', w: 15, h: 27 }
    ];

    const STYLE_LABELS = {
        editorial_hero: 'Variante A · Hero',
        bottom_sheet: 'Variante B · Karte unten',
        minimal_symbolic: 'Variante C · Minimal',
        information_first: 'Infografik · Hell',
        editorial_split: 'Infografik · Dunkel',
        clean_card_copy: 'Clean Card (Kopie)'
    };

    const LETTERS = 'abcdefghijklmnopqrstuvwxyz';

    const state = {
        zoom: 1,
        panX: 0,
        panY: 0,
        isPanning: false,
        panStartX: 0,
        panStartY: 0,
        drawnArrows: new Set(),

        busy: false,
        cacheBust: Date.now(),

        // Step 1: Source
        sourceMode: 'magazine',
        pdfs: [],
        selectedPdf: '',
        segments: [],
        selectedSegmentIdx: 0,
        urlInput: '',
        sourceReady: false,
        sourceRecord: null,

        // Right Branch (Content + Options + Per-Channel Media 4a/4b)
        selectedChannels: ['linkedin_public'],
        r1Confirmed: false,
        sourceMeta: null,
        contentCore: null,
        drafts: {},
        originals: {},
        qa: {},
        grammar: {},
        rejectOpen: {},
        r2Approved: {},
        postOptions: {},
        r3Done: {},
        media: {}, // { [ch]: { mode: 'magazine'|'none'|'custom'|'ai', customFiles: [], aiItems: [] } }
        r4Done: {}, // { [ch]: boolean } -> controls inclusion in Step 5

        // Left Branch (Knowledge + Per-Topic Visual Branches L3a/L4a/L5a, L3b/L4b/L5b)
        l1ScannedTopics: [],
        l1SelectedIndices: [],
        l1CustomTopic: '',
        l1Done: false,
        l2Format: '4:5',
        l2Done: false,
        batch: null,
        topicState: {}, // { [pinId]: { l3AendernOpen, l3Approved, l4Mode, ..., l5Variants, l5SelectedIndices, l5TargetChannels, l5Approved, assignedChannels } }

        // Center Merge: Step 5 (SocialBu Queue) & Step 6 (Confirmed)
        step5Visible: false,
        socialbuAccounts: [],
        socialbuError: null,
        pubMode: 'schedule',
        schedDate: '',
        schedTime: '10:00',
        selectedAccounts: {},
        step6Visible: false,
        dispatchResults: []
    };

    const el = (id) => document.getElementById(id);

    function esc(s) {
        return String(s === null || s === undefined ? '' : s)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#39;');
    }

    function imgSrc(type, path, download) {
        const param = (type === 'magazine' || type === 'custom') ? 'file' : 'path';
        return 'image.php?type=' + encodeURIComponent(type) + '&' + param + '=' + encodeURIComponent(path) +
            (download ? '&download=1' : '&t=' + state.cacheBust);
    }

    function defaultTomorrow() {
        const d = new Date(Date.now() + 86400000);
        return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
    }
    state.schedDate = defaultTomorrow();

    function showToast(msg) {
        const t = el('toast');
        t.textContent = msg;
        t.classList.add('show');
        clearTimeout(showToast._timer);
        showToast._timer = setTimeout(() => t.classList.remove('show'), 3200);
    }

    function setError(msg) {
        const box = el('globalError');
        if (msg) {
            el('globalErrorText').textContent = msg;
            box.style.display = 'flex';
        } else {
            box.style.display = 'none';
        }
    }

    function setThinking(active, label, pct, meta) {
        const bar = el('thinkingBar');
        const fill = el('thinkingFill');
        state.busy = active;
        if (!active) {
            bar.classList.remove('is-active', 'is-indeterminate');
            el('thinkingLabel').textContent = label || 'Bereit';
            el('thinkingStepMeta').textContent = meta || '';
            fill.style.width = pct ? pct + '%' : '0%';
            return;
        }
        bar.classList.add('is-active');
        el('thinkingLabel').textContent = label || 'Arbeite...';
        el('thinkingStepMeta').textContent = meta || '';
        if (typeof pct === 'number') {
            bar.classList.remove('is-indeterminate');
            fill.style.width = Math.max(4, Math.min(100, pct)) + '%';
        } else {
            bar.classList.add('is-indeterminate');
        }
    }

    async function callApi(action, payload) {
        const res = await fetch('api.php', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': CSRF },
            body: JSON.stringify({ action: action, payload: payload || {} })
        });
        const text = await res.text();
        let data;
        try { data = JSON.parse(text); }
        catch (e) { throw new Error('Ungültige Server-Antwort (HTTP ' + res.status + '): ' + text.slice(0, 180)); }
        if (!res.ok || !data.ok) throw new Error(data.error || ('Anfrage fehlgeschlagen (HTTP ' + res.status + ')'));
        return data;
    }

    async function uploadCustomImages(fileList) {
        const fd = new FormData();
        Array.from(fileList).forEach((f) => fd.append('images[]', f));
        const res = await fetch('upload_image.php', {
            method: 'POST',
            headers: { 'X-CSRF-Token': CSRF },
            body: fd
        });
        const data = await res.json();
        if (!res.ok || !data.ok) throw new Error(data.error || 'Bild-Upload fehlgeschlagen.');
        return data.files || (data.file ? [data.file] : []);
    }

    function openLightbox(src, caption, dlUrl) {
        el('modalImg').src = src;
        el('modalCaption').textContent = caption || '';
        el('modalDownload').href = dlUrl || src;
        el('imageModal').style.display = 'flex';
    }

    // ---------- Canvas Pan, Zoom & Animated SVG Arrows ----------
    function applyTransform() {
        el('canvasWorld').style.transform = 'translate(' + state.panX + 'px, ' + state.panY + 'px) scale(' + state.zoom + ')';
        el('zoomLabel').textContent = Math.round(state.zoom * 100) + '%';
    }

    function centerOnNode(nodeEl, smooth) {
        if (!nodeEl || nodeEl.style.display === 'none') return;
        const vp = el('canvasViewport').getBoundingClientRect();
        const world = el('canvasWorld').getBoundingClientRect();
        const nr = nodeEl.getBoundingClientRect();
        const nodeCenterX = (nr.left - world.left + nr.width / 2) / state.zoom;
        const nodeTopY = (nr.top - world.top) / state.zoom;
        const targetX = vp.width / 2 - nodeCenterX * state.zoom;
        const targetY = Math.max(vp.height * 0.14 - nodeTopY * state.zoom, vp.height / 2 - (nodeTopY + nr.height / (2 * state.zoom)) * state.zoom);
        if (smooth) {
            el('canvasWorld').style.transition = 'transform 0.4s cubic-bezier(0.22, 1, 0.36, 1)';
            setTimeout(() => { el('canvasWorld').style.transition = ''; }, 420);
        }
        state.panX = targetX;
        state.panY = targetY;
        applyTransform();
    }

    function fitCanvas() {
        const vp = el('canvasViewport').getBoundingClientRect();
        const root = el('flowRoot');
        const world = el('canvasWorld');
        const rr = root.getBoundingClientRect();
        const wr = world.getBoundingClientRect();
        const contentW = rr.width / state.zoom;
        const contentH = rr.height / state.zoom;
        if (contentW < 10 || contentH < 10) return;
        const pad = 70;
        const nextZoom = Math.max(0.35, Math.min(1, Math.min((vp.width - pad) / contentW, (vp.height - pad) / contentH)));
        const rootOffsetX = (rr.left - wr.left) / state.zoom;
        const rootOffsetY = (rr.top - wr.top) / state.zoom;
        state.zoom = nextZoom;
        state.panX = (vp.width - contentW * nextZoom) / 2 - rootOffsetX * nextZoom;
        state.panY = Math.max(24, (vp.height - contentH * nextZoom) / 2) - rootOffsetY * nextZoom;
        el('canvasWorld').style.transition = 'transform 0.35s ease';
        setTimeout(() => { el('canvasWorld').style.transition = ''; }, 370);
        applyTransform();
    }

    function setZoom(nextZoom, anchorX, anchorY) {
        const clamped = Math.max(0.3, Math.min(1.4, nextZoom));
        const vp = el('canvasViewport').getBoundingClientRect();
        const ax = typeof anchorX === 'number' ? anchorX : vp.width / 2;
        const ay = typeof anchorY === 'number' ? anchorY : vp.height / 2;
        const worldX = (ax - state.panX) / state.zoom;
        const worldY = (ay - state.panY) / state.zoom;
        state.zoom = clamped;
        state.panX = ax - worldX * clamped;
        state.panY = ay - worldY * clamped;
        applyTransform();
    }

    function isVisible(node) {
        return Boolean(node && node.offsetParent !== null && node.style.display !== 'none');
    }

    function localBox(node) {
        const wr = el('canvasWorld').getBoundingClientRect();
        const r = node.getBoundingClientRect();
        return {
            x: (r.left - wr.left) / state.zoom,
            y: (r.top - wr.top) / state.zoom,
            w: r.width / state.zoom,
            h: r.height / state.zoom
        };
    }

    function redrawConnectors() {
        const g = el('connectorPaths');
        if (!g) return;
        const edges = [];

        const n1 = el('node-step1');
        const nr1 = el('node-r1');
        const nl1 = el('node-l1');
        const nl2 = el('node-l2');
        const n5 = el('node-step5');
        const n6 = el('node-step6');

        // Step 1 -> L1 & R1
        if (isVisible(n1) && isVisible(nl1)) edges.push({ id: 'e-1-l1', from: n1, to: nl1, style: state.l1Done ? 'blue' : 'muted' });
        if (isVisible(n1) && isVisible(nr1)) edges.push({ id: 'e-1-r1', from: n1, to: nr1, style: 'blue' });

        // Right Branch: R1 -> R2_{ch} -> R3_{ch} -> R4_{ch} -> Step 5
        if (state.r1Confirmed) {
            state.selectedChannels.forEach((ch) => {
                const r2 = el('node-r2-' + ch);
                const r3 = el('node-r3-' + ch);
                const r4 = el('node-r4-' + ch);
                if (isVisible(nr1) && isVisible(r2)) edges.push({ id: 'e-r1-r2-' + ch, from: nr1, to: r2, style: 'blue' });
                if (isVisible(r2) && isVisible(r3)) edges.push({ id: 'e-r2-r3-' + ch, from: r2, to: r3, style: state.r3Done[ch] ? 'green' : 'blue' });
                if (isVisible(r3) && isVisible(r4)) edges.push({ id: 'e-r3-r4-' + ch, from: r3, to: r4, style: state.r4Done[ch] ? 'green' : 'blue' });
                if (isVisible(r4) && isVisible(n5) && state.r4Done[ch]) {
                    edges.push({ id: 'e-r4-5-' + ch, from: r4, to: n5, style: 'green' });
                }
            });
        }

        // Left Branch: L1 -> L2 -> L3_{pid} -> L4_{pid} -> L5_{pid} -> R4_{ch}
        if (isVisible(nl1) && isVisible(nl2)) edges.push({ id: 'e-l1-l2', from: nl1, to: nl2, style: 'blue' });

        const pins = (state.batch && state.batch.pins) || [];
        pins.forEach((pin) => {
            const pid = pin.pin_id;
            const ts = getTopicState(pid);
            const l3 = el('node-l3-' + pid);
            const l4 = el('node-l4-' + pid);
            const l5 = el('node-l5-' + pid);
            if (isVisible(nl2) && isVisible(l3)) edges.push({ id: 'e-l2-l3-' + pid, from: nl2, to: l3, style: 'blue' });
            if (isVisible(l3) && isVisible(l4)) edges.push({ id: 'e-l3-l4-' + pid, from: l3, to: l4, style: ts.l3Approved ? 'green' : 'blue' });
            if (isVisible(l4) && isVisible(l5)) edges.push({ id: 'e-l4-l5-' + pid, from: l4, to: l5, style: 'blue' });
            if (isVisible(l5) && ts.l5Approved && Array.isArray(ts.assignedChannels)) {
                ts.assignedChannels.forEach((ch) => {
                    const r4 = el('node-r4-' + ch);
                    if (isVisible(r4)) {
                        edges.push({ id: 'e-l5-' + pid + '-r4-' + ch, from: l5, to: r4, style: 'green', horizontal: true });
                    }
                });
            }
        });

        // Step 5 -> Step 6
        if (isVisible(n5) && isVisible(n6)) edges.push({ id: 'e-5-6', from: n5, to: n6, style: 'green' });

        g.innerHTML = '';
        edges.forEach((edge) => {
            const a = localBox(edge.from);
            const b = localBox(edge.to);
            let d;
            if (edge.horizontal && a.x + a.w < b.x) {
                const x1 = a.x + a.w;
                const y1 = a.y + a.h / 2;
                const x2 = b.x - 5;
                const y2 = b.y + b.h / 2;
                const dx = Math.max(70, Math.abs(x2 - x1) * 0.45);
                d = 'M ' + x1 + ' ' + y1 + ' C ' + (x1 + dx) + ' ' + y1 + ', ' + (x2 - dx) + ' ' + y2 + ', ' + x2 + ' ' + y2;
            } else {
                const x1 = a.x + a.w / 2;
                const y1 = a.y + a.h;
                const x2 = b.x + b.w / 2;
                const y2 = b.y - 4;
                const dy = Math.max(44, Math.abs(y2 - y1) * 0.5);
                d = 'M ' + x1 + ' ' + y1 + ' C ' + x1 + ' ' + (y1 + dy) + ', ' + x2 + ' ' + (y2 - dy) + ', ' + x2 + ' ' + y2;
            }

            const path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
            path.setAttribute('d', d);
            const cls = edge.style === 'green' ? 'conn-path conn-green' : (edge.style === 'muted' ? 'conn-path conn-muted' : 'conn-path');
            path.setAttribute('class', cls);
            const marker = edge.style === 'green' ? 'url(#arrowGreen)' : (edge.style === 'muted' ? 'url(#arrowMuted)' : 'url(#arrowBlue)');
            path.setAttribute('marker-end', marker);
            g.appendChild(path);

            if (!state.drawnArrows.has(edge.id) && edge.style !== 'muted') {
                const len = path.getTotalLength();
                path.style.setProperty('--path-len', String(len));
                path.style.strokeDasharray = String(len);
                path.style.strokeDashoffset = String(len);
                path.classList.add('conn-animate');
                state.drawnArrows.add(edge.id);
            }
        });
    }

    function scheduleRedraw() {
        requestAnimationFrame(() => requestAnimationFrame(redrawConnectors));
    }

    // ---------- State Helpers ----------
    function getChannelObj(chKey) {
        return CHANNELS.find((c) => c.key === chKey) || { key: chKey, label: chKey, keyword: null };
    }

    function getChannelLetter(chKey) {
        const idx = state.selectedChannels.indexOf(chKey);
        return idx >= 0 ? (LETTERS[idx] || String(idx + 1)) : '';
    }

    function getTopicState(pinId) {
        if (!state.topicState[pinId]) {
            state.topicState[pinId] = {
                l3AendernOpen: false,
                l3Approved: false,
                l4Mode: 'auto',
                l4LayoutStyle: '',
                l4VariantsCount: 3,
                l4Renderer: '',
                l4RunVisionQa: true,
                l4Done: false,
                l5Variants: [],
                l5SelectedIndices: [0],
                l5TargetChannels: [],
                l5RevisionIdx: null,
                l5Approved: false,
                assignedChannels: []
            };
        }
        return state.topicState[pinId];
    }

    function getChannelMedia(chKey) {
        if (!state.media[chKey]) {
            const hasMag = Boolean(state.sourceRecord && state.sourceRecord.source_mode === 'magazine' && state.sourceRecord.visual_file);
            state.media[chKey] = { mode: hasMag ? 'magazine' : 'none', customFiles: [], aiItems: [] };
        }
        return state.media[chKey];
    }

    function getChannelOptions(chKey) {
        if (!state.postOptions[chKey]) {
            const draft = state.drafts[chKey];
            const srcTitle = (state.sourceRecord && state.sourceRecord.title) || '';
            if (chKey === 'instagram') {
                state.postOptions[chKey] = { format: 'feed', trial_reel_graduation_strategy: false, is_ai_generated: false, collaborators: '', comment: '' };
            } else if (chKey === 'linkedin_public') {
                state.postOptions[chKey] = { add_poll: false, poll_question: '', poll_opt1: '', poll_opt2: '', poll_opt3: '', poll_opt4: '', poll_duration: 'THREE_DAYS', comment: '' };
            } else if (chKey === 'facebook_public') {
                state.postOptions[chKey] = { format: 'feed', is_ai_generated: false, comment: '' };
            } else if (chKey === 'x_twitter') {
                state.postOptions[chKey] = { made_with_ai: false, paid_partnership: false, threaded_replies_text: '' };
            } else if (chKey === 'threads') {
                state.postOptions[chKey] = { reply_control: 'everyone', is_made_with_ai: false, threaded_replies_text: '' };
            } else if (chKey === 'reddit') {
                state.postOptions[chKey] = { title: (draft && draft.title) || srcTitle || '', comment: '', is_spoiler: false, is_nsfw: false, flair_id: '' };
            } else {
                state.postOptions[chKey] = {};
            }
        }
        return state.postOptions[chKey];
    }

    function parseThreadedReplies(raw) {
        return String(raw || '').split(/\r?\n\s*---\s*\r?\n/).map((s) => s.trim()).filter(Boolean).map((t) => ({ text: t }));
    }

    function buildSocialBuOptions(chKey, draft) {
        const opt = getChannelOptions(chKey);
        const out = {};
        if (chKey === 'instagram') {
            if (opt.format === 'story') out.post_as_story = true;
            else if (opt.format === 'reel_feed') out.share_reel_to_feed = true;
            else if (opt.format === 'trial_reel') {
                out.post_as_trial_reel = true;
                if (opt.trial_reel_graduation_strategy) out.trial_reel_graduation_strategy = true;
            }
            if (opt.is_ai_generated) out.is_ai_generated = true;
            const collabs = String(opt.collaborators || '').split(',').map((s) => s.trim().replace(/^@+/, '')).filter(Boolean);
            if (collabs.length) out.collaborators = collabs.slice(0, 5).join(',');
            if ((opt.comment || '').trim()) out.comment = opt.comment.trim();
        } else if (chKey === 'linkedin_public') {
            if ((opt.comment || '').trim()) out.comment = opt.comment.trim();
            if (opt.add_poll) {
                const q = (opt.poll_question || '').trim();
                const choices = [opt.poll_opt1, opt.poll_opt2, opt.poll_opt3, opt.poll_opt4]
                    .map((v) => String(v || '').trim()).filter(Boolean).map((t) => ({ text: t }));
                if (q && choices.length >= 2) {
                    out.poll = { question: q, options: choices, settings: { duration: opt.poll_duration || 'THREE_DAYS' } };
                }
            }
        } else if (chKey === 'facebook_public') {
            if (opt.format === 'story') out.post_as_story = true;
            else if (opt.format === 'reel') out.post_as_reel = true;
            if (opt.is_ai_generated) out.is_ai_generated = true;
            if ((opt.comment || '').trim()) out.comment = opt.comment.trim();
        } else if (chKey === 'x_twitter') {
            if (opt.made_with_ai) out.made_with_ai = true;
            if (opt.paid_partnership) out.paid_partnership = true;
            const replies = parseThreadedReplies(opt.threaded_replies_text);
            if (replies.length) out.threaded_replies = replies;
        } else if (chKey === 'threads') {
            if (opt.reply_control && opt.reply_control !== 'everyone') out.reply_control = opt.reply_control;
            if (opt.is_made_with_ai) out.is_made_with_ai = true;
            const replies = parseThreadedReplies(opt.threaded_replies_text);
            if (replies.length) out.threaded_replies = replies;
        } else if (chKey === 'reddit') {
            const title = (opt.title || (draft && draft.title) || '').trim();
            if (title) out.title = title;
            if ((opt.comment || '').trim()) out.comment = opt.comment.trim();
            if (opt.is_spoiler) out.is_spoiler = true;
            if (opt.is_nsfw) out.is_nsfw = true;
            if ((opt.flair_id || '').trim() && /^\d+$/.test(opt.flair_id.trim())) out.flair_id = parseInt(opt.flair_id.trim(), 10);
        }
        return out;
    }

    function summarizeOptions(chKey, draft) {
        const o = buildSocialBuOptions(chKey, draft);
        const tags = [];
        if (o.post_as_story) tags.push('Story');
        if (o.post_as_reel) tags.push('Reel');
        if (o.share_reel_to_feed) tags.push('Reel im Feed');
        if (o.post_as_trial_reel) tags.push('Trial Reel');
        if (o.is_ai_generated || o.made_with_ai || o.is_made_with_ai) tags.push('KI-Hinweis');
        if (o.paid_partnership) tags.push('Bezahlte Partnerschaft');
        if (o.collaborators) tags.push('Kollaborateure');
        if (o.poll) tags.push('Umfrage');
        if (o.comment) tags.push('1. Kommentar');
        if (o.threaded_replies) tags.push(o.threaded_replies.length + ' Thread-Antwort(en)');
        if (o.is_spoiler) tags.push('Spoiler');
        if (o.is_nsfw) tags.push('NSFW');
        return tags;
    }

    function getSelectedSegment() {
        return state.segments.length ? (state.segments[state.selectedSegmentIdx] || state.segments[0]) : null;
    }

    function getPageBounds(seg) {
        const p = Array.isArray(seg && seg.pdf_pages) && seg.pdf_pages.length ? seg.pdf_pages : [1, 1];
        return { start: p[0], end: p[p.length - 1] };
    }

    function getReadyChannelsForStep5() {
        return state.selectedChannels.filter((ch) => state.r4Done[ch] && state.drafts[ch]);
    }

    function getAiPendingChannels() {
        return state.selectedChannels.filter((ch) => {
            if (!state.r3Done[ch]) return false;
            const m = getChannelMedia(ch);
            return m.mode === 'ai' && (!m.aiItems || !m.aiItems.length);
        });
    }

    function getAiSelectedChannels() {
        return state.selectedChannels.filter((ch) => state.r3Done[ch] && getChannelMedia(ch).mode === 'ai');
    }

    function refreshStep5IfVisible() {
        if (state.step5Visible) {
            renderStep5();
            scheduleRedraw();
        }
    }

    function refreshAllL5Nodes() {
        const pins = (state.batch && state.batch.pins) || [];
        pins.forEach((pin, idx) => {
            const ts = getTopicState(pin.pin_id);
            if (ts.l4Done) renderL5Node(pin, LETTERS[idx] || String(idx + 1));
        });
    }

    // ---------- STEP 1: Source Node ----------
    function renderStep1() {
        const node = el('node-step1');
        node.classList.toggle('done-node', state.sourceReady);
        node.classList.toggle('active-node', !state.sourceReady);

        const seg = getSelectedSegment();
        const bounds = seg ? getPageBounds(seg) : null;
        let bodyHtml =
            '<div class="seg-switch">' +
            '<button type="button" class="seg-btn' + (state.sourceMode === 'magazine' ? ' active' : '') + '" id="modeMagBtn">Magazin (PDF)</button>' +
            '<button type="button" class="seg-btn' + (state.sourceMode === 'url' ? ' active' : '') + '" id="modeUrlBtn">Artikel-URL</button>' +
            '</div>';

        if (state.sourceMode === 'magazine') {
            const pdfOpts = state.pdfs.length
                ? state.pdfs.map((p) => '<option value="' + esc(p) + '"' + (p === state.selectedPdf ? ' selected' : '') + '>' + esc(p) + '</option>').join('')
                : '<option value="">Keine PDFs gefunden</option>';
            const segOpts = state.segments.length
                ? state.segments.map((s, i) => '<option value="' + i + '"' + (i === state.selectedSegmentIdx ? ' selected' : '') + '>' + esc((s.segment_id ? '[' + s.segment_id + '] ' : '') + (s.title || 'Artikel')) + '</option>').join('')
                : '<option value="">Bitte zuerst segmentieren</option>';

            bodyHtml +=
                '<div class="field">' +
                '<label for="s1PdfSel">Magazin</label>' +
                '<div class="row-inline">' +
                '<select id="s1PdfSel">' + pdfOpts + '</select>' +
                '<button type="button" id="s1RefreshBtn" class="btn btn-sm">Neu laden</button>' +
                '</div>' +
                '</div>' +
                '<div class="row-inline" style="justify-content:space-between;margin-bottom:10px;">' +
                '<span class="muted">' + (state.segments.length ? (state.segments.length + ' Artikel bereit') : 'Noch nicht segmentiert') + '</span>' +
                '<button type="button" id="s1ArchivistBtn" class="btn btn-sm">' + (state.segments.length ? 'Neu scannen' : 'Segmentieren') + '</button>' +
                '</div>' +
                '<div class="field">' +
                '<label for="s1ArtSel">Artikel</label>' +
                '<select id="s1ArtSel"' + (state.segments.length ? '' : ' disabled') + '>' + segOpts + '</select>' +
                '</div>';

            if (seg) {
                if (seg.visual_exists && seg.visual_file) {
                    const src = imgSrc('magazine', seg.visual_file, false);
                    bodyHtml +=
                        '<div class="thumb-mini">' +
                        '<img src="' + src + '" alt="Magazinseite" id="s1PreviewImg">' +
                        '<div class="muted" style="padding:4px 8px;">Seite ' + esc(bounds.start) + '&ndash;' + esc(bounds.end) + '</div>' +
                        '</div>';
                } else {
                    bodyHtml += '<button type="button" id="s1RenderPageBtn" class="btn btn-sm btn-full" style="margin-top:6px;">Seite ' + esc(bounds.start) + ' als Vorschau laden</button>';
                }
            }
        } else {
            bodyHtml +=
                '<div class="field">' +
                '<label for="s1UrlInput">Artikel-URL</label>' +
                '<input type="url" id="s1UrlInput" placeholder="https://example.com/..." value="' + esc(state.urlInput) + '">' +
                '</div>';
        }

        const canNext = state.sourceMode === 'magazine'
            ? Boolean(state.selectedPdf && seg)
            : Boolean(state.urlInput.trim().startsWith('http'));

        node.innerHTML =
            '<div class="node-head">' +
            '<div class="node-title-wrap"><span class="node-step-tag">1</span><h3 class="node-title">Quelle wählen</h3></div>' +
            (state.sourceReady ? '<span class="badge badge-pass">Bereit</span>' : '') +
            '</div>' +
            bodyHtml +
            '<div class="node-foot node-foot-end">' +
            '<button type="button" id="s1NextBtn" class="btn btn-primary"' + (canNext ? '' : ' disabled') + '>Weiter</button>' +
            '</div>';

        el('modeMagBtn').onclick = () => { state.sourceMode = 'magazine'; renderStep1(); scheduleRedraw(); };
        el('modeUrlBtn').onclick = () => { state.sourceMode = 'url'; renderStep1(); scheduleRedraw(); };

        if (state.sourceMode === 'magazine') {
            el('s1PdfSel').onchange = (e) => loadLibrary(e.target.value);
            el('s1RefreshBtn').onclick = () => { loadLibrary(state.selectedPdf); loadSocialBuAccounts(); };
            el('s1ArchivistBtn').onclick = runArchivist;
            el('s1ArtSel').onchange = (e) => { state.selectedSegmentIdx = parseInt(e.target.value, 10) || 0; renderStep1(); scheduleRedraw(); };
            if (el('s1PreviewImg')) {
                el('s1PreviewImg').onclick = () => openLightbox(imgSrc('magazine', seg.visual_file, false), seg.title, imgSrc('magazine', seg.visual_file, true));
            }
            if (el('s1RenderPageBtn')) {
                el('s1RenderPageBtn').onclick = async () => {
                    if (state.busy) return;
                    setError('');
                    setThinking(true, 'Extrahiere Seite ' + bounds.start + '...', 55);
                    try {
                        const res = await callApi('render_page', { pdf: state.selectedPdf, segment_id: seg.segment_id, page: bounds.start });
                        seg.visual_file = res.visual_file;
                        seg.visual_exists = true;
                        state.cacheBust = Date.now();
                        renderStep1();
                    } catch (err) { setError(err.message); }
                    finally { setThinking(false, 'Bereit'); }
                };
            }
        } else {
            el('s1UrlInput').oninput = (e) => {
                state.urlInput = e.target.value;
                el('s1NextBtn').disabled = !state.urlInput.trim().startsWith('http');
            };
        }

        el('s1NextBtn').onclick = confirmStep1;
        scheduleRedraw();
    }

    async function runArchivist() {
        if (state.busy || !state.selectedPdf) return;
        setError('');
        setThinking(true, 'Analysiere Inhaltsverzeichnis...', 12, 'Archivist');
        try {
            const scanRes = await callApi('archivist_scan', { pdf: state.selectedPdf });
            const segs = (scanRes.result && scanRes.result.segments) || [];
            for (let i = 0; i < segs.length; i++) {
                const s = segs[i];
                const b = getPageBounds(s);
                setThinking(true, 'Extrahiere Seite ' + b.start + ' (' + (i + 1) + '/' + segs.length + ')...', 20 + ((i + 1) / Math.max(1, segs.length)) * 75, 'Archivist');
                try {
                    await callApi('render_page', { pdf: state.selectedPdf, segment_id: s.segment_id || ('SEG' + (i + 1)), page: b.start });
                } catch (ignore) {}
            }
            await loadLibrary(state.selectedPdf);
            showToast(segs.length + ' Artikel gefunden.');
        } catch (err) { setError(err.message); }
        finally { setThinking(false, 'Bereit'); }
    }

    async function confirmStep1() {
        if (state.busy) return;
        setError('');
        const payload = state.sourceMode === 'magazine'
            ? { source_mode: 'magazine', pdf: state.selectedPdf, segment: getSelectedSegment() }
            : { source_mode: 'url', url: state.urlInput.trim() };

        setThinking(true, 'Lese Quelle ein...', null, 'Schritt 1');
        try {
            const res = await callApi('prepare_source', payload);
            resetAfterStep1();
            state.sourceReady = true;
            state.sourceRecord = res.source;
            el('splitStage').style.display = 'flex';
            el('node-r1').style.display = 'block';
            el('node-l1').style.display = 'block';
            renderStep1();
            renderR1();
            renderL1();
            scheduleRedraw();
            setTimeout(() => centerOnNode(el('node-r1'), true), 120);
            showToast('Quelle geladen. Wähle Deine Kanäle.');
        } catch (err) { setError(err.message); }
        finally { setThinking(false, 'Bereit'); }
    }

    // ---------- RIGHT BRANCH: R1 -> R2a..n (Beitrag) -> R3a..n (Optionen) -> R4a..n (Beitragsbild) ----------
    function renderR1() {
        const node = el('node-r1');
        node.classList.toggle('done-node', state.r1Confirmed);
        node.classList.toggle('active-node', !state.r1Confirmed);

        const pills = CHANNELS.map((c) => {
            const sel = state.selectedChannels.includes(c.key);
            return '<button type="button" class="choice-pill' + (sel ? ' selected' : '') + '" data-ch="' + c.key + '">' + esc(c.label) + '</button>';
        }).join('');

        node.innerHTML =
            '<div class="node-head">' +
            '<div class="node-title-wrap"><span class="node-step-tag">1</span><h3 class="node-title">Kanäle</h3></div>' +
            (state.r1Confirmed ? '<span class="badge badge-pass">' + state.selectedChannels.length + ' aktiv</span>' : '') +
            '</div>' +
            '<div class="pill-grid">' + pills + '</div>' +
            '<div class="node-foot node-foot-end">' +
            '<button type="button" id="r1NextBtn" class="btn btn-primary"' + (state.selectedChannels.length ? '' : ' disabled') + '>Weiter</button>' +
            '</div>';

        node.querySelectorAll('.choice-pill').forEach((btn) => {
            btn.onclick = () => {
                const k = btn.getAttribute('data-ch');
                if (state.selectedChannels.includes(k)) {
                    state.selectedChannels = state.selectedChannels.filter((x) => x !== k);
                } else {
                    state.selectedChannels.push(k);
                }
                renderR1();
            };
        });
        el('r1NextBtn').onclick = runContentBranches;
        scheduleRedraw();
    }

    async function runContentBranches() {
        if (state.busy || !state.selectedChannels.length) return;
        setError('');
        try {
            if (!state.sourceMeta) {
                setThinking(true, 'Analysiere Fakten & Grenzen...', 18, 'Researcher');
                const r = await callApi('content_research', { source_id: state.sourceRecord.source_id });
                state.sourceMeta = r.source_meta;
            }
            if (!state.contentCore) {
                setThinking(true, 'Erstelle Content Core...', 42, 'Copywriter');
                const c = await callApi('content_core', { source_meta: state.sourceMeta });
                state.contentCore = c.core;
            }
            const visualLabel = state.sourceRecord.start_page ? ('Einzelseite (Seite ' + state.sourceRecord.start_page + ')') : 'Artikelbild';
            const total = state.selectedChannels.length;
            for (let i = 0; i < total; i++) {
                const ch = state.selectedChannels[i];
                if (!state.drafts[ch]) {
                    const chName = getChannelObj(ch).label;
                    setThinking(true, 'Schreibe ' + chName + ' (' + (i + 1) + '/' + total + ')...', 50 + ((i + 1) / total) * 45, 'Copywriter');
                    const d = await callApi('content_channel_draft', {
                        channel: ch,
                        core: state.contentCore,
                        source_meta: state.sourceMeta,
                        visual_label: visualLabel,
                        article_url: state.sourceRecord.article_url || ''
                    });
                    state.drafts[ch] = d.draft;
                    state.originals[ch] = d.draft.full_text || d.draft.text || '';
                    state.qa[ch] = { errors: d.errors || [], warns: d.warns || [] };
                    if (ch === 'reddit' && d.draft.title) getChannelOptions('reddit').title = d.draft.title;
                }
            }
            state.r1Confirmed = true;
            renderR1();
            renderChannelBranches();
            scheduleRedraw();
            const firstR2 = el('node-r2-' + state.selectedChannels[0]);
            setTimeout(() => centerOnNode(firstR2, true), 120);
        } catch (err) { setError(err.message); }
        finally { setThinking(false, 'Bereit'); }
    }

    function renderChannelBranches() {
        const wrap = el('channelBranches');
        if (!state.r1Confirmed) {
            wrap.style.display = 'none';
            wrap.innerHTML = '';
            return;
        }
        wrap.style.display = 'flex';

        wrap.innerHTML = state.selectedChannels.map((ch) => {
            const r3Visible = Boolean(state.r2Approved[ch]);
            const r4Visible = Boolean(state.r3Done[ch]);
            return '<div class="channel-col">' +
                '<div id="node-r2-' + ch + '" class="flow-node node-branch"></div>' +
                '<div id="node-r3-' + ch + '" class="flow-node node-branch" style="display:' + (r3Visible ? 'block' : 'none') + ';"></div>' +
                '<div id="node-r4-' + ch + '" class="flow-node node-branch" style="display:' + (r4Visible ? 'block' : 'none') + ';"></div>' +
                '</div>';
        }).join('');

        state.selectedChannels.forEach((ch, idx) => {
            const sub = LETTERS[idx] || String(idx + 1);
            renderR2Node(ch, sub);
            if (state.r2Approved[ch]) renderR3Node(ch, sub);
            if (state.r3Done[ch]) renderR4Node(ch, sub);
        });
        scheduleRedraw();
    }

    function renderGrammarHtml(ch) {
        const g = state.grammar[ch];
        if (!g) return '';
        const issues = Array.isArray(g.issues) ? g.issues : [];
        if (!issues.length) return '<div class="grammar-panel pass"><strong>Grammatik:</strong> ' + esc(g.summary || 'Alles sauber.') + '</div>';
        const items = issues.map((it, idx) => {
            const btn = it._applied
                ? '<span class="badge badge-pass">Übernommen</span>'
                : '<button type="button" class="btn btn-xs btn-primary grammar-fix-btn" data-ch="' + ch + '" data-idx="' + idx + '">Übernehmen</button>';
            return '<div class="grammar-item">' +
                '<div class="grammar-top"><span class="badge badge-blue">Zeile ' + esc(it.line) + '</span>' + btn + '</div>' +
                '<div class="grammar-diff"><span class="g-orig">' + esc(it.original) + '</span> &rarr; <span class="g-sugg">' + esc(it.suggestion) + '</span></div>' +
                '<div class="muted">' + esc(it.issue) + '</div></div>';
        }).join('');
        return '<div class="grammar-panel warn"><strong>Grammatik:</strong> ' + esc(g.summary || (issues.length + ' Hinweise')) + items + '</div>';
    }

    function renderR2Node(ch, subLetter) {
        const node = el('node-r2-' + ch);
        if (!node) return;
        const draft = state.drafts[ch];
        const chObj = getChannelObj(ch);
        const qa = state.qa[ch] || { errors: [], warns: [] };
        const approved = Boolean(state.r2Approved[ch]);
        node.classList.toggle('done-node', approved);
        node.classList.toggle('active-node', !approved);

        let qaBadge = '<span class="badge badge-pass">OK</span>';
        if (qa.errors.length) qaBadge = '<span class="badge badge-fail">' + qa.errors.length + ' Fehler</span>';
        else if (qa.warns.length) qaBadge = '<span class="badge badge-warn">' + qa.warns.length + ' Hinweis</span>';

        let qaHtml = '';
        if (qa.errors.length) qaHtml += '<ul class="qa-list qa-err">' + qa.errors.map((e) => '<li>' + esc(e[1]) + '</li>').join('') + '</ul>';
        if (qa.warns.length) qaHtml += '<ul class="qa-list qa-warn">' + qa.warns.map((w) => '<li>' + esc(w[1]) + '</li>').join('') + '</ul>';

        const hasLi = Boolean(ch !== 'linkedin_public' && state.drafts.linkedin_public);
        const textVal = (draft && (draft.full_text !== undefined ? draft.full_text : (draft.text || draft.caption || ''))) || '';

        node.innerHTML =
            '<div class="node-head">' +
            '<div class="node-title-wrap"><span class="node-step-tag">2' + subLetter + '</span><h3 class="node-title">' + esc(chObj.label) + '</h3></div>' +
            qaBadge +
            '</div>' +
            qaHtml +
            renderGrammarHtml(ch) +
            '<div class="field"><textarea id="postText-' + ch + '" class="post-textarea" placeholder="Beitragstext, CTA und Artikel-Link...">' + esc(textVal) + '</textarea></div>' +
            '<div class="mini-toolbar">' +
            '<button type="button" class="btn btn-xs" id="btnProof-' + ch + '">Prüfen</button>' +
            '<button type="button" class="btn btn-xs" id="btnRegen-' + ch + '">Neu</button>' +
            (hasLi ? '<button type="button" class="btn btn-xs" id="btnCopyLi-' + ch + '">Von LinkedIn</button>' : '') +
            '<button type="button" class="btn btn-xs" id="btnMore-' + ch + '">Mehr</button>' +
            '<button type="button" class="btn btn-xs btn-danger" id="btnLess-' + ch + '">Weniger</button>' +
            '</div>' +
            (state.rejectOpen[ch]
                ? '<div class="inline-drawer drawer-danger">' +
                  '<input type="text" id="rejReason-' + ch + '" placeholder="Optionaler Grund...">' +
                  '<button type="button" class="btn btn-xs btn-danger" id="rejSave-' + ch + '">Speichern</button>' +
                  '<button type="button" class="btn btn-xs" id="rejCancel-' + ch + '">Abbrechen</button>' +
                  '</div>'
                : '') +
            '<div class="node-foot node-foot-end">' +
            '<button type="button" id="btnApprove-' + ch + '" class="btn ' + (approved ? 'btn-pass' : 'btn-primary') + '">' + (approved ? 'Freigegeben' : 'Freigeben') + '</button>' +
            '</div>';

        const ta = el('postText-' + ch);
        ta.oninput = () => {
            draft.full_text = ta.value;
            draft.text = ta.value;
            if (ch === 'instagram') draft.caption = ta.value;
            refreshStep5IfVisible();
        };

        node.querySelectorAll('.grammar-fix-btn').forEach((btn) => {
            btn.onclick = () => {
                const idx = parseInt(btn.getAttribute('data-idx'), 10);
                const item = state.grammar[ch] && state.grammar[ch].issues && state.grammar[ch].issues[idx];
                if (!item || !item.original) return;
                const cur = ta.value;
                if (cur.indexOf(item.original) !== -1) {
                    const updated = cur.replace(item.original, item.suggestion || '');
                    draft.full_text = updated;
                    draft.text = updated;
                    if (ch === 'instagram') draft.caption = updated;
                    item._applied = true;
                    renderR2Node(ch, subLetter);
                    refreshStep5IfVisible();
                    scheduleRedraw();
                    showToast('Korrektur übernommen.');
                }
            };
        });

        el('btnProof-' + ch).onclick = async () => {
            if (state.busy) return;
            setError('');
            setThinking(true, 'Prüfe Grammatik & Regeln (' + chObj.label + ')...', null, 'Proofreader');
            try {
                const res = await callApi('content_proofread_full', { draft: draft });
                state.qa[ch] = { errors: res.errors || [], warns: res.warns || [] };
                state.grammar[ch] = res.grammar || null;
                renderR2Node(ch, subLetter);
                scheduleRedraw();
            } catch (err) { setError(err.message); }
            finally { setThinking(false, 'Bereit'); }
        };

        el('btnRegen-' + ch).onclick = async () => {
            if (state.busy) return;
            setError('');
            setThinking(true, 'Generiere ' + chObj.label + ' neu...', null, 'Copywriter');
            try {
                const d = await callApi('content_channel_draft', {
                    channel: ch,
                    core: state.contentCore,
                    source_meta: state.sourceMeta,
                    visual_label: state.sourceRecord.start_page ? ('Einzelseite (Seite ' + state.sourceRecord.start_page + ')') : 'Artikelbild',
                    article_url: state.sourceRecord.article_url || ''
                });
                state.drafts[ch] = d.draft;
                state.originals[ch] = d.draft.full_text || '';
                state.qa[ch] = { errors: d.errors || [], warns: d.warns || [] };
                state.grammar[ch] = null;
                renderR2Node(ch, subLetter);
                refreshStep5IfVisible();
                scheduleRedraw();
            } catch (err) { setError(err.message); }
            finally { setThinking(false, 'Bereit'); }
        };

        if (el('btnCopyLi-' + ch)) {
            el('btnCopyLi-' + ch).onclick = async () => {
                const li = state.drafts.linkedin_public;
                if (!li) return;
                draft.full_text = li.full_text || li.text || '';
                draft.text = draft.full_text;
                if (ch === 'instagram') draft.caption = draft.full_text;
                state.grammar[ch] = null;
                try {
                    const q = await callApi('content_proofread', { draft: draft });
                    state.qa[ch] = { errors: q.errors || [], warns: q.warns || [] };
                } catch (e) {}
                renderR2Node(ch, subLetter);
                refreshStep5IfVisible();
                scheduleRedraw();
                showToast('Von LinkedIn übernommen.');
            };
        }

        el('btnMore-' + ch).onclick = async () => {
            try {
                await callApi('content_feedback', {
                    source_id: state.sourceRecord.source_id,
                    channel: ch,
                    title: state.sourceRecord.title,
                    action: 'more_of_this',
                    edited: (draft.full_text || '').trim() !== (state.originals[ch] || '').trim(),
                    text: draft.full_text || ''
                });
                showToast('Als Vorbild gespeichert.');
            } catch (err) { setError(err.message); }
        };

        el('btnLess-' + ch).onclick = () => { state.rejectOpen[ch] = !state.rejectOpen[ch]; renderR2Node(ch, subLetter); scheduleRedraw(); };
        if (el('rejCancel-' + ch)) el('rejCancel-' + ch).onclick = () => { state.rejectOpen[ch] = false; renderR2Node(ch, subLetter); scheduleRedraw(); };
        if (el('rejSave-' + ch)) {
            el('rejSave-' + ch).onclick = async () => {
                try {
                    await callApi('content_feedback', {
                        source_id: state.sourceRecord.source_id,
                        channel: ch,
                        title: state.sourceRecord.title,
                        action: 'less_of_this',
                        edited: (draft.full_text || '').trim() !== (state.originals[ch] || '').trim(),
                        text: draft.full_text || '',
                        reason: (el('rejReason-' + ch).value || '').trim()
                    });
                    state.rejectOpen[ch] = false;
                    renderR2Node(ch, subLetter);
                    showToast('Feedback gespeichert.');
                } catch (err) { setError(err.message); }
            };
        }

        el('btnApprove-' + ch).onclick = async () => {
            draft.full_text = ta.value;
            draft.text = ta.value;
            if (ch === 'instagram') draft.caption = ta.value;
            state.r2Approved[ch] = true;
            try {
                const q = await callApi('content_proofread', { draft: draft });
                state.qa[ch] = { errors: q.errors || [], warns: q.warns || [] };
            } catch (e) {}
            renderR2Node(ch, subLetter);
            const r3 = el('node-r3-' + ch);
            r3.style.display = 'block';
            renderR3Node(ch, subLetter);
            refreshStep5IfVisible();
            scheduleRedraw();
            setTimeout(() => centerOnNode(r3, true), 120);
        };
    }

    function renderR3Node(ch, subLetter) {
        const node = el('node-r3-' + ch);
        if (!node) return;
        const chObj = getChannelObj(ch);
        const opt = getChannelOptions(ch);
        const done = Boolean(state.r3Done[ch]);
        node.classList.toggle('done-node', done);
        node.classList.toggle('active-node', !done);

        let body = '';
        if (ch === 'xing_personal') {
            body = '<div class="alert alert-info" style="margin-bottom:0;">XING wird manuell gepostet. Im letzten Schritt kannst Du den Beitrag direkt kopieren.</div>';
        } else if (ch === 'linkedin_public') {
            body =
                '<div class="field"><label class="check-row"><input type="checkbox" id="optLiPoll-' + ch + '"' + (opt.add_poll ? ' checked' : '') + '> Umfrage hinzufügen (nur ohne Bild)</label></div>' +
                '<div id="optLiPollBox-' + ch + '" style="display:' + (opt.add_poll ? 'block' : 'none') + ';margin-bottom:10px;">' +
                '<div class="field"><input type="text" id="optLiPollQ-' + ch + '" maxlength="140" placeholder="Umfrage-Frage" value="' + esc(opt.poll_question) + '"></div>' +
                '<div class="two-col" style="margin-bottom:8px;">' +
                '<input type="text" id="optLiOpt1-' + ch + '" maxlength="30" placeholder="Option 1" value="' + esc(opt.poll_opt1) + '">' +
                '<input type="text" id="optLiOpt2-' + ch + '" maxlength="30" placeholder="Option 2" value="' + esc(opt.poll_opt2) + '">' +
                '<input type="text" id="optLiOpt3-' + ch + '" maxlength="30" placeholder="Option 3 (optional)" value="' + esc(opt.poll_opt3) + '">' +
                '<input type="text" id="optLiOpt4-' + ch + '" maxlength="30" placeholder="Option 4 (optional)" value="' + esc(opt.poll_opt4) + '">' +
                '</div>' +
                '<select id="optLiDur-' + ch + '">' +
                '<option value="ONE_DAY"' + (opt.poll_duration === 'ONE_DAY' ? ' selected' : '') + '>1 Tag</option>' +
                '<option value="THREE_DAYS"' + (opt.poll_duration === 'THREE_DAYS' ? ' selected' : '') + '>3 Tage</option>' +
                '<option value="SEVEN_DAYS"' + (opt.poll_duration === 'SEVEN_DAYS' ? ' selected' : '') + '>7 Tage</option>' +
                '<option value="FOURTEEN_DAYS"' + (opt.poll_duration === 'FOURTEEN_DAYS' ? ' selected' : '') + '>14 Tage</option>' +
                '</select></div>' +
                '<div class="field"><label>Erster Kommentar</label><textarea id="optLiCom-' + ch + '" rows="2" placeholder="Optional...">' + esc(opt.comment) + '</textarea></div>';
        } else if (ch === 'instagram') {
            body =
                '<div class="field"><label>Format</label><select id="optIgFmt-' + ch + '">' +
                '<option value="feed"' + (opt.format === 'feed' ? ' selected' : '') + '>Feed-Beitrag</option>' +
                '<option value="story"' + (opt.format === 'story' ? ' selected' : '') + '>Story</option>' +
                '<option value="reel_feed"' + (opt.format === 'reel_feed' ? ' selected' : '') + '>Reel im Feed</option>' +
                '<option value="trial_reel"' + (opt.format === 'trial_reel' ? ' selected' : '') + '>Trial Reel</option>' +
                '</select></div>' +
                '<div class="field"><label class="check-row"><input type="checkbox" id="optIgAi-' + ch + '"' + (opt.is_ai_generated ? ' checked' : '') + '> Als KI-Inhalt kennzeichnen</label></div>' +
                '<div class="field"><label>Kollaborateure (max. 5)</label><input type="text" id="optIgCol-' + ch + '" placeholder="name1, name2" value="' + esc(opt.collaborators) + '"></div>' +
                '<div class="field"><label>Erster Kommentar</label><textarea id="optIgCom-' + ch + '" rows="2" placeholder="Optional...">' + esc(opt.comment) + '</textarea></div>';
        } else if (ch === 'facebook_public') {
            body =
                '<div class="field"><label>Format</label><select id="optFbFmt-' + ch + '">' +
                '<option value="feed"' + (opt.format === 'feed' ? ' selected' : '') + '>Feed-Beitrag</option>' +
                '<option value="story"' + (opt.format === 'story' ? ' selected' : '') + '>Story</option>' +
                '<option value="reel"' + (opt.format === 'reel' ? ' selected' : '') + '>Reel</option>' +
                '</select></div>' +
                '<div class="field"><label class="check-row"><input type="checkbox" id="optFbAi-' + ch + '"' + (opt.is_ai_generated ? ' checked' : '') + '> Als KI-Inhalt kennzeichnen</label></div>' +
                '<div class="field"><label>Erster Kommentar</label><textarea id="optFbCom-' + ch + '" rows="2" placeholder="Optional...">' + esc(opt.comment) + '</textarea></div>';
        } else if (ch === 'x_twitter') {
            body =
                '<div class="field"><label class="check-row"><input type="checkbox" id="optXAi-' + ch + '"' + (opt.made_with_ai ? ' checked' : '') + '> Mit KI erstellt</label></div>' +
                '<div class="field"><label class="check-row"><input type="checkbox" id="optXPaid-' + ch + '"' + (opt.paid_partnership ? ' checked' : '') + '> Bezahlte Partnerschaft</label></div>' +
                '<div class="field"><label>Thread-Antworten (mit --- trennen)</label><textarea id="optXRep-' + ch + '" rows="2" placeholder="Optional...">' + esc(opt.threaded_replies_text) + '</textarea></div>';
        } else if (ch === 'threads') {
            body =
                '<div class="field"><label>Antworten erlaubt für</label><select id="optThCtrl-' + ch + '">' +
                '<option value="everyone"' + (opt.reply_control === 'everyone' ? ' selected' : '') + '>Alle</option>' +
                '<option value="accounts_you_follow"' + (opt.reply_control === 'accounts_you_follow' ? ' selected' : '') + '>Gefolgte Konten</option>' +
                '<option value="mentioned_only"' + (opt.reply_control === 'mentioned_only' ? ' selected' : '') + '>Nur Erwähnte</option>' +
                '</select></div>' +
                '<div class="field"><label class="check-row"><input type="checkbox" id="optThAi-' + ch + '"' + (opt.is_made_with_ai ? ' checked' : '') + '> Als KI-Inhalt kennzeichnen</label></div>' +
                '<div class="field"><label>Thread-Antworten (mit --- trennen)</label><textarea id="optThRep-' + ch + '" rows="2" placeholder="Optional...">' + esc(opt.threaded_replies_text) + '</textarea></div>';
        } else if (ch === 'reddit') {
            body =
                '<div class="field"><label>Beitragstitel</label><input type="text" id="optRdTitle-' + ch + '" value="' + esc(opt.title) + '"></div>' +
                '<div class="two-col" style="margin-bottom:8px;">' +
                '<label class="check-row"><input type="checkbox" id="optRdSp-' + ch + '"' + (opt.is_spoiler ? ' checked' : '') + '> Spoiler</label>' +
                '<label class="check-row"><input type="checkbox" id="optRdNsfw-' + ch + '"' + (opt.is_nsfw ? ' checked' : '') + '> NSFW</label>' +
                '</div>' +
                '<div class="field"><label>Flair-ID (optional)</label><input type="text" id="optRdFlair-' + ch + '" value="' + esc(opt.flair_id) + '"></div>' +
                '<div class="field"><label>Erster Kommentar</label><textarea id="optRdCom-' + ch + '" rows="2">' + esc(opt.comment) + '</textarea></div>';
        }

        node.innerHTML =
            '<div class="node-head">' +
            '<div class="node-title-wrap"><span class="node-step-tag">3' + subLetter + '</span><h3 class="node-title">Optionen · ' + esc(chObj.label) + '</h3></div>' +
            (done ? '<span class="badge badge-pass">Bereit</span>' : '') +
            '</div>' +
            body +
            '<div class="node-foot node-foot-end">' +
            '<button type="button" id="btnR3Next-' + ch + '" class="btn btn-primary">Weiter</button>' +
            '</div>';

        if (ch === 'linkedin_public' && el('optLiPoll-' + ch)) {
            el('optLiPoll-' + ch).onchange = (e) => {
                opt.add_poll = e.target.checked;
                el('optLiPollBox-' + ch).style.display = opt.add_poll ? 'block' : 'none';
                scheduleRedraw();
            };
        }

        el('btnR3Next-' + ch).onclick = () => {
            saveR3Options(ch);
            if (ch === 'linkedin_public' && opt.add_poll) {
                const filled = [opt.poll_opt1, opt.poll_opt2, opt.poll_opt3, opt.poll_opt4].filter((v) => String(v || '').trim());
                if (!(opt.poll_question || '').trim() || filled.length < 2) {
                    setError('LinkedIn-Umfrage braucht eine Frage und mindestens 2 Optionen.');
                    return;
                }
                getChannelMedia(ch).mode = 'none';
            }
            setError('');
            state.r3Done[ch] = true;
            renderR3Node(ch, subLetter);
            const r4 = el('node-r4-' + ch);
            r4.style.display = 'block';
            renderR4Node(ch, subLetter);
            refreshStep5IfVisible();
            scheduleRedraw();
            setTimeout(() => centerOnNode(r4, true), 120);
        };
    }

    function saveR3Options(ch) {
        const opt = getChannelOptions(ch);
        if (ch === 'linkedin_public') {
            opt.add_poll = Boolean(el('optLiPoll-' + ch) && el('optLiPoll-' + ch).checked);
            opt.poll_question = el('optLiPollQ-' + ch) ? el('optLiPollQ-' + ch).value : '';
            opt.poll_opt1 = el('optLiOpt1-' + ch) ? el('optLiOpt1-' + ch).value : '';
            opt.poll_opt2 = el('optLiOpt2-' + ch) ? el('optLiOpt2-' + ch).value : '';
            opt.poll_opt3 = el('optLiOpt3-' + ch) ? el('optLiOpt3-' + ch).value : '';
            opt.poll_opt4 = el('optLiOpt4-' + ch) ? el('optLiOpt4-' + ch).value : '';
            opt.poll_duration = el('optLiDur-' + ch) ? el('optLiDur-' + ch).value : 'THREE_DAYS';
            opt.comment = el('optLiCom-' + ch) ? el('optLiCom-' + ch).value : '';
        } else if (ch === 'instagram') {
            opt.format = el('optIgFmt-' + ch).value;
            opt.is_ai_generated = el('optIgAi-' + ch).checked;
            opt.collaborators = el('optIgCol-' + ch).value;
            opt.comment = el('optIgCom-' + ch).value;
        } else if (ch === 'facebook_public') {
            opt.format = el('optFbFmt-' + ch).value;
            opt.is_ai_generated = el('optFbAi-' + ch).checked;
            opt.comment = el('optFbCom-' + ch).value;
        } else if (ch === 'x_twitter') {
            opt.made_with_ai = el('optXAi-' + ch).checked;
            opt.paid_partnership = el('optXPaid-' + ch).checked;
            opt.threaded_replies_text = el('optXRep-' + ch).value;
        } else if (ch === 'threads') {
            opt.reply_control = el('optThCtrl-' + ch).value;
            opt.is_made_with_ai = el('optThAi-' + ch).checked;
            opt.threaded_replies_text = el('optThRep-' + ch).value;
        } else if (ch === 'reddit') {
            opt.title = el('optRdTitle-' + ch).value;
            opt.is_spoiler = el('optRdSp-' + ch).checked;
            opt.is_nsfw = el('optRdNsfw-' + ch).checked;
            opt.flair_id = el('optRdFlair-' + ch).value;
            opt.comment = el('optRdCom-' + ch).value;
        }
    }

    // ---------- RIGHT BRANCH STEP 4 (Per-Channel Beitragsbild: 4a, 4b, ...) ----------
    function renderR4Node(ch, subLetter) {
        const node = el('node-r4-' + ch);
        if (!node) return;
        const m = getChannelMedia(ch);
        const chObj = getChannelObj(ch);
        const hasMag = Boolean(state.sourceRecord && state.sourceRecord.source_mode === 'magazine' && state.sourceRecord.visual_file);
        const liPoll = ch === 'linkedin_public' && getChannelOptions(ch).add_poll;

        const needsAi = m.mode === 'ai' && (!m.aiItems || !m.aiItems.length);
        const needsCustom = m.mode === 'custom' && (!m.customFiles || !m.customFiles.length);
        const blocked = needsAi || needsCustom;
        if (blocked && state.r4Done[ch]) {
            state.r4Done[ch] = false;
        }
        const done = Boolean(state.r4Done[ch]) && !blocked;

        node.classList.toggle('done-node', done);
        node.classList.toggle('active-node', !done);

        let detailHtml = '';
        if (m.mode === 'magazine' && hasMag) {
            const s = imgSrc('magazine', state.sourceRecord.visual_file, false);
            detailHtml = '<div class="thumb-strip"><div class="thumb-chip"><img src="' + s + '" class="r4-zoom" data-src="' + esc(s) + '"></div></div>';
        } else if (m.mode === 'custom') {
            const thumbs = m.customFiles.map((f, i) => {
                const s = imgSrc('custom', f, false);
                return '<div class="thumb-chip"><img src="' + s + '" class="r4-zoom" data-src="' + esc(s) + '">' +
                    '<button type="button" class="thumb-chip-del" data-idx="' + i + '">&times;</button></div>';
            }).join('');
            detailHtml =
                '<div style="margin-top:10px;">' +
                '<input type="file" id="r4File-' + ch + '" accept="image/png,image/jpeg" multiple style="display:none;">' +
                '<button type="button" id="r4UpBtn-' + ch + '" class="btn btn-xs btn-full">Bilder wählen (JPG/PNG)</button>' +
                (thumbs ? '<div class="thumb-strip">' + thumbs + '</div>' : '') +
                '</div>';
        } else if (m.mode === 'ai') {
            if (m.aiItems && m.aiItems.length) {
                const thumbs = m.aiItems.map((it) => {
                    const s = imgSrc(it.type, it.path, false);
                    return '<div class="thumb-chip"><img src="' + s + '" class="r4-zoom" data-src="' + esc(s) + '"></div>';
                }).join('');
                detailHtml = '<div class="thumb-strip">' + thumbs + '</div>';
            } else {
                detailHtml =
                    '<div class="alert alert-info" style="margin:10px 0 0;display:flex;align-items:center;justify-content:space-between;gap:8px;">' +
                    '<span>Wähle links im Bild-Pfad ein KI-Bild.</span>' +
                    '<button type="button" class="btn btn-xs btn-primary" id="r4GoLeft-' + ch + '">Bild-Pfad</button>' +
                    '</div>';
            }
        }

        const badge = needsAi
            ? '<span class="badge badge-warn">Wartet auf KI-Bild</span>'
            : (done ? '<span class="badge badge-pass">In Warteschlange</span>' : '');

        node.innerHTML =
            '<div class="node-head">' +
            '<div class="node-title-wrap"><span class="node-step-tag">4' + subLetter + '</span><h3 class="node-title">Beitragsbild · ' + esc(chObj.label) + '</h3></div>' +
            badge +
            '</div>' +
            (liPoll ? '<div class="alert alert-warn" style="margin-bottom:8px;">LinkedIn-Umfrage erfordert „Nur Text“.</div>' : '') +
            '<div class="media-mode-grid">' +
            '<button type="button" class="media-mode-btn' + (m.mode === 'magazine' ? ' active' : '') + '" data-mode="magazine"' + (hasMag && !liPoll ? '' : ' disabled') + '>Artikel-Seite</button>' +
            '<button type="button" class="media-mode-btn' + (m.mode === 'none' ? ' active' : '') + '" data-mode="none">Nur Text</button>' +
            '<button type="button" class="media-mode-btn' + (m.mode === 'custom' ? ' active' : '') + '" data-mode="custom"' + (liPoll ? ' disabled' : '') + '>Eigener Upload</button>' +
            '<button type="button" class="media-mode-btn' + (m.mode === 'ai' ? ' active' : '') + '" data-mode="ai"' + (liPoll ? ' disabled' : '') + '>KI-Bild</button>' +
            '</div>' +
            detailHtml +
            '<div class="node-foot node-foot-end">' +
            '<button type="button" id="r4NextBtn-' + ch + '" class="btn ' + (done ? 'btn-pass' : 'btn-primary') + '"' + (blocked ? ' disabled' : '') + '>' + (done ? 'Übernommen' : 'Weiter') + '</button>' +
            '</div>';

        node.querySelectorAll('.media-mode-btn').forEach((btn) => {
            btn.onclick = () => {
                m.mode = btn.getAttribute('data-mode');
                renderR4Node(ch, subLetter);
                if (m.mode === 'ai') {
                    renderL1();
                    refreshAllL5Nodes();
                }
                refreshStep5IfVisible();
                scheduleRedraw();
            };
        });

        if (el('r4UpBtn-' + ch)) el('r4UpBtn-' + ch).onclick = () => el('r4File-' + ch).click();
        if (el('r4File-' + ch)) {
            el('r4File-' + ch).onchange = async () => {
                const inp = el('r4File-' + ch);
                if (!inp.files || !inp.files.length) return;
                setError('');
                setThinking(true, 'Lade Bild(er) hoch...', null);
                try {
                    const files = await uploadCustomImages(inp.files);
                    m.customFiles = m.customFiles.concat(files);
                    state.cacheBust = Date.now();
                    renderR4Node(ch, subLetter);
                    refreshStep5IfVisible();
                    scheduleRedraw();
                } catch (err) { setError(err.message); }
                finally { setThinking(false, 'Bereit'); }
            };
        }

        node.querySelectorAll('.thumb-chip-del').forEach((btn) => {
            btn.onclick = () => {
                m.customFiles.splice(parseInt(btn.getAttribute('data-idx'), 10), 1);
                renderR4Node(ch, subLetter);
                refreshStep5IfVisible();
                scheduleRedraw();
            };
        });

        node.querySelectorAll('.r4-zoom').forEach((img) => {
            img.onclick = () => openLightbox(img.getAttribute('data-src'), 'Medien-Vorschau · ' + chObj.label, img.getAttribute('data-src'));
        });

        if (el('r4GoLeft-' + ch)) {
            el('r4GoLeft-' + ch).onclick = () => {
                const pins = (state.batch && state.batch.pins) || [];
                let target = el('node-l1');
                if (state.l2Done && pins.length) {
                    const firstPin = pins[0];
                    const ts = getTopicState(firstPin.pin_id);
                    target = ts.l4Done ? el('node-l5-' + firstPin.pin_id) : (ts.l3Approved ? el('node-l4-' + firstPin.pin_id) : el('node-l3-' + firstPin.pin_id));
                } else if (state.l1Done) {
                    target = el('node-l2');
                }
                if (target) {
                    target.classList.remove('attention-pulse');
                    void target.offsetWidth;
                    target.classList.add('attention-pulse');
                    centerOnNode(target, true);
                }
            };
        }

        el('r4NextBtn-' + ch).onclick = () => {
            if (blocked) return;
            state.r4Done[ch] = true;
            state.step5Visible = true;
            state.drawnArrows.delete('e-r4-5-' + ch);
            renderR4Node(ch, subLetter);
            renderStep5();
            scheduleRedraw();
            setTimeout(() => centerOnNode(el('node-step5'), true), 120);
        };
    }

    // ---------- LEFT BRANCH: L1 -> L2 -> Multi-Topic Branches (L3a/L4a/L5a, L3b/L4b/L5b...) ----------
    function renderL1() {
        const node = el('node-l1');
        node.classList.toggle('done-node', state.l1Done);
        node.classList.toggle('active-node', !state.l1Done && getAiPendingChannels().length > 0);

        let listHtml = '';
        if (state.l1ScannedTopics.length) {
            listHtml = '<div class="topic-list">' + state.l1ScannedTopics.map((atom, idx) => {
                const checked = state.l1SelectedIndices.includes(idx) ? ' checked' : '';
                return '<label class="topic-item">' +
                    '<input type="checkbox" class="l1-cb" data-idx="' + idx + '"' + checked + '>' +
                    '<div><div class="topic-item-title">' + esc(atom.topic || ('Thema ' + (idx + 1))) + '</div>' +
                    '<div class="topic-item-sub">' + esc(atom.summary || '') + '</div></div>' +
                    '</label>';
            }).join('') + '</div>';
        }

        const canNext = state.l1SelectedIndices.length > 0 || state.l1CustomTopic.trim().length > 0;

        node.innerHTML =
            '<div class="node-head">' +
            '<div class="node-title-wrap"><span class="node-step-tag">L1</span><h3 class="node-title">Thema wählen</h3></div>' +
            (state.l1Done ? '<span class="badge badge-pass">' + Math.max(1, state.l1SelectedIndices.length) + ' gewählt</span>' : '<span class="badge badge-blue">Pausiert</span>') +
            '</div>' +
            '<button type="button" id="l1ScanBtn" class="btn btn-full" style="margin-bottom:10px;">Themen scannen</button>' +
            listHtml +
            '<div class="field">' +
            '<label for="l1CustomInput">Wunschthema (optional)</label>' +
            '<input type="text" id="l1CustomInput" placeholder="Eigenes Thema aus dem Artikel..." value="' + esc(state.l1CustomTopic) + '">' +
            '</div>' +
            '<div class="node-foot node-foot-end">' +
            '<button type="button" id="l1NextBtn" class="btn btn-primary"' + (canNext ? '' : ' disabled') + '>Weiter</button>' +
            '</div>';

        el('l1ScanBtn').onclick = async () => {
            if (state.busy) return;
            setError('');
            setThinking(true, 'Scanne Artikel nach Bild-Themen...', null, 'Knowledge Agent');
            try {
                const res = await callApi('knowledge_scan', { source_id: state.sourceRecord.source_id, max_topics: 8 });
                state.l1ScannedTopics = res.topics || [];
                state.l1SelectedIndices = state.l1ScannedTopics.length ? [0] : [];
                renderL1();
                scheduleRedraw();
            } catch (err) { setError(err.message); }
            finally { setThinking(false, 'Bereit'); }
        };

        node.querySelectorAll('.l1-cb').forEach((cb) => {
            cb.onchange = () => {
                const idx = parseInt(cb.getAttribute('data-idx'), 10);
                if (cb.checked) {
                    if (!state.l1SelectedIndices.includes(idx)) state.l1SelectedIndices.push(idx);
                } else {
                    state.l1SelectedIndices = state.l1SelectedIndices.filter((x) => x !== idx);
                }
                el('l1NextBtn').disabled = !(state.l1SelectedIndices.length > 0 || state.l1CustomTopic.trim().length > 0);
            };
        });

        el('l1CustomInput').oninput = (e) => {
            state.l1CustomTopic = e.target.value;
            el('l1NextBtn').disabled = !(state.l1SelectedIndices.length > 0 || state.l1CustomTopic.trim().length > 0);
        };

        el('l1NextBtn').onclick = () => {
            state.l1Done = true;
            renderL1();
            el('node-l2').style.display = 'block';
            renderL2();
            scheduleRedraw();
            setTimeout(() => centerOnNode(el('node-l2'), true), 120);
        };
        scheduleRedraw();
    }

    function renderL2() {
        const node = el('node-l2');
        node.classList.toggle('done-node', state.l2Done);
        node.classList.toggle('active-node', !state.l2Done);

        const cards = FORMATS.map((f) => {
            const sel = state.l2Format === f.key ? ' selected' : '';
            return '<button type="button" class="format-card' + sel + '" data-fmt="' + f.key + '">' +
                '<span class="format-shape" style="width:' + f.w + 'px;height:' + f.h + 'px;"></span>' +
                '<span class="format-name">' + esc(f.label) + '</span>' +
                '<span class="format-dim">' + esc(f.dim) + '</span>' +
                '</button>';
        }).join('');

        node.innerHTML =
            '<div class="node-head">' +
            '<div class="node-title-wrap"><span class="node-step-tag">L2</span><h3 class="node-title">Bildformat</h3></div>' +
            (state.l2Done ? '<span class="badge badge-pass">' + esc(state.l2Format) + '</span>' : '') +
            '</div>' +
            '<div class="format-grid">' + cards + '</div>' +
            '<div class="node-foot node-foot-end">' +
            '<button type="button" id="l2NextBtn" class="btn btn-primary">Weiter</button>' +
            '</div>';

        node.querySelectorAll('.format-card').forEach((btn) => {
            btn.onclick = () => { state.l2Format = btn.getAttribute('data-fmt'); renderL2(); };
        });

        el('l2NextBtn').onclick = async () => {
            if (state.busy) return;
            setError('');
            const selectedAtoms = state.l1SelectedIndices.map((i) => state.l1ScannedTopics[i]).filter(Boolean);
            setThinking(true, 'Erstelle Bildtexte & Clean-Card-Vorschauen...', null, 'Knowledge Agent');
            try {
                const res = await callApi('knowledge_create_batch', {
                    source_id: state.sourceRecord.source_id,
                    format_key: state.l2Format,
                    selected_atoms: selectedAtoms,
                    custom_topic: state.l1CustomTopic.trim()
                });
                state.l2Done = true;
                state.batch = res.batch;
                state.topicState = {};
                state.cacheBust = Date.now();
                renderL2();
                renderTopicBranches();
                scheduleRedraw();
                const firstPin = (state.batch && state.batch.pins && state.batch.pins[0]) || null;
                if (firstPin) setTimeout(() => centerOnNode(el('node-l3-' + firstPin.pin_id), true), 120);
            } catch (err) { setError(err.message); }
            finally { setThinking(false, 'Bereit'); }
        };
    }

    function renderTopicBranches() {
        const wrap = el('topicBranches');
        const pins = (state.batch && state.batch.pins) || [];
        if (!state.l2Done || !pins.length) {
            wrap.style.display = 'none';
            wrap.innerHTML = '';
            scheduleRedraw();
            return;
        }
        wrap.style.display = 'flex';
        wrap.innerHTML = pins.map((pin) => {
            const pid = pin.pin_id;
            const ts = getTopicState(pid);
            return '<div class="topic-col">' +
                '<div id="node-l3-' + pid + '" class="flow-node node-topic-l3"></div>' +
                '<div id="node-l4-' + pid + '" class="flow-node node-topic-l4" style="display:' + (ts.l3Approved ? 'block' : 'none') + ';"></div>' +
                '<div id="node-l5-' + pid + '" class="flow-node node-topic-l5" style="display:' + (ts.l4Done ? 'block' : 'none') + ';"></div>' +
                '</div>';
        }).join('');

        pins.forEach((pin, idx) => {
            const sub = LETTERS[idx] || String(idx + 1);
            const ts = getTopicState(pin.pin_id);
            renderL3Node(pin, sub);
            if (ts.l3Approved) renderL4Node(pin, sub);
            if (ts.l4Done) renderL5Node(pin, sub);
        });
        scheduleRedraw();
    }

    function readL3Fields(pid) {
        return {
            kicker: el('l3Kicker-' + pid) ? el('l3Kicker-' + pid).value.trim() : '',
            title: el('l3Title-' + pid) ? el('l3Title-' + pid).value.trim() : '',
            subtitle: el('l3Subtitle-' + pid) ? el('l3Subtitle-' + pid).value.trim() : '',
            image_copy: el('l3Copy-' + pid) ? el('l3Copy-' + pid).value.split(/\r?\n/).map((s) => s.trim()).filter(Boolean) : [],
            image_direction: el('l3Dir-' + pid) ? el('l3Dir-' + pid).value.trim() : ''
        };
    }

    function syncPinInBatch(updatedPin) {
        if (!state.batch || !Array.isArray(state.batch.pins)) return;
        const idx = state.batch.pins.findIndex((p) => p.pin_id === updatedPin.pin_id);
        if (idx !== -1) state.batch.pins[idx] = updatedPin;
    }

    function renderL3Node(pin, subLetter) {
        const pid = pin.pin_id;
        const node = el('node-l3-' + pid);
        if (!node) return;
        const ts = getTopicState(pid);
        const copy = pin.pin_copy || {};
        const vb = pin.visual_brief || {};
        const asset = vb.asset_record || {};
        const gates = (pin.qa && pin.qa.gates) || {};
        const hasImg = Boolean(asset.file);
        const previewUrl = hasImg ? imgSrc('render', asset.file, false) : '';
        const dlUrl = hasImg ? imgSrc('render', asset.file, true) : '';

        node.classList.toggle('done-node', ts.l3Approved);
        node.classList.toggle('active-node', !ts.l3Approved);

        const kickerVal = copy.kicker !== undefined ? copy.kicker : '';
        const subVal = copy.subtitle !== undefined ? copy.subtitle : (pin.knowledge_atom_summary || '');
        const gatesSummary = Object.keys(gates).map((k) => {
            const g = gates[k];
            return '<div><strong>' + esc(k) + ':</strong> ' + (g.pass ? 'OK' : esc((g.issues || []).join(' · '))) + '</div>';
        }).join('');

        node.innerHTML =
            '<div class="node-head">' +
            '<div class="node-title-wrap"><span class="node-step-tag">L3' + subLetter + '</span><h3 class="node-title">' + esc(kickerVal || copy.title || pid) + '</h3></div>' +
            (ts.l3Approved ? '<span class="badge badge-pass">Freigegeben</span>' : '<span class="badge badge-blue">' + esc(state.l2Format) + '</span>') +
            '</div>' +
            '<div class="l3-split">' +
            '<div>' +
            '<div class="field"><label for="l3Kicker-' + pid + '">Dachzeile</label><input type="text" id="l3Kicker-' + pid + '" value="' + esc(kickerVal) + '"></div>' +
            '<div class="field"><label for="l3Title-' + pid + '">Titel</label><input type="text" id="l3Title-' + pid + '" value="' + esc(copy.title || '') + '"></div>' +
            '<div class="field"><label for="l3Subtitle-' + pid + '">Untertitel (optional)</label><textarea id="l3Subtitle-' + pid + '" rows="2">' + esc(subVal) + '</textarea></div>' +
            '<div class="field"><label for="l3Copy-' + pid + '">Bildtext (1 Zeile pro Punkt)</label><textarea id="l3Copy-' + pid + '" rows="4">' + esc((copy.image_copy || []).join('\n')) + '</textarea></div>' +
            '<div class="field"><label for="l3Dir-' + pid + '">Bildidee</label><textarea id="l3Dir-' + pid + '" rows="2">' + esc(vb.image_direction || '') + '</textarea></div>' +
            '<div class="mini-toolbar">' +
            '<button type="button" id="l3Save-' + pid + '" class="btn btn-xs">Speichern</button>' +
            '<button type="button" id="l3Aendern-' + pid + '" class="btn btn-xs">Ändern</button>' +
            '<button type="button" id="l3Mehr-' + pid + '" class="btn btn-xs">Mehr</button>' +
            '<button type="button" id="l3Del-' + pid + '" class="btn btn-xs btn-danger">Verwerfen</button>' +
            '</div>' +
            (ts.l3AendernOpen
                ? '<div class="inline-drawer">' +
                  '<input type="text" id="l3AendernIn-' + pid + '" placeholder="z. B. kürzer, lockerer, ohne Nummern...">' +
                  '<button type="button" id="l3AendernRun-' + pid + '" class="btn btn-xs btn-primary">Anwenden</button>' +
                  '</div>'
                : '') +
            '<details class="details-box"><summary>Qualitätsprüfung</summary><div class="details-body">' + gatesSummary + '</div></details>' +
            '</div>' +
            '<div class="preview-box">' +
            (hasImg
                ? '<img src="' + previewUrl + '" alt="Vorschau" id="l3PrevImg-' + pid + '">' +
                  '<div class="mini-toolbar" style="justify-content:center;"><a class="btn btn-xs" href="' + dlUrl + '">PNG laden</a></div>'
                : '<div class="muted" style="padding:40px 10px;">Noch keine Vorschau</div>') +
            '</div>' +
            '</div>' +
            '<div class="node-foot node-foot-end">' +
            '<button type="button" id="l3Approve-' + pid + '" class="btn ' + (ts.l3Approved ? 'btn-pass' : 'btn-primary') + '">' + (ts.l3Approved ? 'Freigegeben' : 'Freigeben') + '</button>' +
            '</div>';

        if (el('l3PrevImg-' + pid)) {
            el('l3PrevImg-' + pid).onclick = () => openLightbox(previewUrl, copy.title, dlUrl);
        }

        el('l3Save-' + pid).onclick = async () => {
            if (state.busy) return;
            setError('');
            setThinking(true, 'Speichere & aktualisiere Vorschau (' + pid + ')...', null, 'Knowledge Agent');
            try {
                const res = await callApi('knowledge_edit_topic', { batch_id: state.batch.batch_id, pin_id: pid, ...readL3Fields(pid) });
                syncPinInBatch(res.pin);
                state.cacheBust = Date.now();
                renderL3Node(res.pin, subLetter);
                showToast('Vorschau aktualisiert.');
            } catch (err) { setError(err.message); }
            finally { setThinking(false, 'Bereit'); }
        };

        el('l3Aendern-' + pid).onclick = () => {
            ts.l3AendernOpen = !ts.l3AendernOpen;
            renderL3Node(pin, subLetter);
            if (ts.l3AendernOpen && el('l3AendernIn-' + pid)) el('l3AendernIn-' + pid).focus();
            scheduleRedraw();
        };

        if (el('l3AendernRun-' + pid)) {
            el('l3AendernRun-' + pid).onclick = async () => {
                const instr = (el('l3AendernIn-' + pid).value || '').trim();
                if (!instr || state.busy) return;
                setError('');
                setThinking(true, 'Überarbeite Bildtext mit KI (' + pid + ')...', null, 'Knowledge Agent');
                try {
                    const res = await callApi('knowledge_rewrite_topic', { batch_id: state.batch.batch_id, pin_id: pid, instruction: instr, ...readL3Fields(pid) });
                    syncPinInBatch(res.pin);
                    ts.l3AendernOpen = false;
                    state.cacheBust = Date.now();
                    renderL3Node(res.pin, subLetter);
                    showToast('Text angepasst & gespeichert.');
                } catch (err) { setError(err.message); }
                finally { setThinking(false, 'Bereit'); }
            };
        }

        el('l3Mehr-' + pid).onclick = async () => {
            if (state.busy) return;
            try {
                await callApi('knowledge_more_of_this', { batch_id: state.batch.batch_id, pin_id: pid, ...readL3Fields(pid) });
                showToast('Als Vorbild gespeichert.');
            } catch (err) { setError(err.message); }
        };

        el('l3Del-' + pid).onclick = async () => {
            if (state.busy) return;
            setError('');
            setThinking(true, 'Entferne Thema ' + pid + '...', null);
            try {
                const res = await callApi('knowledge_delete_topic', { batch_id: state.batch.batch_id, pin_id: pid });
                state.batch.pins = state.batch.pins.filter((p) => p.pin_id !== pid);
                delete state.topicState[pid];
                if (res.batch_deleted || !state.batch.pins.length) {
                    state.batch = null;
                    state.l2Done = false;
                    renderL2();
                }
                renderTopicBranches();
                scheduleRedraw();
                showToast('Thema verworfen.');
            } catch (err) { setError(err.message); }
            finally { setThinking(false, 'Bereit'); }
        };

        el('l3Approve-' + pid).onclick = async () => {
            if (state.busy) return;
            setError('');
            setThinking(true, 'Gebe Thema ' + pid + ' frei...', null, 'Knowledge Agent');
            try {
                const res = await callApi('knowledge_approve_topic', { batch_id: state.batch.batch_id, pin_id: pid, ...readL3Fields(pid) });
                syncPinInBatch(res.pin);
                ts.l3Approved = true;
                state.cacheBust = Date.now();
                renderL3Node(res.pin, subLetter);
                const l4 = el('node-l4-' + pid);
                l4.style.display = 'block';
                renderL4Node(res.pin, subLetter);
                scheduleRedraw();
                setTimeout(() => centerOnNode(l4, true), 120);
            } catch (err) { setError(err.message); }
            finally { setThinking(false, 'Bereit'); }
        };
    }

    function renderL4Node(pin, subLetter) {
        const pid = pin.pin_id;
        const node = el('node-l4-' + pid);
        if (!node) return;
        const ts = getTopicState(pid);
        node.classList.toggle('done-node', ts.l4Done);
        node.classList.toggle('active-node', !ts.l4Done);

        let manualHtml = '';
        if (ts.l4Mode === 'manual') {
            manualHtml =
                '<div class="field"><label>Layout-Stil</label><select id="l4Style-' + pid + '">' +
                '<option value=""' + (!ts.l4LayoutStyle ? ' selected' : '') + '>Auto (Art Director)</option>' +
                '<option value="editorial_hero"' + (ts.l4LayoutStyle === 'editorial_hero' ? ' selected' : '') + '>Stil A: Editorial Hero</option>' +
                '<option value="bottom_sheet"' + (ts.l4LayoutStyle === 'bottom_sheet' ? ' selected' : '') + '>Stil B: Karte unten</option>' +
                '<option value="minimal_symbolic"' + (ts.l4LayoutStyle === 'minimal_symbolic' ? ' selected' : '') + '>Stil C: Minimal</option>' +
                '<option value="information_first"' + (ts.l4LayoutStyle === 'information_first' ? ' selected' : '') + '>Infografik: Hell</option>' +
                '<option value="editorial_split"' + (ts.l4LayoutStyle === 'editorial_split' ? ' selected' : '') + '>Infografik: Dunkel</option>' +
                '</select></div>' +
                '<div class="two-col">' +
                '<div class="field"><label>Varianten</label><select id="l4Var-' + pid + '"' + (ts.l4LayoutStyle ? ' disabled' : '') + '>' +
                '<option value="1"' + (ts.l4VariantsCount === 1 ? ' selected' : '') + '>1 Variante</option>' +
                '<option value="2"' + (ts.l4VariantsCount === 2 ? ' selected' : '') + '>2 Varianten (A+B)</option>' +
                '<option value="3"' + (ts.l4VariantsCount === 3 ? ' selected' : '') + '>3 Varianten (A+B+C)</option>' +
                '</select></div>' +
                '<div class="field"><label>Renderer</label><select id="l4Rend-' + pid + '">' +
                '<option value=""' + (!ts.l4Renderer ? ' selected' : '') + '>Auto</option>' +
                '<option value="HYBRID"' + (ts.l4Renderer === 'HYBRID' ? ' selected' : '') + '>HYBRID (KI-Foto)</option>' +
                '<option value="INFOGRAPHIC"' + (ts.l4Renderer === 'INFOGRAPHIC' ? ' selected' : '') + '>INFOGRAPHIC</option>' +
                '<option value="DETERMINISTIC_LAYOUT"' + (ts.l4Renderer === 'DETERMINISTIC_LAYOUT' ? ' selected' : '') + '>DETERMINISTIC</option>' +
                '<option value="AI_IMAGE"' + (ts.l4Renderer === 'AI_IMAGE' ? ' selected' : '') + '>AI_IMAGE</option>' +
                '</select></div>' +
                '</div>' +
                '<div class="field" style="margin-top:8px;"><label class="check-row"><input type="checkbox" id="l4Qa-' + pid + '"' + (ts.l4RunVisionQa ? ' checked' : '') + '> Stage-2 Vision-QA aktivieren</label></div>';
        } else if (ts.l4Mode === 'auto') {
            manualHtml = '<div class="muted">Produktion: Layout Auto &middot; 3 Varianten (A+B+C) &middot; Renderer Auto &middot; Stage-2-QA Ein</div>';
        } else {
            manualHtml = '<div class="muted">Übernimmt die Clean-Card-Vorschau direkt ohne neue KI-Generierung.</div>';
        }

        node.innerHTML =
            '<div class="node-head">' +
            '<div class="node-title-wrap"><span class="node-step-tag">L4' + subLetter + '</span><h3 class="node-title">Bild erzeugen · ' + esc(pid) + '</h3></div>' +
            (ts.l4Done ? '<span class="badge badge-pass">Erstellt</span>' : '') +
            '</div>' +
            '<div class="seg-switch seg-3">' +
            '<button type="button" class="seg-btn' + (ts.l4Mode === 'auto' ? ' active' : '') + '" data-m="auto">Auto</button>' +
            '<button type="button" class="seg-btn' + (ts.l4Mode === 'manual' ? ' active' : '') + '" data-m="manual">Manuell</button>' +
            '<button type="button" class="seg-btn' + (ts.l4Mode === 'copy' ? ' active' : '') + '" data-m="copy">Ohne KI</button>' +
            '</div>' +
            manualHtml +
            '<div class="node-foot node-foot-end">' +
            '<button type="button" id="l4Next-' + pid + '" class="btn btn-primary">Weiter</button>' +
            '</div>';

        node.querySelectorAll('.seg-btn').forEach((b) => {
            b.onclick = () => { ts.l4Mode = b.getAttribute('data-m'); renderL4Node(pin, subLetter); scheduleRedraw(); };
        });

        if (ts.l4Mode === 'manual') {
            el('l4Style-' + pid).onchange = (e) => { ts.l4LayoutStyle = e.target.value; el('l4Var-' + pid).disabled = Boolean(ts.l4LayoutStyle); };
            el('l4Var-' + pid).onchange = (e) => { ts.l4VariantsCount = parseInt(e.target.value, 10) || 3; };
            el('l4Rend-' + pid).onchange = (e) => { ts.l4Renderer = e.target.value; };
            el('l4Qa-' + pid).onchange = (e) => { ts.l4RunVisionQa = e.target.checked; };
        }

        el('l4Next-' + pid).onclick = async () => {
            if (state.busy || !state.batch) return;
            setError('');
            const label = ts.l4Mode === 'copy' ? ('Übernehme Clean-Card (' + pid + ')...') : ('Erzeuge Bildvarianten (' + pid + ')...');
            setThinking(true, label, null, 'Visual Agent');
            try {
                const res = await callApi('visual_generate', {
                    batch_id: state.batch.batch_id,
                    pin_id: pid,
                    mode: ts.l4Mode,
                    layout_style: ts.l4LayoutStyle,
                    variants: ts.l4VariantsCount,
                    force_renderer: ts.l4Renderer,
                    run_vision_qa: ts.l4RunVisionQa
                });
                ts.l4Done = true;
                ts.l5Variants = res.variants || [];
                ts.l5SelectedIndices = ts.l5Variants.length ? [0] : [];
                ts.l5Approved = false;

                // Smart default target channel selection
                const pendingAi = getAiPendingChannels();
                const allAi = getAiSelectedChannels();
                const multiTopic = (state.batch.pins || []).length > 1;
                if (pendingAi.length) {
                    ts.l5TargetChannels = multiTopic ? [pendingAi[0]] : pendingAi.slice();
                } else if (allAi.length) {
                    ts.l5TargetChannels = [allAi[0]];
                } else {
                    ts.l5TargetChannels = state.selectedChannels.length ? [state.selectedChannels[0]] : [];
                }

                state.cacheBust = Date.now();
                renderL4Node(pin, subLetter);
                const l5 = el('node-l5-' + pid);
                l5.style.display = 'block';
                renderL5Node(pin, subLetter);
                scheduleRedraw();
                setTimeout(() => centerOnNode(l5, true), 120);
            } catch (err) { setError(err.message); }
            finally { setThinking(false, 'Bereit'); }
        };
    }

    function renderL5Node(pin, subLetter) {
        const pid = pin.pin_id;
        const node = el('node-l5-' + pid);
        if (!node) return;
        const ts = getTopicState(pid);
        node.classList.toggle('done-node', ts.l5Approved);
        node.classList.toggle('active-node', !ts.l5Approved);

        const aiChs = getAiSelectedChannels();
        const candidateChs = aiChs.length ? aiChs : state.selectedChannels;
        if (!ts.l5TargetChannels.length && candidateChs.length) {
            ts.l5TargetChannels = [candidateChs[0]];
        }

        const cardsHtml = ts.l5Variants.map((v, idx) => {
            const vo = v.visual_output || {};
            const qa = v.qa_report || {};
            const vc = qa.vision_checks || {};
            const sel = ts.l5SelectedIndices.includes(idx);
            const src = imgSrc(v.image_type || 'visual', v.image_path || vo.asset_path, false);
            const dl = imgSrc(v.image_type || 'visual', v.image_path || vo.asset_path, true);
            const scoreStr = typeof vc.rubric_total === 'number' ? (vc.rubric_total + '/' + (vc.rubric_max || 18)) : (vo.qa_status || 'OK');
            const isVisual = (v.image_type || 'visual') === 'visual';

            return '<div class="variant-card' + (sel ? ' selected' : '') + '">' +
                '<img src="' + src + '" alt="Variante" class="l5-zoom" data-src="' + esc(src) + '" data-dl="' + esc(dl) + '" data-cap="' + esc(STYLE_LABELS[v.variant] || v.variant) + '">' +
                '<div class="variant-meta">' +
                '<label class="variant-check"><input type="checkbox" class="l5-cb" data-idx="' + idx + '"' + (sel ? ' checked' : '') + '> ' + esc(STYLE_LABELS[v.variant] || ('Variante ' + (idx + 1))) + '</label>' +
                '<span class="badge ' + (vo.qa_status === 'PASS' ? 'badge-pass' : 'badge-warn') + '">' + esc(scoreStr) + '</span>' +
                '</div>' +
                (isVisual
                    ? '<div class="mini-toolbar" style="margin-top:6px;">' +
                      '<button type="button" class="btn btn-xs l5-rev-btn" data-idx="' + idx + '">Ändern</button>' +
                      '<button type="button" class="btn btn-xs l5-more-btn" data-idx="' + idx + '">Mehr</button>' +
                      '</div>'
                    : '') +
                '</div>';
        }).join('');

        const targetHtml = candidateChs.length
            ? '<div style="margin-top:12px;">' +
              '<div class="muted" style="margin-bottom:6px;font-weight:700;">Verknüpfen mit Kanal:</div>' +
              '<div class="pill-grid">' + candidateChs.map((ch) => {
                  const on = ts.l5TargetChannels.includes(ch);
                  const chLet = getChannelLetter(ch);
                  return '<button type="button" class="choice-pill l5-tgt-pill' + (on ? ' selected' : '') + '" data-ch="' + ch + '">' + esc('4' + chLet + ' · ' + getChannelObj(ch).label) + '</button>';
              }).join('') + '</div></div>'
            : '';

        const revDrawer = ts.l5RevisionIdx !== null
            ? '<div class="inline-drawer">' +
              '<input type="text" id="l5RevIn-' + pid + '" placeholder="z. B. dunkle Karten, ruhigerer Hintergrund...">' +
              '<button type="button" id="l5RevSub-' + pid + '" class="btn btn-xs btn-primary">Anpassen</button>' +
              '<button type="button" id="l5RevCan-' + pid + '" class="btn btn-xs">Abbrechen</button>' +
              '</div>'
            : '';

        const canApprove = ts.l5SelectedIndices.length > 0 && ts.l5TargetChannels.length > 0;

        node.innerHTML =
            '<div class="node-head">' +
            '<div class="node-title-wrap"><span class="node-step-tag">L5' + subLetter + '</span><h3 class="node-title">Bildauswahl · ' + esc(pid) + '</h3></div>' +
            '<span class="badge badge-blue">' + ts.l5SelectedIndices.length + ' gewählt</span>' +
            '</div>' +
            '<div class="variant-grid">' + cardsHtml + '</div>' +
            revDrawer +
            targetHtml +
            '<div class="node-foot node-foot-end">' +
            '<button type="button" id="l5Approve-' + pid + '" class="btn ' + (ts.l5Approved ? 'btn-pass' : 'btn-primary') + '"' + (canApprove ? '' : ' disabled') + '>Freigeben</button>' +
            '</div>';

        node.querySelectorAll('.l5-zoom').forEach((img) => {
            img.onclick = () => openLightbox(img.getAttribute('data-src'), img.getAttribute('data-cap'), img.getAttribute('data-dl'));
        });

        node.querySelectorAll('.l5-cb').forEach((cb) => {
            cb.onchange = () => {
                const idx = parseInt(cb.getAttribute('data-idx'), 10);
                if (cb.checked) {
                    if (!ts.l5SelectedIndices.includes(idx)) ts.l5SelectedIndices.push(idx);
                } else {
                    ts.l5SelectedIndices = ts.l5SelectedIndices.filter((x) => x !== idx);
                }
                renderL5Node(pin, subLetter);
            };
        });

        node.querySelectorAll('.l5-tgt-pill').forEach((btn) => {
            btn.onclick = () => {
                const ch = btn.getAttribute('data-ch');
                if (ts.l5TargetChannels.includes(ch)) {
                    ts.l5TargetChannels = ts.l5TargetChannels.filter((x) => x !== ch);
                } else {
                    ts.l5TargetChannels.push(ch);
                }
                renderL5Node(pin, subLetter);
            };
        });

        node.querySelectorAll('.l5-rev-btn').forEach((btn) => {
            btn.onclick = () => {
                ts.l5RevisionIdx = parseInt(btn.getAttribute('data-idx'), 10);
                renderL5Node(pin, subLetter);
                if (el('l5RevIn-' + pid)) el('l5RevIn-' + pid).focus();
                scheduleRedraw();
            };
        });

        node.querySelectorAll('.l5-more-btn').forEach((btn) => {
            btn.onclick = async () => {
                const v = ts.l5Variants[parseInt(btn.getAttribute('data-idx'), 10)];
                if (!v || !v.visual_output) return;
                try {
                    await callApi('visual_review', { asset_path: v.visual_output.asset_path, action: 'more_like_this' });
                    showToast('Visuelle Präferenz gespeichert.');
                } catch (err) { setError(err.message); }
            };
        });

        if (el('l5RevCan-' + pid)) el('l5RevCan-' + pid).onclick = () => { ts.l5RevisionIdx = null; renderL5Node(pin, subLetter); scheduleRedraw(); };
        if (el('l5RevSub-' + pid)) {
            el('l5RevSub-' + pid).onclick = async () => {
                const note = (el('l5RevIn-' + pid).value || '').trim();
                const idx = ts.l5RevisionIdx;
                const v = ts.l5Variants[idx];
                if (!note || !v || state.busy) return;
                setError('');
                setThinking(true, 'Überarbeite Variante (' + pid + ')...', null, 'Visual Agent');
                try {
                    const res = await callApi('visual_review', { asset_path: v.visual_output.asset_path, action: 'change', free_text: note });
                    ts.l5Variants[idx].visual_output = res.visual_output;
                    ts.l5Variants[idx].qa_report = res.qa_report;
                    ts.l5RevisionIdx = null;
                    state.cacheBust = Date.now();
                    renderL5Node(pin, subLetter);
                    showToast('Variante aktualisiert.');
                } catch (err) { setError(err.message); }
                finally { setThinking(false, 'Bereit'); }
            };
        }

        el('l5Approve-' + pid).onclick = () => {
            const chosenItems = ts.l5SelectedIndices.map((i) => {
                const v = ts.l5Variants[i];
                return {
                    type: v.image_type || 'visual',
                    path: v.image_path || (v.visual_output && v.visual_output.asset_path)
                };
            }).filter((x) => x.path);

            if (!chosenItems.length || !ts.l5TargetChannels.length) return;

            // Remove reassigned channels from any other topic's assignedChannels so arrows stay clean
            Object.keys(state.topicState).forEach((otherPid) => {
                if (otherPid !== pid && Array.isArray(state.topicState[otherPid].assignedChannels)) {
                    state.topicState[otherPid].assignedChannels = state.topicState[otherPid].assignedChannels.filter(
                        (c) => !ts.l5TargetChannels.includes(c)
                    );
                }
            });

            ts.assignedChannels = ts.l5TargetChannels.slice();
            ts.l5Approved = true;

            ts.assignedChannels.forEach((ch) => {
                const m = getChannelMedia(ch);
                m.mode = 'ai';
                m.aiItems = chosenItems.slice();
                state.drawnArrows.delete('e-l5-' + pid + '-r4-' + ch);
                if (state.r3Done[ch]) {
                    renderR4Node(ch, getChannelLetter(ch));
                }
            });

            renderL5Node(pin, subLetter);
            refreshStep5IfVisible();
            scheduleRedraw();

            const firstTargetR4 = el('node-r4-' + ts.assignedChannels[0]);
            if (firstTargetR4 && isVisible(firstTargetR4)) {
                setTimeout(() => centerOnNode(firstTargetR4, true), 150);
            }
            showToast('KI-Bild verknüpft.');
        };
    }

    // ---------- CENTER MERGE: STEP 5 (SocialBu Queue) & STEP 6 (Confirmed) ----------
    function getChannelImageItems(ch) {
        const m = getChannelMedia(ch);
        if (m.mode === 'magazine' && state.sourceRecord && state.sourceRecord.visual_file) {
            return [{ type: 'magazine', path: state.sourceRecord.visual_file }];
        }
        if (m.mode === 'custom') {
            return (m.customFiles || []).map((f) => ({ type: 'custom', path: f }));
        }
        if (m.mode === 'ai') {
            return (m.aiItems || []).slice();
        }
        return [];
    }

    function renderStep5() {
        const merge = el('mergeStage');
        const node = el('node-step5');
        const readyChs = getReadyChannelsForStep5();

        if (!state.step5Visible || !readyChs.length) {
            node.style.display = 'none';
            if (!state.step6Visible) merge.style.display = 'none';
            return;
        }
        merge.style.display = 'flex';
        node.style.display = 'block';
        node.classList.toggle('done-node', state.step6Visible);
        node.classList.toggle('active-node', !state.step6Visible);

        let hasDispatchable = false;

        const itemsHtml = readyChs.map((ch) => {
            const draft = state.drafts[ch];
            const chObj = getChannelObj(ch);
            const imgs = getChannelImageItems(ch);
            const mediaBadge = imgs.length ? (imgs.length + ' Bild(er)') : 'Nur Text';
            const opts = summarizeOptions(ch, draft);
            const snippet = (draft.full_text || draft.text || '').slice(0, 120);

            const thumbsHtml = imgs.length
                ? '<div class="thumb-strip" style="margin-top:6px;">' + imgs.map((it) => {
                    const s = imgSrc(it.type, it.path, false);
                    return '<div class="thumb-chip" style="width:48px;height:48px;"><img src="' + s + '" class="s5-zoom" data-src="' + esc(s) + '"></div>';
                }).join('') + '</div>'
                : '';

            let accHtml = '';
            if (!chObj.keyword) {
                accHtml =
                    '<div class="row-inline" style="justify-content:space-between;margin-top:8px;">' +
                    '<span class="muted">Manuell posten (nicht über SocialBu)</span>' +
                    '<button type="button" class="btn btn-xs copy-manual-btn" data-ch="' + ch + '">Text kopieren</button>' +
                    '</div>';
            } else {
                const matches = state.socialbuAccounts.filter((acc) => {
                    const t = (String(acc.type || '') + ' ' + String(acc.platform || '')).toLowerCase();
                    return chObj.keyword.split(',').some((kw) => kw === 'x.' ? (t === 'x' || t.indexOf('x.') !== -1) : t.indexOf(kw) !== -1);
                });
                if (matches.length) {
                    hasDispatchable = true;
                    if (state.selectedAccounts[ch] === undefined) state.selectedAccounts[ch] = String(matches[0].id);
                    const optsHtml = matches.map((a) => {
                        const lbl = (a.name || a.username || ('Konto #' + a.id)) + (a.type ? (' (' + a.type + ')') : '');
                        return '<option value="' + esc(a.id) + '"' + (String(a.id) === String(state.selectedAccounts[ch]) ? ' selected' : '') + '>' + esc(lbl) + '</option>';
                    }).join('') + '<option value=""' + (!state.selectedAccounts[ch] ? ' selected' : '') + '>Überspringen</option>';
                    accHtml = '<div class="field" style="margin-top:8px;"><select class="sb-acc-sel" data-ch="' + ch + '">' + optsHtml + '</select></div>';
                } else {
                    accHtml = '<div class="muted" style="color:var(--fail-fg);margin-top:8px;">Kein ' + esc(chObj.label) + '-Konto in SocialBu verbunden. <a href="https://socialbu.com/app/accounts" target="_blank" style="color:inherit;font-weight:700;">Verbinden</a></div>';
                }
            }

            return '<div class="queue-card">' +
                '<div class="row-inline" style="justify-content:space-between;margin-bottom:4px;">' +
                '<strong>' + esc(chObj.label) + '</strong>' +
                '<span class="badge badge-blue">' + esc(mediaBadge) + '</span>' +
                '</div>' +
                '<div class="muted">' + esc(snippet) + (snippet.length >= 120 ? '...' : '') + '</div>' +
                thumbsHtml +
                (opts.length ? '<div class="muted" style="margin-top:4px;color:var(--blue-800);">Optionen: ' + esc(opts.join(' · ')) + '</div>' : '') +
                accHtml +
                '</div>';
        }).join('');

        node.innerHTML =
            '<div class="node-head">' +
            '<div class="node-title-wrap"><span class="node-step-tag">5</span><h3 class="node-title">SocialBu-Warteschlange (' + readyChs.length + ')</h3></div>' +
            '<button type="button" id="s5ReloadAccBtn" class="btn btn-xs">Konten laden</button>' +
            '</div>' +
            itemsHtml +
            '<div class="radio-stack">' +
            '<label class="radio-row"><input type="radio" name="s5Mode" value="draft"' + (state.pubMode === 'draft' ? ' checked' : '') + '> Als Entwurf in SocialBu speichern</label>' +
            '<label class="radio-row"><input type="radio" name="s5Mode" value="schedule"' + (state.pubMode === 'schedule' ? ' checked' : '') + '> Im SocialBu-Kalender planen</label>' +
            '<label class="radio-row"><input type="radio" name="s5Mode" value="now"' + (state.pubMode === 'now' ? ' checked' : '') + '> Sofort live veröffentlichen</label>' +
            '</div>' +
            '<div id="s5SchedWrap" class="two-col" style="display:' + (state.pubMode === 'schedule' ? 'grid' : 'none') + ';margin-bottom:12px;">' +
            '<div class="field"><label>Datum</label><input type="date" id="s5Date" value="' + esc(state.schedDate) + '"></div>' +
            '<div class="field"><label>Uhrzeit</label><input type="time" id="s5Time" value="' + esc(state.schedTime) + '"></div>' +
            '</div>' +
            '<div class="node-foot node-foot-end">' +
            '<button type="button" id="s5SendBtn" class="btn btn-primary"' + (hasDispatchable ? '' : ' disabled') + '>An SocialBu senden</button>' +
            '</div>';

        el('s5ReloadAccBtn').onclick = async () => { await loadSocialBuAccounts(); renderStep5(); };
        node.querySelectorAll('.s5-zoom').forEach((img) => {
            img.onclick = () => openLightbox(img.getAttribute('data-src'), 'Anhang', img.getAttribute('data-src'));
        });
        node.querySelectorAll('.sb-acc-sel').forEach((sel) => {
            sel.onchange = () => { state.selectedAccounts[sel.getAttribute('data-ch')] = sel.value; };
        });
        node.querySelectorAll('.copy-manual-btn').forEach((btn) => {
            btn.onclick = () => {
                const d = state.drafts[btn.getAttribute('data-ch')];
                navigator.clipboard.writeText((d && (d.full_text || d.text)) || '').then(() => showToast('In Zwischenablage kopiert.'));
            };
        });
        node.querySelectorAll('input[name="s5Mode"]').forEach((r) => {
            r.onchange = () => {
                state.pubMode = r.value;
                el('s5SchedWrap').style.display = state.pubMode === 'schedule' ? 'grid' : 'none';
                scheduleRedraw();
            };
        });
        if (el('s5Date')) el('s5Date').onchange = (e) => { state.schedDate = e.target.value; };
        if (el('s5Time')) el('s5Time').onchange = (e) => { state.schedTime = e.target.value; };

        el('s5SendBtn').onclick = dispatchToSocialBu;
    }

    async function dispatchToSocialBu() {
        if (state.busy) return;
        setError('');
        let schedUtc = null;
        if (state.pubMode === 'schedule') {
            const dt = new Date(state.schedDate + 'T' + (state.schedTime || '10:00') + ':00');
            if (isNaN(dt.getTime())) { setError('Ungültiges Datum oder Uhrzeit.'); return; }
            const pad = (n) => String(n).padStart(2, '0');
            schedUtc = dt.getUTCFullYear() + '-' + pad(dt.getUTCMonth() + 1) + '-' + pad(dt.getUTCDate()) + ' ' +
                pad(dt.getUTCHours()) + ':' + pad(dt.getUTCMinutes()) + ':' + pad(dt.getUTCSeconds());
        }

        const jobs = getReadyChannelsForStep5()
            .filter((ch) => state.selectedAccounts[ch])
            .map((ch) => ({ ch: ch, accountId: state.selectedAccounts[ch] }));

        if (!jobs.length) { setError('Kein SocialBu-Konto ausgewählt.'); return; }

        state.dispatchResults = [];
        try {
            for (let i = 0; i < jobs.length; i++) {
                const j = jobs[i];
                const chObj = getChannelObj(j.ch);
                setThinking(true, 'Sende ' + chObj.label + ' an SocialBu (' + (i + 1) + '/' + jobs.length + ')...', ((i + 1) / jobs.length) * 100, 'SocialBu');
                try {
                    const res = await callApi('socialbu_publish', {
                        post: state.drafts[j.ch],
                        account_id: j.accountId,
                        mode: state.pubMode,
                        scheduled_utc_str: schedUtc,
                        image_items: getChannelImageItems(j.ch),
                        options: buildSocialBuOptions(j.ch, state.drafts[j.ch])
                    });
                    state.dispatchResults.push({ ok: true, label: chObj.label, imgs: (res.detail && res.detail.images_attached) || 0 });
                } catch (err) {
                    state.dispatchResults.push({ ok: false, label: chObj.label, error: err.message });
                }
            }
            state.step6Visible = true;
            renderStep5();
            renderStep6();
            scheduleRedraw();
            setTimeout(() => centerOnNode(el('node-step6'), true), 150);
        } finally {
            setThinking(false, 'Abgeschlossen');
        }
    }

    function renderStep6() {
        const node = el('node-step6');
        if (!state.step6Visible) {
            node.style.display = 'none';
            return;
        }
        node.style.display = 'block';
        node.classList.add('done-node');

        const allOk = state.dispatchResults.every((r) => r.ok);
        const rows = state.dispatchResults.map((r) =>
            r.ok
                ? '<div class="alert alert-pass" style="margin-bottom:6px;"><strong>' + esc(r.label) + '</strong> &middot; Übermittelt (' + (r.imgs ? (r.imgs + ' Bild(er)') : 'Nur Text') + ')</div>'
                : '<div class="alert alert-error" style="margin-bottom:6px;"><strong>' + esc(r.label) + '</strong> &middot; ' + esc(r.error) + '</div>'
        ).join('');

        node.innerHTML =
            '<div class="confirm-wrap">' +
            '<svg class="check-circle" viewBox="0 0 64 64">' +
            '<circle cx="32" cy="32" r="28"/>' +
            '<path d="M20 33 L28 41 L45 24"/>' +
            '</svg>' +
            '<h3 class="node-title" style="margin-bottom:6px;">' + (allOk ? 'An SocialBu gesendet' : 'Übermittlung abgeschlossen') + '</h3>' +
            '<div class="muted" style="margin-bottom:14px;">Dein Job wurde erfolgreich übergeben.</div>' +
            '<div style="text-align:left;">' + rows + '</div>' +
            '<div style="margin-top:14px;"><button type="button" id="s6RestartBtn" class="btn btn-primary btn-full">Neuer Beitrag</button></div>' +
            '</div>';

        el('s6RestartBtn').onclick = resetWholeFlow;
    }

    // ---------- Reset & Loaders ----------
    function resetAfterStep1() {
        state.r1Confirmed = false;
        state.sourceMeta = null;
        state.contentCore = null;
        state.drafts = {};
        state.originals = {};
        state.qa = {};
        state.grammar = {};
        state.rejectOpen = {};
        state.r2Approved = {};
        state.postOptions = {};
        state.r3Done = {};
        state.media = {};
        state.r4Done = {};

        state.l1ScannedTopics = [];
        state.l1SelectedIndices = [];
        state.l1CustomTopic = '';
        state.l1Done = false;
        state.l2Done = false;
        state.batch = null;
        state.topicState = {};

        state.step5Visible = false;
        state.step6Visible = false;
        state.dispatchResults = [];
        state.drawnArrows.clear();

        ['node-l2', 'topicBranches', 'channelBranches', 'node-step5', 'node-step6', 'mergeStage']
            .forEach((id) => { const n = el(id); if (n) n.style.display = 'none'; });
    }

    function resetWholeFlow() {
        state.sourceReady = false;
        state.sourceRecord = null;
        state.selectedChannels = ['linkedin_public'];
        resetAfterStep1();
        el('splitStage').style.display = 'none';
        el('node-r1').style.display = 'none';
        el('node-l1').style.display = 'none';
        renderStep1();
        state.zoom = 1;
        setTimeout(() => centerOnNode(el('node-step1'), true), 60);
        scheduleRedraw();
    }

    async function loadLibrary(pdfName) {
        setError('');
        try {
            const res = await callApi('list_state', pdfName ? { pdf: pdfName } : {});
            state.pdfs = res.pdfs || [];
            state.selectedPdf = res.selected_pdf || '';
            state.segments = res.segments || [];
            state.selectedSegmentIdx = 0;
            renderStep1();
        } catch (err) { setError('Mediathek konnte nicht geladen werden: ' + err.message); }
    }

    async function loadSocialBuAccounts() {
        const pill = el('socialbuPill');
        const txt = el('socialbuText');
        try {
            const res = await callApi('socialbu_accounts', {});
            state.socialbuAccounts = res.accounts || [];
            state.socialbuError = null;
            pill.className = 'status-pill status-ok';
            txt.textContent = 'SocialBu (' + state.socialbuAccounts.length + ')';
        } catch (err) {
            state.socialbuAccounts = [];
            state.socialbuError = err.message;
            pill.className = 'status-pill status-err';
            txt.textContent = 'SocialBu getrennt';
        }
    }

    // ---------- Canvas & Global Event Bindings ----------
    const vp = el('canvasViewport');
    vp.addEventListener('mousedown', (e) => {
        if (e.target.closest('.flow-node, .canvas-controls, button, input, select, textarea, a, label')) return;
        state.isPanning = true;
        state.panStartX = e.clientX - state.panX;
        state.panStartY = e.clientY - state.panY;
        vp.classList.add('is-panning');
    });
    window.addEventListener('mousemove', (e) => {
        if (!state.isPanning) return;
        state.panX = e.clientX - state.panStartX;
        state.panY = e.clientY - state.panStartY;
        applyTransform();
    });
    window.addEventListener('mouseup', () => {
        state.isPanning = false;
        vp.classList.remove('is-panning');
    });
    vp.addEventListener('wheel', (e) => {
        if (e.target.closest('textarea, .topic-list')) return;
        e.preventDefault();
        if (e.ctrlKey || e.metaKey) {
            const rect = vp.getBoundingClientRect();
            const factor = e.deltaY < 0 ? 1.09 : 0.92;
            setZoom(state.zoom * factor, e.clientX - rect.left, e.clientY - rect.top);
        } else {
            state.panX -= e.deltaX;
            state.panY -= e.deltaY;
            applyTransform();
        }
    }, { passive: false });

    el('zoomInBtn').onclick = () => setZoom(state.zoom + 0.12);
    el('zoomOutBtn').onclick = () => setZoom(state.zoom - 0.12);
    el('zoomFitBtn').onclick = fitCanvas;
    el('zoomCenterBtn').onclick = () => { state.zoom = 1; centerOnNode(el('node-step1'), true); };
    el('resetFlowBtn').onclick = resetWholeFlow;
    el('closeErrorBtn').onclick = () => setError('');
    el('closeModalBtn').onclick = () => { el('imageModal').style.display = 'none'; };
    el('imageModal').onclick = (e) => { if (e.target === el('imageModal')) el('imageModal').style.display = 'none'; };

    window.addEventListener('resize', scheduleRedraw);
    if (window.ResizeObserver) {
        new ResizeObserver(scheduleRedraw).observe(el('flowRoot'));
    }

    renderStep1();
    setTimeout(() => { centerOnNode(el('node-step1'), false); scheduleRedraw(); }, 60);
    loadLibrary('');
    loadSocialBuAccounts();
})();
