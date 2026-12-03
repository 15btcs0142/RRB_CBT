/**
 * Test Register Frontend Helpers
 * Provides live duplicate check, used-numbers panel, sequence next-number suggestion,
 * and teacher autocomplete for test creation forms.
 */

(function() {
    // Inject stylesheet
    if (!document.getElementById('test-register-helper-styles')) {
        const style = document.createElement('style');
        style.id = 'test-register-helper-styles';
        style.textContent = `
            .tr-helper-panel {
                margin-top: 10px;
                padding: 12px 14px;
                background: #f8fafc;
                border: 1.5px solid #e2e8f0;
                border-radius: 10px;
                font-family: inherit;
                font-size: 0.85rem;
                transition: all 0.2s ease;
            }
            .tr-helper-header {
                display: flex;
                justify-content: space-between;
                align-items: center;
                flex-wrap: wrap;
                gap: 8px;
                margin-bottom: 8px;
            }
            .tr-helper-title {
                font-weight: 600;
                color: #334155;
                display: flex;
                align-items: center;
                gap: 6px;
            }
            .tr-suggestion-pill {
                display: inline-flex;
                align-items: center;
                gap: 6px;
                background: #ecfdf5;
                border: 1px solid #a7f3d0;
                color: #065f46;
                padding: 4px 10px;
                border-radius: 20px;
                font-size: 0.8rem;
                font-weight: 600;
                cursor: pointer;
                transition: all 0.15s ease;
            }
            .tr-suggestion-pill:hover {
                background: #d1fae5;
                transform: translateY(-1px);
                box-shadow: 0 2px 4px rgba(0,0,0,0.06);
            }
            .tr-chips-container {
                display: flex;
                flex-wrap: wrap;
                gap: 6px;
                max-height: 120px;
                overflow-y: auto;
                padding: 2px 0;
            }
            .tr-chip {
                display: inline-flex;
                align-items: center;
                gap: 5px;
                background: #ffffff;
                border: 1px solid #cbd5e1;
                border-radius: 6px;
                padding: 3px 8px;
                font-size: 0.78rem;
                color: #475569;
                white-space: nowrap;
            }
            .tr-chip.active {
                border-color: #3b82f6;
                background: #eff6ff;
                color: #1d4ed8;
                font-weight: 600;
            }
            .tr-chip.deleted {
                border-color: #fca5a5;
                background: #fef2f2;
                color: #991b1b;
                text-decoration: line-through;
            }
            .tr-chip .tr-chip-tag {
                font-size: 0.7rem;
                color: #64748b;
            }
            .tr-feedback-msg {
                margin-top: 6px;
                padding: 8px 12px;
                border-radius: 8px;
                font-size: 0.82rem;
                display: none;
                align-items: flex-start;
                gap: 8px;
                line-height: 1.4;
            }
            .tr-feedback-msg.error {
                display: flex;
                background: #fef2f2;
                border: 1.5px solid #f87171;
                color: #991b1b;
            }
            .tr-feedback-msg.success {
                display: flex;
                background: #f0fdf4;
                border: 1.5px solid #4ade80;
                color: #166534;
            }
            .tr-feedback-msg.warning {
                display: flex;
                background: #fffbeb;
                border: 1.5px solid #fcd34d;
                color: #92400e;
            }
            .input-tr-error {
                border-color: #ef4444 !important;
                box-shadow: 0 0 0 3px rgba(239, 68, 68, 0.15) !important;
            }
            .input-tr-success {
                border-color: #22c55e !important;
                box-shadow: 0 0 0 3px rgba(34, 197, 94, 0.15) !important;
            }
        `;
        document.head.appendChild(style);
    }
})();

