// ── EXAM LIFECYCLE, AUTOSAVE SEQUENCE & HEARTBEAT ──────────────────────────

let examClientSeq = 0;

let examHeartbeatTimer = null;

let isSessionInvalidated = false;

let _flushingOfflineQueue = false;



function getOfflineQueueKey() {

    const stuId = (window.EXAM_LIFECYCLE && window.EXAM_LIFECYCLE.studentId)

        || (typeof studentId !== 'undefined' && studentId)

        || 'current';

    return 'rrb_offline_answers_' + stuId;

}



function readOfflineQueue() {

    try {

        const raw = localStorage.getItem(getOfflineQueueKey());

        return raw ? JSON.parse(raw) : {};

    } catch (e) {

        return {};

    }

}



function writeOfflineQueue(q) {

    try {

        const keys = Object.keys(q || {});

        if (keys.length === 0) {

            localStorage.removeItem(getOfflineQueueKey());

        } else {

            localStorage.setItem(getOfflineQueueKey(), JSON.stringify(q));

        }

    } catch (e) {}

}



function queueOfflineAnswer(payload) {

    if (!payload || !payload.question_id) return;

    const q = readOfflineQueue();

    q[String(payload.question_id)] = payload;

    writeOfflineQueue(q);

}



function dequeueOfflineAnswerIfOlderOrEqual(questionId, seq) {

    if (!questionId) return;

    const q = readOfflineQueue();

    const k = String(questionId);

    if (q[k] && (q[k].client_seq || 0) <= (seq || 0)) {

        delete q[k];

        writeOfflineQueue(q);

    }

}



function getOfflineQueueCount() {

    return Object.keys(readOfflineQueue()).length;

}



async function flushOfflineAnswerQueue() {

    if (_flushingOfflineQueue || isSessionInvalidated || !navigator.onLine) return;

    const q = readOfflineQueue();

    const items = Object.values(q).sort((a, b) => (a.client_seq || 0) - (b.client_seq || 0));

    if (!items.length) {

        if (typeof usHideUnsaved === 'function') usHideUnsaved();

        return;

    }

    _flushingOfflineQueue = true;

    try {

        for (const item of items) {

            const token = (window.EXAM_LIFECYCLE && window.EXAM_LIFECYCLE.sessionToken) || item.session_token || '';

            const res = await fetch('/save_answer', {

                method: 'POST',

                headers: {

                    'Content-Type': 'application/json',

                    'X-Session-Token': token

                },

                body: JSON.stringify(Object.assign({}, item, { session_token: token }))

            });

            if (res.status === 409) {

                handleSessionInvalidated();

                break;

            }

            if (res.status === 401) {

                if (typeof usShowSessionExpired === 'function') usShowSessionExpired('/');

                break;

            }

            if (!res.ok) {

                throw new Error('HTTP ' + res.status);

            }

            await res.json();

            dequeueOfflineAnswerIfOlderOrEqual(item.question_id, item.client_seq);

        }

        if (getOfflineQueueCount() === 0 && typeof usHideUnsaved === 'function') {

            usHideUnsaved();

        }

    } catch (err) {

        console.warn('Offline queue flush paused:', err);

        if (typeof usShowUnsaved === 'function' && getOfflineQueueCount() > 0) {

            usShowUnsaved('⚠ Offline — ' + getOfflineQueueCount() + ' answer(s) queued locally');

        }

    } finally {

        _flushingOfflineQueue = false;

    }

}



window.addEventListener('online', () => {

    flushOfflineAnswerQueue();

});



function handleSessionInvalidated() {

    if (isSessionInvalidated) return;

    isSessionInvalidated = true;

    if (typeof timerInterval !== 'undefined' && timerInterval) clearInterval(timerInterval);

    if (examHeartbeatTimer) clearInterval(examHeartbeatTimer);

    const overlay = document.getElementById('sessionInvalidatedOverlay');

    if (overlay) overlay.style.display = 'flex';

}



function sendSaveAnswer(questionId, selectedOption) {

    if (isSessionInvalidated) return Promise.resolve();

    examClientSeq++;

    const token = (window.EXAM_LIFECYCLE && window.EXAM_LIFECYCLE.sessionToken) || '';

    const payload = {

        question_id: questionId,

        selected_option: (selectedOption !== undefined && selectedOption !== null) ? String(selectedOption) : '',

        client_seq: examClientSeq,

        current_index: (typeof currentIndex !== 'undefined') ? currentIndex : 0,

        marked_for_review: Array.from(typeof markedForReview !== 'undefined' ? markedForReview : []),

        session_token: token

    };



    if (typeof usShowUnsaved === 'function') {

        usShowUnsaved('Saving answer...');

    }



    if (!navigator.onLine) {

        queueOfflineAnswer(payload);

        if (typeof usShowUnsaved === 'function') {

            usShowUnsaved('⚠ No connection — ' + getOfflineQueueCount() + ' answer(s) saved locally');

        }

        return Promise.resolve({ status: 'queued_offline', seq: examClientSeq });

    }



    return fetch('/save_answer', {

        method: 'POST',

        headers: {

            'Content-Type': 'application/json',

            'X-Session-Token': token

        },

        body: JSON.stringify(payload)

    })

    .then(res => {

        if (res.status === 409) {

            handleSessionInvalidated();

            return null;

        }

        if (res.status === 401) {

            if (typeof usShowSessionExpired === 'function') usShowSessionExpired('/');

            return null;

        }

        if (!res.ok) {

            throw new Error('HTTP ' + res.status);

        }

        return res.json();

    })

    .then(data => {

        if (!data) return null;

        dequeueOfflineAnswerIfOlderOrEqual(questionId, payload.client_seq);

        if (getOfflineQueueCount() === 0) {

            if (typeof usHideUnsaved === 'function') usHideUnsaved();

        } else {

            flushOfflineAnswerQueue();

        }

        return data;

    })

    .catch(e => {

        console.warn("Save answer network warning, queued locally:", e);

        queueOfflineAnswer(payload);

        if (typeof usShowUnsaved === 'function') {

            usShowUnsaved('⚠ Connection issue — ' + getOfflineQueueCount() + ' answer(s) queued');

        }

    });

}



function startHeartbeatLoop() {

    if (examHeartbeatTimer) clearInterval(examHeartbeatTimer);

    examHeartbeatTimer = setInterval(() => {

        if (isSessionInvalidated) return;

        const token = (window.EXAM_LIFECYCLE && window.EXAM_LIFECYCLE.sessionToken) || '';

        const stuId = (window.EXAM_LIFECYCLE && window.EXAM_LIFECYCLE.studentId) || '';

        const payload = {

            student_id: stuId,

            session_token: token,

            current_index: (typeof currentIndex !== 'undefined') ? currentIndex : 0,

            client_seq: examClientSeq

        };

        fetch('/api/exam/heartbeat', {

            method: 'POST',

            headers: {

                'Content-Type': 'application/json',

                'X-Session-Token': token

            },

            body: JSON.stringify(payload)

        })

        .then(res => {

            if (res.status === 409) {

                handleSessionInvalidated();

                return null;

            }

            if (res.status === 401) {

                if (typeof timerInterval !== 'undefined' && timerInterval) clearInterval(timerInterval);

                if (examHeartbeatTimer) clearInterval(examHeartbeatTimer);

                if (typeof usShowSessionExpired === 'function') usShowSessionExpired('/');

                return null;

            }

            if (!res.ok) {

                throw new Error('Heartbeat HTTP ' + res.status);

            }

            return res.json();

        })

        .then(data => {

            if (!data) return;

            // ── UI States: heartbeat success ──

            if (typeof usTrackHeartbeat === 'function') usTrackHeartbeat(true);

            if (getOfflineQueueCount() > 0) flushOfflineAnswerQueue();

            if (data.status === 'submitted') {

                window.location.href = '/submitted';

                return;

            }

            if (data.pause_status === 'paused') {

                showLockedPauseScreen();

            } else if (data.pause_status === 'none' && window._studentPaused) {

                hideLockedPauseScreen();

            }

            if (typeof examDuration !== 'undefined' && data.remaining !== undefined && !window._studentPaused) {

                if (Math.abs(examDuration - data.remaining) > 5) {

                    examDuration = data.remaining;

                    updateTimerDisplay();

                }

            }

        })

        .catch(err => {

            // Disconnect: power cut, LAN cut, browser drop

            console.warn("Heartbeat disconnected:", err);

            // ── UI States: show reconnecting indicator ──

            if (typeof usTrackHeartbeat === 'function') usTrackHeartbeat(false);

        });

    }, 10000);

}



// Beacon sync on tab close / unload

window.addEventListener('beforeunload', () => {

    if (isSessionInvalidated) return;

    const token = (window.EXAM_LIFECYCLE && window.EXAM_LIFECYCLE.sessionToken) || '';

    const payload = JSON.stringify({

        session_token: token,

        current_index: (typeof currentIndex !== 'undefined') ? currentIndex : 0,

        marked_for_review: Array.from(typeof markedForReview !== 'undefined' ? markedForReview : []),

        client_seq: examClientSeq

    });

    if (navigator.sendBeacon) {

        navigator.sendBeacon('/api/exam/beacon_sync', new Blob([payload], { type: 'application/json' }));

    }

});



// Student Pause Request functions

function openStudentPauseModal() {

    const modal = document.getElementById('studentPauseModal');

    if (modal) modal.style.display = 'flex';

}



function closeStudentPauseModal() {

    const modal = document.getElementById('studentPauseModal');

    if (modal) modal.style.display = 'none';

}



function sendPauseRequest() {

    const reasonSelect = document.getElementById('pauseReasonSelect');

    const reason = reasonSelect ? reasonSelect.value : 'Personal';

    const btn = document.getElementById('btnSubmitPauseRequest');

    if (btn) btn.disabled = true;



    fetch('/api/exam/pause_request', {

        method: 'POST',

        headers: { 'Content-Type': 'application/json' },

        body: JSON.stringify({ reason: reason })

    })

    .then(r => r.json())

    .then(data => {

        closeStudentPauseModal();

        if (btn) btn.disabled = false;

        showToastNotification(data.message || 'Pause request sent to proctor.', data.status === 'success' ? 'info' : 'warning');

        if (data.status === 'success') {

            const pauseBtn = document.getElementById('btnStudentPause');

            if (pauseBtn) {

                pauseBtn.innerHTML = '<i class="fas fa-clock"></i> <span class="pause-btn-text">Pause Pending...</span>';

                pauseBtn.disabled = true;

            }

        }

    })

    .catch(err => {

        if (btn) btn.disabled = false;

        alert('Could not submit pause request. Please try again.');

    });

}



