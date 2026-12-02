import { bus } from '../core/eventBus.js';
import { escHtml } from '../core/utils.js';

const STYLE_ID = 'superCouncilV26HoloStyles';
const ROOT_ID = 'superAiCouncilSection';
const OWNER_NAME_KEY = 'tp_second_brain_owner_name_v1';
const IS_MOBILE = typeof window !== 'undefined' && window.innerWidth < 768;

const SVG_PATHS = {
  'bar-chart-2': '<line x1="18" y1="20" x2="18" y2="10"/><line x1="12" y1="20" x2="12" y2="4"/><line x1="6" y1="20" x2="6" y2="14"/>',
  globe: '<circle cx="12" cy="12" r="10"/><line x1="2" y1="12" x2="22" y2="12"/><path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/>',
  newspaper: '<path d="M4 22h16a2 2 0 0 0 2-2V4a2 2 0 0 0-2-2H8a2 2 0 0 0-2 2v16a2 2 0 0 1-2 2Zm0 0a2 2 0 0 1-2-2v-9c0-1.1.9-2 2-2h2"/><path d="M18 14h-8"/><path d="M15 18h-5"/><path d="M10 6h8v4h-8V6Z"/>',
  clock: '<circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/>',
  award: '<circle cx="12" cy="8" r="7"/><polyline points="8.21 13.89 7 23 12 20 17 23 15.79 13.88"/>',
  cpu: '<rect x="4" y="4" width="16" height="16" rx="2"/><rect x="9" y="9" width="6" height="6"/><line x1="9" y1="1" x2="9" y2="4"/><line x1="15" y1="1" x2="15" y2="4"/><line x1="9" y1="20" x2="9" y2="23"/><line x1="15" y1="20" x2="15" y2="23"/><line x1="20" y1="9" x2="23" y2="9"/><line x1="20" y1="14" x2="23" y2="14"/><line x1="1" y1="9" x2="4" y2="9"/><line x1="1" y1="14" x2="4" y2="14"/>',
  wrench: '<path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z"/>',
  'shield-check': '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="m9 12 2 2 4-4"/>',
  'shield-alert': '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/>',
  eye: '<path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/>',
  'eye-off': '<path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19m-6.72-1.07a3 3 0 1 1-4.24-4.24"/><line x1="1" y1="1" x2="23" y2="23"/>',
  target: '<circle cx="12" cy="12" r="10"/><circle cx="12" cy="12" r="6"/><circle cx="12" cy="12" r="2"/>',
  layers: '<polygon points="12 2 2 7 12 12 22 7 12 2"/><polyline points="2 17 12 22 22 17"/><polyline points="2 12 12 17 22 12"/>',
  copy: '<rect x="9" y="9" width="13" height="13" rx="2" ry="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>',
  check: '<polyline points="20 6 9 17 4 12"/>',
  x: '<line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/>',
  scale: '<path d="m16 16 3-8 3 8c-.87.65-1.92 1-3 1s-2.13-.35-3-1Z"/><path d="m2 16 3-8 3 8c-.87.65-1.92 1-3 1s-2.13-.35-3-1Z"/><path d="M7 21h10"/><path d="M12 3v18"/><path d="M3 7h2c2 0 5-1 7-2 2 1 5 2 7 2h2"/>',
  calendar: '<rect x="3" y="4" width="18" height="18" rx="2" ry="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/>',
  'alert-triangle': '<path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/>',
  user: '<path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/>',
  edit: '<path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"/><path d="M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z"/>',
  activity: '<polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/>',
};

function renderIcon(name, cls = 'w-3.5 h-3.5') {
  const key = SVG_PATHS[name] ? name : 'activity';
  return `<svg class="${cls} inline-block shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${SVG_PATHS[key]}</svg>`;
}

function getKhTimeGreeting() {
  const kh = new Date(Date.now() + 7 * 3600 * 1000);
  const h = kh.getUTCHours();
  if (h >= 5 && h < 11) return 'អរុណសួស្តី';
  if (h >= 11 && h < 17) return 'ទិវាសួស្តី';
  if (h >= 17 && h < 21) return 'សាយ័ណ្ហសួស្តី';
  return 'រាត្រីសួស្តី';
}

function injectCouncilStyles() {
  if (document.getElementById(STYLE_ID)) return;
  const style = document.createElement('style');
  style.id = STYLE_ID;
  style.textContent = `
    .sc-legacy-hidden { display: none !important; }
    .sc-holo-stage {
      background: linear-gradient(180deg, rgba(14, 10, 34, 0.96) 0%, rgba(7, 5, 18, 0.99) 100%);
      border: 1px solid rgba(139, 92, 246, 0.28);
      box-shadow: 0 20px 52px rgba(0, 0, 0, 0.68), inset 0 1px 0 rgba(255, 255, 255, 0.05);
      contain: layout style;
    }
    .sc-holo-viewport {
      background:
        radial-gradient(circle at 50% 52%, rgba(76, 29, 149, 0.28) 0%, rgba(15, 11, 34, 0.85) 52%, rgba(5, 4, 14, 0.98) 100%);
      box-shadow: inset 0 0 48px rgba(0, 0, 0, 0.82);
    }
    @keyframes scBlinkEye {
      0%, 92%, 100% { transform: scaleY(1); }
      96% { transform: scaleY(0.10); }
    }
    @keyframes scOrbFloat {
      0%, 100% { transform: translate(-50%, -50%) translateY(0px); }
      50% { transform: translate(-50%, -50%) translateY(-4px); }
    }
    @keyframes scBubbleFade {
      0% { opacity: 0; transform: translateY(4px) scale(0.96); }
      100% { opacity: 1; transform: translateY(0) scale(1); }
    }
    .sc-bot-eye {
      transform-origin: center;
      animation: scBlinkEye 4.2s infinite;
    }
    .sc-core-float {
      animation: scOrbFloat 4s ease-in-out infinite;
    }
    .sc-speech-bubble {
      position: relative;
      animation: scBubbleFade 0.25s ease-out forwards;
    }
    .sc-speech-bubble::after {
      content: '';
      position: absolute;
      left: 50%;
      bottom: -5px;
      width: 9px;
      height: 9px;
      background: #120c2c;
      border-right: 1px solid rgba(167, 139, 250, 0.48);
      border-bottom: 1px solid rgba(167, 139, 250, 0.48);
      transform: translateX(-50%) rotate(45deg);
    }
    .sc-pillar-chip {
      background: rgba(12, 9, 28, 0.90);
      border: 1px solid rgba(139, 92, 246, 0.24);
      transition: border-color 0.2s ease, transform 0.14s ease;
    }
    .sc-pillar-chip:active { transform: scale(0.97); }
  `;
  document.head.appendChild(style);
}

function getToneClasses(tone) {
  switch (tone) {
    case 'bull':
      return {
        card: 'bg-emerald-950/28 border-emerald-400/35 hover:border-emerald-400/65',
        pill: 'bg-emerald-500/18 text-emerald-300 border-emerald-400/40',
      };
    case 'bear':
      return {
        card: 'bg-rose-950/28 border-rose-400/35 hover:border-rose-400/65',
        pill: 'bg-rose-500/18 text-rose-300 border-rose-400/40',
      };
    case 'veto':
      return {
        card: 'bg-rose-950/45 border-rose-500/60 hover:border-rose-400',
        pill: 'bg-rose-500/30 text-rose-100 border-rose-400/60',
      };
    case 'ok':
      return {
        card: 'bg-violet-950/30 border-violet-400/35 hover:border-violet-400/65',
        pill: 'bg-violet-500/20 text-violet-200 border-violet-400/40',
      };
    default:
      return {
        card: 'bg-white/[.03] border-white/10 hover:border-amber-400/45',
        pill: 'bg-amber-500/15 text-amber-200 border-amber-400/35',
      };
  }
}

class SuperCouncilWidget {
  constructor() {
    this.root = null;
    this.selectedAgentId = 'fusion';
    this.activeTab = 'council'; // council | plan | brains100 | news
    this.showLegacy = false;
    this.legacyNodes = [];
    this.lastCouncil = null;
    this.lastData = null;
    this.livePrice = 0;
    this.initialized = false;

    // DOM diff signatures (Zero wasted DOM re-renders)
    this._sig = { agents: '', macro: '', audit: '', pillars: '', news: '' };

    // Device-saved owner name
    this.ownerName = this._loadOwnerName();
    this.nameEditorOpen = false;
    this.speechIdx = 0;
    this.lastSpeechKey = '';
    this.speechTimer = null;

    // 3D Holographic Live Data Orbit Canvas
    this.canvas = null;
    this.ctx = null;
    this.cW = 0;
    this.cH = 0;
    this.cDpr = 1;
    this.inViewport = true;
    this.orbitHovered = false;
    this.timeSec = 0;
    this.lastFrameTs = performance.now();
    this.lastDrawTs = 0;
    this.rafId = null;
    this._resizeObs = null;
    this._interObs = null;

    // Orbiting Real-Time Data Nodes (3 tilted 3D planes)
    this.orbitNodes = [
      { key: 'xau',   label: 'XAU',   val: '--', tone: 'accent', ring: 0, angle: 0.0,  speed: 0.34, pulse: 0.10 },
      { key: 'b100',  label: '100B',  val: '--', tone: 'bull',   ring: 0, angle: 2.1,  speed: 0.34, pulse: 0.45 },
      { key: 'smc',   label: 'SMC',   val: '--', tone: 'bull',   ring: 0, angle: 4.2,  speed: 0.34, pulse: 0.80 },
      { key: 'dxy',   label: 'DXY',   val: '--', tone: 'info',   ring: 1, angle: 0.8,  speed: -0.26, pulse: 0.25 },
      { key: 'us10y', label: 'US10Y', val: '--', tone: 'warn',   ring: 1, angle: 2.9,  speed: -0.26, pulse: 0.60 },
      { key: 'vix',   label: 'VIX',   val: '--', tone: 'info',   ring: 1, angle: 5.0,  speed: -0.26, pulse: 0.90 },
      { key: 'cvd',   label: 'CVD',   val: '--', tone: 'bull',   ring: 2, angle: 1.4,  speed: 0.22, pulse: 0.35 },
      { key: 'news',  label: 'NEWS',  val: '--', tone: 'accent', ring: 2, angle: 4.5,  speed: 0.22, pulse: 0.72 },
    ];

    const starCount = IS_MOBILE ? 36 : 64;
    this.sparks = Array.from({ length: starCount }, (_, i) => ({
      a: (i / starCount) * Math.PI * 2,
      elev: ((i * 19) % 100) / 100 * Math.PI - Math.PI / 2,
      rad: 0.52 + ((i * 37) % 100) / 100 * 0.46,
      spd: (i % 2 === 0 ? 1 : -1) * (0.12 + (i % 5) * 0.05),
      size: 0.9 + (i % 3) * 0.5,
    }));
  }