window.TestRegisterHelper = {
    cachedTeachers: null,

    async getTeachersList() {
        if (this.cachedTeachers) return this.cachedTeachers;
        try {
            const res = await fetch('/api/test_register/teachers_list');
            const data = await res.json();
            if (data.status === 'success') {
                this.cachedTeachers = data.teachers || [];
                return this.cachedTeachers;
            }
        } catch (e) {
            console.warn('Failed to load teachers list:', e);
        }
        return [];
    },

    async populateTeacherDatalist(datalistId) {
        let dl = document.getElementById(datalistId);
        if (!dl) {
            dl = document.createElement('datalist');
            dl.id = datalistId;
            document.body.appendChild(dl);
        }
        const teachers = await this.getTeachersList();
        let html = '';
        teachers.forEach(t => {
            html += `<option value="${t.name}" data-id="${t.id}">${t.name} (${t.email || t.mobile || 'Teacher'})</option>`;
        });
        dl.innerHTML = html;
    },

    bindHelper(config) {
        const {
            classEl,
            subjectEl,
            boardEl,
            sectionEl,
            testNoEl,
            containerEl,
            submitBtns = [],
            onValidated = null
        } = config;

        if (!classEl || !subjectEl || !testNoEl || !containerEl) {
            return;
        }

        let debounceTimer = null;
        let isDuplicate = false;

        // Ensure feedback box exists inside container
        let panel = containerEl.querySelector('.tr-helper-panel');
        if (!panel) {
            panel = document.createElement('div');
            panel.className = 'tr-helper-panel';
            panel.style.display = 'none';
            panel.innerHTML = `
                <div class="tr-helper-header">
                    <span class="tr-helper-title"><i class="fas fa-layer-group"></i> Used Test Numbers for this subject:</span>
                    <span class="tr-suggestion-wrap" style="display:none;"></span>
                </div>
                <div class="tr-chips-container"><span style="color:#94a3b8;font-size:0.75rem;">Loading used numbers...</span></div>
                <div class="tr-feedback-msg"></div>
            `;
            containerEl.appendChild(panel);
        }

        const chipsWrap = panel.querySelector('.tr-chips-container');
        const suggestWrap = panel.querySelector('.tr-suggestion-wrap');
        const feedbackMsg = panel.querySelector('.tr-feedback-msg');

        async function refreshUsedNumbers() {
            const cls = (classEl.value || '').trim();
            const sub = (subjectEl.value || '').trim();

            if (!cls || !sub) {
                panel.style.display = 'none';
                chipsWrap.innerHTML = '';
                suggestWrap.style.display = 'none';
                feedbackMsg.style.display = 'none';
                return;
            }

            panel.style.display = 'block';
            chipsWrap.innerHTML = '<span style="color:#94a3b8;font-size:0.75rem;"><i class="fas fa-spinner fa-spin"></i> Checking existing tests...</span>';

            try {
                const [usedRes, nextRes] = await Promise.all([
                    fetch(`/api/test_register/used_numbers?class=${encodeURIComponent(cls)}&subject=${encodeURIComponent(sub)}`),
                    fetch(`/api/test_register/suggest_next?class=${encodeURIComponent(cls)}&subject=${encodeURIComponent(sub)}`)
                ]);

                const usedData = await usedRes.json();
                const nextData = await nextRes.json();

                // 1. Next suggestion
                if (nextData.status === 'success' && nextData.suggested) {
                    const sugg = nextData.suggested;
                    suggestWrap.innerHTML = `
                        <button type="button" class="tr-suggestion-pill" title="Click to apply this test number">
                            <i class="fas fa-magic"></i> Suggestion: <strong>${sugg}</strong> (Use)
                        </button>
                    `;
                    suggestWrap.style.display = 'inline-block';
                    suggestWrap.querySelector('.tr-suggestion-pill').onclick = function() {
                        testNoEl.value = sugg;
                        testNoEl.dispatchEvent(new Event('input', { bubbles: true }));
                    };
                } else {
                    suggestWrap.style.display = 'none';
                }

                // 2. Render chips
                if (usedData.status === 'success' && usedData.used && usedData.used.length > 0) {
                    let html = '';
                    usedData.used.forEach(t => {
                        const isDel = t.status === 'deleted';
                        const clsName = isDel ? 'tr-chip deleted' : 'tr-chip active';
                        const chap = t.chapter ? ` - ${t.chapter}` : '';
                        const dateStr = t.created_at ? t.created_at.split(' ')[0] : '';
                        const titleTip = `Created: ${dateStr} | Status: ${t.status || 'Active'}${t.requested_by_name ? ' | Req by: ' + t.requested_by_name : ''}`;
                        html += `
                            <span class="${clsName}" title="${titleTip}">
                                <i class="fas ${isDel ? 'fa-archive' : 'fa-check'}"></i>
                                <strong>${t.test_no}</strong>
                                <span class="tr-chip-tag">${chap ? chap.substring(0, 18) : ''}</span>
                            </span>
                        `;
                    });
                    chipsWrap.innerHTML = html;
                } else {
                    chipsWrap.innerHTML = '<span style="color:#059669;font-size:0.8rem;"><i class="fas fa-check-circle"></i> No tests created yet for this Class & Subject. Start with Test01!</span>';
                }

                // Check duplicate for current value
                checkTestNoDuplicate();

            } catch (e) {
                console.error('Error loading used numbers:', e);
                chipsWrap.innerHTML = '<span style="color:#ef4444;font-size:0.78rem;">Failed to fetch used numbers.</span>';
            }
        }

        async function checkTestNoDuplicate() {
            const cls = (classEl.value || '').trim();
            const sub = (subjectEl.value || '').trim();
            const tno = (testNoEl.value || '').trim();
            const board = boardEl ? (boardEl.value || '').trim() : '';
            const section = sectionEl ? (sectionEl.value || '').trim() : '';

            if (!cls || !sub || !tno) {
                testNoEl.classList.remove('input-tr-error', 'input-tr-success');
                feedbackMsg.style.display = 'none';
                isDuplicate = false;
                toggleSubmit(true);
                return;
            }

            try {
                const url = `/api/test_register/check_duplicate?class=${encodeURIComponent(cls)}&subject=${encodeURIComponent(sub)}&test_no=${encodeURIComponent(tno)}&board=${encodeURIComponent(board)}&section=${encodeURIComponent(section)}`;
                const res = await fetch(url);
                const data = await res.json();

                if (data.status === 'success' && data.available) {
                    // Available!
                    isDuplicate = false;
                    testNoEl.classList.remove('input-tr-error');
                    testNoEl.classList.add('input-tr-success');
                    feedbackMsg.className = 'tr-feedback-msg success';
                    feedbackMsg.innerHTML = `<i class="fas fa-check-circle" style="margin-top:2px;"></i> <div><strong>${tno}</strong> is available for Class ${cls} (${sub}).</div>`;
                    toggleSubmit(true);
                } else {
                    // DUPLICATE / CONFLICT! HARD BLOCK
                    isDuplicate = true;
                    testNoEl.classList.remove('input-tr-success');
                    testNoEl.classList.add('input-tr-error');
                    feedbackMsg.className = 'tr-feedback-msg error';

                    const conflict = data.conflict || {};
                    const chap = conflict.chapter ? ` (Chapter: "${conflict.chapter}")` : '';
                    const creator = conflict.requested_by_name || (conflict.uploaded_by === 'admin' ? 'Admin' : conflict.uploaded_by) || 'Admin';
                    const dt = conflict.created_at || '';
                    const att = (conflict.student_attempts && conflict.student_attempts > 0) ? ` | <span style="font-weight:700;">${conflict.student_attempts} Student Attempt(s)</span>` : '';

                    feedbackMsg.innerHTML = `
                        <i class="fas fa-ban" style="font-size:1.1rem;margin-top:2px;"></i>
                        <div>
                            <strong style="font-size:0.88rem;">DUPLICATE BLOCKED:</strong> Test number <strong>"${tno}"</strong> is already used for Class ${cls} - ${sub}${chap}.<br>
                            <span style="font-size:0.75rem;color:#7f1d1d;">Created by ${creator} on ${dt} [Status: ${conflict.status || 'active'}]${att}</span>
                            <div style="margin-top:4px;">
                                <a href="/admin/test_register?search=${encodeURIComponent(tno)}" target="_blank" style="color:#b91c1c;text-decoration:underline;font-weight:600;font-size:0.75rem;">
                                    <i class="fas fa-external-link-alt"></i> View this test in Official Test Register
                                </a>
                            </div>
                        </div>
                    `;
                    toggleSubmit(false);
                }

                if (onValidated) {
                    onValidated(!isDuplicate, data);
                }

            } catch (e) {
                console.error('Error checking duplicate:', e);
            }
        }

        function toggleSubmit(enable) {
            submitBtns.forEach(btnId => {
                const btn = typeof btnId === 'string' ? document.getElementById(btnId) : btnId;
                if (btn) {
                    btn.disabled = !enable;
                    if (!enable) {
                        btn.style.opacity = '0.5';
                        btn.style.cursor = 'not-allowed';
                        btn.title = 'Duplicate test number detected. Please enter or select a unique test number.';
                    } else {
                        btn.style.opacity = '1';
                        btn.style.cursor = 'pointer';
                        btn.title = '';
                    }
                }
            });
        }

        // Event listeners
        classEl.addEventListener('change', refreshUsedNumbers);
        subjectEl.addEventListener('change', refreshUsedNumbers);
        if (subjectEl.tagName === 'INPUT') {
            subjectEl.addEventListener('blur', refreshUsedNumbers);
        }

        testNoEl.addEventListener('input', function() {
            clearTimeout(debounceTimer);
            debounceTimer = setTimeout(checkTestNoDuplicate, 300);
        });

        // Trigger initial check if values already filled
        if (classEl.value && subjectEl.value) {
            refreshUsedNumbers();
        }

        return {
            refresh: refreshUsedNumbers,
            check: checkTestNoDuplicate,
            isDuplicate: () => isDuplicate
        };
    }
};

