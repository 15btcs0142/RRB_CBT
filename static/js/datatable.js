/**
 * SHINE Reusable DataTable Component (Server Mode + Local Mode)
 * Zero CDNs, inline SVG icons, strict textContent XSS safety, AbortController,
 * localStorage persistence for rows-per-page & visible columns, Shift-range
 * selection, server filter-mode bulk actions, and slide-over details drawer.
 */
(function (global) {
    'use strict';

    const AVATAR_PALETTE = [
        ['#e0e7ff', '#3730a3'],
        ['#dcfce7', '#166534'],
        ['#fef3c7', '#92400e'],
        ['#fce7f3', '#9d174d'],
        ['#ccfbf1', '#115e59'],
        ['#ede9fe', '#5b21b6'],
        ['#ffedd5', '#9a3412'],
        ['#e0f2fe', '#075985'],
    ];

    const SVG_NS = 'http://www.w3.org/2000/svg';

    function makeSvg(paths, size, viewBox) {
        const svg = document.createElementNS(SVG_NS, 'svg');
        svg.setAttribute('width', String(size || 16));
        svg.setAttribute('height', String(size || 16));
        svg.setAttribute('viewBox', viewBox || '0 0 24 24');
        svg.setAttribute('fill', 'none');
        svg.setAttribute('stroke', 'currentColor');
        svg.setAttribute('stroke-width', '2');
        svg.setAttribute('stroke-linecap', 'round');
        svg.setAttribute('stroke-linejoin', 'round');
        svg.setAttribute('aria-hidden', 'true');
        paths.forEach(p => {
            const node = document.createElementNS(SVG_NS, p.tag || 'path');
            Object.keys(p).forEach(k => {
                if (k !== 'tag') node.setAttribute(k, p[k]);
            });
            svg.appendChild(node);
        });
        return svg;
    }

    const ICONS = {
        search: () => makeSvg([
            { tag: 'circle', cx: '11', cy: '11', r: '7' },
            { tag: 'path', d: 'M21 21l-4.35-4.35' },
        ], 15),
        refresh: () => makeSvg([
            { tag: 'path', d: 'M21 12a9 9 0 1 1-2.64-6.36' },
            { tag: 'polyline', points: '21 3 21 9 15 9' },
        ], 16),
        eye: () => makeSvg([
            { tag: 'path', d: 'M1 12s4-7 11-7 11 7 11 7-4 7-11 7-11-7-11-7z' },
            { tag: 'circle', cx: '12', cy: '12', r: '3' },
        ], 15),
        columns: () => makeSvg([
            { tag: 'rect', x: '3', y: '3', width: '7', height: '18', rx: '1' },
            { tag: 'rect', x: '14', y: '3', width: '7', height: '18', rx: '1' },
        ], 14),
        first: () => makeSvg([
            { tag: 'polyline', points: '17 18 11 12 17 6' },
            { tag: 'line', x1: '7', y1: '6', x2: '7', y2: '18' },
        ], 14),
        prev: () => makeSvg([{ tag: 'polyline', points: '15 18 9 12 15 6' }], 14),
        next: () => makeSvg([{ tag: 'polyline', points: '9 18 15 12 9 6' }], 14),
        last: () => makeSvg([
            { tag: 'polyline', points: '7 18 13 12 7 6' },
            { tag: 'line', x1: '17', y1: '6', x2: '17', y2: '18' },
        ], 14),
        sortNeutral: () => makeSvg([
            { tag: 'path', d: 'M7 15l5 5 5-5' },
            { tag: 'path', d: 'M7 9l5-5 5 5' },
        ], 12),
        sortAsc: () => makeSvg([{ tag: 'path', d: 'M7 14l5-5 5 5' }], 12),
        sortDesc: () => makeSvg([{ tag: 'path', d: 'M7 10l5 5 5-5' }], 12),
        close: () => makeSvg([
            { tag: 'line', x1: '18', y1: '6', x2: '6', y2: '18' },
            { tag: 'line', x1: '6', y1: '6', x2: '18', y2: '18' },
        ], 15),
        edit: () => makeSvg([
            { tag: 'path', d: 'M12 20h9' },
            { tag: 'path', d: 'M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z' },
        ], 13),
        trash: () => makeSvg([
            { tag: 'polyline', points: '3 6 5 6 21 6' },
            { tag: 'path', d: 'M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6' },
            { tag: 'path', d: 'M10 11v6' },
            { tag: 'path', d: 'M14 11v6' },
        ], 13),
        check: () => makeSvg([{ tag: 'polyline', points: '20 6 9 17 4 12' }], 13),
        plus: () => makeSvg([
            { tag: 'line', x1: '12', y1: '5', x2: '12', y2: '19' },
            { tag: 'line', x1: '5', y1: '12', x2: '19', y2: '12' },
        ], 15),
        upload: () => makeSvg([
            { tag: 'path', d: 'M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4' },
            { tag: 'polyline', points: '17 8 12 3 7 8' },
            { tag: 'line', x1: '12', y1: '3', x2: '12', y2: '15' },
        ], 15),
    };

    function el(tag, attrs, children) {
        const node = document.createElement(tag);
        if (attrs) {
            Object.keys(attrs).forEach(k => {
                const v = attrs[k];
                if (v === undefined || v === null) return;
                if (k === 'class') node.className = v;
                else if (k === 'text') node.textContent = String(v);
                else if (k === 'style') node.style.cssText = v;
                else if (k === 'dataset') {
                    Object.keys(v).forEach(dk => { node.dataset[dk] = v[dk]; });
                } else if (k.startsWith('on') && typeof v === 'function') {
                    node.addEventListener(k.slice(2).toLowerCase(), v);
                } else if (k === 'disabled' || k === 'checked' || k === 'readOnly' || k === 'selected') {
                    node[k] = Boolean(v);
                } else {
                    node.setAttribute(k, String(v));
                }
            });
        }
        if (children !== undefined && children !== null) {
            const list = Array.isArray(children) ? children : [children];
            list.forEach(c => {
                if (c === null || c === undefined || c === false) return;
                if (typeof c === 'string' || typeof c === 'number') {
                    node.appendChild(document.createTextNode(String(c)));
                } else {
                    node.appendChild(c);
                }
            });
        }
        return node;
    }

    function avatarStyle(seedText) {
        const str = String(seedText || 'A');
        let h = 0;
        for (let i = 0; i < str.length; i++) {
            h = (h * 31 + str.charCodeAt(i)) >>> 0;
        }
        return AVATAR_PALETTE[h % AVATAR_PALETTE.length];
    }

    function initialsOf(name) {
        const parts = String(name || '?').trim().split(/\s+/).filter(Boolean);
        if (!parts.length) return '?';
        if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
        return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
    }

    function pill(text, tone) {
        return el('span', { class: `shine-dt-pill shine-dt-pill-${tone || 'slate'}`, text: text || '—' });
    }

    function avatarCell(primary, sub) {
        const [bg, fg] = avatarStyle(primary || sub);
        const av = el('span', {
            class: 'shine-dt-avatar',
            style: `background:${bg};color:${fg};`,
            text: initialsOf(primary),
        });
        const textWrap = el('div', { style: 'min-width:0;display:flex;flex-direction:column;' }, [
            el('span', { class: 'shine-dt-primary-text', text: primary || 'Unnamed' }),
            sub ? el('span', { class: 'shine-dt-subtext', text: sub }) : null,
        ]);
        return el('div', { class: 'shine-dt-avatar-cell' }, [av, textWrap]);
    }

    function randomToken() {
        return 'tok_' + Date.now().toString(36) + '_' + Math.random().toString(36).slice(2, 9);
    }

    function safeStorageGet(key) {
        try { return global.localStorage ? global.localStorage.getItem(key) : null; }
        catch (_) { return null; }
    }

    function safeStorageSet(key, val) {
        try { if (global.localStorage) global.localStorage.setItem(key, val); }
        catch (_) {}
    }

    let toastStackEl = null;

    function showToast(msg, type) {
        if (!toastStackEl) {
            toastStackEl = el('div', { class: 'shine-dt-toast-stack' });
            document.body.appendChild(toastStackEl);
        }
        const t = el('div', { class: `shine-dt-toast ${type || 'info'}` }, [
            el('span', { style: 'flex:1;', text: msg || '' }),
            el('button', {
                type: 'button',
                style: 'background:none;border:none;color:#64748b;cursor:pointer;padding:0;display:inline-flex;',
                onClick: () => t.remove(),
            }, [ICONS.close()]),
        ]);
        toastStackEl.appendChild(t);
        setTimeout(() => { if (t.parentNode) t.remove(); }, 4200);
    }

    function showConfirm(opts) {
        return new Promise(resolve => {
            const title = (typeof opts === 'string') ? opts : (opts.title || 'Confirm');
            const message = (typeof opts === 'string') ? '' : (opts.message || '');
            const confirmLabel = (opts && opts.confirmLabel) || 'Confirm';
            const danger = opts && opts.variant === 'danger';
            const ov = el('div', { class: 'shine-dt-confirm-overlay' });
            const cancelBtn = el('button', { type: 'button', class: 'shine-dt-sec-btn', text: (opts && opts.cancelLabel) || 'Cancel' });
            const okBtn = el('button', {
                type: 'button',
                class: danger ? 'shine-dt-bulk-btn danger' : 'shine-dt-cta-btn',
                style: 'height:36px;padding:0 16px;',
                text: confirmLabel,
            });
            const box = el('div', { class: 'shine-dt-confirm-box' }, [
                el('h4', { class: 'shine-dt-confirm-title', text: title }),
                el('div', { class: 'shine-dt-confirm-msg', text: message }),
                el('div', { class: 'shine-dt-confirm-foot' }, [cancelBtn, okBtn]),
            ]);
            ov.appendChild(box);
            document.body.appendChild(ov);
            const cleanup = (val) => { ov.remove(); resolve(val); };
            cancelBtn.addEventListener('click', () => cleanup(false));
            okBtn.addEventListener('click', () => cleanup(true));
            ov.addEventListener('click', (e) => { if (e.target === ov) cleanup(false); });
        });
    }

    // ─── Shared Drawer Singleton ────────────────────────────────────────────
    let drawerDom = null;

    function ensureDrawer() {
        if (drawerDom) return drawerDom;
        const closeBtn = el('button', { type: 'button', class: 'shine-dt-drawer-close', 'aria-label': 'Close details' }, [ICONS.close()]);
        const titleEl = el('h3', { class: 'shine-dt-drawer-title', text: 'Details' });
        const bodyEl = el('div', { class: 'shine-dt-drawer-body' });
        const footEl = el('div', { class: 'shine-dt-drawer-foot' });
        const drawer = el('div', { class: 'shine-dt-drawer', role: 'dialog', 'aria-modal': 'true' }, [
            el('div', { class: 'shine-dt-drawer-head' }, [titleEl, closeBtn]),
            bodyEl,
            footEl,
        ]);
        const backdrop = el('div', { class: 'shine-dt-drawer-backdrop' }, [drawer]);
        document.body.appendChild(backdrop);

        const api = {
            backdrop, titleEl, bodyEl, footEl,
            onClose: null,
            close: function () {
                backdrop.classList.remove('open');
                if (typeof api.onClose === 'function') api.onClose();
            },
        };
        closeBtn.addEventListener('click', () => api.close());
        backdrop.addEventListener('click', (e) => {
            if (e.target === backdrop) api.close();
        });
        document.addEventListener('keydown', (e) => {
            if (e.key === 'Escape' && backdrop.classList.contains('open')) api.close();
        });
        drawerDom = api;
        return api;
    }

    function kvGrid(pairs) {
        return el('div', { class: 'shine-dt-kv-grid' }, pairs.map(([label, val]) =>
            el('div', { class: 'shine-dt-kv-item' }, [
                el('span', { class: 'shine-dt-kv-label', text: label }),
                el('span', { class: 'shine-dt-kv-val', text: (val === undefined || val === null || val === '') ? '—' : String(val) }),
            ])
        ));
    }

    // ─── DataTable Instance ─────────────────────────────────────────────────
    function createTable(opts) {
        const root = typeof opts.container === 'string' ? document.querySelector(opts.container) : opts.container;
        if (!root) throw new Error('DataTable container not found');

        const listId = opts.listId || 'list';
        const mode = opts.mode || 'server'; // 'server' | 'local'
        const apiUrl = opts.apiUrl || `/admin/api/lists/${listId}`;
        const detailUrl = opts.detailUrl || apiUrl;
        const bulkUrl = opts.bulkUrl || `${apiUrl}/bulk`;
        const rowPk = opts.rowPk || 'id';
        const countLabel = opts.countLabel || 'records';
        const columns = opts.columns || [];
        const filterDefs = opts.filters || [];
        const selectable = Boolean(opts.selectable);
        const bulkActions = opts.bulkActions || [];
        const syncUrl = opts.syncUrl !== false;

        const savedRows = parseInt(safeStorageGet(`shine_dt_rows_${listId}`) || '', 10);
        const urlParams = syncUrl ? new URLSearchParams(global.location.search) : new URLSearchParams();
        const initPerPage = [10, 15, 20, 25, 50, 100].includes(parseInt(urlParams.get('per_page'), 10))
            ? parseInt(urlParams.get('per_page'), 10)
            : ([10, 15, 20, 25, 50, 100].includes(savedRows) ? savedRows : (opts.defaultPerPage || 15));

        let hiddenCols = {};
        try {
            hiddenCols = JSON.parse(safeStorageGet(`shine_dt_cols_${listId}`) || '{}') || {};
        } catch (_) { hiddenCols = {}; }

        const state = {
            page: Math.max(1, parseInt(urlParams.get('page') || '1', 10) || 1),
            perPage: initPerPage,
            q: urlParams.get('q') || '',
            sort: urlParams.get('sort') || opts.defaultSort || '',
            dir: urlParams.get('dir') || opts.defaultDir || 'asc',
            filters: {},
            onlyFlagged: false,
            total: 0,
            totalPages: 1,
            items: [],
            facets: {},
            localAllRows: Array.isArray(opts.localRows) ? opts.localRows.slice() : [],
            viewId: syncUrl ? (urlParams.get('view') || '') : '',
            // Selection state
            selectionMode: 'ids', // 'ids' | 'filter'
            selectedIds: new Set(),
            excludedIds: new Set(),
            lastClickedIdx: null,
            // Live polling state
            pollPaused: false,
            lastUpdatedAt: null,
            isLoading: false,
        };

        filterDefs.forEach(f => {
            const uVal = syncUrl ? urlParams.get(f.key) : null;
            state.filters[f.key] = (uVal !== null && uVal !== '') ? uVal : (f.defaultValue || '');
        });

        let abortCtrl = null;
        let searchTimer = null;
        let pollTimer = null;
        let ageTimer = null;
        let facetsLoaded = false;

        // ── Build Scaffold DOM ──
        const card = el('div', { class: 'shine-dt-card' });
        root.appendChild(card);

        // Toolbar
        const searchInput = el('input', {
            type: 'text',
            class: 'shine-dt-search-input',
            placeholder: opts.searchPlaceholder || 'Search...',
            value: state.q,
            'aria-label': opts.searchPlaceholder || 'Search',
        });
        const clearSearchBtn = el('button', {
            type: 'button',
            class: `shine-dt-search-clear${state.q ? ' visible' : ''}`,
            title: 'Clear search',
        }, [ICONS.close()]);
        const searchWrap = el('div', { class: 'shine-dt-search-wrap' }, [
            el('span', { class: 'shine-dt-search-icon' }, [ICONS.search()]),
            searchInput,
            clearSearchBtn,
        ]);

        const filterEls = {};
        const toolbarLeft = el('div', { class: 'shine-dt-toolbar-left' }, [searchWrap]);

        filterDefs.forEach(f => {
            let inputEl;
            if (f.type === 'date') {
                inputEl = el('input', {
                    type: 'date',
                    class: 'shine-dt-date-input',
                    value: state.filters[f.key] || '',
                    'aria-label': f.label || f.key,
                });
            } else {
                inputEl = el('select', { class: 'shine-dt-select', 'aria-label': f.label || f.key });
                inputEl.appendChild(el('option', { value: '', text: f.allLabel || `All ${f.label || f.key}` }));
                (f.options || []).forEach(opt => {
                    const val = typeof opt === 'object' ? opt.value : opt;
                    const lbl = typeof opt === 'object' ? opt.label : opt;
                    inputEl.appendChild(el('option', { value: val, text: lbl }));
                });
                inputEl.value = state.filters[f.key] || '';
            }
            inputEl.addEventListener('change', () => {
                state.filters[f.key] = inputEl.value;
                state.page = 1;
                clearSelection();
                load();
            });
            filterEls[f.key] = inputEl;
            toolbarLeft.appendChild(inputEl);
        });

        let flaggedToggleBtn = null;
        if (mode === 'local' && opts.showFlaggedFilter) {
            flaggedToggleBtn = el('button', { type: 'button', class: 'shine-dt-toggle-pill', text: 'Only Flagged' });
            flaggedToggleBtn.addEventListener('click', () => {
                state.onlyFlagged = !state.onlyFlagged;
                flaggedToggleBtn.classList.toggle('active', state.onlyFlagged);
                state.page = 1;
                load();
            });
            toolbarLeft.appendChild(flaggedToggleBtn);
        }

        const matchCountEl = el('span', { class: 'shine-dt-match-count', text: '' });
        toolbarLeft.appendChild(matchCountEl);

        // Right toolbar: Rows + Columns
        const rowsSel = el('select', { class: 'shine-dt-select', 'aria-label': 'Rows per page' },
            [10, 15, 20, 25, 50, 100].map(n => el('option', { value: String(n), text: String(n), selected: n === state.perPage }))
        );
        rowsSel.addEventListener('change', () => {
            state.perPage = parseInt(rowsSel.value, 10) || 15;
            safeStorageSet(`shine_dt_rows_${listId}`, String(state.perPage));
            state.page = 1;
            load();
        });

        const colBtn = el('button', { type: 'button', class: 'shine-dt-col-btn' }, [ICONS.columns(), 'Columns']);
        const colMenu = el('div', { class: 'shine-dt-col-menu' });
        const colPickerWrap = el('div', { class: 'shine-dt-col-picker-wrap' }, [colBtn, colMenu]);

        function rebuildColMenu() {
            colMenu.textContent = '';
            columns.forEach(c => {
                if (c.hideable === false) return;
                const chk = el('input', { type: 'checkbox', checked: !hiddenCols[c.key] });
                chk.addEventListener('change', () => {
                    if (chk.checked) delete hiddenCols[c.key];
                    else hiddenCols[c.key] = true;
                    safeStorageSet(`shine_dt_cols_${listId}`, JSON.stringify(hiddenCols));
                    renderHeader();
                    renderRows();
                });
                colMenu.appendChild(el('label', null, [chk, c.label]));
            });
        }
        rebuildColMenu();
        colBtn.addEventListener('click', (e) => {
            e.stopPropagation();
            colMenu.classList.toggle('open');
        });
        document.addEventListener('click', (e) => {
            if (!colPickerWrap.contains(e.target)) colMenu.classList.remove('open');
        });

        const toolbarRight = el('div', { class: 'shine-dt-toolbar-right' }, [
            el('div', { class: 'shine-dt-rows-wrap' }, ['Rows', rowsSel]),
            colPickerWrap,
        ]);
        if (opts.extraToolbarRight) {
            toolbarRight.appendChild(opts.extraToolbarRight);
        }

        const toolbar = el('div', { class: 'shine-dt-toolbar' }, [toolbarLeft, toolbarRight]);
        card.appendChild(toolbar);

        // Bulk Bar
        const bulkBar = el('div', { class: 'shine-dt-bulk-bar' });
        card.appendChild(bulkBar);

        // Table
        const thead = el('thead');
        const tbody = el('tbody');
        const table = el('table', { class: 'shine-dt-table' }, [thead, tbody]);
        const tableWrap = el('div', { class: 'shine-dt-table-wrap' }, [table]);
        card.appendChild(tableWrap);

        // Footer
        const footerLeft = el('div', { class: 'shine-dt-footer-left' });
        const rangeEl = el('span', { class: 'shine-dt-range' });
        const btnFirst = el('button', { type: 'button', class: 'shine-dt-pg-btn', title: 'First page' }, [ICONS.first()]);
        const btnPrev = el('button', { type: 'button', class: 'shine-dt-pg-btn', title: 'Previous page' }, [ICONS.prev()]);
        const pageLabelEl = el('span', { class: 'shine-dt-page-label' });
        const btnNext = el('button', { type: 'button', class: 'shine-dt-pg-btn', title: 'Next page' }, [ICONS.next()]);
        const btnLast = el('button', { type: 'button', class: 'shine-dt-pg-btn', title: 'Last page' }, [ICONS.last()]);

        btnFirst.addEventListener('click', () => goToPage(1));
        btnPrev.addEventListener('click', () => goToPage(state.page - 1));
        btnNext.addEventListener('click', () => goToPage(state.page + 1));
        btnLast.addEventListener('click', () => goToPage(state.totalPages));

        const footerRight = el('div', { class: 'shine-dt-footer-right' }, [
            rangeEl,
            el('div', { class: 'shine-dt-pager' }, [btnFirst, btnPrev, pageLabelEl, btnNext, btnLast]),
        ]);
        const footer = el('div', { class: 'shine-dt-footer' }, [footerLeft, footerRight]);
        card.appendChild(footer);

        // Live Polling Footer Pill
        let pollAgeEl = null;
        let pollToggleBtn = null;
        if (opts.pollIntervalMs > 0) {
            pollAgeEl = el('span', { text: 'Live' });
            pollToggleBtn = el('button', { type: 'button', class: 'shine-dt-bulk-link', text: 'Pause auto-refresh' });
            pollToggleBtn.addEventListener('click', () => {
                state.pollPaused = !state.pollPaused;
                pollToggleBtn.textContent = state.pollPaused ? 'Resume auto-refresh' : 'Pause auto-refresh';
            });
            footerLeft.appendChild(pollAgeEl);
            footerLeft.appendChild(pollToggleBtn);
        }

        // External Refresh Button hook
        if (opts.refreshButton) {
            const rb = typeof opts.refreshButton === 'string' ? document.querySelector(opts.refreshButton) : opts.refreshButton;
            if (rb) {
                rb.addEventListener('click', () => load({ resetFacets: true }));
            }
        }

        function setRefreshSpin(on) {
            if (!opts.refreshButton) return;
            const rb = typeof opts.refreshButton === 'string' ? document.querySelector(opts.refreshButton) : opts.refreshButton;
            if (rb) rb.classList.toggle('is-spinning', Boolean(on));
        }

        function visibleColumns() {
            return columns.filter(c => c.hideable === false || !hiddenCols[c.key]);
        }

        function syncQueryString() {
            if (!syncUrl || mode === 'local') return;
            const p = new URLSearchParams();
            if (state.page > 1) p.set('page', String(state.page));
            if (state.perPage !== 15) p.set('per_page', String(state.perPage));
            if (state.q) p.set('q', state.q);
            if (state.sort && state.sort !== (opts.defaultSort || '')) p.set('sort', state.sort);
            if (state.dir && state.dir !== (opts.defaultDir || 'asc')) p.set('dir', state.dir);
            Object.keys(state.filters).forEach(k => {
                if (state.filters[k]) p.set(k, state.filters[k]);
            });
            if (state.viewId) p.set('view', String(state.viewId));
            const qs = p.toString();
            const nextUrl = global.location.pathname + (qs ? '?' + qs : '');
            global.history.replaceState(null, '', nextUrl);
        }

        function goToPage(p) {
            const target = Math.max(1, Math.min(state.totalPages, p));
            if (target === state.page) return;
            state.page = target;
            load();
        }

        // ── Selection Management ──
        function selectedCount() {
            if (state.selectionMode === 'filter') {
                return Math.max(0, state.total - state.excludedIds.size);
            }
            return state.selectedIds.size;
        }

        function isRowSelected(row) {
            const idStr = String(row[rowPk]);
            if (state.selectionMode === 'filter') {
                return row.can_select !== false && !state.excludedIds.has(idStr);
            }
            return state.selectedIds.has(idStr);
        }

        function clearSelection() {
            state.selectionMode = 'ids';
            state.selectedIds.clear();
            state.excludedIds.clear();
            state.lastClickedIdx = null;
            updateBulkBar();
        }

        function updateBulkBar() {
            if (!selectable) {
                bulkBar.classList.remove('visible');
                return;
            }
            const cnt = selectedCount();
            if (cnt === 0) {
                bulkBar.classList.remove('visible');
                return;
            }
            bulkBar.classList.add('visible');
            bulkBar.textContent = '';

            const info = el('div', { class: 'shine-dt-bulk-info' });
            const lbl = state.selectionMode === 'filter'
                ? `All ${cnt} matching ${countLabel} selected`
                : `${cnt} selected`;
            info.appendChild(el('strong', { text: lbl }));

            const selectableOnPage = state.items.filter(r => r.can_select !== false);
            const allPageChecked = selectableOnPage.length > 0 && selectableOnPage.every(r => isRowSelected(r));
            if (mode === 'server' && state.selectionMode === 'ids' && allPageChecked && state.total > selectableOnPage.length) {
                const selectAllMatchingBtn = el('button', {
                    type: 'button',
                    class: 'shine-dt-bulk-link',
                    text: `Select all ${state.total} matching ${countLabel}?`,
                });
                selectAllMatchingBtn.addEventListener('click', () => {
                    state.selectionMode = 'filter';
                    state.excludedIds.clear();
                    updateBulkBar();
                    renderRows();
                });
                info.appendChild(selectAllMatchingBtn);
            }

            const clearBtn = el('button', { type: 'button', class: 'shine-dt-bulk-link', text: 'Clear' });
            clearBtn.addEventListener('click', () => {
                clearSelection();
                renderHeader();
                renderRows();
            });
            info.appendChild(clearBtn);

            const acts = el('div', { class: 'shine-dt-bulk-actions' });
            bulkActions.forEach(ba => {
                const btn = el('button', {
                    type: 'button',
                    class: `shine-dt-bulk-btn ${ba.variant || ''}`,
                    text: ba.label,
                });
                btn.addEventListener('click', () => runBulkAction(ba, btn));
                acts.appendChild(btn);
            });

            bulkBar.appendChild(info);
            bulkBar.appendChild(acts);
        }

        async function runBulkAction(ba, triggerBtn) {
            const cnt = selectedCount();
            if (cnt === 0) return;
            if (ba.onCustomClick) {
                ba.onCustomClick(getSelectionPayload(), api);
                return;
            }
            if (ba.confirmText) {
                const ok = await showConfirm({
                    title: ba.label,
                    message: ba.confirmText.replace('{count}', String(cnt)),
                    confirmLabel: ba.label,
                    variant: ba.variant === 'danger' ? 'danger' : 'primary',
                });
                if (!ok) return;
            }
            let extraParams = {};
            if (typeof ba.collectParams === 'function') {
                extraParams = await ba.collectParams(cnt, getSelectionPayload());
                if (extraParams === null) return; // cancelled by modal
            }

            const reqBody = Object.assign(getSelectionPayload(), {
                action: ba.action,
                token: randomToken(),
                params: extraParams || {},
            });

            triggerBtn.disabled = true;
            try {
                const res = await fetch(bulkUrl, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest' },
                    body: JSON.stringify(reqBody),
                });
                const data = await res.json();
                const summary = data.message || `${data.done || 0} processed, ${data.skipped || 0} skipped, ${data.failed || 0} failed.`;
                showToast(summary, data.failed > 0 ? 'warning' : (res.ok ? 'success' : 'error'));
                if (res.ok) {
                    clearSelection();
                    load({ resetFacets: true });
                }
            } catch (err) {
                showToast('Bulk action failed: ' + err.message, 'error');
            } finally {
                triggerBtn.disabled = false;
            }
        }

        function getSelectionPayload() {
            if (state.selectionMode === 'filter') {
                return {
                    mode: 'filter',
                    excluded_ids: Array.from(state.excludedIds),
                    filters: Object.assign({}, state.filters),
                    q: state.q,
                };
            }
            return {
                mode: 'ids',
                ids: Array.from(state.selectedIds),
            };
        }

        // ── Render Table Header ──
        function renderHeader() {
            thead.textContent = '';
            const tr = el('tr');
            if (selectable) {
                const selectableOnPage = state.items.filter(r => r.can_select !== false);
                const allChecked = selectableOnPage.length > 0 && selectableOnPage.every(r => isRowSelected(r));
                const masterChk = el('input', {
                    type: 'checkbox',
                    class: 'shine-dt-checkbox',
                    checked: allChecked,
                    'aria-label': 'Select all rows on page',
                });
                masterChk.addEventListener('change', () => {
                    const checked = masterChk.checked;
                    selectableOnPage.forEach(r => {
                        const idStr = String(r[rowPk]);
                        if (state.selectionMode === 'filter') {
                            if (checked) state.excludedIds.delete(idStr);
                            else state.excludedIds.add(idStr);
                        } else {
                            if (checked) state.selectedIds.add(idStr);
                            else state.selectedIds.delete(idStr);
                        }
                    });
                    renderRows();
                    updateBulkBar();
                });
                tr.appendChild(el('th', { class: 'shine-dt-check-col' }, [masterChk]));
            }

            visibleColumns().forEach(col => {
                const isSorted = state.sort === col.key;
                const cls = [
                    col.sortable ? 'is-sortable' : '',
                    isSorted ? (state.dir === 'desc' ? 'sort-desc' : 'sort-asc') : '',
                ].filter(Boolean).join(' ');
                const sortIcon = col.sortable
                    ? el('span', { class: 'shine-dt-sort-icon' }, [
                        isSorted ? (state.dir === 'desc' ? ICONS.sortDesc() : ICONS.sortAsc()) : ICONS.sortNeutral()
                    ])
                    : null;
                const th = el('th', {
                    class: cls,
                    style: col.thStyle || (col.align ? `text-align:${col.align};` : ''),
                }, [el('span', { class: 'shine-dt-th-inner' }, [col.label, sortIcon])]);

                if (col.sortable) {
                    th.addEventListener('click', () => {
                        if (state.sort === col.key) {
                            state.dir = state.dir === 'asc' ? 'desc' : 'asc';
                        } else {
                            state.sort = col.key;
                            state.dir = col.defaultDir || 'asc';
                        }
                        state.page = 1;
                        load();
                    });
                }
                tr.appendChild(th);
            });
            thead.appendChild(tr);
        }

        // ── Render Table Body ──
        function renderSkeleton() {
            tbody.textContent = '';
            const colSpan = visibleColumns().length + (selectable ? 1 : 0);
            for (let i = 0; i < 8; i++) {
                const tds = [];
                for (let j = 0; j < colSpan; j++) {
                    tds.push(el('td', null, [el('div', { class: 'shine-dt-skeleton-bar', style: `width:${55 + ((i + j) * 13) % 40}%;` })]));
                }
                tbody.appendChild(el('tr', null, tds));
            }
        }

        function renderEmpty() {
            tbody.textContent = '';
            const colSpan = visibleColumns().length + (selectable ? 1 : 0);
            const clearBtn = el('button', { type: 'button', class: 'shine-dt-sec-btn', text: 'Clear Filters' });
            clearBtn.addEventListener('click', resetAllFilters);
            tbody.appendChild(el('tr', null, [
                el('td', { colspan: String(colSpan) }, [
                    el('div', { class: 'shine-dt-state-box' }, [
                        el('div', { class: 'shine-dt-state-title', text: opts.emptyTitle || 'No matching records found' }),
                        el('div', { text: opts.emptySubtitle || 'Try adjusting your search or filter criteria.' }),
                        clearBtn,
                    ]),
                ]),
            ]));
        }

        function renderError(msg) {
            tbody.textContent = '';
            const colSpan = visibleColumns().length + (selectable ? 1 : 0);
            const retryBtn = el('button', { type: 'button', class: 'shine-dt-cta-btn', text: 'Retry' });
            retryBtn.addEventListener('click', () => load());
            tbody.appendChild(el('tr', null, [
                el('td', { colspan: String(colSpan) }, [
                    el('div', { class: 'shine-dt-state-box' }, [
                        el('div', { class: 'shine-dt-state-title', style: 'color:#b91c1c;', text: 'Could not load records' }),
                        el('div', { text: msg || 'Please check server connection and try again.' }),
                        retryBtn,
                    ]),
                ]),
            ]));
        }

        function renderRows() {
            if (!state.items.length) {
                renderEmpty();
                return;
            }
            tbody.textContent = '';
            const visCols = visibleColumns();
            state.items.forEach((row, rowIdx) => {
                const selected = selectable && isRowSelected(row);
                const trCls = [
                    selected ? 'is-selected' : '',
                    row._isFlagged ? 'is-flagged' : '',
                ].filter(Boolean).join(' ');
                const tr = el('tr', { class: trCls });

                if (selectable) {
                    const eligible = row.can_select !== false;
                    const chk = el('input', {
                        type: 'checkbox',
                        class: 'shine-dt-checkbox',
                        checked: eligible && selected,
                        disabled: !eligible,
                        title: !eligible ? (row.ineligible_reason || 'Not selectable') : 'Select row',
                    });
                    if (eligible) {
                        chk.addEventListener('click', (e) => {
                            const checked = chk.checked;
                            if (e.shiftKey && state.lastClickedIdx !== null) {
                                const lo = Math.min(state.lastClickedIdx, rowIdx);
                                const hi = Math.max(state.lastClickedIdx, rowIdx);
                                for (let k = lo; k <= hi; k++) {
                                    const targetRow = state.items[k];
                                    if (!targetRow || targetRow.can_select === false) continue;
                                    const tid = String(targetRow[rowPk]);
                                    if (state.selectionMode === 'filter') {
                                        if (checked) state.excludedIds.delete(tid);
                                        else state.excludedIds.add(tid);
                                    } else {
                                        if (checked) state.selectedIds.add(tid);
                                        else state.selectedIds.delete(tid);
                                    }
                                }
                            } else {
                                const idStr = String(row[rowPk]);
                                if (state.selectionMode === 'filter') {
                                    if (checked) state.excludedIds.delete(idStr);
                                    else state.excludedIds.add(idStr);
                                } else {
                                    if (checked) state.selectedIds.add(idStr);
                                    else state.selectedIds.delete(idStr);
                                }
                            }
                            state.lastClickedIdx = rowIdx;
                            renderHeader();
                            renderRows();
                            updateBulkBar();
                        });
                    }
                    tr.appendChild(el('td', { class: 'shine-dt-check-col' }, [chk]));
                }

                visCols.forEach(col => {
                    const td = el('td', { style: col.tdStyle || (col.align ? `text-align:${col.align};` : '') });
                    if (col.key === 'actions' || col.type === 'actions') {
                        const actionsWrap = el('div', { class: 'shine-dt-actions' });
                        if (opts.enableDetailDrawer !== false && col.showEye !== false) {
                            const eyeBtn = el('button', {
                                type: 'button',
                                class: 'shine-dt-eye-btn',
                                title: 'View details',
                                'aria-label': 'View details',
                            }, [ICONS.eye()]);
                            eyeBtn.addEventListener('click', (e) => {
                                e.stopPropagation();
                                openDetail(row[rowPk], row);
                            });
                            actionsWrap.appendChild(eyeBtn);
                        }
                        if (typeof col.render === 'function') {
                            const custom = col.render(row, api, rowIdx);
                            if (Array.isArray(custom)) custom.forEach(c => c && actionsWrap.appendChild(c));
                            else if (custom) actionsWrap.appendChild(custom);
                        }
                        td.appendChild(actionsWrap);
                    } else if (typeof col.render === 'function') {
                        const rendered = col.render(row, api, rowIdx);
                        if (rendered !== null && rendered !== undefined) {
                            if (typeof rendered === 'string' || typeof rendered === 'number') {
                                td.textContent = String(rendered);
                            } else {
                                td.appendChild(rendered);
                            }
                        }
                    } else {
                        const raw = row[col.key];
                        td.textContent = (raw === null || raw === undefined || raw === '') ? '—' : String(raw);
                    }
                    tr.appendChild(td);
                });

                if (typeof opts.onRowClick === 'function') {
                    tr.style.cursor = 'pointer';
                    tr.addEventListener('click', (e) => {
                        if (e.target.closest('button, a, input, select')) return;
                        opts.onRowClick(row, api);
                    });
                }

                tbody.appendChild(tr);
            });
            if (typeof opts.onAfterRender === 'function') {
                opts.onAfterRender(state.items, tbody, api);
            }
        }

        function renderFooter() {
            const start = state.total === 0 ? 0 : (state.page - 1) * state.perPage + 1;
            const end = Math.min(state.total, state.page * state.perPage);
            rangeEl.textContent = '';
            rangeEl.appendChild(el('strong', { text: `${start} to ${end}` }));
            rangeEl.appendChild(document.createTextNode(' of '));
            rangeEl.appendChild(el('strong', { text: String(state.total) }));

            pageLabelEl.textContent = '';
            pageLabelEl.appendChild(document.createTextNode('Page '));
            pageLabelEl.appendChild(el('strong', { text: String(state.page) }));
            pageLabelEl.appendChild(document.createTextNode(' of '));
            pageLabelEl.appendChild(el('strong', { text: String(state.totalPages) }));

            btnFirst.disabled = state.page <= 1;
            btnPrev.disabled = state.page <= 1;
            btnNext.disabled = state.page >= state.totalPages;
            btnLast.disabled = state.page >= state.totalPages;

            matchCountEl.textContent = `${state.total.toLocaleString()} ${countLabel}`;
        }

        function populateDynamicFacets(facets) {
            if (!facets) return;
            state.facets = facets;
            filterDefs.forEach(f => {
                if (!f.facetKey || !filterEls[f.key]) return;
                const vals = facets[f.facetKey];
                if (!Array.isArray(vals)) return;
                const sel = filterEls[f.key];
                const current = state.filters[f.key] || '';
                sel.textContent = '';
                sel.appendChild(el('option', { value: '', text: f.allLabel || `All ${f.label || f.key}` }));
                vals.forEach(v => {
                    const optVal = typeof v === 'object' ? v.value : v;
                    const optLbl = typeof v === 'object' ? v.label : (f.optionPrefix ? `${f.optionPrefix}${v}` : v);
                    sel.appendChild(el('option', { value: optVal, text: optLbl }));
                });
                sel.value = current;
            });
            if (typeof opts.onFacets === 'function') opts.onFacets(facets, api);
        }

        // ── Data Loading (Server vs Local) ──
        async function load(loadOpts) {
            const silent = Boolean(loadOpts && loadOpts.silent);
            const resetFacets = Boolean(loadOpts && loadOpts.resetFacets);
            if (resetFacets) facetsLoaded = false;

            if (mode === 'local') {
                loadLocal();
                return;
            }

            if (abortCtrl) abortCtrl.abort();
            abortCtrl = new AbortController();
            state.isLoading = true;
            setRefreshSpin(!silent);
            if (!silent && state.items.length === 0) renderSkeleton();

            const qp = new URLSearchParams();
            qp.set('page', String(state.page));
            qp.set('per_page', String(state.perPage));
            if (state.q) qp.set('q', state.q);
            if (state.sort) qp.set('sort', state.sort);
            if (state.dir) qp.set('dir', state.dir);
            Object.keys(state.filters).forEach(k => {
                if (state.filters[k]) qp.set(k, state.filters[k]);
            });
            if (!facetsLoaded) qp.set('include_facets', '1');

            try {
                const res = await fetch(`${apiUrl}?${qp.toString()}`, {
                    signal: abortCtrl.signal,
                    headers: { 'X-Requested-With': 'XMLHttpRequest' },
                });
                const data = await res.json();
                if (!res.ok || data.status === 'error') {
                    throw new Error(data.message || `HTTP ${res.status}`);
                }
                state.items = data.items || [];
                state.total = data.total || 0;
                state.page = data.page || 1;
                state.perPage = data.per_page || state.perPage;
                state.totalPages = data.total_pages || 1;
                state.lastUpdatedAt = Date.now();
                if (data.facets) {
                    facetsLoaded = true;
                    populateDynamicFacets(data.facets);
                }
                renderHeader();
                renderRows();
                renderFooter();
                updateBulkBar();
                syncQueryString();
                if (typeof opts.onData === 'function') opts.onData(data, api);
            } catch (err) {
                if (err.name === 'AbortError') return;
                renderError(err.message);
                renderFooter();
            } finally {
                state.isLoading = false;
                setRefreshSpin(false);
            }
        }

        function loadLocal() {
            let filtered = state.localAllRows.filter(row => {
                if (state.onlyFlagged && !row._isFlagged) return false;
                if (typeof opts.localFilterFn === 'function') {
                    return opts.localFilterFn(row, state.q, state.filters);
                }
                if (state.q) {
                    const qLow = state.q.toLowerCase();
                    const hay = JSON.stringify(row).toLowerCase();
                    if (!hay.includes(qLow)) return false;
                }
                return true;
            });

            if (state.sort) {
                const col = columns.find(c => c.key === state.sort);
                const mul = state.dir === 'desc' ? -1 : 1;
                filtered = filtered.slice().sort((a, b) => {
                    if (col && typeof col.sortValue === 'function') {
                        const va = col.sortValue(a);
                        const vb = col.sortValue(b);
                        return va < vb ? -mul : (va > vb ? mul : 0);
                    }
                    const sa = String(a[state.sort] || '').toLowerCase();
                    const sb = String(b[state.sort] || '').toLowerCase();
                    return sa < sb ? -mul : (sa > sb ? mul : 0);
                });
            }

            state.total = filtered.length;
            state.totalPages = Math.max(1, Math.ceil(state.total / state.perPage));
            state.page = Math.min(state.page, state.totalPages);
            const start = (state.page - 1) * state.perPage;
            state.items = filtered.slice(start, start + state.perPage);
            renderHeader();
            renderRows();
            renderFooter();
            updateBulkBar();
            if (typeof opts.onData === 'function') {
                opts.onData({ total: state.total, items: state.items, allRows: state.localAllRows }, api);
            }
        }

        // ── Details Drawer ──
        async function openDetail(id, rowSnapshot) {
            const drawer = ensureDrawer();
            state.viewId = String(id);
            syncQueryString();
            drawer.onClose = () => {
                state.viewId = '';
                syncQueryString();
            };

            if (typeof opts.renderLocalDetail === 'function') {
                opts.renderLocalDetail(rowSnapshot, drawer, api);
                drawer.backdrop.classList.add('open');
                return;
            }

            drawer.titleEl.textContent = opts.detailTitle ? opts.detailTitle(rowSnapshot) : 'Record Details';
            drawer.bodyEl.textContent = '';
            drawer.bodyEl.appendChild(el('div', { class: 'shine-dt-skeleton-bar', style: 'width:80%;' }));
            drawer.bodyEl.appendChild(el('div', { class: 'shine-dt-skeleton-bar', style: 'width:60%;' }));
            drawer.footEl.textContent = '';
            drawer.backdrop.classList.add('open');

            try {
                const res = await fetch(`${detailUrl}/${encodeURIComponent(id)}`, {
                    headers: { 'X-Requested-With': 'XMLHttpRequest' },
                });
                const data = await res.json();
                if (!res.ok || data.status === 'error') {
                    throw new Error(data.message || `HTTP ${res.status}`);
                }
                drawer.bodyEl.textContent = '';
                drawer.footEl.textContent = '';
                if (typeof opts.renderDetail === 'function') {
                    opts.renderDetail(data, drawer, api);
                } else {
                    const rec = data.record || data;
                    drawer.bodyEl.appendChild(kvGrid(Object.keys(rec).slice(0, 14).map(k => [k, rec[k]])));
                }
            } catch (err) {
                drawer.bodyEl.textContent = '';
                drawer.bodyEl.appendChild(el('div', { style: 'color:#b91c1c;font-weight:600;', text: 'Failed to load details: ' + err.message }));
            }
        }

        function resetAllFilters() {
            searchInput.value = '';
            clearSearchBtn.classList.remove('visible');
            state.q = '';
            state.onlyFlagged = false;
            if (flaggedToggleBtn) flaggedToggleBtn.classList.remove('active');
            Object.keys(state.filters).forEach(k => {
                const def = filterDefs.find(f => f.key === k);
                state.filters[k] = (def && def.defaultValue) || '';
                if (filterEls[k]) filterEls[k].value = state.filters[k];
            });
            state.page = 1;
            clearSelection();
            load();
        }

        // Search debounce
        searchInput.addEventListener('input', () => {
            clearSearchBtn.classList.toggle('visible', Boolean(searchInput.value));
            clearTimeout(searchTimer);
            searchTimer = setTimeout(() => {
                state.q = searchInput.value.trim();
                state.page = 1;
                clearSelection();
                load();
            }, 300);
        });
        searchInput.addEventListener('keydown', (e) => {
            if (e.key === 'Enter') {
                clearTimeout(searchTimer);
                state.q = searchInput.value.trim();
                state.page = 1;
                clearSelection();
                load();
            }
        });
        clearSearchBtn.addEventListener('click', () => {
            searchInput.value = '';
            clearSearchBtn.classList.remove('visible');
            state.q = '';
            state.page = 1;
            clearSelection();
            load();
        });

        // Smart live polling
        if (opts.pollIntervalMs > 0) {
            pollTimer = setInterval(() => {
                if (state.pollPaused || state.isLoading) return;
                if (document.activeElement === searchInput) return;
                if (drawerDom && drawerDom.backdrop.classList.contains('open')) return;
                if (colMenu.classList.contains('open')) return;
                load({ silent: true, resetFacets: true });
            }, opts.pollIntervalMs);

            ageTimer = setInterval(() => {
                if (!pollAgeEl || !state.lastUpdatedAt) return;
                const secs = Math.max(0, Math.floor((Date.now() - state.lastUpdatedAt) / 1000));
                pollAgeEl.textContent = state.pollPaused
                    ? `Paused · Updated ${secs}s ago`
                    : `Updated ${secs}s ago`;
            }, 1000);
        }

        const api = {
            state,
            load,
            reload: () => load({ resetFacets: true }),
            setLocalRows: (rows, preservePage) => {
                state.localAllRows = Array.isArray(rows) ? rows : [];
                if (!preservePage) state.page = 1;
                loadLocal();
            },
            getLocalRows: () => state.localAllRows,
            openDetail,
            closeDetail: () => { if (drawerDom) drawerDom.close(); },
            clearSelection,
            resetFilters: resetAllFilters,
            setFilter: (k, val) => {
                state.filters[k] = val;
                if (filterEls[k]) filterEls[k].value = val;
                state.page = 1;
                load();
            },
            destroy: () => {
                clearInterval(pollTimer);
                clearInterval(ageTimer);
                if (abortCtrl) abortCtrl.abort();
            },
        };

        renderHeader();
        load();
        if (state.viewId && mode === 'server' && opts.enableDetailDrawer !== false) {
            openDetail(state.viewId, {});
        }
        return api;
    }

    global.ShineDataTable = {
        create: createTable,
        el,
        pill,
        avatarCell,
        kvGrid,
        ICONS,
        ensureDrawer,
        toast: showToast,
        confirm: showConfirm,
    };
})(window);
