/**
 * question_types_creation.js
 * Manages True/False, Fill in Blank, One-Word toggles, Excel template download,
 * paginated Local-Mode DataTable review modal with inline error fixing, and AI alternates.
 */

window.QTypesManager = {
    state: {
        true_false: false,
        fill_blank: false,
        one_word: false,
        excelData: null,
        reviewRows: [],
        reviewDt: null,
        metadata: {},
    },

    init: function () {},

    toggleType: function (typeName) {
        const toggleEl = document.getElementById('toggle_' + typeName);
        const cardEl = document.getElementById('card_' + typeName);
        const countInput = document.getElementById('input_' + typeName);
        if (!toggleEl || !cardEl || !countInput) return;
        const isChecked = toggleEl.checked;
        this.state[typeName] = isChecked;
        if (isChecked) {
            cardEl.style.display = 'flex';
            if (parseInt(countInput.value, 10) <= 0) countInput.value = 5;
        } else {
            cardEl.style.display = 'none';
            countInput.value = 0;
        }
        if (typeof updateTotal === 'function') updateTotal();
    },

    downloadTemplate: function () {
        window.location.href = '/api/download_question_template?mcq=1&true_false=1&fill_blank=1&one_word=1';
    },

    uploadXlsxFile: async function (file, metadata) {
        if (!file) {
            alert('Please choose an Excel file (.xlsx) first.');
            return;
        }
        const formData = new FormData();
        formData.append('file', file);
        const overlay = document.createElement('div');
        overlay.id = 'xlsxUploadLoadingOverlay';
        overlay.style.cssText = 'position:fixed;inset:0;background:rgba(15,23,42,0.7);z-index:99999;display:flex;align-items:center;justify-content:center;color:#fff;font-family:sans-serif;font-size:1.05rem;font-weight:600;';
        overlay.textContent = 'Parsing & Validating Excel Sheets...';
        document.body.appendChild(overlay);
        try {
            const res = await fetch('/api/upload_questions_xlsx', { method: 'POST', body: formData });
            const data = await res.json();
            if (overlay.parentNode) overlay.remove();
            if (data.status === 'success') {
                this.state.excelData = data;
                this.state.metadata = metadata || {};
                this.openReviewModal(data);
            } else {
                alert('Upload failed: ' + (data.message || 'Unknown error'));
            }
        } catch (e) {
            if (overlay.parentNode) overlay.remove();
            alert('Upload request failed: ' + e);
        }
    },

    _normalizeExcelRows: function (data) {
        const rows = [];
        let uid = 0;
        (data.valid_rows || []).forEach(r => {
            rows.push({
                _uid: uid++,
                _origin: 'valid',
                _isFlagged: false,
                error: '',
                qtype: r.question_type || 'MCQ',
                payload: r,
            });
        });
        (data.flagged_rows || []).forEach(f => {
            const d = Object.assign({ question_type: f.sheet || 'MCQ', question: f.question || '' }, f.data || {});
            rows.push({
                _uid: uid++,
                _origin: 'flagged',
                _isFlagged: true,
                rowNo: f.row,
                error: f.error || 'Missing required fields',
                qtype: f.sheet || d.question_type || 'MCQ',
                payload: d,
            });
        });
        this.state.reviewRows = rows;
        this._revalidateReviewRows();
    },

    _getPrimaryAns: function (row) {
        const p = row.payload;
        const qt = String(row.qtype || p.question_type || '').toLowerCase();
        if (qt.includes('true') || qt === 'tf') {
            return p.correct !== undefined ? (p.correct ? 'True' : 'False') : (p.correct_answer || '');
        }
        if (qt.includes('fill') || qt.includes('blank') || qt === 'fib') {
            return (p.blanks && p.blanks.length) ? p.blanks.map(b => b.answer || '').join(' | ') : (p.correct_answer || '');
        }
        if (qt.includes('one') || qt.includes('word')) {
            return p.answer || p.correct_answer || '';
        }
        return p.correct_answer || '';
    },

    _setPrimaryAns: function (row, val) {
        const p = row.payload;
        const qt = String(row.qtype || p.question_type || '').toLowerCase();
        if (qt.includes('true') || qt === 'tf') {
            p.correct_answer = val;
            p.correct = String(val).trim().toLowerCase() === 'true';
        } else if (qt.includes('fill') || qt.includes('blank') || qt === 'fib') {
            const parts = val.split('|').map(s => s.trim()).filter(Boolean);
            p.blanks = parts.map((ans, idx) => ({ index: idx + 1, answer: ans, alternates: (p.blanks && p.blanks[idx] && p.blanks[idx].alternates) || [] }));
            p.question_type = 'fill_blank';
        } else if (qt.includes('one') || qt.includes('word')) {
            p.answer = val;
            p.correct_answer = val;
            p.question_type = 'one_word';
        } else {
            p.correct_answer = val;
        }
    },

    _revalidateReviewRows: function () {
        let validCnt = 0;
        let flaggedCnt = 0;
        const typeCnt = { MCQ: 0, True_False: 0, Fill_Blank: 0, One_Word: 0 };

        this.state.reviewRows.forEach(r => {
            const p = r.payload;
            const qOk = Boolean(String(p.question || '').trim());
            const ansOk = Boolean(String(this._getPrimaryAns(r) || '').trim());
            const qt = String(r.qtype || p.question_type || '').toLowerCase();
            let optsOk = true;
            if (qt === 'mcq' || qt === '') {
                optsOk = Boolean(String(p.option_a || '').trim() && String(p.option_b || '').trim());
            }
            if (qOk && ansOk && optsOk) {
                r._isFlagged = false;
                r.error = '';
                validCnt++;
                if (qt.includes('true') || qt === 'tf') typeCnt.True_False++;
                else if (qt.includes('fill') || qt.includes('blank')) typeCnt.Fill_Blank++;
                else if (qt.includes('one') || qt.includes('word')) typeCnt.One_Word++;
                else typeCnt.MCQ++;
            } else {
                r._isFlagged = true;
                if (!r.error) {
                    r.error = !qOk ? 'Question required' : (!ansOk ? 'Answer required' : 'Options A & B required');
                }
                flaggedCnt++;
            }
        });

        const setTxt = (id, t) => { const e = document.getElementById(id); if (e) e.textContent = t; };
        setTxt('badgeMcq', 'MCQ: ' + typeCnt.MCQ);
        setTxt('badgeTf', 'True/False: ' + typeCnt.True_False);
        setTxt('badgeFb', 'Fill Blank: ' + typeCnt.Fill_Blank);
        setTxt('badgeOw', 'One-Word: ' + typeCnt.One_Word);
        setTxt('badgeValid', 'Valid: ' + validCnt);
        setTxt('badgeFlagged', 'Flagged: ' + flaggedCnt);
        setTxt('saveCount', String(validCnt));
    },

    openReviewModal: function (data) {
        const modal = document.getElementById('excelReviewModal');
        if (!modal) return;
        this._normalizeExcelRows(data);
        modal.style.display = 'block';

        const container = document.getElementById('excelReviewTableContainer');
        if (window.ShineDataTable && container) {
            container.textContent = '';
            const { el, pill, kvGrid } = window.ShineDataTable;
            const self = this;

            this.state.reviewDt = window.ShineDataTable.create({
                container,
                listId: 'excel_question_review',
                mode: 'local',
                rowPk: '_uid',
                localRows: this.state.reviewRows,
                countLabel: 'questions',
                showFlaggedFilter: true,
                syncUrl: false,
                searchPlaceholder: 'Search question, answer, sheet type...',
                filters: [
                    {
                        key: 'qtype',
                        label: 'Type',
                        allLabel: 'All types',
                        options: ['MCQ', 'true_false', 'fill_blank', 'one_word', 'Fill_Blank', 'One_Word'],
                    },
                ],
                localFilterFn: (r, q, filters) => {
                    if (filters.qtype && String(r.qtype || '').toLowerCase() !== filters.qtype.toLowerCase()) return false;
                    if (q) {
                        const ql = q.toLowerCase();
                        const hay = `${r.payload.question || ''} ${self._getPrimaryAns(r)} ${r.qtype || ''} ${r.error || ''}`.toLowerCase();
                        if (!hay.includes(ql)) return false;
                    }
                    return true;
                },
                columns: [
                    { key: '_uid', label: '#', render: r => el('span', { class: 'shine-dt-mono', text: String(r._uid + 1) }) },
                    { key: 'qtype', label: 'Type', render: r => pill(String(r.qtype || 'MCQ').toUpperCase(), 'indigo') },
                    {
                        key: 'question',
                        label: 'Question (Inline Editable)',
                        hideable: false,
                        render: r => {
                            const inp = el('input', {
                                type: 'text',
                                class: `shine-dt-inline-input ${!String(r.payload.question || '').trim() ? 'is-invalid' : ''}`,
                                value: r.payload.question || '',
                                placeholder: 'Enter question statement...',
                            });
                            inp.addEventListener('input', () => {
                                r.payload.question = inp.value;
                                self._revalidateReviewRows();
                            });
                            return el('div', { style: 'display:flex;flex-direction:column;gap:4px;' }, [
                                inp,
                                r.error ? el('span', { style: 'font-size:0.71rem;color:#b91c1c;font-weight:600;', text: `Row ${r.rowNo || r._uid + 1}: ${r.error}` }) : null,
                            ]);
                        },
                    },
                    {
                        key: 'primary_answer',
                        label: 'Primary Answer',
                        render: r => {
                            const inp = el('input', {
                                type: 'text',
                                class: `shine-dt-inline-input ${!self._getPrimaryAns(r).trim() ? 'is-invalid' : ''}`,
                                value: self._getPrimaryAns(r),
                                placeholder: 'Answer...',
                            });
                            inp.addEventListener('input', () => {
                                self._setPrimaryAns(r, inp.value);
                                self._revalidateReviewRows();
                            });
                            return inp;
                        },
                    },
                    {
                        key: 'alternates',
                        label: 'Alternates & AI',
                        render: r => {
                            const qt = String(r.qtype || '').toLowerCase();
                            const alts = (r.payload.blanks && r.payload.blanks.length)
                                ? r.payload.blanks.map(b => (b.alternates || []).join(', ')).filter(Boolean).join(' | ')
                                : (r.payload.alternates || []).join(' | ');
                            const wrap = el('div', { style: 'display:flex;flex-direction:column;gap:4px;' }, [
                                el('span', { id: `excel-alt-${r._uid}`, style: 'font-size:0.76rem;color:#475569;', text: alts || 'None' }),
                            ]);
                            if (!r._isFlagged && (qt.includes('one') || qt.includes('fill') || qt.includes('blank') || qt.includes('word'))) {
                                wrap.appendChild(el('button', {
                                    type: 'button',
                                    class: 'shine-dt-row-btn',
                                    text: 'AI Suggest',
                                    onClick: (e) => { e.stopPropagation(); self.suggestAlternatesWithAi(r, e.currentTarget); },
                                }));
                            }
                            return wrap;
                        },
                    },
                    {
                        key: 'status',
                        label: 'Status',
                        render: r => r._isFlagged ? pill('Flagged', 'red') : pill('Ready', 'green'),
                    },
                    { key: 'actions', label: 'Action', align: 'right', hideable: false },
                ],
                renderLocalDetail: (r, drawer) => {
                    const p = r.payload || {};
                    drawer.titleEl.textContent = `Excel Row #${r.rowNo || r._uid + 1} (${r.qtype})`;
                    drawer.bodyEl.textContent = '';
                    drawer.footEl.textContent = '';
                    drawer.bodyEl.appendChild(kvGrid([
                        ['Type', r.qtype],
                        ['Status', r._isFlagged ? 'Flagged' : 'Ready'],
                        ['Option A', p.option_a],
                        ['Option B', p.option_b],
                        ['Option C', p.option_c],
                        ['Option D', p.option_d],
                        ['Primary Answer', self._getPrimaryAns(r)],
                        ['Error', r.error || 'None'],
                    ]));
                },
            });
        }
    },

    suggestAlternatesWithAi: async function (row, btn) {
        const q = row.payload;
        btn.disabled = true;
        btn.textContent = 'Suggesting...';
        try {
            const primary = this._getPrimaryAns(row).split('|')[0].trim();
            const res = await fetch('/api/suggest_alternates_ai', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ question: q.question, answer: primary, question_type: q.question_type || row.qtype }),
            });
            const data = await res.json();
            if (data.status === 'success' && data.suggestions && data.suggestions.length) {
                if (q.blanks && q.blanks.length) q.blanks[0].alternates = data.suggestions;
                else q.alternates = data.suggestions;
                const box = document.getElementById(`excel-alt-${row._uid}`);
                if (box) box.textContent = data.suggestions.join(' | ');
                btn.textContent = 'Added';
            } else {
                btn.textContent = 'No Suggestions';
                btn.disabled = false;
            }
        } catch (_) {
            btn.textContent = 'AI Error';
            btn.disabled = false;
        }
    },

    saveValidQuestions: async function () {
        this._revalidateReviewRows();
        const validRows = this.state.reviewRows.filter(r => !r._isFlagged).map(r => r.payload);
        if (!validRows.length) {
            alert('No valid questions to save.');
            return;
        }
        const meta = this.state.metadata || {};
        const payload = {
            questions: validRows,
            class: meta.class || document.getElementById('uploadClassSelect')?.value || document.getElementById('classSelect')?.value || '',
            section: meta.section || document.getElementById('uploadSectionSelect')?.value || document.getElementById('sectionSelect')?.value || '',
            subject: meta.subject || document.getElementById('uploadSubjectInput')?.value || document.getElementById('uploadSubjectSelect')?.value || document.getElementById('subjectInput')?.value || '',
            chapter: meta.chapter || document.querySelector('#upload-tab input[name="chapter"]')?.value || document.querySelector('input[name="chapter"]')?.value || '',
            test_no: meta.test_no || document.getElementById('uploadTestNoCustom')?.value || document.getElementById('uploadTestNoSelect')?.value || document.getElementById('testNoCustom')?.value || 'Test01',
            board: meta.board || document.getElementById('uploadBoardSelect')?.value || document.getElementById('boardSelect')?.value || 'CBSE',
            output_mode: meta.output_mode || 'cbt',
        };
        const saveBtn = document.getElementById('btnSaveExcelQuestions');
        if (saveBtn) saveBtn.disabled = true;
        try {
            const res = await fetch('/api/save_reviewed_questions', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload),
            });
            const data = await res.json();
            if (data.status === 'success') {
                alert(`Success: ${data.message}`);
                window.location.reload();
            } else {
                alert(`Error saving: ${data.message || 'Unknown error'}`);
                if (saveBtn) saveBtn.disabled = false;
            }
        } catch (e) {
            alert(`Request failed: ${e}`);
            if (saveBtn) saveBtn.disabled = false;
        }
    },
};

function closeExcelReviewModal() {
    const modal = document.getElementById('excelReviewModal');
    if (modal) modal.style.display = 'none';
}