  _loadOwnerName() {
    try {
      const saved = (localStorage.getItem(OWNER_NAME_KEY) || '').trim();
      return saved ? saved.slice(0, 28) : '';
    } catch {
      return '';
    }
  }

  _saveOwnerName(raw) {
    const clean = String(raw || '').trim().slice(0, 28);
    this.ownerName = clean;
    try {
      if (clean) localStorage.setItem(OWNER_NAME_KEY, clean);
      else localStorage.removeItem(OWNER_NAME_KEY);
    } catch {}
    this._updateOwnerBadge();
    this._updateSmartSpeech(true);
  }

  _displayOwner() {
    return this.ownerName || 'មេ';
  }

  init() {
    if (this.initialized) return;
    this.initialized = true;
    injectCouncilStyles();

    const mountNow = () => {
      this._ensureMounted();
      this._absorbLegacyPanels();
      this._updateOwnerBadge();
      this._updateSmartSpeech(true);
      if (this.lastData) this.update(this.lastData);
    };

    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', mountNow, { once: true });
    } else {
      mountNow();
    }

    bus.on('market:full', ({ data }) => {
      if (!data) return;
      this.update(data);
    });

    bus.on('price:updated', ({ price, bid }) => {
      const px = Number(bid || price || 0);
      if (px > 1000) {
        this.livePrice = px;
        const xauNode = this.orbitNodes[0];
        if (xauNode) xauNode.val = `$${px.toFixed(2)}`;
      }
    });

