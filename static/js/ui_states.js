/* ══════════════════════════════════════════════════════════════════════════════
   RRB CBT — ui_states.js
   Comprehensive UI State Management Library
   ══════════════════════════════════════════════════════════════════════════════ */

(function () {
    'use strict';

    /* ── Ensure DOM is ready & HTML escaping helper ───────────────────────── */
    function ready(fn) {
        if (document.readyState !== 'loading') fn();
        else document.addEventListener('DOMContentLoaded', fn);
    }

    function escHtml(s) {
        if (s === null || s === undefined) return '';
        return String(s)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#39;');
    }

    function safeRedirectUrl(u) {
        if (typeof u !== 'string') return '/';
        const trimmed = u.trim();
        if (trimmed.startsWith('/') && !trimmed.startsWith('//')) return trimmed;
        if (/^https?:\/\//i.test(trimmed)) return trimmed;
        return '/';
    }

    /* ═══════════════════════════════════════════════════════════════════════
       TOAST SYSTEM
       ═══════════════════════════════════════════════════════════════════════ */
    function ensureToastContainer() {
        let c = document.getElementById('us-toast-container');
        if (!c) {
            c = document.createElement('div');
            c.id = 'us-toast-container';
            document.body.appendChild(c);
        }
        return c;
    }

    const TOAST_ICONS = {
        success: 'fa-check-circle',
        error:   'fa-times-circle',
        warning: 'fa-exclamation-triangle',
        info:    'fa-info-circle',
        offline: 'fa-wifi',
        processing: 'fa-circle-notch fa-spin'
    };

    /**
     * Show a toast notification.
     * @param {string} type   'success'|'error'|'warning'|'info'|'offline'
     * @param {string} title  Bold heading
     * @param {string} msg    Sub-message (optional)
     * @param {number} dur    Auto-dismiss ms (0 = persistent)
     */
    window.usToast = function (type, title, msg, dur) {
        dur = (dur === undefined) ? 4000 : dur;
        const safeType = TOAST_ICONS[type] ? type : 'info';
        const container = ensureToastContainer();
        const icon = TOAST_ICONS[safeType] || 'fa-info-circle';

        const t = document.createElement('div');
        t.className = 'us-toast us-' + safeType;
        t.innerHTML =
            '<i class="fas ' + icon + ' us-toast-icon"></i>' +
            '<div class="us-toast-body">' +
              '<div class="us-toast-title">' + escHtml(title) + '</div>' +
              (msg ? '<div class="us-toast-msg">' + escHtml(msg) + '</div>' : '') +
            '</div>' +
            '<button type="button" class="us-toast-close" onclick="this.closest(\'.us-toast\').remove()">×</button>';

        container.appendChild(t);

        if (dur > 0) {
            setTimeout(function () {
                t.classList.add('us-removing');
                setTimeout(function () { t.remove(); }, 350);
            }, dur);
        }
        return t;
    };

    /* ═══════════════════════════════════════════════════════════════════════
       OFFLINE / RECONNECTING BANNERS
       ═══════════════════════════════════════════════════════════════════════ */
    function ensureOfflineBanner() {
        let b = document.getElementById('us-offline-banner');
        if (!b) {
            b = document.createElement('div');
            b.id = 'us-offline-banner';
            b.className = 'us-banner';
            b.innerHTML =
                '<div class="us-banner-pulse"></div>' +
                '<i class="fas fa-wifi"></i>' +
                '<strong>No Internet Connection</strong>' +
                '<span style="font-weight:400;margin-left:4px;">— Your answers are saved locally. Reconnecting...</span>';
            document.body.insertBefore(b, document.body.firstChild);
        }
        return b;
    }

    function ensureReconnectingBanner() {
        let b = document.getElementById('us-reconnecting-banner');
        if (!b) {
            b = document.createElement('div');
            b.id = 'us-reconnecting-banner';
            b.className = 'us-banner';
            b.innerHTML =
                '<i class="fas fa-circle-notch fa-spin"></i>' +
                '<strong>Reconnecting to server...</strong>' +
                '<span style="font-weight:400;margin-left:4px;">Please wait, do not close the tab.</span>';
            document.body.insertBefore(b, document.body.firstChild);
        }
        return b;
    }

    window.usShowOffline = function () {
        const b = ensureOfflineBanner();
        b.classList.add('us-visible');
        document.getElementById('us-reconnecting-banner') && document.getElementById('us-reconnecting-banner').classList.remove('us-visible');
    };
    window.usHideOffline = function () {
        const b = document.getElementById('us-offline-banner');
        if (b) b.classList.remove('us-visible');
    };
    window.usShowReconnecting = function () {
        const b = ensureReconnectingBanner();
        b.classList.add('us-visible');
    };
    window.usHideReconnecting = function () {
        const b = document.getElementById('us-reconnecting-banner');
        if (b) b.classList.remove('us-visible');
    };

    /* ── Wire up browser online/offline events ───────────────────────────── */
    ready(function () {
        window.addEventListener('offline', function () {
            usShowOffline();
            usToast('offline', 'Connection Lost', 'Please check your network. Answers are safe.', 0);
        });
        window.addEventListener('online', function () {
            usHideOffline();
            usHideReconnecting();
            usToast('success', 'Back Online', 'Connection restored successfully.', 3000);
        });
        if (!navigator.onLine) {
            usShowOffline();
        }
    });

    /* ═══════════════════════════════════════════════════════════════════════
       SESSION EXPIRED BANNER
       ═══════════════════════════════════════════════════════════════════════ */
    window.usShowSessionExpired = function (redirectUrl) {
        const safeUrl = safeRedirectUrl(redirectUrl || '/');
        let b = document.getElementById('us-session-expired-banner');
        if (!b) {
            b = document.createElement('div');
            b.id = 'us-session-expired-banner';
            b.className = 'us-banner us-visible';
            b.style.position = 'fixed';
            b.style.top = '0'; b.style.left = '0'; b.style.right = '0';
            b.style.zIndex = '99898';
            document.body.insertBefore(b, document.body.firstChild);
        }
        b.innerHTML =
            '<i class="fas fa-clock"></i>' +
            '<strong>Session Expired</strong>' +
            '<span style="font-weight:400;margin-left:4px;">— Your session has timed out. </span>' +
            '<a href="' + escHtml(safeUrl) + '" style="color:#fff;font-weight:700;margin-left:6px;text-decoration:underline;">Login again</a>';
        b.classList.add('us-visible');
    };

    /* ═══════════════════════════════════════════════════════════════════════
       FULLSCREEN OVERLAY (generic)
       ═══════════════════════════════════════════════════════════════════════ */
    /**
     * Show a reusable fullscreen overlay.
     * @param {object} opts { id, iconClass, iconColor, title, message, buttons:[{label,cls,onClick,onclick}] }
     */
    window.usShowOverlay = function (opts) {
        let overlay = document.getElementById(opts.id);
        if (!overlay) {
            overlay = document.createElement('div');
            overlay.id = opts.id;
            overlay.className = 'us-overlay';
            document.body.appendChild(overlay);
        }
        overlay.innerHTML =
            '<div class="us-overlay-box">' +
              '<div class="us-overlay-icon ' + escHtml(opts.iconColor || 'us-icon-info') + '">' +
                '<i class="fas ' + escHtml(opts.iconClass || 'fa-info-circle') + '"></i>' +
              '</div>' +
              '<h3>' + escHtml(opts.title) + '</h3>' +
              '<p>' + escHtml(opts.message || '') + '</p>' +
              '<div class="us-overlay-actions" style="display:flex;gap:10px;justify-content:center;flex-wrap:wrap;"></div>' +
            '</div>';
        const actionsEl = overlay.querySelector('.us-overlay-actions');
        (opts.buttons || []).forEach(function (btn) {
            const b = document.createElement('button');
            b.type = 'button';
            b.className = 'us-overlay-btn ' + (btn.cls || 'us-primary');
            b.textContent = btn.label || 'OK';
            if (typeof btn.onClick === 'function') {
                b.addEventListener('click', btn.onClick);
            } else if (typeof btn.onclick === 'string' && btn.onclick.trim()) {
                b.setAttribute('onclick', btn.onclick);
            }
            actionsEl.appendChild(b);
        });
        overlay.classList.add('us-visible');
        return overlay;
    };
    window.usHideOverlay = function (id) {
        const o = document.getElementById(id);
        if (o) o.classList.remove('us-visible');
    };

    /* ═══════════════════════════════════════════════════════════════════════
       TIMEOUT OVERLAY (Exam time's up)
       ═══════════════════════════════════════════════════════════════════════ */
    window.usShowTimeout = function (secondsBeforeSubmit, onComplete) {
        secondsBeforeSubmit = (typeof secondsBeforeSubmit === 'number' && !isNaN(secondsBeforeSubmit))
            ? Math.max(0, Math.floor(secondsBeforeSubmit))
            : 5;
        let overlay = document.getElementById('us-timeout-overlay');
        if (!overlay) {
            overlay = document.createElement('div');
            overlay.id = 'us-timeout-overlay';
            overlay.innerHTML =
                '<div class="us-timeout-countdown" id="us-timeout-num">' + secondsBeforeSubmit + '</div>' +
                '<div class="us-timeout-label">⏰ Time\'s Up!</div>' +
                '<div class="us-timeout-sub">Your exam is being submitted automatically...</div>';
            document.body.appendChild(overlay);
        }
        if (overlay._usTimer) {
            clearInterval(overlay._usTimer);
            overlay._usTimer = null;
        }
        overlay.classList.add('us-visible');
        let n = secondsBeforeSubmit;
        const numEl = document.getElementById('us-timeout-num');
        if (numEl) numEl.textContent = String(n);
        if (n <= 0) {
            if (typeof onComplete === 'function') onComplete();
            return;
        }
        overlay._usTimer = setInterval(function () {
            n--;
            if (numEl) numEl.textContent = String(Math.max(0, n));
            if (n <= 0) {
                clearInterval(overlay._usTimer);
                overlay._usTimer = null;
                if (typeof onComplete === 'function') onComplete();
            }
        }, 1000);
    };

    /* ═══════════════════════════════════════════════════════════════════════
       CONFIRMATION DIALOG
       ═══════════════════════════════════════════════════════════════════════ */
    /**
     * Show a custom confirm dialog.
     * @param {object} opts { title, message, confirmLabel, cancelLabel, type:'danger'|'primary', onConfirm, onCancel }
     */
    window.usConfirm = function (opts) {
        const type    = opts.type === 'primary' ? 'primary' : 'danger';
        const iconCls = type === 'danger' ? 'fa-exclamation-triangle us-icon-error'
                                          : 'fa-question-circle us-icon-info';
        const btnCls  = type === 'danger' ? 'us-confirm-danger' : 'us-confirm-ok';

        let overlay = document.getElementById('us-confirm-overlay');
        if (!overlay) {
            overlay = document.createElement('div');
            overlay.id = 'us-confirm-overlay';
            document.body.appendChild(overlay);
        }
        overlay.innerHTML =
            '<div class="us-confirm-box">' +
              '<div class="us-confirm-icon ' + iconCls + '">' +
                '<i class="fas ' + (type === 'danger' ? 'fa-exclamation-triangle' : 'fa-question-circle') + '"></i>' +
              '</div>' +
              '<div class="us-confirm-title">' + escHtml(opts.title) + '</div>' +
              '<div class="us-confirm-msg">' + escHtml(opts.message || '') + '</div>' +
              '<div class="us-confirm-actions">' +
                '<button type="button" class="us-confirm-btn us-cancel" id="us-confirm-cancel">' + escHtml(opts.cancelLabel || 'Cancel') + '</button>' +
                '<button type="button" class="us-confirm-btn ' + btnCls + '" id="us-confirm-ok">' + escHtml(opts.confirmLabel || 'Confirm') + '</button>' +
              '</div>' +
            '</div>';
        overlay.classList.add('us-visible');

        document.getElementById('us-confirm-cancel').onclick = function () {
            overlay.classList.remove('us-visible');
            if (typeof opts.onCancel === 'function') opts.onCancel();
        };
        document.getElementById('us-confirm-ok').onclick = function () {
            overlay.classList.remove('us-visible');
            if (typeof opts.onConfirm === 'function') opts.onConfirm();
        };
    };

    /* ═══════════════════════════════════════════════════════════════════════
       UNSAVED CHANGES BAR
       ═══════════════════════════════════════════════════════════════════════ */
    function ensureUnsavedBar() {
        let b = document.getElementById('us-unsaved-bar');
        if (!b) {
            b = document.createElement('div');
            b.id = 'us-unsaved-bar';
            b.innerHTML =
                '<span class="us-unsaved-dot"></span>' +
                '<i class="fas fa-save"></i>' +
                '<span id="us-unsaved-text">Unsaved changes — saving...</span>';
            document.body.appendChild(b);
        }
        return b;
    }
    window.usShowUnsaved = function (msg) {
        const b = ensureUnsavedBar();
        const t = document.getElementById('us-unsaved-text');
        if (t) t.textContent = msg || 'Unsaved changes — saving...';
        b.classList.add('us-visible');
    };
    window.usHideUnsaved = function () {
        const b = document.getElementById('us-unsaved-bar');
        if (b) b.classList.remove('us-visible');
    };

    /* ═══════════════════════════════════════════════════════════════════════
       PROGRESS BAR
       ═══════════════════════════════════════════════════════════════════════ */
    /**
     * Create or update a named progress bar inside a container.
     * @param {string} containerId  ID of the container element
     * @param {number|null} pct     0-100, or null for indeterminate
     * @param {string} label        Optional label text
     */
    window.usProgress = function (containerId, pct, label) {
        let container = document.getElementById(containerId);
        if (!container) return;
        let wrap = container.querySelector('.us-upload-wrap');
        if (!wrap) {
            wrap = document.createElement('div');
            wrap.className = 'us-upload-wrap';
            wrap.innerHTML =
                '<div class="us-upload-header">' +
                  '<span class="us-progress-label">Processing...</span>' +
                  '<span class="us-upload-pct">0%</span>' +
                '</div>' +
                '<div class="us-progress-bar-wrap">' +
                  '<div class="us-progress-bar-fill"></div>' +
                '</div>';
            container.innerHTML = '';
            container.appendChild(wrap);
        }
        const fill  = wrap.querySelector('.us-progress-bar-fill');
        const pctEl = wrap.querySelector('.us-upload-pct');
        const lblEl = wrap.querySelector('.us-progress-label');
        if (label && lblEl) lblEl.textContent = label;
        if (pct === null || pct === undefined) {
            fill.classList.add('us-indeterminate');
            fill.style.width = '';
            if (pctEl) pctEl.textContent = '...';
        } else {
            fill.classList.remove('us-indeterminate');
            fill.style.width = Math.min(100, pct) + '%';
            if (pctEl) pctEl.textContent = Math.min(100, Math.round(pct)) + '%';
        }
    };

    /* ═══════════════════════════════════════════════════════════════════════
       INLINE FIELD VALIDATION HELPERS
       ═══════════════════════════════════════════════════════════════════════ */
    /**
     * Mark a form field as valid/invalid with a message.
     * @param {HTMLElement|string} fieldOrId
     * @param {boolean} valid
     * @param {string}  message
     */
    window.usValidateField = function (fieldOrId, valid, message) {
        const el = typeof fieldOrId === 'string' ? document.getElementById(fieldOrId) : fieldOrId;
        if (!el) return;
        el.classList.remove('us-valid', 'us-invalid');
        el.classList.add(valid ? 'us-valid' : 'us-invalid');

        let msgEl = el.nextElementSibling;
        if (!msgEl || !msgEl.classList.contains('us-field-msg')) {
            msgEl = document.createElement('div');
            msgEl.className = 'us-field-msg';
            el.parentNode.insertBefore(msgEl, el.nextSibling);
        }
        msgEl.className = 'us-field-msg ' + (valid ? 'us-valid' : 'us-invalid');
        msgEl.innerHTML = '<i class="fas ' + (valid ? 'fa-check' : 'fa-times') + '"></i> ' + escHtml(message || '');
    };

    window.usClearField = function (fieldOrId) {
        const el = typeof fieldOrId === 'string' ? document.getElementById(fieldOrId) : fieldOrId;
        if (!el) return;
        el.classList.remove('us-valid', 'us-invalid');
        const msgEl = el.nextElementSibling;
        if (msgEl && msgEl.classList.contains('us-field-msg')) msgEl.textContent = '';
    };

    /* ═══════════════════════════════════════════════════════════════════════
       BUTTON LOADING STATE
       ═══════════════════════════════════════════════════════════════════════ */
    window.usBtnLoading = function (btnOrId, loading, originalText) {
        const btn = typeof btnOrId === 'string' ? document.getElementById(btnOrId) : btnOrId;
        if (!btn) return;
        if (loading) {
            if (!btn.classList.contains('us-btn-loading')) {
                btn._usOriginalText = btn.innerHTML;
            }
            btn.innerHTML = (originalText || '<i class="fas fa-circle-notch fa-spin"></i> Please wait...');
            btn.classList.add('us-btn-loading');
            btn.disabled = true;
        } else {
            btn.innerHTML = btn._usOriginalText || originalText || btn.innerHTML;
            btn.classList.remove('us-btn-loading');
            btn.disabled = false;
        }
    };

    /* ═══════════════════════════════════════════════════════════════════════
       INLINE ALERT CARD INJECTION
       ═══════════════════════════════════════════════════════════════════════ */
    /**
     * Insert an inline alert card before/after a target element or inside a container.
     * @param {string} containerId  Element ID to inject inside
     * @param {string} type         'error'|'warning'|'info'|'success'
     * @param {string} title        Bold heading
     * @param {string} message      Body text
     * @param {string} id           Optional element id for the card
     */
    window.usInlineAlert = function (containerId, type, title, message, id) {
        const container = document.getElementById(containerId);
        if (!container) return;
        const icons = { error:'fa-times-circle', warning:'fa-exclamation-triangle', info:'fa-info-circle', success:'fa-check-circle' };
        const safeType = icons[type] ? type : 'info';
        const div = document.createElement('div');
        if (id) div.id = id;
        div.className = 'us-alert-card us-ac-' + safeType;
        div.innerHTML =
            '<i class="fas ' + icons[safeType] + ' us-ac-icon"></i>' +
            '<div class="us-ac-body"><strong>' + escHtml(title) + '</strong>' + escHtml(message || '') + '</div>' +
            '<button type="button" onclick="this.closest(\'.us-alert-card\').remove()" style="background:none;border:none;cursor:pointer;color:inherit;opacity:0.6;font-size:1rem;padding:0 4px;margin-left:auto;">×</button>';
        container.insertBefore(div, container.firstChild);
        return div;
    };

    /* ═══════════════════════════════════════════════════════════════════════
       CONFETTI (Completion State)
       ═══════════════════════════════════════════════════════════════════════ */
    window.usConfetti = function (duration) {
        duration = duration || 2500;
        const colors = ['#059669','#1a237e','#d97706','#dc2626','#7c3aed','#0891b2','#f59e0b'];
        const wrap = document.createElement('div');
        wrap.className = 'us-confetti';
        document.body.appendChild(wrap);
        for (let i = 0; i < 60; i++) {
            const p = document.createElement('div');
            p.className = 'us-confetti-piece';
            p.style.left = Math.random() * 100 + 'vw';
            p.style.background = colors[Math.floor(Math.random() * colors.length)];
            p.style.animationDuration = (1.5 + Math.random() * 2) + 's';
            p.style.animationDelay    = (Math.random() * 1) + 's';
            p.style.width  = (6 + Math.random() * 8) + 'px';
            p.style.height = (10 + Math.random() * 10) + 'px';
            wrap.appendChild(p);
        }
        setTimeout(function () { wrap.remove(); }, duration + 1500);
    };

    /* ═══════════════════════════════════════════════════════════════════════
       PROCESSING CARD (Background Processing)
       ═══════════════════════════════════════════════════════════════════════ */
    /**
     * Show or hide a processing card inside a container.
     * @param {string} containerId
     * @param {boolean} show
     * @param {string} title
     * @param {string} subtitle
     * @param {string} id
     */
    window.usProcessing = function (containerId, show, title, subtitle, id) {
        const container = document.getElementById(containerId);
        if (!container) return;
        const existingId = id || ('us-proc-' + containerId);
        let card = document.getElementById(existingId);
        if (show) {
            if (!card) {
                card = document.createElement('div');
                card.id = existingId;
                card.className = 'us-processing-card';
                container.appendChild(card);
            }
            card.innerHTML =
                '<div class="us-processing-spinner"></div>' +
                '<div class="us-processing-text">' +
                  '<strong>' + escHtml(title || 'Processing...') + '</strong>' +
                  '<span>' + escHtml(subtitle || 'Please wait, do not close this page.') + '</span>' +
                '</div>';
        } else {
            if (card) card.remove();
        }
    };

    /* ═══════════════════════════════════════════════════════════════════════
       HEARTBEAT RECONNECT TRACKER (exam.js integration)
       Wraps the existing heartbeat to show offline/reconnecting UI states
       ═══════════════════════════════════════════════════════════════════════ */
    window._usHeartbeatFails = 0;
    window.usTrackHeartbeat  = function (success) {
        if (success) {
            if (window._usHeartbeatFails > 0) {
                window._usHeartbeatFails = 0;
                usHideOffline();
                usHideReconnecting();
                if (navigator.onLine) {
                    usToast('success', 'Connection Restored', 'Server sync resumed.', 2500);
                }
            }
        } else {
            window._usHeartbeatFails++;
            if (window._usHeartbeatFails === 1) {
                usShowReconnecting();
            } else if (window._usHeartbeatFails >= 3) {
                usHideReconnecting();
                if (!navigator.onLine) {
                    usShowOffline();
                } else {
                    usShowReconnecting();
                }
            }
        }
    };

    /* ═══════════════════════════════════════════════════════════════════════
       MAINTENANCE MODE HELPER
       ═══════════════════════════════════════════════════════════════════════ */
    window.usCheckMaintenance = function () {
        fetch('/api/maintenance_status')
            .then(function (r) { return r.json(); })
            .then(function (data) {
                if (data && data.maintenance) {
                    document.body.innerHTML =
                        '<div class="us-maintenance-wrap">' +
                          '<div class="us-maintenance-box">' +
                            '<div class="us-big-icon">🔧</div>' +
                            '<h2>Under Maintenance</h2>' +
                            '<p>' + escHtml(data.message || 'The system is temporarily under maintenance. Please try again shortly.') + '</p>' +
                            (data.eta ? '<div class="us-maintenance-eta">🕐 Expected back: ' + escHtml(data.eta) + '</div>' : '') +
                          '</div>' +
                        '</div>';
                }
            })
            .catch(function () { /* silently ignore */ });
    };

    /* ═══════════════════════════════════════════════════════════════════════
       EXPOSE ui_states namespace
       ═══════════════════════════════════════════════════════════════════════ */
    window.UIStates = {
        toast:          window.usToast,
        showOffline:    window.usShowOffline,
        hideOffline:    window.usHideOffline,
        showReconnecting: window.usShowReconnecting,
        hideReconnecting: window.usHideReconnecting,
        showSessionExpired: window.usShowSessionExpired,
        showOverlay:    window.usShowOverlay,
        hideOverlay:    window.usHideOverlay,
        showTimeout:    window.usShowTimeout,
        confirm:        window.usConfirm,
        showUnsaved:    window.usShowUnsaved,
        hideUnsaved:    window.usHideUnsaved,
        progress:       window.usProgress,
        validateField:  window.usValidateField,
        clearField:     window.usClearField,
        btnLoading:     window.usBtnLoading,
        inlineAlert:    window.usInlineAlert,
        confetti:       window.usConfetti,
        processing:     window.usProcessing,
        trackHeartbeat: window.usTrackHeartbeat
    };

    console.log('[ui_states.js] RRB CBT UI States library loaded ✓');

})();