function showLockedPauseScreen() {

    window._studentPaused = true;

    const overlay = document.getElementById('lockedPauseOverlay');

    if (overlay) overlay.style.display = 'flex';

}



function hideLockedPauseScreen() {

    window._studentPaused = false;

    const overlay = document.getElementById('lockedPauseOverlay');

    if (overlay) overlay.style.display = 'none';

    const pauseBtn = document.getElementById('btnStudentPause');

    if (pauseBtn) {

        pauseBtn.innerHTML = '<i class="fas fa-pause-circle"></i> <span class="pause-btn-text">Pause</span>';

        pauseBtn.disabled = false;

    }

    if (typeof startTimer === 'function') startTimer();

}









// ── ESCAPE HTML HELPER ────────────────────────────────────────────────────────



function escapeHtml(str) {



    if (str === null || str === undefined) return '';



    return String(str)



        .replace(/&/g, '&amp;')



        .replace(/</g, '&lt;')



        .replace(/>/g, '&gt;')



        .replace(/"/g, '&quot;')



        .replace(/'/g, '&#039;');



}



window.escapeHtml = escapeHtml;







// ── NORMALIZED QUESTION TYPE HELPER ───────────────────────────────────────────



function getNormalizedQuestionType(q) {



    if (!q) return 'mcq';



    const raw = q.question_type || q.type || 'mcq';



    const s = String(raw).trim().toLowerCase().replace(/[\s\-_]+/g, '_');



    if (s.includes('true') || s.includes('false') || s === 'tf') return 'true_false';



    if (s.includes('blank') || s.includes('fill')) return 'fill_blank';



    if (s.includes('word') || s.includes('short') || s === 'one_word') return 'one_word';



    return 'mcq';



}



window.getNormalizedQuestionType = getNormalizedQuestionType;







// ── BLANK DETECTION & FORMATTING HELPERS ──────────────────────────────────────



function extractBlankPlaceholders(text) {



    if (!text) return [1];



    // 1. Double curly braces: {{1}}, {{2}}



    const dMatches = [...text.matchAll(/\{\{(\d+)\}\}/g)];



    if (dMatches && dMatches.length > 0) {



        return dMatches.map(m => parseInt(m[1], 10));



    }



    // 2. Single curly braces: {1}, {2}



    const sMatches = [...text.matchAll(/\{(\d+)\}/g)];



    if (sMatches && sMatches.length > 0) {



        return sMatches.map(m => parseInt(m[1], 10));



    }



    // 3. Underscore sequences: ___



    const uMatches = text.match(/_{3,}/g);



    if (uMatches && uMatches.length > 0) {



        return uMatches.map((_, i) => i + 1);



    }



    return [1];



}







function formatFillBlankQuestionText(text) {



    if (!text) return '';



    let formatted = text;



    // Replace {{n}} or {n} in a single pass without inserting raw braces



    formatted = formatted.replace(/\{{1,2}(\d+)\}{1,2}/g, (m, g1) => `<span class="exam-blank-pill">Blank [ ${g1} ]</span>`);



    // Replace underscores ___ with sequential badges



    let idx = 1;



    formatted = formatted.replace(/_{3,}/g, () => `<span class="exam-blank-pill">Blank [ ${idx++} ]</span>`);



    return formatted;



}







// ── TYPED QUESTION ANSWER HELPERS ─────────────────────────────────────────────



let _typedDebounceTimers = {};







function isAnswerGiven(val) {



    if (val === undefined || val === null || val === '') return false;



    if (typeof val === 'string' && val.startsWith('[') && val.endsWith(']')) {



        try {



            const arr = JSON.parse(val);



            if (Array.isArray(arr)) {



                return arr.some(x => x && String(x).trim() !== '');



            }



        } catch(e) {}



    }



    return String(val).trim() !== '';



}



window.isAnswerGiven = isAnswerGiven;







function selectTypedAnswer(qIndex, val, keepMarked = false) {



    responses[qIndex] = val;



    if (!keepMarked) {



        markedForReview.delete(qIndex);



    }



    refreshQuestionStatus(qIndex);



    updatePaletteButton(qIndex);







    if (questions && questions[qIndex] && questions[qIndex].id) {



        sendSaveAnswer(questions[qIndex].id, val);



    }



}







function handleTypedInputChanged(qIndex, val) {



    responses[qIndex] = val;



    refreshQuestionStatus(qIndex);



    updatePaletteButton(qIndex);







    clearTimeout(_typedDebounceTimers[qIndex]);



    _typedDebounceTimers[qIndex] = setTimeout(() => {



        selectTypedAnswer(qIndex, val, markedForReview.has(qIndex));



    }, 600);



}







function handleFillBlankChanged(qIndex) {



    const inputs = document.querySelectorAll(`.fill-blank-input-${qIndex}`);



    const answers = Array.from(inputs).map(inp => inp.value.trim());



    const jsonStr = JSON.stringify(answers);







    responses[qIndex] = jsonStr;



    refreshQuestionStatus(qIndex);



    updatePaletteButton(qIndex);







    clearTimeout(_typedDebounceTimers[qIndex]);



    _typedDebounceTimers[qIndex] = setTimeout(() => {



        selectTypedAnswer(qIndex, jsonStr, markedForReview.has(qIndex));



    }, 600);



}







function onBlankEnterKey(qIndex, blankIdx, totalBlanks) {



    if (blankIdx < totalBlanks - 1) {



        const nextInput = document.querySelector(`.fill-blank-input-${qIndex}[data-index="${blankIdx + 1}"]`);



        if (nextInput) {



            nextInput.focus();



            return;



        }



    }



    saveCurrentAndNext();



}







function flushCurrentTypedAnswer(keepMarked = false) {



    if (typeof currentIndex === 'undefined' || !questions || !questions[currentIndex]) return;



    const q = questions[currentIndex];



    const qType = getNormalizedQuestionType(q);







    clearTimeout(_typedDebounceTimers[currentIndex]);







    if (qType === 'one_word') {



        const inp = document.getElementById(`typedInput_${currentIndex}`) || document.querySelector('.exam-typed-text-box');



        if (inp) {



            const val = inp.value.trim();



            selectTypedAnswer(currentIndex, val, keepMarked);



        }



    } else if (qType === 'fill_blank') {



        const inputs = document.querySelectorAll(`.fill-blank-input-${currentIndex}`);



        if (inputs && inputs.length > 0) {



            const answers = Array.from(inputs).map(inp => inp.value.trim());



            selectTypedAnswer(currentIndex, JSON.stringify(answers), keepMarked);



        }



    } else if (qType === 'true_false') {



        const selectedRadio = document.querySelector('input[name="option"]:checked');



        if (selectedRadio) {



            selectTypedAnswer(currentIndex, selectedRadio.value, keepMarked);



        }



    }



}











// ================================================================



// IN-SCREEN TOAST NOTIFICATIONS (No Fullscreen Exit / No Window Blur)



// ================================================================



function showToastNotification(message, type = 'info') {



    let container = document.getElementById('examToastContainer');



    if (!container) {



        container = document.createElement('div');



        container.id = 'examToastContainer';



        container.style.cssText = `



            position: fixed;



            top: 60px;



            left: 50%;



            transform: translateX(-50%);



            z-index: 999999;



            display: flex;



            flex-direction: column;



            align-items: center;



            gap: 8px;



            pointer-events: none;



        `;



        document.body.appendChild(container);



    }







    const toast = document.createElement('div');



    toast.style.cssText = `



        background: ${type === 'warning' ? '#be123c' : 'linear-gradient(135deg, #0f172a, #1e293b)'};



        color: #ffffff;



        padding: 10px 22px;



        border-radius: 30px;



        font-size: 0.88rem;



        font-weight: 600;



        box-shadow: 0 10px 30px rgba(0,0,0,0.35);



        display: flex;



        align-items: center;



        gap: 8px;



        border: 1px solid rgba(255,255,255,0.2);



        pointer-events: auto;



    `;



    toast.innerHTML = message;



    container.appendChild(toast);







    setTimeout(() => {



        toast.style.opacity = '0';



        toast.style.transition = 'opacity 0.4s ease';



        setTimeout(() => toast.remove(), 400);



    }, 3500);



}







// ========================================



// COMPREHENSIVE COPY/PASTE PREVENTION



// ========================================







// Disable right-click context menu



document.addEventListener('contextmenu', e => e.preventDefault());







// Disable text selection



document.addEventListener('selectstart', e => e.preventDefault());



document.addEventListener('mousedown', e => {



    if (e.detail > 1) {  // Prevent double/triple click selection



        e.preventDefault();



    }



});







// Disable all copy/cut/paste keyboard shortcuts



document.addEventListener('keydown', function(e) {



    // Prevent F12, Ctrl+Shift+I, Ctrl+U (dev tools)



    if (e.key === 'F12' || 



        (e.ctrlKey && e.shiftKey && e.key === 'I') || 



        (e.ctrlKey && e.key === 'U')) {



        e.preventDefault();



        return false;



    }



    



    // Prevent Ctrl+C, Ctrl+X, Ctrl+V, Ctrl+A (copy/cut/paste/select all)



    if (e.ctrlKey && (e.key === 'c' || e.key === 'C' ||



                      e.key === 'x' || e.key === 'X' ||



                      e.key === 'v' || e.key === 'V' ||



                      e.key === 'a' || e.key === 'A')) {



        e.preventDefault();



        return false;



    }



    



    // Prevent Cmd+C, Cmd+X, Cmd+V on Mac



    if (e.metaKey && (e.key === 'c' || e.key === 'C' ||



                      e.key === 'x' || e.key === 'X' ||



                      e.key === 'v' || e.key === 'V')) {



        e.preventDefault();



        return false;



    }



});







// Disable copy/cut/paste events



document.addEventListener('copy', e => {



    e.preventDefault();



    return false;



});



document.addEventListener('cut', e => {



    e.preventDefault();



    return false;



});



document.addEventListener('paste', e => {



    e.preventDefault();



    return false;



});







// Disable drag events



document.addEventListener('dragstart', e => e.preventDefault());







// Add CSS to prevent text selection



const style = document.createElement('style');



style.textContent = `



    * {



        -webkit-user-select: none !important;



        -moz-user-select: none !important;



        -ms-user-select: none !important;



        user-select: none !important;



    }



    input, textarea {



        -webkit-user-select: text !important;



        -moz-user-select: text !important;



        -ms-user-select: text !important;



        user-select: text !important;



    }



`;



document.head.appendChild(style);







// ========================================



// END COPY/PASTE PREVENTION



// ========================================











// Detect mobile device (strictly mobile UAs, excluding touchscreen Windows PCs/laptops)



function isMobileDevice() {



    const ua = navigator.userAgent || '';



    return /Android|webOS|iPhone|iPod|BlackBerry|IEMobile|Opera Mini/i.test(ua);



}







const isMobile = isMobileDevice();



let fullscreenEnabled = false;







// ── GLOBAL TAB SWITCH & FULLSCREEN SECURITY MONITOR ──────────────────────────



// Reset stale submission state for fresh/reattempted exam sessions



sessionStorage.removeItem('examSubmitted');



sessionStorage.removeItem('submitted');



let _submittingTriggered = false;



window._isSubmittingModalOpen = false;







function triggerAutoSubmit(reason) {



    if (_submittingTriggered) return;



    if (sessionStorage.getItem('examSubmitted')) return;



    if (window._isSubmittingModalOpen) return;







    _submittingTriggered = true;



    console.warn('Security violation auto-submit:', reason);



    silentSubmit(reason, true);



}







// Global Tab Switch Protection with Warning Counter (Desktop & Mobile)
let _tabSwitchCount = 0;
const MAX_TAB_SWITCH_WARNINGS = 2; // 2 warnings allowed, auto-submits on 3rd violation

function showTabSwitchWarningModal(currentCount, maxAllowed) {
    let oldModal = document.getElementById('tabSwitchWarningModal');
    if (oldModal) oldModal.remove();

    const remainingWarnings = maxAllowed - currentCount + 1;
    const modal = document.createElement('div');
    modal.id = 'tabSwitchWarningModal';
    modal.style.cssText = `
        position: fixed; top: 0; left: 0; width: 100vw; height: 100vh;
        background: rgba(15, 23, 42, 0.85); z-index: 999999;
        display: flex; align-items: center; justify-content: center;
        font-family: 'Poppins', sans-serif; backdrop-filter: blur(4px);
    `;
    modal.innerHTML = `
        <div style="background: #ffffff; border-radius: 16px; padding: 28px 24px; max-width: 440px; width: 90%; text-align: center; box-shadow: 0 20px 40px rgba(0,0,0,0.3); border-top: 5px solid #ef4444;">
            <div style="font-size: 2.8rem; margin-bottom: 10px;">⚠️</div>
            <h3 style="color: #1e293b; font-size: 1.25rem; margin-bottom: 8px; font-weight: 700;">Security Warning: Tab Switch Detected</h3>
            <p style="color: #64748b; font-size: 0.9rem; line-height: 1.5; margin-bottom: 16px;">
                You navigated away or switched windows during the exam.
                <br><strong style="color: #dc2626;">Warning ${currentCount} of ${maxAllowed}.</strong>
                ${remainingWarnings > 0 ? `<br>You have <strong>${remainingWarnings}</strong> more warning before your exam is automatically submitted.` : '<br>Final warning! Any further navigation will submit your exam.'}
            </p>
            <button id="resumeTabBtn" style="background: linear-gradient(135deg, #10b981 0%, #059669 100%); color: #ffffff; border: none; padding: 10px 24px; border-radius: 8px; font-size: 0.95rem; font-weight: 600; cursor: pointer; box-shadow: 0 4px 12px rgba(16, 185, 129, 0.3);">
                I Understand &amp; Resume Test
            </button>
        </div>
    `;
    document.body.appendChild(modal);

    document.getElementById('resumeTabBtn').addEventListener('click', function() {
        modal.remove();
    });
}

function handleTabSwitchViolation() {
    if (_submittingTriggered) return;
    if (sessionStorage.getItem('examSubmitted')) return;
    if (window._isSubmittingModalOpen || window._isSubmittingOverlayOpen) return;

    _tabSwitchCount++;
    if (_tabSwitchCount > MAX_TAB_SWITCH_WARNINGS) {
        let oldModal = document.getElementById('tabSwitchWarningModal');
        if (oldModal) oldModal.remove();
        triggerAutoSubmit('tab_switch');
    } else {
        showTabSwitchWarningModal(_tabSwitchCount, MAX_TAB_SWITCH_WARNINGS);
    }
}

// Track actual tab switch / minimize via visibilitychange
document.addEventListener('visibilitychange', () => {
    if (document.hidden || document.visibilityState === 'hidden') {
        // Send state beacon immediately with session_token and marked_for_review
        if (navigator.sendBeacon && !isSessionInvalidated) {
            try {
                const token = (window.EXAM_LIFECYCLE && window.EXAM_LIFECYCLE.sessionToken) || '';
                const stuId = (window.EXAM_LIFECYCLE && window.EXAM_LIFECYCLE.studentId)
                    || (typeof studentId !== 'undefined' ? studentId : null);
                const payload = JSON.stringify({
                    student_id: stuId,
                    session_token: token,
                    current_index: (typeof currentIndex !== 'undefined' ? currentIndex : 0),
                    marked_for_review: Array.from(typeof markedForReview !== 'undefined' ? markedForReview : []),
                    client_seq: (typeof examClientSeq !== 'undefined' ? examClientSeq : 0)
                });
                navigator.sendBeacon('/api/exam/beacon_sync', new Blob([payload], { type: 'application/json' }));
            } catch(e) {}
        }
        handleTabSwitchViolation();
    }
});







// Fullscreen exit monitor for desktop devices



if (!isMobile) {



    function requestFullscreen() {



        const elem = document.documentElement;



        if      (elem.requestFullscreen)       elem.requestFullscreen();



        else if (elem.webkitRequestFullscreen) elem.webkitRequestFullscreen();



        else if (elem.msRequestFullscreen)     elem.msRequestFullscreen();



    }







    function isInFullscreen() {



        return !!(document.fullscreenElement   ||



                  document.webkitFullscreenElement ||



                  document.mozFullScreenElement    ||



                  document.msFullscreenElement);



    }







    function enterFullscreen() {



        requestFullscreen();



        setTimeout(() => {



            if (!isInFullscreen()) {



                showFullscreenPrompt(true);



            } else {



                fullscreenEnabled = true;



            }



        }, 500);



    }







    function showFullscreenPrompt(isInitial) {



        if (document.getElementById('fullscreenPrompt')) return;



        const div   = document.createElement('div');



        div.id      = 'fullscreenPrompt';



        div.style.cssText = `



            position:fixed;top:0;left:0;width:100%;height:100%;



            background:rgba(0,0,0,0.88);z-index:99999;



            display:flex;align-items:center;justify-content:center;`;



        div.innerHTML = `



            <div style="background:white;padding:36px 40px;border-radius:18px;



                        box-shadow:0 20px 60px rgba(0,0,0,0.5);text-align:center;max-width:420px;">



                <div style="font-size:2.5rem;margin-bottom:12px;">⚠️</div>



                <h3 style="color:#b71c1c;margin-bottom:10px;">Fullscreen Required</h3>



                <p style="color:#555;margin-bottom:20px;line-height:1.6;">



                    This exam must be taken in fullscreen mode to continue.



                </p>



                <button id="fsBtnRe" style="background:#1b5e20;color:white;border:none;



                        padding:12px 28px;border-radius:30px;font-size:1rem;cursor:pointer;



                        display:inline-flex;align-items:center;gap:8px;">



                    ⛶ Enter Fullscreen



                </button>



            </div>`;



        document.body.appendChild(div);



        document.getElementById('fsBtnRe').addEventListener('click', () => {



            requestFullscreen();



            setTimeout(() => {



                if (isInFullscreen()) {



                    fullscreenEnabled = true;



                    const p = document.getElementById('fullscreenPrompt');



                    if (p) p.remove();



                }



            }, 400);



        });



    }







    function exitHandler() {



        if (isInFullscreen()) {



            const p = document.getElementById('fullscreenPrompt');



            if (p) p.remove();



            return;



        }







        if (!isInFullscreen() && !sessionStorage.getItem('examSubmitted') && !window._isSubmittingModalOpen) {



            triggerAutoSubmit('fullscreen_exit');



        }



    }







    enterFullscreen();







    document.addEventListener('fullscreenchange',       exitHandler);



    document.addEventListener('webkitfullscreenchange', exitHandler);



    document.addEventListener('mozfullscreenchange',    exitHandler);



    document.addEventListener('MSFullscreenChange',     exitHandler);



} else {



    console.log('Mobile device detected – fullscreen not enforced.');



}







// Global variables



let questions = [];



let currentIndex = 0;



let responses = {};



let markedForReview = new Set();



let visited = new Set();



let timerInterval;



let examDuration = 0;







// Mobile palette elements



let desktopGrid, mobileGrid;



let paletteToggleBtn, paletteOverlay, mobilePalette, closePaletteBtn;







function initMobilePalette() {



    paletteToggleBtn = document.getElementById('paletteToggleBtn');



    paletteOverlay = document.getElementById('paletteOverlay');



    mobilePalette = document.getElementById('mobilePalette');



    closePaletteBtn = document.getElementById('closePaletteBtn');







    if (paletteToggleBtn) {



        paletteToggleBtn.addEventListener('click', function() {



            paletteOverlay.classList.add('active');



            mobilePalette.classList.add('active');



        });



    }



    if (closePaletteBtn) {



        closePaletteBtn.addEventListener('click', function() {



            paletteOverlay.classList.remove('active');



            mobilePalette.classList.remove('active');



        });



    }



    if (paletteOverlay) {



        paletteOverlay.addEventListener('click', function() {



            paletteOverlay.classList.remove('active');



            mobilePalette.classList.remove('active');



        });



    }



}







// Fetch questions and initialize



fetch('/get_questions')



    .then(res => res.json())



    .then(data => {



        questions = data;



        window.questions = questions;   // expose for combined tab JS



        if (questions.length === 0) {



            alert('No questions available for this subject/class.');



            window.location.href = '/';



            return;



        }



                questions.forEach((q, idx) => {
            if (isAnswerGiven(q.selected)) {
                responses[idx] = q.selected;
                visited.add(idx);
            }
        });



        const totalHeader = document.getElementById('questionTotalHeader');



        const totalPanel = document.getElementById('questionTotalPanel');



        if (totalHeader) totalHeader.textContent = questions.length;



        if (totalPanel) totalPanel.textContent = questions.length;



        initMobilePalette();



        renderPalette();



        // Restore state if resuming attempt

        let initQIndex = 0;

        if (window.EXAM_LIFECYCLE) {

            if (window.EXAM_LIFECYCLE.initialMarkedReview && Array.isArray(window.EXAM_LIFECYCLE.initialMarkedReview)) {

                window.EXAM_LIFECYCLE.initialMarkedReview.forEach(idx => markedForReview.add(idx));

            }

            if (typeof window.EXAM_LIFECYCLE.initialIndex === 'number' && window.EXAM_LIFECYCLE.initialIndex < questions.length && window.EXAM_LIFECYCLE.initialIndex >= 0) {

                initQIndex = window.EXAM_LIFECYCLE.initialIndex;

            }

                        if (window.EXAM_LIFECYCLE.pauseStatus === 'paused') {
                showLockedPauseScreen();
            }
        }
        // Ensure all palette indicators immediately reflect saved answers as green
        questions.forEach((q, idx) => updatePaletteButton(idx));
        loadQuestion(initQIndex);



        startTimer();



        startHeartbeatLoop();



        questions.forEach((_, i) => updatePaletteButton(i));



        // Trigger combined-test tab init if applicable



        if (typeof window.initExam === 'function') window.initExam();



    });







let isExamPaused = false;



let pauseBanner = null;







function setExamPaused(paused, message) {



    isExamPaused = paused;



    const submitBtn = document.getElementById('submitBtn');



    if (paused) {



        if (!pauseBanner) {



            pauseBanner = document.createElement('div');



            pauseBanner.id = 'examPausedBanner';



            pauseBanner.style.cssText = `



                position: fixed;



                top: 0;



                left: 0;



                right: 0;



                background: linear-gradient(90deg, #b45309, #d97706);



                color: #ffffff;



                text-align: center;



                padding: 12px 20px;



                font-size: 0.95rem;



                font-weight: 700;



                z-index: 9999999;



                box-shadow: 0 4px 20px rgba(0,0,0,0.3);



                display: flex;



                align-items: center;



                justify-content: center;



                gap: 10px;



                letter-spacing: 0.02em;



            `;



            pauseBanner.innerHTML = `<i class="fas fa-pause-circle" style="font-size:1.3rem;"></i> <span>${message || 'EXAM PAUSED BY SUPERVISOR — Countdown timer is temporarily frozen. Please wait.'}</span>`;



            document.body.appendChild(pauseBanner);



        } else {



            pauseBanner.style.display = 'flex';



        }



        if (submitBtn) {



            submitBtn.disabled = true;



            submitBtn.style.opacity = '0.5';



            submitBtn.style.cursor = 'not-allowed';



        }



        const timerSpan = document.querySelector('#timer .timer-time');



        if (timerSpan) timerSpan.style.color = '#f59e0b';



    } else {



        if (pauseBanner) {



            pauseBanner.style.display = 'none';



        }



        if (submitBtn) {



            submitBtn.disabled = false;



            submitBtn.style.opacity = '1';



            submitBtn.style.cursor = 'pointer';



        }



        const timerSpan = document.querySelector('#timer .timer-time');



        if (timerSpan) timerSpan.style.color = '';



    }



}







function startTimer() {



    fetch('/get_exam_time')



        .then(res => res.json())



        .then(data => {



            if (data.force_submitted) {



                sessionStorage.setItem('examSubmitted', 'true');



                clearInterval(timerInterval);



                clearInterval(statusPollInterval);



                window.location.href = '/submitted';



                return;



            }



            examDuration = data.remaining;



            if (data.paused) {



                setExamPaused(true, data.message);



            } else {



                setExamPaused(false);



            }



            if (examDuration <= 0 && !data.paused) {

                if (typeof usShowTimeout === 'function') {
                    usShowTimeout(5, function() { silentSubmit('timeout', true); });
                } else {
                    alert('Time is up! Your exam will be submitted now.');
                    silentSubmit('timeout', true);
                }

                return;

            }



            updateTimerDisplay();



            if (timerInterval) clearInterval(timerInterval);



            timerInterval = setInterval(() => {



                if (!isExamPaused) {



                    examDuration--;



                    updateTimerDisplay();



                    if (examDuration <= 0) {

                        clearInterval(timerInterval);

                        if (typeof usShowTimeout === 'function') {
                            usShowTimeout(5, function() { silentSubmit('timeout', true); });
                        } else {
                            alert('Time is up! Your exam will be submitted now.');
                            silentSubmit('timeout', true);
                        }

                    }



                }



            }, 1000);



        });



}







// Poll status every 4s to detect admin/teacher forced submission or pause



let statusPollInterval = setInterval(() => {



    if (sessionStorage.getItem('examSubmitted')) {



        clearInterval(statusPollInterval);



        return;



    }



    fetch('/check_exam_status')



        .then(r => r.json())



        .then(data => {



            if (data.force_submitted) {



                clearInterval(timerInterval);



                clearInterval(statusPollInterval);



                sessionStorage.setItem('examSubmitted', 'true');



                if (data.end_message) {



                    alert(data.end_message);



                }



                window.location.href = '/submitted';



            } else if (data.paused) {



                setExamPaused(true, data.message || 'Exam is paused by proctor.');



            } else if (isExamPaused && !data.paused) {



                setExamPaused(false);



                fetch('/get_exam_time')



                    .then(res => res.json())



                    .then(tData => {



                        if (tData.remaining !== undefined) {



                            examDuration = tData.remaining;



                            updateTimerDisplay();



                        }



                    })



                    .catch(() => {});



            }



        })



        .catch(() => {});



}, 4000);







function updateTimerDisplay() {



    const mins = Math.floor(examDuration / 60);



    const secs = examDuration % 60;



    const timerSpan = document.querySelector('#timer .timer-time');



    if (timerSpan) {



        timerSpan.textContent = `${mins.toString().padStart(2, '0')}:${secs.toString().padStart(2, '0')}`;

        // ── UI States: timer color classes ──
        timerSpan.classList.remove('us-timer-warning', 'us-timer-critical');
        if (examDuration <= 60) {
            timerSpan.classList.add('us-timer-critical');
        } else if (examDuration <= 300) {
            timerSpan.classList.add('us-timer-warning');
        }

    }



}







function renderPalette() {



    desktopGrid = document.getElementById('paletteGrid');



    mobileGrid = document.getElementById('mobilePaletteGrid');



    



    if (desktopGrid) desktopGrid.innerHTML = '';



    if (mobileGrid) mobileGrid.innerHTML = '';



    



    questions.forEach((q, idx) => {



        if (desktopGrid) {



            const btn = document.createElement('div');



            btn.className = 'palette-btn';



            btn.textContent = idx + 1;



            btn.addEventListener('click', () => {



                flushCurrentTypedAnswer(markedForReview.has(currentIndex));



                loadQuestion(idx);



                if (paletteOverlay) paletteOverlay.classList.remove('active');



                if (mobilePalette) mobilePalette.classList.remove('active');



            });



            desktopGrid.appendChild(btn);



            q.btnRef = btn;



        }



        



        if (mobileGrid) {



            const mBtn = document.createElement('div');



            mBtn.className = 'palette-btn';



            mBtn.textContent = idx + 1;



            mBtn.addEventListener('click', () => {



                flushCurrentTypedAnswer(markedForReview.has(currentIndex));



                loadQuestion(idx);



                if (paletteOverlay) paletteOverlay.classList.remove('active');



                if (mobilePalette) mobilePalette.classList.remove('active');



            });



            mobileGrid.appendChild(mBtn);



            q.mobileBtnRef = mBtn;



        }



        



        updatePaletteButton(idx);



    });



}







function updatePaletteButton(index) {



    const q = questions[index];



    if (!q) return;



    



    const btn = q.btnRef;



    const mBtn = q.mobileBtnRef;



    



        function updateBtn(b) {
        if (!b) return;
        b.classList.remove('not-visited', 'not-answered', 'answered', 'marked');
        const hasAns = isAnswerGiven(responses[index]);
        const isMarked = markedForReview.has(index);

        if (isMarked) {
            b.classList.add('marked');
        } else if (hasAns) {
            b.classList.add('answered');
        } else if (visited.has(index)) {
            b.classList.add('not-answered');
        } else {
            b.classList.add('not-visited');
        }
    }



    



    updateBtn(btn);



    updateBtn(mBtn);



}







function refreshQuestionStatus(index) {



    const hasAns = isAnswerGiven(responses[index]);



    const isMarked = markedForReview.has(index);



    let status = 'Not Answered';



    if (isMarked && hasAns) {



        status = (window.I18N && window.I18N.marked) ? (window.I18N.answered + ' & ' + window.I18N.marked) : 'Answered & Marked for Review';



    } else if (isMarked) {



        status = (window.I18N && window.I18N.marked) || 'Marked for Review';



    } else if (hasAns) {



        status = (window.I18N && window.I18N.answered) || 'Answered';



    } else {



        status = (window.I18N && window.I18N.notAnswered) || 'Not Answered';



    }



    const statusEl = document.getElementById('currentStatus');



    if (statusEl) statusEl.textContent = status;



}







function refreshQuestionCounters(index) {



    const headerNumber = document.getElementById('questionNumberHeader');



    const panelNumber = document.getElementById('questionNumberPanel');



    if (headerNumber) headerNumber.textContent = (index + 1).toString();



    if (panelNumber) panelNumber.textContent = (index + 1).toString();



}







// ── Language Subject Non-Translation Helpers ─────────────────────────────────



// English, Hindi, and any other language subjects MUST NEVER be translated.



function isLanguageSubject(subj) {



    if (!subj) return false;



    const s = subj.toString().trim().toLowerCase();



    const languageKeywords = [



        'english', 'अंग्रेजी', 'अंग्रेज़ी',



        'hindi', 'हिन्दी', 'हिंदी',



        'sanskrit', 'संस्कृत',



        'urdu', 'उर्दू',



        'french', 'français',



        'german', 'deutsch',



        'spanish', 'español',



        'bengali', 'bangla', 'বাংলা',



        'marathi', 'मराठी',



        'gujarati', 'ગુજરાતી',



        'tamil', 'தமிழ்',



        'telugu', 'తెలుగు',



        'kannada', 'ಕನ್ನಡ',



        'malayalam', 'മലയാളം',



        'punjabi', 'ਪੰਜਾਬੀ',



        'odia', 'oriya', 'ଓଡ଼ିଆ',



        'assamese', 'অসমীয়া',



        'maithili', 'मैथिली',



        'kashmiri', 'कॉशुर',



        'nepali', 'नेपाली',



        'konkani', 'कोंकणी',



        'sindhi', 'سنڌي',



        'manipuri', 'meitei',



        'arabic', 'عربي',



        'persian', 'فارسی',



        'russian', 'русский',



        'japanese', '日本語',



        'chinese', 'mandarin', '中文',



        'korean', '한국어',



        'latin',



        'language', 'literature', 'vyakaran', 'sahitya', 'grammar', 'bhasha'



    ];



    return languageKeywords.some(kw => s.includes(kw));



}







function getQuestionSubject(q) {



    if (!q) return window.studentSubject || '';



    if (q.subject && q.subject.trim()) return q.subject.trim();



    if (window.msSectionMap && q.section_id && window.msSectionMap[q.section_id] && window.msSectionMap[q.section_id].subject) {



        return window.msSectionMap[q.section_id].subject.trim();



    }



    return window.studentSubject || '';



}







function loadQuestion(index) {



    currentIndex = index;



    visited.add(index);



    const q = questions[index];







    refreshQuestionCounters(index);



    refreshQuestionStatus(index);







    // Update Previous button state (disabled on Question 1)



    const prevBtnEl = document.getElementById('prevBtn');



    if (prevBtnEl) {



        prevBtnEl.disabled = (index === 0);



        prevBtnEl.style.opacity = (index === 0) ? '0.45' : '1';



        prevBtnEl.style.cursor = (index === 0) ? 'not-allowed' : 'pointer';



    }







    // In-screen notification on reaching the last question



    if (questions.length > 0 && index === questions.length - 1 && !window._lastQNotified) {



        window._lastQNotified = true;



        showToastNotification('📌 Note: You are on the last question of the exam.', 'info');



    } else if (index < questions.length - 1) {



        window._lastQNotified = false;



    }







    // Language subjects (English, Hindi, Sanskrit, etc.) must NEVER translate



    const qSubj = getQuestionSubject(q);



    const isLang = isLanguageSubject(qSubj);















    const translateBtn = document.getElementById('translateBtn');



    if (translateBtn) {



        translateBtn.style.display = isLang ? 'none' : 'inline-flex';



    }







    // ── Question text ─────────────────────────────────────────────────────────



    const qText = document.getElementById('questionText');



    const qType = getNormalizedQuestionType(q);



    if (qText) {



        qText.id = 'questionText'; // keep id stable



        if (qType === 'fill_blank') {



            const formatted = formatFillBlankQuestionText(q.question || '');



            qText.innerHTML = `<strong>Q${index + 1}:</strong> ` + formatted;



            if (window.RRBMultimodal && (q.question || '').includes('$')) {



                window.RRBMultimodal.typeset(qText).catch(() => {});



            }



        } else if (window.RRBMultimodal) {



            window.RRBMultimodal.render(qText, q).catch(() => {



                qText.textContent = 'Q' + (index + 1) + ': ' + (q.question || '');



            });



        } else {



            qText.innerHTML = `<strong>Q${index + 1}:</strong> ` + (q.question || '');



        }



    }







    // ── Static image (database image_path) ───────────────────────────────────



    let imageContainer = document.getElementById('questionImageContainer');



    const questionPanel = document.querySelector('.question-panel');



    if (!imageContainer && questionPanel) {



        imageContainer = document.createElement('div');



        imageContainer.id = 'questionImageContainer';



        imageContainer.style.cssText = 'margin-bottom:16px;text-align:center;';



        if (qText) qText.parentNode.insertBefore(imageContainer, qText.nextSibling);



    }



    if (imageContainer) {



        if (q.image_path) {



            imageContainer.innerHTML =



                `<img src="/static/${q.image_path}" alt="Question diagram"



                      style="max-width:100%;max-height:280px;border-radius:8px;



                             box-shadow:0 4px 12px rgba(0,0,0,.12);cursor:zoom-in;"



                      onclick="if(window.RRBMultimodal)RRBMultimodal.openLightbox(this.src,'Question diagram')">`;



        } else {



            imageContainer.innerHTML = '';



        }



    }







    // ── Options & Typed Question Inputs ──────────────────────────────────────



    const optsDiv = document.getElementById('optionsContainer');



    if (optsDiv) {



        optsDiv.innerHTML = '';







        // A. True / False rendering



        if (qType === 'true_false') {



            const tfContainer = document.createElement('div');



            tfContainer.className = 'tf-container';



            tfContainer.style.cssText = 'display:flex;flex-direction:column;gap:12px;margin-top:8px;';







            ['True', 'False'].forEach(tfVal => {



                const div = document.createElement('div');



                div.className = 'option-item tf-option-item';



                const curSel = responses[index] ? responses[index].toString().trim().toLowerCase() : '';



                const isSel = (curSel === tfVal.toLowerCase() || (curSel === 't' && tfVal === 'True') || (curSel === 'f' && tfVal === 'False'));



                if (isSel) div.classList.add('selected');







                const icon = tfVal === 'True'



                    ? '<i class="fas fa-check-circle" style="color:#16a34a;margin-right:12px;font-size:1.2rem;"></i>'



                    : '<i class="fas fa-times-circle" style="color:#dc2626;margin-right:12px;font-size:1.2rem;"></i>';







                div.innerHTML = `



                    <input type="radio" name="option" value="${tfVal}" ${isSel ? 'checked' : ''} style="display:none;">



                    <span style="flex:1;font-weight:700;font-size:1.05rem;display:flex;align-items:center;">



                        ${icon} ${tfVal}



                    </span>



                `;



                div.addEventListener('click', function () {



                    Array.from(tfContainer.children).forEach(c => c.classList.remove('selected'));



                    this.classList.add('selected');



                    const radio = this.querySelector('input[type="radio"]');



                    if (radio) radio.checked = true;



                    selectTypedAnswer(index, tfVal, markedForReview.has(index));



                });



                tfContainer.appendChild(div);



            });



            optsDiv.appendChild(tfContainer);



            return;



        }







        // B. One-Word typed input rendering



        if (qType === 'one_word') {



            const currentVal = responses[index] || '';



            const showPalette = (typeof EXAM_TOOLS === 'undefined' || EXAM_TOOLS.symbol_palette !== false);



            const paletteHtml = (showPalette && window.ExamTools && window.ExamTools.renderFormulaPaletteHtml)



                ? window.ExamTools.renderFormulaPaletteHtml(index)



                : '';



            const div = document.createElement('div');



            div.className = 'typed-input-container';



            div.innerHTML = `



                <div class="typed-input-header">



                    <i class="fas fa-keyboard" style="color:#2563eb;font-size:1.2rem;"></i>



                    <span>Type your short answer:</span>



                </div>



                <div class="typed-input-wrapper">



                    <input type="text" id="typedInput_${index}" class="exam-typed-text-box"



                           autocomplete="off" autocorrect="off" autocapitalize="off" spellcheck="false"



                           placeholder="Type your answer here using keyboard..."



                           value="${escapeHtml(currentVal)}"



                           onfocus="if(window.ExamTools) ExamTools.registerActiveInput(this)"



                           oninput="handleTypedInputChanged(${index}, this.value)"



                           onkeydown="if(event.key==='Enter'){event.preventDefault();saveCurrentAndNext();}">



                </div>



                ${paletteHtml}



                <div class="typed-help-text">



                    <i class="fas fa-info-circle" style="color:#3b82f6;"></i>



                    <span>Answers are evaluated case-insensitively with formula and typo tolerance. Press <strong>Enter</strong> or click <strong>Save & Next</strong> to continue.</span>



                </div>



            `;



            optsDiv.appendChild(div);



            setTimeout(() => {



                const inp = document.getElementById(`typedInput_${index}`);



                if (inp) {



                    inp.focus();



                    if (window.ExamTools) ExamTools.registerActiveInput(inp);



                }



            }, 60);



            return;



        }







        // C. Fill in the Blank rendering (supports multiple blanks)



        if (qType === 'fill_blank') {



            const qStr = q.question || '';



            const blanks = extractBlankPlaceholders(qStr);



            const showPalette = (typeof EXAM_TOOLS === 'undefined' || EXAM_TOOLS.symbol_palette !== false);



            const paletteHtml = (showPalette && window.ExamTools && window.ExamTools.renderFormulaPaletteHtml)



                ? window.ExamTools.renderFormulaPaletteHtml(index)



                : '';







            let existingAnswers = [];



            const rawResp = responses[index] || '';



            if (rawResp) {



                if (rawResp.startsWith('[') && rawResp.endsWith(']')) {



                    try { existingAnswers = JSON.parse(rawResp); } catch(e) { existingAnswers = [rawResp]; }



                } else {



                    existingAnswers = [rawResp];



                }



            }







            const div = document.createElement('div');



            div.className = 'fill-blank-container';







            let blanksHtml = `



                <div class="fill-blank-title">



                    <i class="fas fa-pencil-alt" style="color:#0f766e;font-size:1.2rem;"></i>



                    <span>Fill in the blanks using keyboard:</span>



                </div>



                <div class="fill-blank-grid">



            `;







            blanks.forEach((bNum, i) => {



                const val = existingAnswers[i] !== undefined ? existingAnswers[i] : '';



                blanksHtml += `



                    <div class="fill-blank-row">



                        <span class="fill-blank-num">



                            <i class="fas fa-edit" style="margin-right:6px;font-size:0.8rem;"></i>Blank {{${bNum}}}



                        </span>



                        <input type="text" id="blankInput_${index}_${bNum}"



                                class="fill-blank-input fill-blank-input-${index}"



                                data-blank="${bNum}"



                                data-index="${i}"



                                autocomplete="off" autocorrect="off" autocapitalize="off" spellcheck="false"



                                placeholder="Type answer for Blank ${bNum}..."



                                value="${escapeHtml(val)}"



                                onfocus="if(window.ExamTools) ExamTools.registerActiveInput(this)"



                                oninput="handleFillBlankChanged(${index})"



                                onkeydown="if(event.key==='Enter'){event.preventDefault();onBlankEnterKey(${index}, ${i}, ${blanks.length});}">



                    </div>



                `;



            });







            blanksHtml += `



                </div>



                ${paletteHtml}



                <div class="typed-help-text" style="color:#0f766e;">



                    <i class="fas fa-info-circle"></i>



                    <span>Type your answer for each blank. Subscript, formula, and typo tolerance supported. Press <strong>Enter</strong> to advance between blanks.</span>



                </div>



            `;



            div.innerHTML = blanksHtml;



            optsDiv.appendChild(div);



            setTimeout(() => {



                const firstInp = div.querySelector('.fill-blank-input');



                if (firstInp) {



                    firstInp.focus();



                    if (window.ExamTools) ExamTools.registerActiveInput(firstInp);



                }



            }, 60);



            return;



        }







        // D. Existing MCQ rendering



        let anyOptMath = false;



        ['A', 'B', 'C', 'D'].forEach(opt => {



            const key     = `option_${opt.toLowerCase()}`;



            const optText = (q[key] || '').trim();



            const imgKey  = `option_${opt.toLowerCase()}_image`;



            const optImg  = (q[imgKey] || '').trim();



            if (!optText && !optImg) return;







            const hasMath = window.RRBMultimodal



                ? window.RRBMultimodal.needsMath(optText)



                : optText.includes('$') || optText.includes('\\ce{');







            if (hasMath) anyOptMath = true;







            const div = document.createElement('div');



            div.className = 'option-item';



            if (responses[index] === opt) div.classList.add('selected');







            const contentWrap = document.createElement('div');



            contentWrap.className = 'option-text-container';



            contentWrap.style.cssText = 'flex:1;display:flex;flex-direction:column;gap:4px;';







            const label = document.createElement('span');



            label.style.cssText = 'line-height:1.7;';



            label.className = 'option-label-text' + (hasMath ? ' mj-content' : '');



            label.innerHTML  = `<strong>${opt}.</strong>${optText ? `&nbsp;${optText}` : ''}`;



            contentWrap.appendChild(label);







            if (optImg) {



                const imgBox = document.createElement('div');



                imgBox.className = 'opt-img-box';



                imgBox.style.cssText = 'margin-top:4px;max-width:100%;';



                const imgPath = (optImg.startsWith('http') || optImg.startsWith('/')) ? optImg : `/static/${optImg}`;



                imgBox.innerHTML = `



                    <img src="${imgPath}" alt="Option ${opt}"



                         style="max-width:100%;max-height:150px;border-radius:6px;border:1px solid #cbd5e1;object-fit:contain;cursor:zoom-in;display:block;background:#fff;"



                         onclick="event.stopPropagation();if(window.RRBMultimodal&&window.RRBMultimodal.openLightbox){window.RRBMultimodal.openLightbox(this.src,'Option ${opt}');}else{window.open(this.src,'_blank');}">



                `;



                contentWrap.appendChild(imgBox);



            }







            const radio = document.createElement('input');



            radio.type  = 'radio';



            radio.name  = 'option';



            radio.value = opt;



            if (responses[index] === opt) radio.checked = true;







            div.appendChild(radio);



            div.appendChild(contentWrap);



            div.addEventListener('click', function () {



                this.querySelector('input[type=radio]').checked = true;



                selectOption(index, opt);



            });



            optsDiv.appendChild(div);



        });







        // Typeset options that contain math



        if (anyOptMath) {



            if (window.RRBMultimodal) {



                window.RRBMultimodal.initMathJax().then(() => {



                    window.RRBMultimodal.typeset(optsDiv);



                });



            } else if (window.MathJax?.typesetPromise) {



                MathJax.typesetPromise([optsDiv]).catch(() => {});



            }



        }



    }







    // If translationState is 'hi', auto-apply translation for this question



    if (translateBtn) {



        translateBtn.style.display = isLang ? 'none' : 'inline-flex';



    }



    if (!isLang && translationState === 'hi') {



        updateTranslateButtonUI('hi');



        if (q.question_hi && q.question_hi.trim() !== '') {



            applyTranslation(index, {



                question: q.question_hi,



                option_a: q.option_a_hi || q.option_a || '',



                option_b: q.option_b_hi || q.option_b || '',



                option_c: q.option_c_hi || q.option_c || '',



                option_d: q.option_d_hi || q.option_d || ''



            });



        } else if (translationCache[index]?.hi) {



            applyTranslation(index, translationCache[index].hi);



        } else {



            switchQuestionToHindi(index);



        }



    } else {



        updateTranslateButtonUI('en');



    }







    questions.forEach((_, i) => updatePaletteButton(i));



}







function selectOption(qIndex, option, keepMarked = false) {



    responses[qIndex] = option;



    if (!keepMarked) {



        markedForReview.delete(qIndex);



    }



    refreshQuestionStatus(qIndex);



    



    sendSaveAnswer(questions[qIndex].id, option);



    



    const optionsDiv = document.getElementById('optionsContainer');



    if (optionsDiv) {



        Array.from(optionsDiv.children).forEach((child) => {



            const radio = child.querySelector('input[type="radio"]');



            if (radio && radio.value === option) {



                child.classList.add('selected');



                radio.checked = true;



            } else {



                child.classList.remove('selected');



            }



        });



    }



    



    updatePaletteButton(qIndex);



}







function goToPreviousQuestion() {



    flushCurrentTypedAnswer(false);







    const q = questions[currentIndex];



    const qType = getNormalizedQuestionType(q);







    if (qType === 'mcq') {



        const selectedRadio = document.querySelector('input[name="option"]:checked');



        if (selectedRadio) {



            const option = selectedRadio.value;



            selectOption(currentIndex, option, false);



        }



    }







    if (currentIndex > 0) {



        loadQuestion(currentIndex - 1);



    } else {



        showToastNotification('📌 Note: You are on the first question of the exam.', 'info');



    }



}







function saveCurrentAndNext() {



    flushCurrentTypedAnswer(false);







    const q = questions[currentIndex];



    const qType = getNormalizedQuestionType(q);







    if (qType === 'mcq') {



        const selectedRadio = document.querySelector('input[name="option"]:checked');



        if (selectedRadio) {



            const option = selectedRadio.value;



            selectOption(currentIndex, option, false);



        }



    }







    if (currentIndex < questions.length - 1) {



        loadQuestion(currentIndex + 1);



    } else {



        showToastNotification('📌 Note: You are on the last question of the exam.', 'info');



    }



}







function markForReviewAndNext() {



    markedForReview.add(currentIndex);



    flushCurrentTypedAnswer(true);







    const q = questions[currentIndex];



    const qType = getNormalizedQuestionType(q);







    if (qType === 'mcq') {



        const selectedRadio = document.querySelector('input[name="option"]:checked');



        if (selectedRadio) {



            selectOption(currentIndex, option, true);



        } else {



            refreshQuestionStatus(currentIndex);



            updatePaletteButton(currentIndex);



        }



    } else {



        refreshQuestionStatus(currentIndex);



        updatePaletteButton(currentIndex);



    }







    if (currentIndex < questions.length - 1) {



        loadQuestion(currentIndex + 1);



    } else {



        showToastNotification('📌 Note: You are on the last question of the exam.', 'info');



    }



}







function clearResponse() {



    clearTimeout(_typedDebounceTimers[currentIndex]);



    delete responses[currentIndex];



    markedForReview.delete(currentIndex);







    sendSaveAnswer(questions[currentIndex].id, '');







    const optionsDiv = document.getElementById('optionsContainer');



    if (optionsDiv) {



        Array.from(optionsDiv.children).forEach(child => {



            child.classList.remove('selected');



            const radio = child.querySelector('input[type="radio"]');



            if (radio) radio.checked = false;



        });



        Array.from(optionsDiv.querySelectorAll('input[type="text"]')).forEach(inp => {



            inp.value = '';



        });



    }







    refreshQuestionStatus(currentIndex);



    updatePaletteButton(currentIndex);



}







function silentSubmit(reason, force = false) {

    flushCurrentTypedAnswer(markedForReview.has(currentIndex));

    if (sessionStorage.getItem('examSubmitted') && !force) return;

    sessionStorage.setItem('examSubmitted', 'true');
    window._isSubmittingOverlayOpen = true;

    let subOverlay = document.getElementById('submittingOverlay');

    if (!subOverlay) {

        subOverlay = document.createElement('div');

        subOverlay.id = 'submittingOverlay';

        subOverlay.style.cssText = `
            position: fixed; top: 0; left: 0; width: 100vw; height: 100vh;
            background: rgba(15, 23, 42, 0.92); z-index: 9999999;
            display: flex; flex-direction: column; align-items: center; justify-content: center;
            color: #ffffff; font-family: 'Poppins', sans-serif; text-align: center; padding: 24px;
        `;

        document.body.appendChild(subOverlay);

    }

    subOverlay.innerHTML = `
        <div style="font-size: 2.5rem; margin-bottom: 12px;"><i class="fas fa-circle-notch fa-spin"></i></div>
        <h3 style="margin-bottom: 8px;">Submitting Exam...</h3>
        <p style="font-size: 0.85rem; opacity: 0.8;">Syncing your answers and recording submission...</p>
    `;

    const flushPromise = (typeof flushOfflineAnswerQueue === 'function')
        ? flushOfflineAnswerQueue().catch(() => {})
        : Promise.resolve();

    flushPromise.then(() => fetch('/submit_exam', {

        method: 'POST',

        headers: { 'Content-Type': 'application/json' },

        body: JSON.stringify({ reason: reason || 'manual' })

    }))

    .then(async res => {

        if (res.status === 401) {
            sessionStorage.removeItem('examSubmitted');
            _submittingTriggered = false;
            window._isSubmittingOverlayOpen = false;
            if (subOverlay) subOverlay.remove();
            if (typeof usShowSessionExpired === 'function') usShowSessionExpired('/');
            throw new Error('Session expired');
        }

        if (!res.ok) {
            let errMsg = 'Server returned status ' + res.status;
            try {
                const errJson = await res.json();
                if (errJson && errJson.message) errMsg = errJson.message;
            } catch (e) {}
            throw new Error(errMsg);
        }

        return res.json();

    })

    .then(data => {

        if (!data) return;
        writeOfflineQueue({});
        if (typeof usHideUnsaved === 'function') usHideUnsaved();
        window._isSubmittingOverlayOpen = false;
        window.location.href = data.redirect || '/submitted';

    })

    .catch(err => {

        console.warn('Submit failed — awaiting retry:', err);
        sessionStorage.removeItem('examSubmitted');
        _submittingTriggered = false;
        if (!subOverlay || err.message === 'Session expired') return;

        const isManual = !reason || reason === 'manual';
        subOverlay.innerHTML = `
            <div style="font-size: 2.8rem; color: #f87171; margin-bottom: 12px;"><i class="fas fa-wifi"></i></div>
            <h3 style="margin-bottom: 8px; color: #fca5a5;">Submission Not Completed</h3>
            <p style="font-size: 0.88rem; opacity: 0.9; max-width: 400px; line-height: 1.5; margin-bottom: 20px;">
                Could not reach the server. Your answers are safely saved locally — please check your connection and retry.
            </p>
            <div style="display: flex; gap: 12px; flex-wrap: wrap; justify-content: center;">
                <button type="button" id="retrySubmitBtn" style="background: #10b981; color: #fff; border: none; padding: 11px 24px; border-radius: 10px; font-weight: 700; cursor: pointer;">
                    <i class="fas fa-redo"></i> Retry Submit
                </button>
                ${isManual ? `<button type="button" id="cancelRetrySubmitBtn" style="background: rgba(255,255,255,0.15); color: #fff; border: 1px solid rgba(255,255,255,0.3); padding: 11px 20px; border-radius: 10px; font-weight: 600; cursor: pointer;">Back to Exam</button>` : ''}
            </div>
        `;
        const retryBtn = document.getElementById('retrySubmitBtn');
        if (retryBtn) {
            retryBtn.onclick = function() {
                silentSubmit(reason, true);
            };
        }
        const backBtn = document.getElementById('cancelRetrySubmitBtn');
        if (backBtn) {
            backBtn.onclick = function() {
                window._isSubmittingOverlayOpen = false;
                subOverlay.remove();
            };
        }

    });

}







function showSubmitConfirmationModal() {



    flushCurrentTypedAnswer(markedForReview.has(currentIndex));



    if (document.getElementById('submitConfirmModal')) return;



    



    window._isSubmittingModalOpen = true;







    // Count statistics



    let answered = 0;



    let marked = markedForReview.size;



    let notVisited = 0;



    let notAnswered = 0;







    questions.forEach((q, idx) => {



        if (isAnswerGiven(responses[idx])) {



            answered++;



        } else if (visited.has(idx)) {



            notAnswered++;



        } else {



            notVisited++;



        }



    });







    const total = questions.length;







    const modal = document.createElement('div');



    modal.id = 'submitConfirmModal';



    modal.style.cssText = `



        position: fixed;



        top: 0;



        left: 0;



        width: 100vw;



        height: 100vh;



        background: rgba(15, 23, 42, 0.82);



        backdrop-filter: blur(8px);



        z-index: 999999;



        display: flex;



        align-items: center;



        justify-content: center;



        padding: 20px;



    `;







    modal.innerHTML = `



        <div style="background: #ffffff; width: 100%; max-width: 440px; border-radius: 20px;



                    padding: 28px 24px; box-shadow: 0 25px 50px -12px rgba(0, 0, 0, 0.4);



                    text-align: center; font-family: 'Poppins', sans-serif;">



            <div style="width: 60px; height: 60px; background: #e0e7ff; color: #3730a3;



                        border-radius: 50%; display: flex; align-items: center; justify-content: center;



                        margin: 0 auto 16px; font-size: 1.8rem;">



                📝



            </div>



            <h3 style="color: #1e1b4b; font-size: 1.3rem; font-weight: 700; margin-bottom: 8px;">



                ${(window.I18N && window.I18N.confirmSubmitTitle) || 'Are you sure you want to submit your exam?'}



            </h3>



            <p style="color: #64748b; font-size: 0.88rem; margin-bottom: 20px;">



                ${(window.I18N && window.I18N.confirmSubmitSubtitle) || 'Please review your exam summary before final submission.'}



            </p>







            <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-bottom: 24px; text-align: left;">



                <div style="background: #f8fafc; padding: 10px 14px; border-radius: 12px; border: 1px solid #e2e8f0;">



                    <div style="font-size: 0.72rem; color: #64748b; font-weight: 600;">${((window.I18N && window.I18N.answered) || 'ANSWERED').toUpperCase()}</div>



                    <div style="font-size: 1.1rem; color: #16a34a; font-weight: 700;">${answered} / ${total}</div>



                </div>



                <div style="background: #f8fafc; padding: 10px 14px; border-radius: 12px; border: 1px solid #e2e8f0;">



                    <div style="font-size: 0.72rem; color: #64748b; font-weight: 600;">${((window.I18N && window.I18N.marked) || 'MARKED FOR REVIEW').toUpperCase()}</div>



                    <div style="font-size: 1.1rem; color: #7c3aed; font-weight: 700;">${marked}</div>



                </div>



                <div style="background: #f8fafc; padding: 10px 14px; border-radius: 12px; border: 1px solid #e2e8f0;">



                    <div style="font-size: 0.72rem; color: #64748b; font-weight: 600;">${((window.I18N && window.I18N.notAnswered) || 'NOT ANSWERED').toUpperCase()}</div>



                    <div style="font-size: 1.1rem; color: #dc2626; font-weight: 700;">${notAnswered}</div>



                </div>



                <div style="background: #f8fafc; padding: 10px 14px; border-radius: 12px; border: 1px solid #e2e8f0;">



                    <div style="font-size: 0.72rem; color: #64748b; font-weight: 600;">${((window.I18N && window.I18N.notVisited) || 'UNVISITED').toUpperCase()}</div>



                    <div style="font-size: 1.1rem; color: #64748b; font-weight: 700;">${notVisited}</div>



                </div>



            </div>







            <div style="display: flex; gap: 12px;">



                <button id="cancelSubmitBtn" style="flex: 1; padding: 12px; border: 1.5px solid #cbd5e1;



                        background: #ffffff; color: #475569; border-radius: 12px; font-weight: 600;



                        font-size: 0.92rem; cursor: pointer; transition: all 0.2s;">



                    ${(window.I18N && window.I18N.btnCancel) || 'Cancel'}



                </button>



                <button id="confirmSubmitBtn" style="flex: 1; padding: 12px; border: none;



                        background: linear-gradient(135deg, #16a34a, #15803d); color: #ffffff;



                        border-radius: 12px; font-weight: 600; font-size: 0.92rem; cursor: pointer;



                        box-shadow: 0 4px 12px rgba(22, 163, 74, 0.3); transition: all 0.2s;">



                    ${(window.I18N && window.I18N.btnYesSubmit) || 'Yes, Submit'}



                </button>



            </div>



        </div>



    `;







    document.body.appendChild(modal);







    document.getElementById('cancelSubmitBtn').addEventListener('click', () => {



        modal.remove();



        window._isSubmittingModalOpen = false;



    });







    document.getElementById('confirmSubmitBtn').addEventListener('click', () => {



        modal.remove();



        window._isSubmittingModalOpen = false;



        silentSubmit('manual', true);



    });



}







function submitExam() {



    showSubmitConfirmationModal();



}







// Event listeners for buttons



document.getElementById('prevBtn')?.addEventListener('click', goToPreviousQuestion);



document.getElementById('saveNextBtn')?.addEventListener('click', saveCurrentAndNext);



document.getElementById('markReviewBtn')?.addEventListener('click', markForReviewAndNext);



document.getElementById('clearBtn')?.addEventListener('click', clearResponse);



document.getElementById('submitBtn')?.addEventListener('click', submitExam);



// ================================================================



// FEATURE #1 — Hindi/English Translation Toggle



// ================================================================







let translationState = (typeof window !== 'undefined' && window.activeLanguage === 'hi') ? 'hi' : 'en';



let translationCache = {};             // { questionIndex: { en: {...}, hi: {...} } }



let translationInProgress = false;







function updateTranslateButtonUI(state) {



    const lbl = document.getElementById('translateLabel');



    if (lbl) lbl.textContent = (state === 'hi') ? 'ENGLISH' : 'हिंदी';



    const btn = document.getElementById('translateBtn');



    if (btn) {



        if (state === 'hi') {



            btn.classList.add('active-hi');



            btn.title = 'Switch Question to English';



        } else {



            btn.classList.remove('active-hi');



            btn.title = 'Switch Question to Hindi';



        }



    }



}







function injectTranslateButton() {



    let btn = document.getElementById('translateBtn');



    if (!btn) {



        btn = document.createElement('button');



        btn.id = 'translateBtn';



        btn.type = 'button';



        btn.className = 'btn-translate';



        btn.title = 'Switch Question Language';



        btn.innerHTML = '<i class="fas fa-language" style="font-size:0.95rem;"></i> <span id="translateLabel" class="translate-btn-label">हिंदी</span>';



        const qHeader = document.querySelector('.question-header');



        if (qHeader) {



            const statusWrap = qHeader.querySelector('.question-status');



            if (statusWrap && statusWrap.parentNode) {



                statusWrap.parentNode.insertBefore(btn, statusWrap);



            } else {



                qHeader.appendChild(btn);



            }



        } else {



            const header = document.querySelector('.exam-header');



            if (header) header.appendChild(btn);



        }



    }



    btn.onclick = toggleTranslation;







    if (typeof questions !== 'undefined' && questions[currentIndex]) {



        const qSubj = getQuestionSubject(questions[currentIndex]);



        if (isLanguageSubject(qSubj)) {



            btn.style.display = 'none';



        } else {



            btn.style.display = 'inline-flex';



        }



    }



    updateTranslateButtonUI(translationState);



}







async function toggleTranslation() {



    if (translationInProgress) return;



    const q = questions[currentIndex];



    if (!q) return;







    // Language subjects (English, Hindi, Sanskrit, etc.) must NEVER translate



    const qSubj = getQuestionSubject(q);



    if (isLanguageSubject(qSubj)) {



        return;



    }







    // If currently in Hindi -> switch back to English



    if (translationState === 'hi') {



        translationState = 'en';



        updateTranslateButtonUI('en');



        restoreEnglish(currentIndex);



        return;



    }







    // Otherwise switch to Hindi



    await switchQuestionToHindi(currentIndex);



}







async function switchQuestionToHindi(index) {



    const q = questions[index];



    if (!q) return;







    const qSubj = getQuestionSubject(q);



    if (isLanguageSubject(qSubj)) return;







    // 1. Check if database already has Hindi text for this question (q.question_hi)



    if (q.question_hi && q.question_hi.trim() !== '') {



        const hiObj = {



            question: q.question_hi,



            option_a: q.option_a_hi || q.option_a || '',



            option_b: q.option_b_hi || q.option_b || '',



            option_c: q.option_c_hi || q.option_c || '',



            option_d: q.option_d_hi || q.option_d || ''



        };



        translationCache[index] = { hi: hiObj };



        translationState = 'hi';



        updateTranslateButtonUI('hi');



        applyTranslation(index, hiObj);



        return;



    }







    // 2. If Hindi already cached in translationCache -> use it



    if (translationCache[index]?.hi) {



        translationState = 'hi';



        updateTranslateButtonUI('hi');



        applyTranslation(index, translationCache[index].hi);



        return;



    }







    // 3. Fetch translation via backend /api/translate_question or fallback to Gemini



    translationInProgress = true;



    const btn = document.getElementById('translateBtn');



    if (btn) btn.classList.add('loading');



    const lbl = document.getElementById('translateLabel');



    if (lbl) lbl.textContent = '...';







    try {



        let translated = null;







        // Try backend route first



        try {



            const res = await fetch('/api/translate_question', {



                method: 'POST',



                headers: { 'Content-Type': 'application/json' },



                body: JSON.stringify({ question_id: q.id })



            });



            if (res.ok) {



                const data = await res.json();



                if (data.status === 'success' && data.translated) {



                    translated = data.translated;



                    q.question_hi = translated.question;



                    q.option_a_hi = translated.option_a;



                    q.option_b_hi = translated.option_b;



                    q.option_c_hi = translated.option_c;



                    q.option_d_hi = translated.option_d;



                }



            }



        } catch (backendErr) {



            console.warn('Backend translation route error:', backendErr);



        }







        // Fallback to client Gemini call if backend translation unavailable



        if (!translated) {



            const apiKey = window._GEMINI_KEY || '';



            if (!apiKey) throw new Error('API key not configured');







            const textsToTranslate = {



                question: q.question || '',



                option_a: q.option_a || '',



                option_b: q.option_b || '',



                option_c: q.option_c || '',



                option_d: q.option_d || '',



            };







            const prompt = `Translate the following exam question and options from English to Hindi (Devanagari script).



Keep mathematical expressions, formulas, variable names, code, and placeholders like {{1}}, {1}, or ___ exactly as-is.



Return ONLY a valid JSON object with keys: "question", "option_a", "option_b", "option_c", "option_d".



Do not add any explanation or markdown.







Input JSON:



${JSON.stringify(textsToTranslate)}`;







            const modelsToTry = ['gemini-2.5-flash', 'gemini-2.0-flash', 'gemini-1.5-flash'];



            let lastErr = null;



            for (const model of modelsToTry) {



                try {



                    const url = `https://generativelanguage.googleapis.com/v1beta/models/${model}:generateContent?key=${apiKey}`;



                    const res = await fetch(url, {



                        method: 'POST',



                        headers: { 'Content-Type': 'application/json' },



                        body: JSON.stringify({



                            contents: [{ parts: [{ text: prompt }] }],



                            generationConfig: { temperature: 0.1, maxOutputTokens: 1024, response_mime_type: 'application/json' }



                        })



                    });



                    if (res.ok) {



                        const data = await res.json();



                        let raw = data?.candidates?.[0]?.content?.parts?.[0]?.text?.trim() || '';



                        raw = raw.replace(/^```(?:json)?|```$/gm, '').trim();



                        translated = JSON.parse(raw);



                        break;



                    }



                } catch (mErr) {



                    lastErr = mErr;



                }



            }



            if (!translated) throw (lastErr || new Error('Translation failed'));



        }







        // Cache it & apply



        translationCache[index] = { hi: translated };



        translationState = 'hi';



        updateTranslateButtonUI('hi');



        applyTranslation(index, translated);







    } catch (err) {



        console.warn('Translation error:', err);



        updateTranslateButtonUI('en');



        const qText = document.getElementById('questionText');



        if (qText) {



            const errMsg = document.createElement('div');



            errMsg.style.cssText = 'background:#fde;color:#c00;padding:6px 12px;border-radius:6px;font-size:0.82rem;margin-top:8px;';



            errMsg.textContent = '⚠ Translation failed. Please try again.';



            qText.appendChild(errMsg);



            setTimeout(() => errMsg.remove(), 4000);



        }



    } finally {



        translationInProgress = false;



        if (btn) btn.classList.remove('loading');



    }



}







function applyTranslation(index, translated) {



    const q = questions[index];



    if (!q || !translated) return;



    const qText = document.getElementById('questionText');



    const optsDiv = document.getElementById('optionsContainer');



    const qType = getNormalizedQuestionType(q);







    // 1. Update question text



    if (qText) {



        let questionContent = translated.question || q.question || '';



        if (qType === 'fill_blank') {



            questionContent = formatFillBlankQuestionText(questionContent);



        }



        qText.innerHTML = `<span style="font-family:'Noto Sans Devanagari',Arial,sans-serif;">`



            + `<strong>Q${index + 1}:</strong> ${questionContent}</span>`



            + `<span class="translation-badge">हिंदी</span>`;







        if (window.RRBMultimodal && (questionContent.includes('$') || questionContent.includes('\\('))) {



            window.RRBMultimodal.typeset(qText).catch(() => {});



        }



    }







    // 2. Update options / inputs by question type



    if (!optsDiv) return;







    if (qType === 'mcq') {



        ['A', 'B', 'C', 'D'].forEach(opt => {



            const key  = `option_${opt.toLowerCase()}`;



            const text = translated[key];



            if (!text) return;



            const el   = optsDiv.querySelectorAll('.option-item')[['A','B','C','D'].indexOf(opt)];



            if (el) {



                const span = el.querySelector('.option-label-text') || el.querySelector('span');



                if (span) {



                    span.style.fontFamily = "'Noto Sans Devanagari', Arial, sans-serif";



                    span.innerHTML = `<strong>${opt}.</strong>&nbsp;${text}`;



                }



            }



        });



    } else if (qType === 'true_false') {



        const tfItems = optsDiv.querySelectorAll('.tf-option-item');



        if (tfItems.length >= 2) {



            const spanTrue = tfItems[0].querySelector('span');



            if (spanTrue) {



                spanTrue.style.fontFamily = "'Noto Sans Devanagari', Arial, sans-serif";



                spanTrue.innerHTML = `<i class="fas fa-check-circle" style="color:#16a34a;margin-right:12px;font-size:1.2rem;"></i> सत्य (True)`;



            }



            const spanFalse = tfItems[1].querySelector('span');



            if (spanFalse) {



                spanFalse.style.fontFamily = "'Noto Sans Devanagari', Arial, sans-serif";



                spanFalse.innerHTML = `<i class="fas fa-times-circle" style="color:#dc2626;margin-right:12px;font-size:1.2rem;"></i> गलत (False)`;



            }



        }



    } else if (qType === 'fill_blank') {



        const blankLabels = optsDiv.querySelectorAll('.blank-input-row label');



        blankLabels.forEach((lbl, bIdx) => {



            lbl.style.fontFamily = "'Noto Sans Devanagari', Arial, sans-serif";



            lbl.innerHTML = `<span class="exam-blank-pill">रिक्त स्थान {{${bIdx + 1}}}</span>`;



        });



    } else if (qType === 'one_word') {



        const oneWordInput = optsDiv.querySelector('.one-word-input');



        if (oneWordInput && !oneWordInput.value) {



            oneWordInput.placeholder = "अपना उत्तर यहाँ टाइप करें (Type your answer here)...";



        }



    }



}







function restoreEnglish(index) {



    const q = questions[index];



    if (!q) return;



    const qText = document.getElementById('questionText');



    const optsDiv = document.getElementById('optionsContainer');



    const qType = getNormalizedQuestionType(q);







    // 1. Restore question text



    if (qText) {



        qText.style.fontFamily = '';



        let questionContent = q.question || '';



        if (qType === 'fill_blank') {



            questionContent = formatFillBlankQuestionText(questionContent);



        }



        qText.innerHTML = `<strong>Q${index + 1}:</strong> ${questionContent}`;



        if (window.RRBMultimodal && (questionContent.includes('$') || questionContent.includes('\\('))) {



            window.RRBMultimodal.typeset(qText).catch(() => {});



        }



    }







    // 2. Restore options / inputs by question type



    if (!optsDiv) return;







    if (qType === 'mcq') {



        ['A', 'B', 'C', 'D'].forEach((opt, idx) => {



            const text = q[`option_${opt.toLowerCase()}`];



            const el   = optsDiv.querySelectorAll('.option-item')[idx];



            if (el && text) {



                const span = el.querySelector('span');



                if (span) {



                    span.style.fontFamily = '';



                    span.innerHTML = `<strong>${opt}.</strong>&nbsp;${text}`;



                }



            }



        });



    } else if (qType === 'true_false') {



        const tfItems = optsDiv.querySelectorAll('.tf-option-item');



        if (tfItems.length >= 2) {



            const spanTrue = tfItems[0].querySelector('span');



            if (spanTrue) {



                spanTrue.style.fontFamily = '';



                spanTrue.innerHTML = `<i class="fas fa-check-circle" style="color:#16a34a;margin-right:12px;font-size:1.2rem;"></i> True`;



            }



            const spanFalse = tfItems[1].querySelector('span');



            if (spanFalse) {



                spanFalse.style.fontFamily = '';



                spanFalse.innerHTML = `<i class="fas fa-times-circle" style="color:#dc2626;margin-right:12px;font-size:1.2rem;"></i> False`;



            }



        }



    } else if (qType === 'fill_blank') {



        const blankLabels = optsDiv.querySelectorAll('.blank-input-row label');



        blankLabels.forEach((lbl, bIdx) => {



            lbl.style.fontFamily = '';



            lbl.innerHTML = `<span class="exam-blank-pill">Blank {{${bIdx + 1}}}</span>`;



        });



    } else if (qType === 'one_word') {



        const oneWordInput = optsDiv.querySelector('.one-word-input');



        if (oneWordInput && !oneWordInput.value) {



            oneWordInput.placeholder = "Type your answer here...";



        }



    }



}







// Read Gemini key from meta tag (injected by server)



document.addEventListener('DOMContentLoaded', () => {



    const meta = document.querySelector('meta[name="gemini-key"]');



    if (meta) window._GEMINI_KEY = meta.content;



    injectTranslateButton();



});



if (document.readyState !== 'loading') {



    const meta = document.querySelector('meta[name="gemini-key"]');



    if (meta) window._GEMINI_KEY = meta.content;



    setTimeout(injectTranslateButton, 200);



}