    this.speechTimer = setInterval(() => {
      if (!document.hidden && this.inViewport && this.root) {
        this.speechIdx = (this.speechIdx + 1) % 3;
        this._updateSmartSpeech(false);
      }
    }, 11000);
  }

  _findChartTopSection() {
    const mainEl = document.querySelector('main') || document.querySelector('.max-w-6xl') || document.body;
    const chartEl = document.getElementById('chartCard') || document.getElementById('chartStage') || document.getElementById('chart');
    if (!chartEl) return { parent: mainEl, chartSection: null };

    let cur = chartEl;
    while (cur && cur.parentElement && cur.parentElement !== mainEl) {
      cur = cur.parentElement;
    }
    if (cur && cur.parentElement === mainEl) {
      return { parent: mainEl, chartSection: cur };
    }
    return { parent: mainEl, chartSection: null };
  }

  _absorbLegacyPanels() {
    if (!this.root || !this.root.parentElement) return;
    const parent = this.root.parentElement;
    const children = Array.from(parent.children);
    const myIdx = children.indexOf(this.root);
    if (myIdx < 0) return;

    const keptIds = new Set([
      ROOT_ID,
      'neuralScannerBox',
      'chartHud',
      'aiChatModal',
      'aiChatBox',
      'expertModal',
      'tpslModal',
      'tpSlModal',
      'auditPanel',
      'auditScorecard',
      'aiAuditSection',
      'aiSection',
    ]);

    this.legacyNodes = [];
    for (let i = myIdx + 1; i < children.length; i++) {
      const el = children[i];
      const tag = el.tagName;
      if (tag === 'SCRIPT' || tag === 'STYLE' || tag === 'LINK') continue;
      if (keptIds.has(el.id)) continue;
      const pos = window.getComputedStyle(el).position;
      if (pos === 'fixed' && !el.textContent.includes('លំហូរមាសពិភពលោក')) continue;
      this.legacyNodes.push(el);
    }

    const cmdBar = document.getElementById('liveCommandBar');
    if (cmdBar && !this.legacyNodes.includes(cmdBar)) {
      this.legacyNodes.push(cmdBar);
    }

    this._applyLegacyVisibility();
  }

  _applyLegacyVisibility() {
    for (const el of this.legacyNodes) {
      el.classList.toggle('sc-legacy-hidden', !this.showLegacy);
    }
    const btn = document.getElementById('scToggleLegacyBtn');
    if (btn) {
      btn.innerHTML = this.showLegacy
        ? `${renderIcon('eye-off', 'w-3 h-3')}<span>លាក់</span>`
        : `${renderIcon('eye', 'w-3 h-3')}<span>ផ្ទាំងចាស់</span>`;
    }
  }

  async _copyText(text, btnEl) {
    try {
      if (navigator.clipboard?.writeText) await navigator.clipboard.writeText(text);
      else {
        const ta = document.createElement('textarea');
        ta.value = text;
        ta.style.cssText = 'position:fixed;opacity:0';
        document.body.appendChild(ta);
        ta.select();
        document.execCommand('copy');
        document.body.removeChild(ta);
      }
      if (btnEl) {
        const old = btnEl.innerHTML;
        btnEl.innerHTML = `${renderIcon('check', 'w-3 h-3 mr-1')}Copied`;
        setTimeout(() => { btnEl.innerHTML = old; }, 900);
      }
    } catch {}
  }

  _ensureMounted() {
    if (this.root && document.body.contains(this.root)) {
      if (!this.canvas || !document.body.contains(this.canvas)) {
        this._initHoloCanvas();
        this._startHoloLoop();
      }
      return;
    }

    document.getElementById(ROOT_ID)?.remove();

    const sec = document.createElement('section');
    sec.id = ROOT_ID;
    sec.className = 'w-full my-2.5';
    sec.innerHTML = `
      <div class="sc-holo-stage rounded-2xl overflow-hidden">
        <!-- Clean Responsive Header -->
        <div class="flex flex-wrap items-center justify-between gap-2 px-3 sm:px-4 py-2.5 border-b border-violet-500/20 bg-[#0d0924]/95">
          <div class="flex items-center gap-2 min-w-0">
            <span class="w-2 h-2 rounded-full bg-emerald-400 shadow-[0_0_10px_#34d399] shrink-0"></span>
            <h2 class="text-xs sm:text-sm font-black tracking-wider text-white truncate uppercase">
              SECOND BRAIN <span class="text-violet-300 font-bold hidden sm:inline">| LIVE NEURAL CORE</span>
            </h2>
            <span id="sc100bTag" class="px-2 py-0.5 rounded-full bg-violet-500/20 border border-violet-400/35 text-[9.5px] font-black text-violet-200 tabular-nums shrink-0">100B --</span>
          </div>

          <div class="flex items-center gap-1.5 text-[9.5px] font-black tabular-nums overflow-x-auto no-scrollbar">
            <button id="scOwnerBtn" type="button" title="ដាក់ ឬប្តូរឈ្មោះផ្ទាល់ខ្លួនលើឧបករណ៍នេះ" class="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-amber-400/12 hover:bg-amber-400/24 border border-amber-400/35 text-amber-200 transition cursor-pointer shrink-0">
              ${renderIcon('user', 'w-3 h-3')}
              <span id="scOwnerLabel">ដាក់ឈ្មោះ</span>
              ${renderIcon('edit', 'w-2.5 h-2.5 opacity-75')}
            </button>
            <span id="scWatchdogBadge" class="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-emerald-500/15 border border-emerald-400/30 text-emerald-300 shrink-0">${renderIcon('wrench', 'w-3 h-3')}OK</span>
            <span id="scAuditBadge" class="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-sky-500/15 border border-sky-400/35 text-sky-300 shrink-0">${renderIcon('shield-check', 'w-3 h-3')}VERIFIED</span>
            <button id="scToggleLegacyBtn" type="button" class="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-white/8 hover:bg-white/15 border border-white/15 text-slate-300 transition cursor-pointer shrink-0">${renderIcon('eye', 'w-3 h-3')}<span>ផ្ទាំងចាស់</span></button>
          </div>
        </div>

        <!-- Inline Name Editor Bar (Saved per Phone/Device) -->
        <div id="scNameEditorBar" class="hidden px-3.5 py-2 bg-[#140e30]/95 border-b border-violet-400/30 flex flex-wrap items-center justify-between gap-2 text-[11px]">
          <div class="flex items-center gap-2 flex-1 min-w-[200px]">
            <span class="inline-flex items-center gap-1 text-amber-200 font-bold shrink-0">${renderIcon('user', 'w-3.5 h-3.5')}<span>ឈ្មោះលើឧបករណ៍នេះ៖</span></span>
            <input id="scOwnerInput" type="text" maxlength="28" placeholder="ឧ. រស្មី ឬ ពិសាល..." class="flex-1 max-w-[220px] bg-black/50 border border-violet-400/45 rounded-lg px-2.5 py-1 text-xs font-bold text-white placeholder-slate-500 focus:outline-none focus:border-amber-300" />
          </div>
          <div class="flex items-center gap-1.5">
            <button id="scOwnerSaveBtn" type="button" class="inline-flex items-center gap-1 px-3 py-1 rounded-lg bg-violet-600 hover:bg-violet-500 text-white text-[10.5px] font-black transition cursor-pointer">${renderIcon('check', 'w-3 h-3')}<span>រក្សាទុក</span></button>
            <button id="scOwnerCancelBtn" type="button" class="px-2.5 py-1 rounded-lg bg-white/10 hover:bg-white/20 text-slate-300 text-[10.5px] font-bold transition cursor-pointer">បិទ</button>
          </div>
        </div>

        <!-- Main Split: Left 3D Live Data Orbit + Right Unified Console -->
        <div class="grid grid-cols-1 lg:grid-cols-12 gap-3.5 p-3 sm:p-3.5 items-start">

          <!-- LEFT: 3D HOLOGRAPHIC LIVE DATA ORBIT -->
          <div class="lg:col-span-5 flex flex-col space-y-2.5">
            <div id="scTorusWrap" class="sc-holo-viewport relative w-full h-[350px] sm:h-[385px] rounded-2xl overflow-hidden border border-violet-500/25">
              <canvas id="scTorusCanvas" class="w-full h-full block"></canvas>

              <!-- Top-Left Live Neural Telemetry -->
              <div class="pointer-events-none absolute top-2.5 left-3 space-y-0.5 text-[9px] tracking-wider uppercase tabular-nums">
                <div class="text-slate-400 font-bold">NEURAL STREAM</div>
                <div class="flex items-center gap-1.5">
                  <span id="scNetLinks" class="text-xs font-black text-amber-200">503</span>
                  <span class="text-[8.5px] text-emerald-400 font-bold">LIVE</span>
                </div>
                <div id="scVotesLabel" class="text-[8.5px] text-violet-300/90 font-bold">BUY 0 | SELL 0</div>
              </div>

              <!-- Top-Right Live Routing Status -->
              <div class="pointer-events-none absolute top-2.5 right-3 text-right space-y-0.5 text-[9px] tracking-wider uppercase tabular-nums">
                <div class="text-slate-400 font-bold">ROUTING</div>
                <div id="scRoutingState" class="text-xs font-black text-emerald-300">SYNCHRONIZED</div>
                <div id="scVerifiedTime" class="text-[8.5px] text-sky-300/90 font-bold">VERIFIED --:--</div>
              </div>

              <!-- Central Floating Neural Core + Smart Speech Bubble -->
              <div class="pointer-events-none sc-core-float absolute left-1/2 top-[52%] flex flex-col items-center w-[min(84%,260px)] z-10">
                <div id="scSpeechBubble" class="sc-speech-bubble mb-2 px-2.5 py-1.5 rounded-xl bg-[#120c2c]/95 border border-violet-400/50 shadow-[0_10px_28px_rgba(0,0,0,0.85)] text-center max-w-full backdrop-blur-md">
                  <div id="scSpeechText" class="text-[10px] sm:text-[10.5px] font-bold text-slate-100 leading-snug">កំពុងភ្ជាប់ទិន្នន័យមាស XAU/USD...</div>
                </div>

                <div class="relative flex items-center justify-center">
                  <div id="scOrbGlow" class="absolute -inset-4 rounded-full bg-violet-500/35 blur-xl transition-colors duration-300"></div>
                  <div id="scCoreOrb" class="relative w-14 h-14 sm:w-16 sm:h-16 rounded-full bg-gradient-to-br from-[#ffffff] via-[#e0e7ff] to-[#94a3b8] shadow-[0_0_28px_rgba(255,255,255,0.38),inset_-5px_-7px_14px_rgba(15,23,42,0.48)] flex items-center justify-center border border-white/85">
                    <div class="flex items-center gap-2 -rotate-6">
                      <span class="w-1.5 h-3.5 sm:w-2 sm:h-4 rounded-full bg-[#09061b] sc-bot-eye block"></span>
                      <span class="w-1.5 h-3.5 sm:w-2 sm:h-4 rounded-full bg-[#09061b] sc-bot-eye block"></span>
                    </div>
                  </div>
                </div>

                <div class="mt-2 flex items-center gap-1.5 px-2.5 py-0.5 rounded-full bg-[#070514]/88 border border-violet-400/45 shadow-lg tabular-nums backdrop-blur-sm">
                  <span id="scCoreSide" class="text-[10.5px] font-black tracking-wider text-amber-300 uppercase">WAIT</span>
                  <span class="text-slate-600">|</span>
                  <span id="scCoreScore" class="text-[10px] font-black text-white">--%</span>
                </div>
                <div id="scCoreMiniPlan" class="mt-1 text-[9px] font-bold text-slate-300/90 tabular-nums bg-[#070514]/75 px-2 py-0.5 rounded truncate max-w-[220px]">--</div>
              </div>

              <!-- Bottom Corner Status Badges -->
              <div class="pointer-events-none absolute left-3 bottom-2.5 px-2 py-0.5 rounded bg-black/75 border border-white/12 text-[8.5px] font-black tracking-wider text-slate-200 uppercase tabular-nums">
                SMC <span id="scNodeSmc" class="text-sky-300 ml-1">--</span>
              </div>
              <div class="pointer-events-none absolute right-3 bottom-2.5 px-2 py-0.5 rounded bg-black/75 border border-white/12 text-[8.5px] font-black tracking-wider text-slate-200 uppercase tabular-nums">
                RISK <span id="scNodeRisk" class="text-emerald-300 ml-1">CLEAR</span>
              </div>
            </div>

            <!-- Master Verdict Banner + Quick Limit / SL / TP1 Strip -->
            <div id="scMasterBanner" class="w-full rounded-xl bg-black/45 border border-violet-400/25 px-3 py-2 text-center text-[11px] font-black text-violet-200 leading-snug">
              កំពុងសមកាលកម្មសភា AI ៨ អង្គភាព...
            </div>
            <div class="w-full grid grid-cols-3 gap-1.5 text-center tabular-nums text-[10px]">
              <div class="rounded-xl bg-amber-400/10 border border-amber-400/28 py-1.5">
                <div class="text-[8px] text-amber-200/80 font-bold uppercase">Limit Entry</div>
                <div id="scCoreLim" class="font-black text-amber-300 mt-0.5">--</div>
              </div>
              <div class="rounded-xl bg-rose-500/10 border border-rose-400/28 py-1.5">
                <div class="text-[8px] text-rose-200/80 font-bold uppercase">Stop Loss</div>
                <div id="scCoreSl" class="font-black text-rose-300 mt-0.5">--</div>
              </div>
              <div class="rounded-xl bg-emerald-500/10 border border-emerald-400/28 py-1.5">
                <div class="text-[8px] text-emerald-200/80 font-bold uppercase">TP 1 (50%)</div>
                <div id="scCoreTp1" class="font-black text-emerald-300 mt-0.5">--</div>
              </div>
            </div>
          </div>

          <!-- RIGHT: TABBED UNIFIED BRAIN CONSOLE -->
          <div class="lg:col-span-7 space-y-2.5 min-w-0">
            <div class="grid grid-cols-4 gap-1.5 bg-black/45 p-1 rounded-xl border border-violet-500/20 text-[10px] font-black">
              <button type="button" data-sc-tab="council" class="sc-tab-btn inline-flex items-center justify-center gap-1 py-1.5 rounded-lg transition cursor-pointer">${renderIcon('cpu', 'w-3 h-3')}<span>ខួរក្បាល ៨</span></button>
              <button type="button" data-sc-tab="plan" class="sc-tab-btn inline-flex items-center justify-center gap-1 py-1.5 rounded-lg transition cursor-pointer">${renderIcon('target', 'w-3 h-3')}<span>ផែនការ MT5</span></button>
              <button type="button" data-sc-tab="brains100" class="sc-tab-btn inline-flex items-center justify-center gap-1 py-1.5 rounded-lg transition cursor-pointer">${renderIcon('layers', 'w-3 h-3')}<span>100 Brains</span></button>
              <button type="button" data-sc-tab="news" class="sc-tab-btn inline-flex items-center justify-center gap-1 py-1.5 rounded-lg transition cursor-pointer">${renderIcon('newspaper', 'w-3 h-3')}<span>ព័ត៌មាន</span></button>
            </div>

            <!-- TAB 1: 8 SPECIALIZED AI COUNCIL -->
            <div id="scTabCouncil" class="space-y-2.5">
              <div class="rounded-xl bg-violet-950/35 border border-violet-400/35 px-3 py-2 flex items-start justify-between gap-2">
                <div class="min-w-0">
                  <div id="scInspectorTitle" class="inline-flex items-center gap-1.5 text-[11.5px] font-black text-violet-200">${renderIcon('cpu', 'w-3.5 h-3.5')}AI បញ្ចូលគណនាល្បឿនលឿន</div>
                  <div id="scInspectorDetail" class="text-[11px] font-semibold text-slate-200 mt-0.5 leading-snug">ចុចលើប្រអប់ខួរ AI ណាមួយខាងក្រោមដើម្បីមើលការវិភាគលម្អិត...</div>
                </div>
                <span id="scInspectorScore" class="shrink-0 px-2 py-0.5 rounded-lg bg-violet-500/20 border border-violet-400/40 text-[10.5px] font-black text-violet-200 tabular-nums">--%</span>
              </div>

              <div id="scAgentsGrid" class="grid grid-cols-2 sm:grid-cols-4 gap-1.5"></div>

              <div class="rounded-xl bg-black/40 border border-white/10 p-2.5 space-y-1.5">
                <div class="flex items-center justify-between text-[9.5px] font-black">
                  <span class="inline-flex items-center gap-1 text-amber-300">${renderIcon('globe', 'w-3 h-3')}ទីផ្សារពិភពលោកផ្ទាល់ (FREE MACRO API)</span>
                  <span id="scMacroUpdated" class="text-slate-400 tabular-nums">--:--</span>
                </div>
                <div id="scMacroStrip" class="grid grid-cols-3 sm:grid-cols-6 gap-1.5 tabular-nums"></div>
              </div>

              <div class="grid grid-cols-1 sm:grid-cols-2 gap-1.5 text-[10px]">
                <div class="rounded-xl bg-black/35 border border-white/10 px-2.5 py-2">
                  <div class="inline-flex items-center gap-1 font-black text-emerald-300 text-[9.5px]">${renderIcon('wrench', 'w-3 h-3')}WATCHDOG DOCTOR (AUTO-HEAL)</div>
                  <div id="scDoctorText" class="text-slate-200 font-semibold mt-0.5 leading-snug">--</div>
                </div>
                <div class="rounded-xl bg-black/35 border border-white/10 px-2.5 py-2">
                  <div class="flex items-center justify-between">
                    <span class="inline-flex items-center gap-1 font-black text-sky-300 text-[9.5px]">${renderIcon('shield-check', 'w-3 h-3')}FINAL AUDITOR (PRE-UI)</span>
                    <span id="scAuditorRatio" class="font-black text-emerald-300 text-[9.5px] tabular-nums">--/5</span>
                  </div>
                  <div id="scAuditorChecks" class="flex flex-wrap gap-1 mt-1"></div>
                </div>
              </div>
            </div>

            <!-- TAB 2: PRECISION MT5 PLAN -->
            <div id="scTabPlan" class="hidden space-y-2.5">
              <div class="rounded-xl bg-[#0a071b] border border-violet-400/25 p-2.5 space-y-2">
                <div class="flex flex-wrap items-center justify-between gap-2 text-[10px] tabular-nums">
                  <span id="scPlanBadge" class="px-2 py-0.5 rounded bg-violet-500/20 text-violet-200 font-black">ORDER PLAN</span>
                  <span id="scPlanZone" class="text-amber-200 font-bold truncate">--</span>
                  <button id="scPlanCopyAll" type="button" class="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-violet-600 hover:bg-violet-500 text-white text-[10px] font-black cursor-pointer transition">${renderIcon('copy', 'w-3 h-3')}Copy ទាំងអស់</button>
                </div>

                <div class="flex flex-wrap items-center gap-1.5 text-[9px] font-bold text-slate-300 tabular-nums">
                  <span id="scPlanTfBadge" class="px-1.5 py-0.5 rounded bg-white/8 border border-white/12 text-sky-300">TF: --</span>
                  <span id="scPlanPoiBadge" class="px-1.5 py-0.5 rounded bg-white/8 border border-white/12 text-emerald-300">POI: --</span>
                  <span id="scPlanSlAnchorBadge" class="px-1.5 py-0.5 rounded bg-white/8 border border-white/12 text-rose-300">SL: --</span>
                </div>

                <div class="grid grid-cols-2 sm:grid-cols-4 gap-1.5 tabular-nums">
                  <button type="button" data-sc-copy="market_entry" class="rounded-lg bg-white/[.05] hover:bg-white/[.12] border border-white/15 p-2 text-left cursor-pointer transition">
                    <div class="text-[8.5px] text-slate-400 font-bold">MARKET (ឥឡូវ)</div>
                    <div id="scPlMarket" class="text-xs font-black text-white">--</div>
                  </button>
                  <button type="button" data-sc-copy="limit_entry" class="rounded-lg bg-amber-400/12 hover:bg-amber-400/22 border border-amber-400/40 p-2 text-left cursor-pointer transition">
                    <div class="text-[8.5px] text-amber-200 font-bold">LIMIT (ដាក់ចាំ)</div>
                    <div id="scPlLimit" class="text-xs font-black text-amber-300">--</div>
                  </button>
                  <button type="button" data-sc-copy="sl" class="rounded-lg bg-rose-500/12 hover:bg-rose-500/22 border border-rose-400/40 p-2 text-left cursor-pointer transition">
                    <div class="text-[8.5px] text-rose-200 font-bold">SL (ឈប់ខាត)</div>
                    <div id="scPlSl" class="text-xs font-black text-rose-300">--</div>
                  </button>
                  <button type="button" data-sc-copy="be" class="rounded-lg bg-sky-500/12 hover:bg-sky-500/22 border border-sky-400/35 p-2 text-left cursor-pointer transition">
                    <div class="text-[8.5px] text-sky-200 font-bold">BE (ស្មើដើម)</div>
                    <div id="scPlBe" class="text-xs font-black text-sky-300">--</div>
                  </button>
                </div>

                <div class="grid grid-cols-3 gap-1.5 tabular-nums">
                  <button type="button" data-sc-copy="tp1" class="rounded-lg bg-emerald-500/12 hover:bg-emerald-500/22 border border-emerald-400/40 p-2 text-left cursor-pointer transition">
                    <div class="text-[8.5px] text-emerald-200 font-bold">TP 1 (កាត់ 50%)</div>
                    <div id="scPlTp1" class="text-xs font-black text-emerald-300">--</div>
                  </button>
                  <button type="button" data-sc-copy="tp2" class="rounded-lg bg-sky-500/12 hover:bg-sky-500/22 border border-sky-400/35 p-2 text-left cursor-pointer transition">
                    <div class="text-[8.5px] text-sky-200 font-bold">TP 2</div>
                    <div id="scPlTp2" class="text-xs font-black text-sky-300">--</div>
                  </button>
                  <button type="button" data-sc-copy="tp3" class="rounded-lg bg-violet-500/14 hover:bg-violet-500/24 border border-violet-400/40 p-2 text-left cursor-pointer transition">
                    <div class="text-[8.5px] text-violet-200 font-bold">TP 3 (Max)</div>
                    <div id="scPlTp3" class="text-xs font-black text-violet-200">--</div>
                  </button>
                </div>
              </div>

              <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
                <div class="rounded-xl bg-black/40 border border-white/10 p-2.5 space-y-1.5">
                  <div class="flex items-center justify-between text-[9.5px] font-black">
                    <span class="inline-flex items-center gap-1 text-sky-300">${renderIcon('bar-chart-2', 'w-3 h-3')}ផ្ទៀងផ្ទាត់ 4 TIMEFRAMES (MTF)</span>
                    <span id="scMtfVerdict" class="text-amber-300">--</span>
                  </div>
                  <div id="scMtfGrid" class="grid grid-cols-4 gap-1 text-center tabular-nums"></div>
                </div>
                <div class="rounded-xl bg-black/40 border border-white/10 p-2.5 space-y-1.5">
                  <div class="inline-flex items-center gap-1 text-[9.5px] font-black text-emerald-300">${renderIcon('scale', 'w-3 h-3')}គណនា LOT សុវត្ថិភាព (Risk 1%)</div>
                  <div id="scLotGuide" class="grid grid-cols-3 gap-1.5 text-center tabular-nums"></div>
                </div>
              </div>
            </div>

            <!-- TAB 3: 100 MICRO-BRAINS -->
            <div id="scTabBrains100" class="hidden space-y-2">
              <div id="scPillars10Grid" class="grid grid-cols-2 sm:grid-cols-5 gap-1.5"></div>
              <div class="rounded-xl bg-black/40 border border-white/10 p-2.5 space-y-1">
                <div class="inline-flex items-center gap-1 text-[9.5px] font-black text-violet-300">${renderIcon('layers', 'w-3 h-3')}ហេតុផលស្នូលពី V8 + 100 Micro-Brains + SMC</div>
                <ul id="scReasonsList" class="space-y-1 text-[10.5px] text-slate-200 font-semibold"></ul>
              </div>
            </div>

            <!-- TAB 4: GLOBAL GOLD NEWS, WAR & NEXT USD EVENT -->
            <div id="scTabNews" class="hidden space-y-2">
              <div id="scUsdNextBox" class="rounded-xl bg-white/[.04] border border-white/10 px-3 py-2 flex items-center justify-between gap-2 text-[10.5px]">
                <span id="scUsdNextText" class="inline-flex items-center gap-1.5 font-bold text-slate-200">${renderIcon('calendar', 'w-3.5 h-3.5 text-sky-300')}កំពុងពិនិត្យប្រតិទិនព័ត៌មាន USD...</span>
                <span id="scUsdNextBadge" class="px-2 py-0.5 rounded bg-emerald-500/20 text-emerald-300 text-[9.5px] font-black shrink-0">SAFE</span>
              </div>
              <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
                <div class="rounded-xl bg-black/40 border border-white/10 p-2.5 space-y-1.5">
                  <div class="flex items-center justify-between text-[10px] font-black">
                    <span class="inline-flex items-center gap-1 text-sky-300">${renderIcon('globe', 'w-3 h-3')}ព័ត៌មានមាស & សេដ្ឋកិច្ច</span>
                    <span id="scNewsBias" class="text-amber-300">--</span>
                  </div>
                  <div id="scNewsList" class="space-y-1.5 max-h-[210px] overflow-y-auto text-[10px]"></div>
                </div>
                <div class="rounded-xl bg-black/40 border border-white/10 p-2.5 space-y-1.5">
                  <div class="flex items-center justify-between text-[10px] font-black">
                    <span class="inline-flex items-center gap-1 text-rose-300">${renderIcon('alert-triangle', 'w-3 h-3')}សង្គ្រាម & ភូមិសាស្ត្រនយោបាយ</span>
                    <span id="scWarLevel" class="text-rose-300">--</span>
                  </div>
                  <div id="scWarSummary" class="text-[10.5px] text-slate-200 font-semibold leading-snug">--</div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    `;

    const { parent, chartSection } = this._findChartTopSection();
    if (chartSection && chartSection.nextSibling) {
      parent.insertBefore(sec, chartSection.nextSibling);
    } else {
      parent.appendChild(sec);
    }
    this.root = sec;

    this._syncTabUI();
    this._bindEvents(sec);
    this._updateOwnerBadge();
    this._initHoloCanvas();
    this._startHoloLoop();
  }

  _bindEvents(sec) {
    const wrap = document.getElementById('scTorusWrap');
    if (wrap) {
      wrap.addEventListener('pointerenter', () => { this.orbitHovered = true; }, { passive: true });
      wrap.addEventListener('pointerleave', () => { this.orbitHovered = false; }, { passive: true });
    }

    sec.addEventListener('click', (e) => {
      if (e.target.closest('#scToggleLegacyBtn')) {
        this.showLegacy = !this.showLegacy;
        this._applyLegacyVisibility();
        return;
      }

      if (e.target.closest('#scOwnerBtn')) {
        this._toggleNameEditor(!this.nameEditorOpen);
        return;
      }

      if (e.target.closest('#scOwnerSaveBtn')) {
        const inp = document.getElementById('scOwnerInput');
        this._saveOwnerName(inp?.value || '');
        this._toggleNameEditor(false);
        return;
      }

      if (e.target.closest('#scOwnerCancelBtn')) {
        this._toggleNameEditor(false);
        return;
      }

      const tabBtn = e.target.closest('[data-sc-tab]');
      if (tabBtn) {
        this.activeTab = tabBtn.dataset.scTab;
        this._syncTabUI();
        return;
      }

      const agBtn = e.target.closest('[data-sc-agent]');
      if (agBtn && this.lastCouncil) {
        this.selectedAgentId = agBtn.dataset.scAgent;
        this.activeTab = 'council';
        this._syncTabUI();
        this._renderInspector(this.lastCouncil);
        this._renderAgentsGrid(this.lastCouncil, true);
        return;
      }

      const copyOne = e.target.closest('[data-sc-copy]');
      if (copyOne) {
        const pl = this.lastData?.brain?.precision_plan || this.lastData?.brain?.plan;
        const val = pl?.[copyOne.dataset.scCopy];
        if (val != null) this._copyText(Number(val).toFixed(2), copyOne.querySelector('div:last-child'));
        return;
      }

      if (e.target.closest('#scPlanCopyAll')) {
        const pl = this.lastData?.brain?.precision_plan || this.lastData?.brain?.plan;
        if (pl && pl.sl) {
          const txt = `${pl.side || ''} LIMIT ${Number(pl.limit_entry || pl.entry).toFixed(2)} (Mkt ${Number(pl.market_entry || pl.entry).toFixed(2)}) | SL ${Number(pl.sl).toFixed(2)} | BE ${Number(pl.be || pl.entry).toFixed(2)} | TP1 ${Number(pl.tp1 || pl.tp).toFixed(2)} | TP2 ${Number(pl.tp2 || pl.tp1).toFixed(2)} | TP3 ${Number(pl.tp3 || pl.tp2).toFixed(2)}`;
          this._copyText(txt, e.target.closest('#scPlanCopyAll'));
        }
      }
    });

    const inp = document.getElementById('scOwnerInput');
    inp?.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') {
        e.preventDefault();
        this._saveOwnerName(inp.value);
        this._toggleNameEditor(false);
      } else if (e.key === 'Escape') {
        this._toggleNameEditor(false);
      }
    });
  }

  _toggleNameEditor(open) {
    this.nameEditorOpen = Boolean(open);
    const bar = document.getElementById('scNameEditorBar');
    const inp = document.getElementById('scOwnerInput');
    if (bar) bar.classList.toggle('hidden', !this.nameEditorOpen);
    if (this.nameEditorOpen && inp) {
      inp.value = this.ownerName;
      setTimeout(() => { inp.focus(); inp.select(); }, 30);
    }
  }

  _updateOwnerBadge() {
    const lbl = document.getElementById('scOwnerLabel');
    if (lbl) lbl.textContent = this.ownerName ? this.ownerName : 'ដាក់ឈ្មោះ';
  }

  _syncOrbitNodesData(council, data) {
    const px = this.livePrice || Number(data?.bid || data?.price || 0);
    const b100 = data?.brain?.brains100 || {};
    const passCount = Number(b100.pass_count ?? council?.master_score ?? 0);
    const smcBias = String(data?.smc?.bias || 'NEUTRAL').toUpperCase();
    const lastChoch = data?.smc?.last_choch;
    const assets = council?.macro?.assets || {};
    const cvdPct = Number(data?.quant?.cvd_pct ?? 50);
    const news = council?.news || {};

    const setNode = (key, val, tone) => {
      const n = this.orbitNodes.find((x) => x.key === key);
      if (!n) return;
      n.val = val;
      n.tone = tone;
    };

    if (px > 1000) {
      const chg = Number(data?.change || 0);
      setNode('xau', `$${px.toFixed(2)}`, chg > 0 ? 'bull' : (chg < 0 ? 'bear' : 'accent'));
    }

    setNode(
      'b100',
      `${passCount}/100`,
      b100.veto_count > 0 ? 'bear' : (passCount >= 60 ? 'bull' : 'info')
    );

    const smcTxt = lastChoch
      ? (String(lastChoch.type || '').endsWith('_UP') ? 'CHoCH UP' : 'CHoCH DN')
      : (smcBias === 'BULLISH' ? 'BULL' : (smcBias === 'BEARISH' ? 'BEAR' : 'NEUT'));
    setNode('smc', smcTxt, smcBias === 'BULLISH' ? 'bull' : (smcBias === 'BEARISH' ? 'bear' : 'info'));

    if (assets.dxy) {
      const chg = Number(assets.dxy.chg_pct || 0);
      setNode('dxy', `${Number(assets.dxy.price).toFixed(2)}`, chg <= 0 ? 'bull' : 'bear');
    }
    if (assets.us10y) {
      const chg = Number(assets.us10y.chg_pct || 0);
      setNode('us10y', `${Number(assets.us10y.price).toFixed(2)}%`, chg <= 0 ? 'bull' : 'warn');
    }
    if (assets.vix) {
      setNode('vix', `${Number(assets.vix.price).toFixed(1)}`, Number(assets.vix.price) >= 20 ? 'warn' : 'info');
    }

    setNode('cvd', `${cvdPct}%`, cvdPct >= 55 ? 'bull' : (cvdPct <= 45 ? 'bear' : 'info'));
    setNode('news', `${news.bias || 'NEUT'} ${Number(news.score || 50)}%`, news.bias === 'BUY' ? 'bull' : (news.bias === 'SELL' || news.bias === 'VETO' ? 'bear' : 'accent'));
  }

  _buildSmartSpeechMessage() {
    const name = this._displayOwner();
    const greet = getKhTimeGreeting();
    const council = this.lastCouncil;
    const data = this.lastData;

    if (!council || !data) {
      return `${greet} ${name}! ខ្ញុំកំពុងភ្ជាប់ទិន្នន័យ 100 Brains ស្កេនមាស XAU/USD`;
    }

    const mSide = String(council.master_side || 'WAIT').toUpperCase();
    const mScore = Number(council.master_score || 0);
    const pl = data?.brain?.precision_plan || data?.brain?.plan || data?.brain?.preview_plan || null;
    const lastChoch = data?.smc?.last_choch || null;
    const tf = String(data.interval || '1h').toUpperCase();

    if (mSide === 'VETO') {
      const vetoMsgs = [
        `${name} ប្រយ័ត្ន! សភា AI ចាប់បាន VETO កុំទាន់ចូលអី ការពារដើមទុនសិន`,
        `${name} ទីផ្សារជាប់អន្ទាក់ VETO — ផ្អាកជួញដូរមួយភ្លែតសិនណា`,
        `ប្រព័ន្ធការពារដើមទុនកំពុងប្លុក VETO ជូន ${name}`,
      ];
      return vetoMsgs[this.speechIdx % vetoMsgs.length];
    }

    if (mSide === 'BUY' && pl?.sl) {
      const lim = Number(pl.limit_entry || pl.entry).toFixed(2);
      const sl = Number(pl.sl).toFixed(2);
      const tp1 = Number(pl.tp1 || pl.tp).toFixed(2);
      const buyMsgs = [
        `${name}! ឱកាស BUY (${mScore}% | ${tf}) — Limit $${lim} | SL $${sl}`,
        `${name} ពិនិត្យជើង BUY! គោលដៅ TP1 $${tp1} (${pl.poi_type || 'SMC'})`,
        `${greet} ${name}! សភា AI ស្របទិស BUY ហើយ កុំភ្លេច SL $${sl}`,
      ];
      return buyMsgs[this.speechIdx % buyMsgs.length];
    }

    if (mSide === 'SELL' && pl?.sl) {
      const lim = Number(pl.limit_entry || pl.entry).toFixed(2);
      const sl = Number(pl.sl).toFixed(2);
      const tp1 = Number(pl.tp1 || pl.tp).toFixed(2);
      const sellMsgs = [
        `${name}! ឱកាស SELL (${mScore}% | ${tf}) — Limit $${lim} | SL $${sl}`,
        `${name} ពិនិត្យជើង SELL! គោលដៅ TP1 $${tp1} (${pl.poi_type || 'SMC'})`,
        `${greet} ${name}! សភា AI ស្របទិស SELL ហើយ កុំភ្លេច SL $${sl}`,
      ];
      return sellMsgs[this.speechIdx % sellMsgs.length];
    }

    const waitMsgs = [
      `${greet} ${name}! កំពុងឃ្លាំមើល ${tf} OB/FVG ជូន ចាំចំណុចច្បាស់សិន`,
      lastChoch
        ? `${name} ក្រាហ្វ ${tf} មាន CHoCH នៅ $${Number(lastChoch.price).toFixed(1)} — ចាំ Pullback`
        : `${name} កុំប្រញាប់ចូលកណ្តាលផ្លូវ ចាំសញ្ញា ${tf} ពេញពិន្ទុសិន`,
      pl?.limit_entry
        ? `${name} តាមដានតំបន់ត្រៀម $${Number(pl.limit_entry).toFixed(2)} (${pl.poi_type || 'OB/FVG'})`
        : `${greet} ${name}! រក្សាវិន័យ Risk 1% ក្នុង ១ ជើងជានិច្ច`,
    ];
    return waitMsgs[this.speechIdx % waitMsgs.length];
  }

  _updateSmartSpeech(force = false) {
    const bubble = document.getElementById('scSpeechBubble');
    const txtEl = document.getElementById('scSpeechText');
    if (!bubble || !txtEl) return;

    const msg = this._buildSmartSpeechMessage();
    if (!force && msg === this.lastSpeechKey) return;
    this.lastSpeechKey = msg;

    const mSide = String(this.lastCouncil?.master_side || 'WAIT').toUpperCase();
    const borderCls = mSide === 'BUY'
      ? 'border-emerald-400/60 text-emerald-100'
      : (mSide === 'SELL' || mSide === 'VETO'
        ? 'border-rose-400/60 text-rose-100'
        : 'border-violet-400/50 text-slate-100');

    bubble.className = `sc-speech-bubble mb-2 px-2.5 py-1.5 rounded-xl bg-[#120c2c]/95 border ${borderCls} shadow-[0_10px_28px_rgba(0,0,0,0.85)] text-center max-w-full backdrop-blur-md`;
    txtEl.textContent = msg;
  }

  _syncCanvasSize() {
    const wrap = document.getElementById('scTorusWrap');
    if (!this.canvas || !wrap) return;
    const r = wrap.getBoundingClientRect();
    const w = Math.round(r.width);
    const h = Math.round(r.height);
    if (w < 20 || h < 20) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const tw = Math.round(w * dpr);
    const th = Math.round(h * dpr);
    if (this.canvas.width !== tw || this.canvas.height !== th) {
      this.canvas.width = tw;
      this.canvas.height = th;
    }
    this.cW = w;
    this.cH = h;
    this.cDpr = dpr;
  }

  _initHoloCanvas() {
    const canvas = document.getElementById('scTorusCanvas');
    const wrap = document.getElementById('scTorusWrap');
    if (!canvas || !wrap) return;

    if (this._resizeObs) { try { this._resizeObs.disconnect(); } catch {} }
    if (this._interObs) { try { this._interObs.disconnect(); } catch {} }

    this.canvas = canvas;
    this.ctx = canvas.getContext('2d', { alpha: true });
    this._syncCanvasSize();

    if (window.ResizeObserver) {
      this._resizeObs = new ResizeObserver(() => this._syncCanvasSize());
      this._resizeObs.observe(wrap);
    }
    if (window.IntersectionObserver) {
      this._interObs = new IntersectionObserver((entries) => {
        this.inViewport = Boolean(entries[0]?.isIntersecting);
      }, { threshold: 0.02 });
      this._interObs.observe(wrap);
    }
  }

  _startHoloLoop() {
    if (this.rafId) cancelAnimationFrame(this.rafId);
    const loop = (now) => {
      this.rafId = requestAnimationFrame(loop);
      if (document.hidden || !this.inViewport || !this.ctx) return;
      // 30fps cap on mobile, 45fps cap on desktop -> silky smooth & ultra-low CPU
      const minInterval = IS_MOBILE ? 32 : 22;
      if ((now - this.lastDrawTs) < minInterval) return;
      this.lastDrawTs = now;

      if (!this.canvas || !document.body.contains(this.canvas)) {
        this._initHoloCanvas();
        return;
      }
      if (this.cW < 20 || this.cH < 20) {
        this._syncCanvasSize();
        if (this.cW < 20 || this.cH < 20) return;
      }

      const dt = Math.min(0.05, Math.max(0.001, (now - this.lastFrameTs) / 1000));
      this.lastFrameTs = now;
      this._drawHoloOrbit(dt, now);
    };
    this.rafId = requestAnimationFrame(loop);
  }

  _drawRoundRect(ctx, x, y, w, h, r) {
    const rad = Math.min(r, w / 2, h / 2);
    ctx.beginPath();
    ctx.moveTo(x + rad, y);
    ctx.lineTo(x + w - rad, y);
    ctx.quadraticCurveTo(x + w, y, x + w, y + rad);
    ctx.lineTo(x + w, y + h - rad);
    ctx.quadraticCurveTo(x + w, y + h, x + w - rad, y + h);
    ctx.lineTo(x + rad, y + h);
    ctx.quadraticCurveTo(x, y + h, x, y + h - rad);
    ctx.lineTo(x, y + rad);
    ctx.quadraticCurveTo(x, y, x + rad, y);
    ctx.closePath();
  }

  _getNodeColors(tone) {
    switch (tone) {
      case 'bull': return { stroke: '#34d399', text: '#a7f3d0', dot: '#10b981' };
      case 'bear': return { stroke: '#fb7185', text: '#fecdd3', dot: '#f43f5e' };
      case 'warn': return { stroke: '#fbbf24', text: '#fde68a', dot: '#f59e0b' };
      case 'accent': return { stroke: '#a78bfa', text: '#ddd6fe', dot: '#8b5cf6' };
      default: return { stroke: '#38bdf8', text: '#bae6fd', dot: '#0ea5e9' };
    }
  }

  _drawHoloOrbit(dt, now) {
    const ctx = this.ctx;
    const W = this.cW;
    const H = this.cH;
    const cx = W / 2;
    const cy = H * 0.54;

    ctx.setTransform(this.cDpr, 0, 0, this.cDpr, 0, 0);
    ctx.clearRect(0, 0, W, H);

    const speedMult = this.orbitHovered ? 0.28 : 1.0;
    this.timeSec += dt * speedMult;

    const mSide = String(this.lastCouncil?.master_side || 'WAIT').toUpperCase();
    const primaryRgb = mSide === 'BUY'
      ? '52, 211, 153'
      : (mSide === 'SELL' || mSide === 'VETO' ? '251, 113, 133' : '167, 139, 250');

    const rxBase = Math.min(W * 0.43, 196);
    const ryBase = Math.min(H * 0.32, 114);

    // 1) Holographic Radar Grid & Rotating Scan Arc
    ctx.save();
    ctx.strokeStyle = `rgba(${primaryRgb}, 0.11)`;
    ctx.lineWidth = 1;
    [0.48, 0.78, 1.04].forEach((m) => {
      ctx.beginPath();
      ctx.ellipse(cx, cy, rxBase * m, ryBase * m, 0, 0, Math.PI * 2);
      ctx.stroke();
    });

    const scanAngle = (this.timeSec * 0.85) % (Math.PI * 2);
    ctx.beginPath();
    ctx.moveTo(cx, cy);
    ctx.arc(cx, cy, rxBase * 0.92, scanAngle, scanAngle + 0.55);
    ctx.closePath();
    const scanGrad = ctx.createRadialGradient(cx, cy, 8, cx, cy, rxBase * 0.92);
    scanGrad.addColorStop(0, `rgba(${primaryRgb}, 0.22)`);
    scanGrad.addColorStop(1, `rgba(${primaryRgb}, 0.00)`);
    ctx.fillStyle = scanGrad;
    ctx.fill();
    ctx.restore();

    // 2) 3D Tilted Orbital Tracks (3 Planes)
    const rings = [
      { rx: rxBase * 0.96, ry: ryBase * 0.82, tilt: -0.22, alpha: 0.34, dash: [] },
      { rx: rxBase * 0.84, ry: ryBase * 0.94, tilt: 0.30,  alpha: 0.26, dash: [4, 4] },
      { rx: rxBase * 0.68, ry: ryBase * 0.62, tilt: -0.05, alpha: 0.22, dash: [2, 5] },
    ];

    rings.forEach((rg) => {
      ctx.save();
      ctx.translate(cx, cy);
      ctx.rotate(rg.tilt);
      ctx.strokeStyle = `rgba(${primaryRgb}, ${rg.alpha})`;
      ctx.lineWidth = 1.1;
      if (rg.dash.length) ctx.setLineDash(rg.dash);
      ctx.beginPath();
      ctx.ellipse(0, 0, rg.rx, rg.ry, 0, 0, Math.PI * 2);
      ctx.stroke();
      ctx.restore();
    });

    // 3) Ambient 3D Neural Starfield Sparks
    for (let i = 0; i < this.sparks.length; i++) {
      const sp = this.sparks[i];
      sp.a += dt * sp.spd * speedMult;
      const sx = cx + Math.cos(sp.a) * Math.cos(sp.elev) * rxBase * sp.rad;
      const sy = cy + Math.sin(sp.elev) * ryBase * sp.rad * 1.15;
      const sz = Math.sin(sp.a) * Math.cos(sp.elev);
      const alpha = Math.max(0.10, Math.min(0.75, 0.35 + sz * 0.35));
      ctx.fillStyle = `rgba(${primaryRgb}, ${alpha.toFixed(2)})`;
      ctx.beginPath();
      ctx.arc(sx, sy, sp.size * (0.8 + sz * 0.25), 0, Math.PI * 2);
      ctx.fill();
    }

    // 4) Project Live Data Nodes in 3D & Sort Back-to-Front
    const projected = this.orbitNodes.map((n) => {
      n.angle += dt * n.speed * speedMult;
      n.pulse = (n.pulse + dt * 0.55) % 1.0;

      const rg = rings[n.ring];
      const lx = Math.cos(n.angle) * rg.rx;
      const ly = Math.sin(n.angle) * rg.ry;
      const cosT = Math.cos(rg.tilt);
      const sinT = Math.sin(rg.tilt);

      const px = cx + (lx * cosT - ly * sinT);
      const py = cy + (lx * sinT + ly * cosT);
      const depth = Math.sin(n.angle);
      const scale = 0.80 + (depth + 1) * 0.16;
      return { node: n, x: px, y: py, depth, scale };
    });

    projected.sort((a, b) => a.depth - b.depth);

    // 5) Draw Synaptic Tethers + Traveling Pulse Packets + Live Data Pills
    for (const item of projected) {
      const { node, x, y, depth, scale } = item;
      const col = this._getNodeColors(node.tone);
      const isFront = depth >= 0;
      const alpha = isFront ? (0.82 + depth * 0.18) : (0.45 + (depth + 1) * 0.32);

      const midX = (x + cx) / 2 + (y - cy) * 0.10;
      const midY = (y + cy) / 2 - (x - cx) * 0.08;

      ctx.save();
      ctx.globalAlpha = alpha * 0.45;
      ctx.strokeStyle = col.stroke;
      ctx.lineWidth = isFront ? 1.0 : 0.7;
      ctx.beginPath();
      ctx.moveTo(x, y);
      ctx.quadraticCurveTo(midX, midY, cx, cy);
      ctx.stroke();

      const t = node.pulse;
      const inv = 1 - t;
      const bx = inv * inv * x + 2 * inv * t * midX + t * t * cx;
      const by = inv * inv * y + 2 * inv * t * midY + t * t * cy;
      ctx.globalAlpha = Math.min(1, alpha + 0.15);
      ctx.fillStyle = col.dot;
      ctx.beginPath();
      ctx.arc(bx, by, 2.2 * scale, 0, Math.PI * 2);
      ctx.fill();
      ctx.restore();

      ctx.save();
      ctx.globalAlpha = alpha;
      const fontSize = Math.round(9.5 * scale);
      const lblTxt = `${node.label} `;
      const valTxt = String(node.val || '--');

      ctx.font = `800 ${fontSize}px ui-sans-serif, system-ui, sans-serif`;
      const lblW = ctx.measureText(lblTxt).width;
      const valW = ctx.measureText(valTxt).width;
      const pillW = Math.round(lblW + valW + 20 * scale);
      const pillH = Math.round(20 * scale);
      const rx = Math.max(4, Math.min(W - pillW - 4, x - pillW / 2));
      const ry = Math.max(36, Math.min(H - pillH - 28, y - pillH / 2));

      this._drawRoundRect(ctx, rx, ry, pillW, pillH, 6 * scale);
      ctx.fillStyle = 'rgba(8, 6, 22, 0.92)';
      ctx.fill();
      ctx.strokeStyle = col.stroke;
      ctx.lineWidth = isFront ? 1.15 : 0.8;
      ctx.stroke();

      ctx.fillStyle = col.dot;
      ctx.beginPath();
      ctx.arc(rx + 7 * scale, ry + pillH / 2, 2.3 * scale, 0, Math.PI * 2);
      ctx.fill();

      ctx.textAlign = 'left';
      ctx.textBaseline = 'middle';
      ctx.fillStyle = 'rgba(203, 213, 225, 0.85)';
      ctx.fillText(lblTxt, rx + 13 * scale, ry + pillH / 2 + 0.5);
      ctx.fillStyle = col.text;
      ctx.fillText(valTxt, rx + 13 * scale + lblW, ry + pillH / 2 + 0.5);
      ctx.restore();
    }

    // 6) Pulsing Center Halo Ring
    const pulse = 0.5 + 0.5 * Math.sin(now * 0.004);
    ctx.save();
    ctx.strokeStyle = `rgba(${primaryRgb}, ${(0.22 + pulse * 0.25).toFixed(2)})`;
    ctx.lineWidth = 1.4;
    ctx.beginPath();
    ctx.arc(cx, cy, 42 + pulse * 6, 0, Math.PI * 2);
    ctx.stroke();
    ctx.restore();
  }

  _syncTabUI() {
    if (!this.root) return;
    this.root.querySelectorAll('[data-sc-tab]').forEach((btn) => {
      const active = btn.dataset.scTab === this.activeTab;
      btn.className = active
        ? 'sc-tab-btn inline-flex items-center justify-center gap-1 py-1.5 rounded-lg bg-violet-600/35 border border-violet-400/55 text-violet-100 transition cursor-pointer'
        : 'sc-tab-btn inline-flex items-center justify-center gap-1 py-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-white/5 transition cursor-pointer';
    });
    document.getElementById('scTabCouncil')?.classList.toggle('hidden', this.activeTab !== 'council');
    document.getElementById('scTabPlan')?.classList.toggle('hidden', this.activeTab !== 'plan');
    document.getElementById('scTabBrains100')?.classList.toggle('hidden', this.activeTab !== 'brains100');
    document.getElementById('scTabNews')?.classList.toggle('hidden', this.activeTab !== 'news');
  }

  _renderCoreHud(council, data) {
    const mSide = String(council.master_side || 'WAIT').toUpperCase();
    const mScore = Number(council.master_score || 0);
    const b100 = data?.brain?.brains100 || {};
    const passCount = Number(b100.pass_count ?? mScore);
    const vetoCount = Number(b100.veto_count ?? 0);

    const coreSide = document.getElementById('scCoreSide');
    const coreScore = document.getElementById('scCoreScore');
    const coreMiniPlan = document.getElementById('scCoreMiniPlan');
    const orbGlow = document.getElementById('scOrbGlow');
    const routingEl = document.getElementById('scRoutingState');
    const linksEl = document.getElementById('scNetLinks');
    const nodeSmc = document.getElementById('scNodeSmc');
    const nodeRisk = document.getElementById('scNodeRisk');

    if (coreSide) {
      coreSide.textContent = mSide;
      coreSide.className = mSide === 'BUY'
        ? 'text-[10.5px] font-black tracking-wider text-emerald-300 uppercase'
        : (mSide === 'SELL' || mSide === 'VETO'
          ? 'text-[10.5px] font-black tracking-wider text-rose-300 uppercase'
          : 'text-[10.5px] font-black tracking-wider text-amber-300 uppercase');
    }
    if (coreScore) coreScore.textContent = `${mScore}%`;
    if (orbGlow) {
      orbGlow.className = mSide === 'BUY'
        ? 'absolute -inset-4 rounded-full bg-emerald-500/45 blur-xl transition-colors duration-300'
        : (mSide === 'SELL' || mSide === 'VETO'
          ? 'absolute -inset-4 rounded-full bg-rose-500/45 blur-xl transition-colors duration-300'
          : 'absolute -inset-4 rounded-full bg-violet-500/35 blur-xl transition-colors duration-300');
    }
    if (routingEl) {
      routingEl.textContent = mSide === 'BUY' ? 'LOCKED BUY' : (mSide === 'SELL' ? 'LOCKED SELL' : (mSide === 'VETO' ? 'BLOCKED' : 'SYNCHRONIZED'));
      routingEl.className = mSide === 'BUY'
        ? 'text-xs font-black text-emerald-300'
        : (mSide === 'SELL' || mSide === 'VETO' ? 'text-xs font-black text-rose-300' : 'text-xs font-black text-sky-300');
    }
    if (linksEl) linksEl.textContent = String(320 + passCount * 3);
    if (nodeSmc) nodeSmc.textContent = String(data?.smc?.bias || 'NEUTRAL');
    if (nodeRisk) {
      nodeRisk.textContent = vetoCount > 0 ? `${vetoCount} VETO` : 'CLEAR';
      nodeRisk.className = vetoCount > 0 ? 'text-rose-400 ml-1' : 'text-emerald-300 ml-1';
    }

    const plan = data?.brain?.precision_plan || data?.brain?.plan || data?.brain?.preview_plan || null;
    if (coreMiniPlan) {
      coreMiniPlan.textContent = plan?.limit_entry
        ? `Lim $${Number(plan.limit_entry).toFixed(2)} | SL $${Number(plan.sl || 0).toFixed(2)}`
        : (data?.price ? `XAU $${Number(data.price).toFixed(2)}` : '--');
    }
    if (document.getElementById('scCoreLim')) {
      document.getElementById('scCoreLim').textContent = plan?.limit_entry ? `$${Number(plan.limit_entry).toFixed(2)}` : '--';
    }
    if (document.getElementById('scCoreSl')) {
      document.getElementById('scCoreSl').textContent = plan?.sl ? `$${Number(plan.sl).toFixed(2)}` : '--';
    }
    if (document.getElementById('scCoreTp1')) {
      document.getElementById('scCoreTp1').textContent = (plan?.tp1 || plan?.tp) ? `$${Number(plan.tp1 || plan.tp).toFixed(2)}` : '--';
    }
  }

  _renderInspector(council) {
    const agents = council.orbit_agents || [];
    const active = agents.find((a) => a.id === this.selectedAgentId) || agents[0];
    if (!active) return;

    const tEl = document.getElementById('scInspectorTitle');
    const dEl = document.getElementById('scInspectorDetail');
    const sEl = document.getElementById('scInspectorScore');
    if (tEl) tEl.innerHTML = `${renderIcon(active.icon, 'w-3.5 h-3.5')}<span>${escHtml(active.name_km)} (${escHtml(active.bias)})</span>`;
    if (dEl) dEl.textContent = active.detail_km || '--';
    if (sEl) sEl.textContent = `${Number(active.score || 0)}%`;
  }

  _renderAgentsGrid(council, force = false) {
    const grid = document.getElementById('scAgentsGrid');
    if (!grid) return;
    const agents = council.orbit_agents || [];
    const sig = JSON.stringify(agents.map((a) => [a.id, a.score, a.tone, a.detail_km])) + '|' + this.selectedAgentId;
    if (!force && this._sig.agents === sig) return;
    this._sig.agents = sig;

    grid.innerHTML = agents.map((ag) => {
      const cls = getToneClasses(ag.tone);
      const isSel = ag.id === this.selectedAgentId ? 'ring-1 ring-amber-300/85' : '';
      return `
        <button type="button" data-sc-agent="${escHtml(ag.id)}" class="sc-pillar-chip rounded-xl border px-2 py-1.5 text-left transition cursor-pointer ${cls.card} ${isSel}">
          <div class="flex items-center justify-between gap-1">
            <span class="inline-flex items-center gap-1 text-[11px] leading-none">${renderIcon(ag.icon, 'w-3 h-3 text-current')}<b class="text-[9.5px] text-white">${escHtml(ag.short)}</b></span>
            <span class="px-1 py-0.5 rounded border text-[8.5px] font-black tabular-nums ${cls.pill}">${Number(ag.score || 0)}%</span>
          </div>
          <div class="text-[9px] text-slate-300 font-semibold truncate mt-1">${escHtml(ag.detail_km || ag.bias)}</div>
        </button>
      `;
    }).join('');
  }

  _renderPlanTab(data) {
    const pl = data?.brain?.precision_plan || data?.brain?.plan || data?.brain?.preview_plan;
    const set = (id, v) => { const el = document.getElementById(id); if (el) el.textContent = v; };

    if (pl && pl.sl) {
      const side = pl.side || data?.brain?.side || 'WAIT';
      const badge = document.getElementById('scPlanBadge');
      if (badge) {
        badge.textContent = `${side} LIMIT | R:R ${pl.rr_limit || pl.rr_num || '--'}:1`;
        badge.className = side === 'BUY'
          ? 'px-2 py-0.5 rounded bg-emerald-500/20 text-emerald-300 font-black'
          : 'px-2 py-0.5 rounded bg-rose-500/20 text-rose-300 font-black';
      }
      set('scPlanZone', pl.zone_km || '');
      set('scPlanTfBadge', `TF: ${String(pl.interval || data?.interval || '15m').toUpperCase()}`);
      set('scPlanPoiBadge', `POI: ${pl.poi_type || 'SMC'}`);
      set('scPlanSlAnchorBadge', `SL: ${pl.sl_anchor_type || 'SWING'} (${pl.sl_pips || '--'}p)`);

      set('scPlMarket', `$${Number(pl.market_entry || data.price || 0).toFixed(2)}`);
      set('scPlLimit', `$${Number(pl.limit_entry || pl.entry || 0).toFixed(2)}`);
      set('scPlSl', `$${Number(pl.sl).toFixed(2)}`);
      set('scPlBe', `$${Number(pl.be || pl.be_trigger || pl.entry || 0).toFixed(2)}`);
      set('scPlTp1', `$${Number(pl.tp1 || pl.tp || 0).toFixed(2)}`);
      set('scPlTp2', `$${Number(pl.tp2 || pl.tp1 || 0).toFixed(2)}`);
      set('scPlTp3', `$${Number(pl.tp3 || pl.tp2 || 0).toFixed(2)}`);

      const slDist = Math.max(1.5, Math.abs((pl.limit_entry || pl.entry) - pl.sl) + (Number(data.spread) || 0.3));
      const calcLot = (bal) => Math.max(0.01, Math.min(1.0, (bal * 0.01) / (slDist * 100))).toFixed(2);
      const lotBox = document.getElementById('scLotGuide');
      if (lotBox) {
        lotBox.innerHTML = [100, 500, 1000].map((bal) => `
          <div class="rounded-lg bg-white/[.04] border border-white/10 py-1.5">
            <div class="text-[8.5px] text-slate-400 font-bold">ដើម $${bal}</div>
            <div class="text-[11px] font-black text-emerald-300">${calcLot(bal)} L</div>
          </div>
        `).join('');
      }
    }

    const mtf = data?.mtf || {};
    set('scMtfVerdict', mtf.aligned || 'MIXED');
    const mtfGrid = document.getElementById('scMtfGrid');
    if (mtfGrid && Array.isArray(mtf.timeframes)) {
      mtfGrid.innerHTML = mtf.timeframes.slice(0, 4).map((t) => {
        const b = String(t.bias || 'NEUTRAL').toUpperCase();
        const cls = b === 'BUY' ? 'bg-emerald-500/15 border-emerald-400/40 text-emerald-300'
          : (b === 'SELL' ? 'bg-rose-500/15 border-rose-400/40 text-rose-300' : 'bg-white/[.04] border-white/10 text-slate-300');
        return `<div class="rounded-lg border py-1 ${cls}">
          <div class="text-[8.5px] font-bold opacity-80">${escHtml(t.label || '')}</div>
          <div class="text-[9.5px] font-black">${escHtml(b)}</div>
        </div>`;
      }).join('');
    }
  }

  _render100BrainsTab(data) {
    const b100 = data?.brain?.brains100;
    const grid = document.getElementById('scPillars10Grid');
    const sig = JSON.stringify((b100?.pillars || []).map((p) => [p.id, p.state, p.pass_10]));
    if (grid && b100?.pillars && this._sig.pillars !== sig) {
      this._sig.pillars = sig;
      grid.innerHTML = b100.pillars.map((p) => {
        const st = String(p.state || 'WAIT');
        const cls = st === 'VETO' ? 'bg-rose-950/55 border-rose-500/65 text-rose-200'
          : (st === 'PASS' ? 'bg-emerald-950/35 border-emerald-400/40 text-emerald-200' : 'bg-white/[.03] border-white/10 text-slate-300');
        return `<div class="rounded-xl border px-2 py-1.5 ${cls}">
          <div class="flex items-center justify-between text-[8.5px] font-black">
            <span class="truncate">${escHtml(p.id)}</span>
            <span class="tabular-nums">${p.pass_10}/10</span>
          </div>
          <div class="text-[8.5px] opacity-80 truncate mt-0.5">${escHtml(p.short || st)}</div>
        </div>`;
      }).join('');
    }

    const rList = document.getElementById('scReasonsList');
    if (rList) {
      const reasons = data?.brain?.reasons || [];
      rList.innerHTML = (reasons.length ? reasons : ['កំពុងតាមដាន 100 Micro-Brains & V8 AI...'])
        .map((r) => `<li class="flex items-start gap-1.5"><span class="mt-1.5 w-1 h-1 rounded-full bg-violet-400 shrink-0"></span><span>${escHtml(r)}</span></li>`)
        .join('');
    }
  }

  _renderNewsTab(council, data) {
    const cal = data?.news || {};
    const usdTxt = document.getElementById('scUsdNextText');
    const usdBadge = document.getElementById('scUsdNextBadge');
    if (usdTxt && usdBadge) {
      if (cal.danger && cal.danger_event) {
        usdTxt.innerHTML = `${renderIcon('shield-alert', 'w-3.5 h-3.5 text-rose-400')}<span>ព័ត៌មានក្រហម USD៖ ${escHtml(cal.danger_event.title || 'High Impact')}</span>`;
        usdBadge.textContent = 'DANGER';
        usdBadge.className = 'px-2 py-0.5 rounded bg-rose-500/30 text-rose-200 text-[9.5px] font-black shrink-0';
      } else if (cal.upcoming?.length) {
        const ev = cal.upcoming[0];
        usdTxt.innerHTML = `${renderIcon('calendar', 'w-3.5 h-3.5 text-sky-300')}<span>ព័ត៌មាន USD បន្ទាប់៖ ${escHtml(ev.title || '--')} (${escHtml(ev.time_kh || '')})</span>`;
        usdBadge.textContent = 'SAFE NOW';
        usdBadge.className = 'px-2 py-0.5 rounded bg-emerald-500/20 text-emerald-300 text-[9.5px] font-black shrink-0';
      }
    }

    const n = council.news || {};
    const nBias = document.getElementById('scNewsBias');
    if (nBias) nBias.textContent = `${n.bias || 'NEUTRAL'} (${n.score || 50}%)`;
    const nList = document.getElementById('scNewsList');
    const items = n.headlines || [];
    const nSig = JSON.stringify(items.map((h) => h.title));
    if (nList && this._sig.news !== nSig) {
      this._sig.news = nSig;
      nList.innerHTML = items.length
        ? items.map((h) => {
          const tCls = h.tone === 'BULL' ? 'text-emerald-300' : (h.tone === 'BEAR' ? 'text-rose-300' : 'text-slate-300');
          return `<div class="rounded-lg bg-white/[.03] border border-white/8 px-2 py-1.5 flex items-start justify-between gap-2">
            <span class="text-slate-200 font-semibold leading-snug">${escHtml(h.title)}</span>
            <span class="text-[8.5px] font-black shrink-0 ${tCls}">${escHtml(h.tone)}</span>
          </div>`;
        }).join('')
        : `<div class="text-slate-400">${escHtml(n.summary_km || 'កំពុងស្រង់ព័ត៌មាន...')}</div>`;
    }

    const war = data?.brain?.war_news || {};
    const wLvl = document.getElementById('scWarLevel');
    const wSum = document.getElementById('scWarSummary');
    if (wLvl) wLvl.textContent = war.level || n.war_risk || 'NORMAL';
    if (wSum) wSum.textContent = war.summary_km || n.summary_km || 'កំពុងតាមដានស្ថានការណ៍ភូមិសាស្ត្រនយោបាយ...';
  }

  _renderMacroAndHealth(council) {
    const macro = council.macro || {};
    const assets = macro.assets || {};
    const strip = document.getElementById('scMacroStrip');
    const mUpd = document.getElementById('scMacroUpdated');
    if (mUpd) mUpd.textContent = `អាប់ដេត ${macro.updated_kh || '--:--'} | ${macro.gold_bias || 'NEUTRAL'}`;

    const keys = ['dxy', 'us10y', 'vix', 'silver', 'oil', 'spx'];
    const mSig = JSON.stringify(keys.map((k) => assets[k]?.price));
    if (strip && this._sig.macro !== mSig) {
      this._sig.macro = mSig;
      strip.innerHTML = keys.map((k) => {
        const a = assets[k];
        if (!a) {
          return `<div class="rounded-lg bg-white/[.03] border border-white/8 px-1.5 py-1 text-center">
            <div class="text-[8px] font-bold text-slate-400 uppercase">${k}</div>
            <div class="text-[10px] font-black text-slate-500">--</div>
          </div>`;
        }
        const chg = Number(a.chg_pct || 0);
        const chgCls = chg > 0 ? 'text-emerald-400' : (chg < 0 ? 'text-rose-400' : 'text-slate-300');
        return `<div class="rounded-lg bg-white/[.04] border border-white/10 px-1.5 py-1 text-center">
          <div class="text-[8px] font-bold text-slate-400 truncate">${escHtml(k.toUpperCase())}</div>
          <div class="text-[10px] font-black text-white">${Number(a.price).toFixed(2)}</div>
          <div class="text-[8.5px] font-black ${chgCls}">${chg >= 0 ? '+' : ''}${chg.toFixed(2)}%</div>
        </div>`;
      }).join('');
    }

    const wd = council.watchdog || {};
    const wdBadge = document.getElementById('scWatchdogBadge');
    const wdText = document.getElementById('scDoctorText');
    if (wdBadge) wdBadge.innerHTML = `${renderIcon('wrench', 'w-3 h-3')}${escHtml(wd.status || 'OK')}`;
    if (wdText) wdText.textContent = wd.summary_km || '[OK] ប្រព័ន្ធដំណើរការល្អ ១០០%';

    const aud = council.auditor || {};
    const audBadge = document.getElementById('scAuditBadge');
    const audRatio = document.getElementById('scAuditorRatio');
    const audChecks = document.getElementById('scAuditorChecks');
    const verTime = document.getElementById('scVerifiedTime');

    if (verTime) verTime.textContent = `VERIFIED ${aud.verified_at_kh || '--:--'}`;
    if (audRatio) audRatio.textContent = `${aud.passed ?? 0}/${aud.total ?? 5} PASS`;
    if (audBadge) {
      const ok = aud.status === 'VERIFIED' || aud.status === 'VERIFIED_HEALED';
      audBadge.innerHTML = ok
        ? `${renderIcon('shield-check', 'w-3 h-3')}VERIFIED`
        : `${renderIcon('shield-alert', 'w-3 h-3')}${escHtml(aud.status || 'CHECK')}`;
      audBadge.className = ok
        ? 'inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-emerald-500/20 border border-emerald-400/40 text-emerald-200 shrink-0'
        : 'inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-rose-500/25 border border-rose-400/50 text-rose-200 shrink-0';
    }
    const aSig = JSON.stringify(aud.checks || []);
    if (audChecks && this._sig.audit !== aSig) {
      this._sig.audit = aSig;
      audChecks.innerHTML = (aud.checks || []).map((c) => {
        const cls = c.ok
          ? 'bg-emerald-500/15 border-emerald-400/35 text-emerald-300'
          : 'bg-rose-500/20 border-rose-400/45 text-rose-300';
        const ic = c.ok ? renderIcon('check', 'w-2.5 h-2.5') : renderIcon('x', 'w-2.5 h-2.5');
        return `<span class="inline-flex items-center gap-1 px-1.5 py-0.5 rounded border text-[8.5px] font-black ${cls}">${ic}${escHtml(c.name)}</span>`;
      }).join('');
    }
  }

  update(data) {
    if (!data) return;
    this.lastData = data;
    this._ensureMounted();
    if (!this.legacyNodes.length) this._absorbLegacyPanels();
    const council = data.ai_council;
    if (!council) return;
    this.lastCouncil = council;

    const b100 = data.brain?.brains100;
    const tag100 = document.getElementById('sc100bTag');
    if (tag100 && b100) {
      tag100.textContent = `100B: ${b100.pass_count}/100 | ${b100.veto_count} VETO`;
    }

    const vLbl = document.getElementById('scVotesLabel');
    if (vLbl) vLbl.textContent = `BUY ${council.buy_votes || 0} | SELL ${council.sell_votes || 0}`;

    const banner = document.getElementById('scMasterBanner');
    if (banner) {
      banner.textContent = council.master_km || '--';
      const ms = String(council.master_side || 'WAIT');
      banner.className = ms === 'BUY'
        ? 'w-full rounded-xl bg-emerald-500/14 border border-emerald-400/45 px-3 py-2 text-center text-[11px] font-black text-emerald-200 leading-snug'
        : (ms === 'SELL' || ms === 'VETO'
          ? 'w-full rounded-xl bg-rose-500/14 border border-rose-400/45 px-3 py-2 text-center text-[11px] font-black text-rose-200 leading-snug'
          : 'w-full rounded-xl bg-black/45 border border-violet-400/25 px-3 py-2 text-center text-[11px] font-black text-violet-200 leading-snug');
    }

    this._syncOrbitNodesData(council, data);
    this._renderCoreHud(council, data);
    this._updateSmartSpeech(true);
    this._renderInspector(council);
    this._renderAgentsGrid(council);
    this._renderMacroAndHealth(council);
    this._renderPlanTab(data);
    this._render100BrainsTab(data);
    this._renderNewsTab(council, data);
  }
}

// Global Singleton Guard: ការពារដាច់ខាតកុំឱ្យកើត 2 Instance ពេលត្រូវ import ជាមួយ ?v= ខុសគ្នា
const GLOBAL_KEY = '__tpSuperCouncilSingleton';
const singleton = (typeof window !== 'undefined' && window[GLOBAL_KEY])
  ? window[GLOBAL_KEY]
  : new SuperCouncilWidget();

if (typeof window !== 'undefined' && !window[GLOBAL_KEY]) {
  window[GLOBAL_KEY] = singleton;
  singleton.init();
}

export const superCouncilWidget = singleton;