/**
 * GATE Virtual Scientific Calculator & Formula Symbol Assistant
 * For RRB CBT Exam System
 * TCS iON / GATE 2026 Compatible
 */

(function () {
    window.ExamTools = window.ExamTools || {};

    let calcState = {
        angleMode: 'deg', // 'deg' or 'rad'
        expr: '',
        current: '0',
        memory: 0,
        hasEvaluated: false,
        isOpen: false,
        isMinimized: false
    };

    let activeExamInput = null;
    let subModeActive = false;
    let superModeActive = false;

    const SUB_MAP = { '0': '₀', '1': '₁', '2': '₂', '3': '₃', '4': '₄', '5': '₅', '6': '₆', '7': '₇', '8': '₈', '9': '₉', '+': '₊', '-': '₋' };
    const SUPER_MAP = { '0': '⁰', '1': '¹', '2': '²', '3': '³', '4': '⁴', '5': '⁵', '6': '⁶', '7': '⁷', '8': '⁸', '9': '⁹', '+': '⁺', '-': '⁻' };

    // ── 1. INITIALIZE CALCULATOR MODAL ───────────────────────────────────────
    function initExamCalculator(toolsConfig) {
        if (!toolsConfig || toolsConfig.calculator === 'none') {
            return;
        }

        const isScientific = (toolsConfig.calculator === 'scientific');
        const reasonText = toolsConfig.ai_reason || 'Assistive Tool Permitted';

        // Check if modal already exists
        let modal = document.getElementById('gateCalcModal');
        if (modal) return;

        modal = document.createElement('div');
        modal.id = 'gateCalcModal';
        modal.className = 'gate-calc-modal';
        modal.setAttribute('role', 'dialog');
        modal.setAttribute('aria-label', 'Scientific Calculator');

        modal.innerHTML = `
            <div class="gate-calc-header" id="gateCalcHeader">
                <div class="gate-calc-title">
                    <i class="fas fa-calculator"></i>
                    <span>${isScientific ? 'GATE Scientific Calculator' : 'Standard Calculator'}</span>
                    <span class="gate-calc-ai-tag" title="${escapeHtml(reasonText)}"><i class="fas fa-robot"></i> AI Permitted</span>
                </div>
                <div class="gate-calc-controls">
                    <button type="button" class="gate-calc-btn-ctrl" onclick="ExamTools.minimizeCalculator()" title="Minimize to icon">
                        <i class="fas fa-minus"></i>
                    </button>
                    <button type="button" class="gate-calc-btn-ctrl close" onclick="ExamTools.closeCalculator()" title="Close">
                        <i class="fas fa-times"></i>
                    </button>
                </div>
            </div>

            <div class="gate-calc-screen">
                <div class="gate-calc-expr" id="gateCalcExpr"></div>
                <div class="gate-calc-result" id="gateCalcResult">0</div>
            </div>

            ${isScientific ? `
            <div class="gate-calc-mode-bar">
                <div class="gate-calc-angle-toggle">
                    <label>
                        <input type="radio" name="angleMode" value="deg" checked onchange="ExamTools.setAngleMode('deg')"> Deg
                    </label>
                    <label>
                        <input type="radio" name="angleMode" value="rad" onchange="ExamTools.setAngleMode('rad')"> Rad
                    </label>
                </div>
                <div class="gate-calc-mem-status" id="gateCalcMemStatus"></div>
            </div>
            ` : ''}

            <div class="gate-calc-body">
                ${isScientific ? getScientificKeypadHtml() : getBasicKeypadHtml()}
            </div>
        `;

        document.body.appendChild(modal);

        // Floating Minimized Pill
        let miniPill = document.createElement('div');
        miniPill.id = 'gateCalcMiniPill';
        miniPill.className = 'gate-calc-pill-mini';
        miniPill.innerHTML = `<i class="fas fa-calculator"></i> <span id="gateCalcMiniVal">Calculator</span>`;
        miniPill.onclick = () => ExamTools.restoreCalculator();
        document.body.appendChild(miniPill);

        // Make draggable
        makeDraggable(modal, document.getElementById('gateCalcHeader'));
    }

    function getScientificKeypadHtml() {
        return `
            <div class="gate-calc-key-grid">
                <!-- Row 1: Memory & Clear -->
                <button type="button" class="gate-calc-key fn" onclick="ExamTools.memClear()">MC</button>
                <button type="button" class="gate-calc-key fn" onclick="ExamTools.memRecall()">MR</button>
                <button type="button" class="gate-calc-key fn" onclick="ExamTools.memStore()">MS</button>
                <button type="button" class="gate-calc-key fn" onclick="ExamTools.memAdd()">M+</button>
                <button type="button" class="gate-calc-key fn" onclick="ExamTools.memSub()">M-</button>

                <!-- Row 2: Trig 1 & Powers -->
                <button type="button" class="gate-calc-key fn" onclick="ExamTools.pressFn('sin')">sin</button>
                <button type="button" class="gate-calc-key fn" onclick="ExamTools.pressFn('cos')">cos</button>
                <button type="button" class="gate-calc-key fn" onclick="ExamTools.pressFn('tan')">tan</button>
                <button type="button" class="gate-calc-key clear" onclick="ExamTools.clearAll()">C</button>
                <button type="button" class="gate-calc-key clear" onclick="ExamTools.backspace()">⌫</button>

                <!-- Row 3: Inverse Trig & Roots -->
                <button type="button" class="gate-calc-key fn" onclick="ExamTools.pressFn('asin')">sin⁻¹</button>
                <button type="button" class="gate-calc-key fn" onclick="ExamTools.pressFn('acos')">cos⁻¹</button>
                <button type="button" class="gate-calc-key fn" onclick="ExamTools.pressFn('atan')">tan⁻¹</button>
                <button type="button" class="gate-calc-key fn" onclick="ExamTools.pressFn('pow2')">x²</button>
                <button type="button" class="gate-calc-key fn" onclick="ExamTools.pressFn('sqrt')">√x</button>

                <!-- Row 4: Logs & Digits 7,8,9, / -->
                <button type="button" class="gate-calc-key fn" onclick="ExamTools.pressFn('log')">log</button>
                <button type="button" class="gate-calc-key fn" onclick="ExamTools.pressFn('ln')">ln</button>
                <button type="button" class="gate-calc-key" onclick="ExamTools.pressDigit('7')">7</button>
                <button type="button" class="gate-calc-key" onclick="ExamTools.pressDigit('8')">8</button>
                <button type="button" class="gate-calc-key" onclick="ExamTools.pressDigit('9')">9</button>

                <!-- Row 5: Powers & Digits 4,5,6, * -->
                <button type="button" class="gate-calc-key fn" onclick="ExamTools.pressFn('powY')">x^y</button>
                <button type="button" class="gate-calc-key op" onclick="ExamTools.pressOp('/')">÷</button>
                <button type="button" class="gate-calc-key" onclick="ExamTools.pressDigit('4')">4</button>
                <button type="button" class="gate-calc-key" onclick="ExamTools.pressDigit('5')">5</button>
                <button type="button" class="gate-calc-key" onclick="ExamTools.pressDigit('6')">6</button>

                <!-- Row 6: Fact & Digits 1,2,3, - -->
                <button type="button" class="gate-calc-key fn" onclick="ExamTools.pressFn('fact')">n!</button>
                <button type="button" class="gate-calc-key op" onclick="ExamTools.pressOp('*')">×</button>
                <button type="button" class="gate-calc-key" onclick="ExamTools.pressDigit('1')">1</button>
                <button type="button" class="gate-calc-key" onclick="ExamTools.pressDigit('2')">2</button>
                <button type="button" class="gate-calc-key" onclick="ExamTools.pressDigit('3')">3</button>

                <!-- Row 7: Constants & 0, ., +, = -->
                <button type="button" class="gate-calc-key fn" onclick="ExamTools.pressConst('pi')">π</button>
                <button type="button" class="gate-calc-key op" onclick="ExamTools.pressOp('-')">−</button>
                <button type="button" class="gate-calc-key" onclick="ExamTools.pressDigit('0')">0</button>
                <button type="button" class="gate-calc-key" onclick="ExamTools.pressDot()">.</button>
                <button type="button" class="gate-calc-key op" onclick="ExamTools.pressOp('+')">+</button>

                <!-- Row 8: Brackets & Large Equals -->
                <button type="button" class="gate-calc-key fn" onclick="ExamTools.pressConst('e')">e</button>
                <button type="button" class="gate-calc-key fn" onclick="ExamTools.pressBracket('(')">(</button>
                <button type="button" class="gate-calc-key fn" onclick="ExamTools.pressBracket(')')">)</button>
                <button type="button" class="gate-calc-key fn" onclick="ExamTools.toggleSign()">±</button>
                <button type="button" class="gate-calc-key equals" onclick="ExamTools.evaluate()" style="grid-column: span 1;">=</button>
            </div>
        `;
    }

    function getBasicKeypadHtml() {
        return `
            <div class="gate-calc-key-grid" style="grid-template-columns: repeat(4, 1fr);">
                <button type="button" class="gate-calc-key clear" onclick="ExamTools.clearAll()">C</button>
                <button type="button" class="gate-calc-key clear" onclick="ExamTools.backspace()">⌫</button>
                <button type="button" class="gate-calc-key fn" onclick="ExamTools.toggleSign()">±</button>
                <button type="button" class="gate-calc-key op" onclick="ExamTools.pressOp('/')">÷</button>

                <button type="button" class="gate-calc-key" onclick="ExamTools.pressDigit('7')">7</button>
                <button type="button" class="gate-calc-key" onclick="ExamTools.pressDigit('8')">8</button>
                <button type="button" class="gate-calc-key" onclick="ExamTools.pressDigit('9')">9</button>
                <button type="button" class="gate-calc-key op" onclick="ExamTools.pressOp('*')">×</button>

                <button type="button" class="gate-calc-key" onclick="ExamTools.pressDigit('4')">4</button>
                <button type="button" class="gate-calc-key" onclick="ExamTools.pressDigit('5')">5</button>
                <button type="button" class="gate-calc-key" onclick="ExamTools.pressDigit('6')">6</button>
                <button type="button" class="gate-calc-key op" onclick="ExamTools.pressOp('-')">−</button>

                <button type="button" class="gate-calc-key" onclick="ExamTools.pressDigit('1')">1</button>
                <button type="button" class="gate-calc-key" onclick="ExamTools.pressDigit('2')">2</button>
                <button type="button" class="gate-calc-key" onclick="ExamTools.pressDigit('3')">3</button>
                <button type="button" class="gate-calc-key op" onclick="ExamTools.pressOp('+')">+</button>

                <button type="button" class="gate-calc-key" onclick="ExamTools.pressDigit('0')" style="grid-column: span 2;">0</button>
                <button type="button" class="gate-calc-key" onclick="ExamTools.pressDot()">.</button>
                <button type="button" class="gate-calc-key equals" onclick="ExamTools.evaluate()">=</button>
            </div>
        `;
    }

    // ── 2. CALCULATOR MATH LOGIC ─────────────────────────────────────────────
    function updateDisplay() {
        const exprEl = document.getElementById('gateCalcExpr');
        const resEl = document.getElementById('gateCalcResult');
        const miniValEl = document.getElementById('gateCalcMiniVal');
        if (exprEl) exprEl.textContent = calcState.expr;
        if (resEl) resEl.textContent = calcState.current;
        if (miniValEl) miniValEl.textContent = calcState.current || 'Calculator';
    }

    function pressDigit(d) {
        if (calcState.hasEvaluated) {
            calcState.current = d;
            calcState.expr = '';
            calcState.hasEvaluated = false;
        } else if (calcState.current === '0' || calcState.current === '') {
            calcState.current = d;
        } else {
            calcState.current += d;
        }
        updateDisplay();
    }

    function pressDot() {
        if (calcState.hasEvaluated) {
            calcState.current = '0.';
            calcState.expr = '';
            calcState.hasEvaluated = false;
        } else if (!calcState.current.includes('.')) {
            calcState.current = (calcState.current || '0') + '.';
        }
        updateDisplay();
    }

    function pressOp(op) {
        calcState.hasEvaluated = false;
        const cur = calcState.current.trim();
        calcState.expr += (cur ? cur + ' ' : '') + op + ' ';
        calcState.current = '';
        updateDisplay();
    }

    function pressBracket(b) {
        if (b === '(') {
            if (calcState.current && calcState.current !== '0') {
                calcState.expr += calcState.current + ' * ( ';
            } else {
                calcState.expr += '( ';
            }
            calcState.current = '';
        } else {
            calcState.expr += (calcState.current ? calcState.current + ' ' : '') + ') ';
            calcState.current = '';
        }
        updateDisplay();
    }

    function toggleSign() {
        if (!calcState.current || calcState.current === '0') return;
        if (calcState.current.startsWith('-')) {
            calcState.current = calcState.current.slice(1);
        } else {
            calcState.current = '-' + calcState.current;
        }
        updateDisplay();
    }

    function clearAll() {
        calcState.expr = '';
        calcState.current = '0';
        calcState.hasEvaluated = false;
        updateDisplay();
    }

    function backspace() {
        if (calcState.hasEvaluated) {
            clearAll();
            return;
        }
        if (calcState.current.length > 1) {
            calcState.current = calcState.current.slice(0, -1);
        } else {
            calcState.current = '0';
        }
        updateDisplay();
    }

    function pressConst(name) {
        let val = (name === 'pi') ? Math.PI : Math.E;
        calcState.current = String(Number(val.toFixed(8)));
        calcState.hasEvaluated = false;
        updateDisplay();
    }

    function pressFn(fn) {
        let num = parseFloat(calcState.current) || 0;
        let angleConv = (calcState.angleMode === 'deg') ? (Math.PI / 180) : 1;
        let invAngleConv = (calcState.angleMode === 'deg') ? (180 / Math.PI) : 1;
        let res = 0;

        switch (fn) {
            case 'sin':
                res = Math.sin(num * angleConv);
                calcState.expr = `sin(${num}) =`;
                break;
            case 'cos':
                res = Math.cos(num * angleConv);
                calcState.expr = `cos(${num}) =`;
                break;
            case 'tan':
                res = Math.tan(num * angleConv);
                calcState.expr = `tan(${num}) =`;
                break;
            case 'asin':
                res = Math.asin(num) * invAngleConv;
                calcState.expr = `sin⁻¹(${num}) =`;
                break;
            case 'acos':
                res = Math.acos(num) * invAngleConv;
                calcState.expr = `cos⁻¹(${num}) =`;
                break;
            case 'atan':
                res = Math.atan(num) * invAngleConv;
                calcState.expr = `tan⁻¹(${num}) =`;
                break;
            case 'log':
                res = Math.log10(num);
                calcState.expr = `log₁₀(${num}) =`;
                break;
            case 'ln':
                res = Math.log(num);
                calcState.expr = `ln(${num}) =`;
                break;
            case 'sqrt':
                res = Math.sqrt(num);
                calcState.expr = `√(${num}) =`;
                break;
            case 'pow2':
                res = Math.pow(num, 2);
                calcState.expr = `sqr(${num}) =`;
                break;
            case 'powY':
                calcState.expr += (calcState.current || '0') + ' ^ ';
                calcState.current = '';
                updateDisplay();
                return;
            case 'fact':
                res = factorial(Math.round(num));
                calcState.expr = `fact(${num}) =`;
                break;
            default:
                return;
        }

        // Clean precision
        if (Math.abs(res) < 1e-12) res = 0;
        calcState.current = String(Number(res.toFixed(8)));
        calcState.hasEvaluated = true;
        updateDisplay();
    }

    function factorial(n) {
        if (n < 0) return NaN;
        if (n === 0 || n === 1) return 1;
        if (n > 170) return Infinity; // overflow
        let f = 1;
        for (let i = 2; i <= n; i++) f *= i;
        return f;
    }

    function evaluate() {
        let full = calcState.expr + (calcState.current || '');
        if (!full.trim()) return;

        try {
            // Replace operators for safe evaluation
            let sanitized = full.replace(/×/g, '*').replace(/÷/g, '/').replace(/−/g, '-').replace(/\^/g, '**');
            // Safe math evaluation with Function
            if (!/^[0-9+\-*/().eE\s*]+$/.test(sanitized)) {
                throw new Error("Invalid characters");
            }
            let val = Function(`'use strict'; return (${sanitized});`)();
            if (typeof val === 'number' && !isNaN(val) && isFinite(val)) {
                calcState.expr = full + ' =';
                calcState.current = String(Number(val.toFixed(8)));
                calcState.hasEvaluated = true;
            } else {
                calcState.current = 'Error';
            }
        } catch (e) {
            calcState.current = 'Error';
        }
        updateDisplay();
    }

    // Memory operations
    function memClear() { calcState.memory = 0; updateMemStatus(); }
    function memRecall() { calcState.current = String(calcState.memory); updateDisplay(); }
    function memStore() { calcState.memory = parseFloat(calcState.current) || 0; updateMemStatus(); }
    function memAdd() { calcState.memory += (parseFloat(calcState.current) || 0); updateMemStatus(); }
    function memSub() { calcState.memory -= (parseFloat(calcState.current) || 0); updateMemStatus(); }
    function updateMemStatus() {
        const el = document.getElementById('gateCalcMemStatus');
        if (el) el.textContent = calcState.memory !== 0 ? `M: ${Number(calcState.memory.toFixed(4))}` : '';
    }

    function setAngleMode(mode) {
        calcState.angleMode = mode;
    }

    // Modal Window toggles
    function toggleCalculator() {
        const modal = document.getElementById('gateCalcModal');
        if (!modal) return;
        if (modal.style.display === 'flex') {
            closeCalculator();
        } else {
            openCalculator();
        }
    }

    function openCalculator() {
        const modal = document.getElementById('gateCalcModal');
        const pill = document.getElementById('gateCalcMiniPill');
        if (modal) {
            modal.style.display = 'flex';
            calcState.isOpen = true;
        }
        if (pill) pill.style.display = 'none';
    }

    function closeCalculator() {
        const modal = document.getElementById('gateCalcModal');
        const pill = document.getElementById('gateCalcMiniPill');
        if (modal) modal.style.display = 'none';
        if (pill) pill.style.display = 'none';
        calcState.isOpen = false;
    }

    function minimizeCalculator() {
        const modal = document.getElementById('gateCalcModal');
        const pill = document.getElementById('gateCalcMiniPill');
        if (modal) modal.style.display = 'none';
        if (pill) pill.style.display = 'inline-flex';
    }

    function restoreCalculator() {
        openCalculator();
    }

    // Draggable window support
    function makeDraggable(element, handle) {
        let pos1 = 0, pos2 = 0, pos3 = 0, pos4 = 0;
        if (handle) {
            handle.onmousedown = dragMouseDown;
            handle.ontouchstart = dragTouchStart;
        }

        function dragMouseDown(e) {
            e.preventDefault();
            pos3 = e.clientX;
            pos4 = e.clientY;
            document.onmouseup = closeDragElement;
            document.onmousemove = elementDrag;
        }

        function elementDrag(e) {
            e.preventDefault();
            pos1 = pos3 - e.clientX;
            pos2 = pos4 - e.clientY;
            pos3 = e.clientX;
            pos4 = e.clientY;
            element.style.top = Math.max(10, (element.offsetTop - pos2)) + "px";
            element.style.left = Math.max(10, (element.offsetLeft - pos1)) + "px";
            element.style.right = 'auto'; // release sticky right
        }

        function closeDragElement() {
            document.onmouseup = null;
            document.onmousemove = null;
        }

        function dragTouchStart(e) {
            const touch = e.touches[0];
            pos3 = touch.clientX;
            pos4 = touch.clientY;
            document.ontouchend = closeTouchDrag;
            document.ontouchmove = touchDrag;
        }

        function touchDrag(e) {
            const touch = e.touches[0];
            pos1 = pos3 - touch.clientX;
            pos2 = pos4 - touch.clientY;
            pos3 = touch.clientX;
            pos4 = touch.clientY;
            element.style.top = Math.max(10, (element.offsetTop - pos2)) + "px";
            element.style.left = Math.max(10, (element.offsetLeft - pos1)) + "px";
            element.style.right = 'auto';
        }

        function closeTouchDrag() {
            document.ontouchend = null;
            document.ontouchmove = null;
        }
    }


    // ── 3. SCIENTIFIC FORMULA & SYMBOL PALETTE MANAGER ─────────────────────────
    function registerActiveInput(inputEl) {
        activeExamInput = inputEl;
    }

    function insertSymbol(symbol) {
        let input = activeExamInput;
        if (!input || !document.body.contains(input)) {
            // Find visible typed text box or first fill-blank input
            input = document.querySelector('.exam-typed-text-box:focus, .fill-blank-input:focus') ||
                    document.querySelector('.exam-typed-text-box, .fill-blank-input');
        }
        if (!input) return;

        const start = input.selectionStart || 0;
        const end = input.selectionEnd || 0;
        const val = input.value || '';
        input.value = val.substring(0, start) + symbol + val.substring(end);
        input.selectionStart = input.selectionEnd = start + symbol.length;
        input.focus();

        // Trigger input change event so response saves
        input.dispatchEvent(new Event('input', { bubbles: true }));
    }

    function toggleSubscriptMode(btn) {
        subModeActive = !subModeActive;
        if (subModeActive) superModeActive = false; // mutually exclusive
        updateModeBtnStyles();
    }

    function toggleSuperscriptMode(btn) {
        superModeActive = !superModeActive;
        if (superModeActive) subModeActive = false;
        updateModeBtnStyles();
    }

    function updateModeBtnStyles() {
        document.querySelectorAll('.btn-sub-mode').forEach(b => {
            b.classList.toggle('active', subModeActive);
        });
        document.querySelectorAll('.btn-super-mode').forEach(b => {
            b.classList.toggle('active', superModeActive);
        });
    }

    // Attach key listener to auto-convert digits if sub/super mode is active
    document.addEventListener('keydown', function (e) {
        if (!subModeActive && !superModeActive) return;
        const active = document.activeElement;
        if (!active || (!active.classList.contains('exam-typed-text-box') && !active.classList.contains('fill-blank-input'))) {
            return;
        }
        if (SUB_MAP[e.key] || SUPER_MAP[e.key]) {
            e.preventDefault();
            const converted = subModeActive ? SUB_MAP[e.key] : SUPER_MAP[e.key];
            insertSymbol(converted);
        }
    });

    // Helper to generate formula palette HTML markup for typed question containers
    function renderFormulaPaletteHtml(qIndex, isPeriodicAllowed) {
        return `
            <div class="formula-palette-wrap">
                <div class="formula-palette-header">
                    <div class="formula-palette-title">
                        <i class="fas fa-atom" style="color:#2563eb;"></i>
                        <span>Formula, Subscript & Symbol Assistant</span>
                    </div>
                    <div class="formula-palette-modes">
                        <button type="button" class="formula-mode-btn btn-sub-mode" onclick="ExamTools.toggleSubscriptMode(this)" title="Auto-convert typed digits to subscripts (e.g. H2SO4 -> H₂SO₄)">
                            <i class="fas fa-subscript"></i> X₂ Sub Mode
                        </button>
                        <button type="button" class="formula-mode-btn btn-super-mode" onclick="ExamTools.toggleSuperscriptMode(this)" title="Auto-convert typed digits to superscripts (e.g. x2 -> x²)">
                            <i class="fas fa-superscript"></i> X² Super Mode
                        </button>
                    </div>
                </div>

                <div class="formula-palette-rows">
                    <!-- Subscripts -->
                    <div class="formula-palette-row">
                        <span class="formula-row-label">Subscripts:</span>
                        ${['₀','₁','₂','₃','₄','₅','₆','₇','₈','₉','₊','₋','ₐ','ₑ','ₒ','ₓ'].map(s => 
                            `<span class="symbol-chip" onclick="ExamTools.insertSymbol('${s}')">${s}</span>`
                        ).join('')}
                    </div>

                    <!-- Superscripts -->
                    <div class="formula-palette-row">
                        <span class="formula-row-label">Superscripts:</span>
                        ${['⁰','¹','²','³','⁴','⁵','⁶','⁷','⁸','⁹','⁺','⁻','⁻¹','⁻²','°'].map(s => 
                            `<span class="symbol-chip" onclick="ExamTools.insertSymbol('${s}')">${s}</span>`
                        ).join('')}
                    </div>

                    <!-- Greek & Math -->
                    <div class="formula-palette-row">
                        <span class="formula-row-label">Math/Greek:</span>
                        ${['π','θ','λ','μ','Ω','Δ','α','β','γ','√','∞','±','≈','≠','≤','≥','×','÷'].map(s => 
                            `<span class="symbol-chip" onclick="ExamTools.insertSymbol('${s}')">${s}</span>`
                        ).join('')}
                    </div>

                    <!-- Chemistry -->
                    <div class="formula-palette-row">
                        <span class="formula-row-label">Chemistry:</span>
                        ${['→','⇌','↑','↓','°C','(aq)','(s)','(g)','(l)'].map(s => 
                            `<span class="symbol-chip chem" onclick="ExamTools.insertSymbol('${s}')">${s}</span>`
                        ).join('')}
                    </div>
                </div>

                <div style="margin-top:6px; font-size:0.72rem; color:#64748b; display:flex; align-items:center; gap:5px;">
                    <i class="fas fa-info-circle" style="color:#3b82f6;"></i>
                    <span>You can click symbols above or type standard text like <strong>H2SO4</strong> or <strong>x^2</strong> directly from your keyboard. Both are evaluated accurately.</span>
                </div>
            </div>
        `;
    }

    function escapeHtml(text) {
        if (!text) return '';
        return String(text).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
    }

    // Expose on window
    window.ExamTools = {
        initExamCalculator,
        toggleCalculator,
        openCalculator,
        closeCalculator,
        minimizeCalculator,
        restoreCalculator,
        pressDigit,
        pressDot,
        pressOp,
        pressBracket,
        pressConst,
        pressFn,
        toggleSign,
        clearAll,
        backspace,
        evaluate,
        memClear,
        memRecall,
        memStore,
        memAdd,
        memSub,
        setAngleMode,
        registerActiveInput,
        insertSymbol,
        toggleSubscriptMode,
        toggleSuperscriptMode,
        renderFormulaPaletteHtml
    };

    // Global toggle hook for topbar
    window.toggleExamCalculator = toggleCalculator;

})();
