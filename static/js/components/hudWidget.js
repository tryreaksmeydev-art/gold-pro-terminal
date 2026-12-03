import { COMM_PIPS } from '../core/config.js';
import { bus } from '../core/eventBus.js';
import { Store } from '../core/storage.js';
import { $, escHtml, toNum } from '../core/utils.js';
import { directFeed } from '../services/directFeed.js';
import { tpslTracker } from './tpslTracker.js';

const HUD_SVG = {
  grip: '<circle cx="9" cy="5" r="1"/><circle cx="9" cy="12" r="1"/><circle cx="9" cy="19" r="1"/><circle cx="15" cy="5" r="1"/><circle cx="15" cy="12" r="1"/><circle cx="15" cy="19" r="1"/>',
  up: '<polyline points="18 15 12 9 6 15"/>',
  down: '<polyline points="6 9 12 15 18 9"/>',
  target: '<circle cx="12" cy="12" r="10"/><circle cx="12" cy="12" r="6"/><circle cx="12" cy="12" r="2"/>',
  'trending-up': '<polyline points="23 6 13.5 15.5 8.5 10.5 1 18"/><polyline points="17 6 23 6 23 12"/>',
  'trending-down': '<polyline points="23 18 13.5 8.5 8.5 13.5 1 6"/><polyline points="17 18 23 18 23 12"/>',
  'shield-alert': '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/>',
  'shield-check': '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="m9 12 2 2 4-4"/>',
  clock: '<circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/>',
  copy: '<rect x="9" y="9" width="13" height="13" rx="2" ry="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>',
  check: '<polyline points="20 6 9 17 4 12"/>',
  lock: '<rect x="3" y="11" width="18" height="11" rx="2" ry="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>',
  pause: '<rect x="6" y="4" width="4" height="16"/><rect x="14" y="4" width="4" height="16"/>',
};

function hIcon(name, cls = 'w-3.5 h-3.5') {
  const path = HUD_SVG[name] || HUD_SVG.clock;
  return `<svg class="${cls} inline-block shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${path}</svg>`;
}

function isForexWeekendUTC() {
  const now = new Date();
  const day = now.getUTCDay();
  const hr = now.getUTCHours();
  return day === 6 || (day === 5 && hr >= 22) || (day === 0 && hr < 22);
}

function getTimeUntilMarketOpenKm() {
  const now = new Date();
  const target = new Date(now.getTime());
  const day = now.getUTCDay();
  const daysToAdd = day === 5 ? 2 : (day === 6 ? 1 : 0);
  target.setUTCDate(now.getUTCDate() + daysToAdd);
  target.setUTCHours(22, 0, 0, 0);

  const diffSec = Math.max(0, Math.floor((target.getTime() - now.getTime()) / 1000));
  const hrs = Math.floor(diffSec / 3600);
  const mins = Math.floor((diffSec % 3600) / 60);
  const secs = diffSec % 60;
  return `${String(hrs).padStart(2, '0')}ម៉ោង ${String(mins).padStart(2, '0')}នាទី ${String(secs).padStart(2, '0')}វិនាទី`;
}

function getKillzoneMini() {
  const now = new Date();
  const kh = new Date(now.getTime() + 7 * 3600 * 1000);
  const khH = kh.getUTCHours();
  const khM = kh.getUTCMinutes();
  const hm = khH + khM / 60;
  const tm = `${String(khH).padStart(2, '0')}:${String(khM).padStart(2, '0')}`;

  if (isForexWeekendUTC()) {
    return { label: `បិទចុងសប្តាហ៍ (${tm})`, tone: 'warn', tip: 'បើកវិញច័ន្ទ 05:00 | ម៉ោងមាស 14:00 & 19:20' };
  }
  if (hm >= 19.33 && hm < 23.0) {
    return { label: `ម៉ោងមាស NY (${tm}) 94%`, tone: 'golden', tip: 'COMEX + NY Overlap (19:20-23:00) ចំណេញធំ' };
  }
  if (hm >= 14.0 && hm < 17.5) {
    return { label: `ម៉ោងមាស LDN (${tm}) 84%`, tone: 'golden', tip: 'London Open (14:00-17:30) និន្នាការច្បាស់' };
  }
  if (hm >= 2.5 && hm < 7.0) {
    return { label: `ម៉ោងងាប់ (${tm}) BLOCK`, tone: 'danger', tip: '02:30-07:00 Spread រីក — ហាមចូល' };
  }
  if (hm >= 7.0 && hm < 13.0) {
    return { label: `វគ្គអាស៊ី (${tm}) LIMIT`, tone: 'warn', tip: 'ដាក់តែ Limit ជិតៗ SL ខ្លី | ម៉ោងមាស 14:00' };
  }
  if (hm >= 13.0 && hm < 14.0) {
    return { label: `មុន LDN (${tm}) TRAP`, tone: 'warn', tip: 'ប្រយ័ត្ន Judas Swing បោស SL — ដាក់តែ Limit' };
  }
  return { label: `សម្រាក/NY (${tm}) LIMIT`, tone: 'warn', tip: 'ម៉ោងមាសបន្ទាប់៖ 19:20 (NY) ឬ 14:00 (LDN)' };
}

class HudWidget {
  constructor() {
    this.el = null;
    this.visible = true;
    this.collapsed = false;
    this.auditLot = 0.01;
    this.lastData = null;
    this.lastBrain = null;
    this.lastDeck = null;
    this.lastPlan = null;
    this.lastSide = 'WAIT';
    this.lastPrice = null;
    this.lastBid = null;
    this.lastAsk = null;
    this.lastSpread = null;
    this.lastInterval = '1h';
    this.lastRemText = '--:--';
    this.lastRemSec = 60;
    this.wasWeekend = isForexWeekendUTC();
    this.weekendTimer = null;
  }

  init(prefs = {}) {
    this.el = $('chartHud');
    if (!this.el) return;

    this.visible = prefs.showHud !== false;
    this.collapsed = Boolean(prefs.hudCollapsed);
    this.auditLot = Number(prefs.auditLot) || 0.01;

    this._renderShell();
    this._initSmartDrag();
    this._bindEvents();

    this.setVisible(this.visible, false);
    this.setCollapsed(this.collapsed, false);

    if (isForexWeekendUTC()) {
      this._renderWeekendStandby(this.lastData);
    }

    if (this.weekendTimer) clearInterval(this.weekendTimer);
    this.weekendTimer = setInterval(() => {
      const wknd = isForexWeekendUTC();
      if (wknd) {
        this._updateWeekendCountdownTick();
      } else if (this.wasWeekend && !wknd) {
        this.wasWeekend = false;
        if (this.lastData) this.update(this.lastData);
      }
      this.wasWeekend = wknd;
    }, 1000);
  }

  _renderShell() {
    this.el.className = 'absolute top-2.5 left-2.5 z-[25] w-[288px] sm:w-[310px] rounded-2xl bg-[#09061a]/95 backdrop-blur-xl border border-violet-400/30 border-l-[3px] border-l-amber-400 shadow-[0_18px_48px_rgba(0,0,0,.78)] overflow-hidden select-none transition-colors';
    this.el.innerHTML = `
      <!-- Header -->
      <div id="hudDragBar" class="flex items-center justify-between gap-1.5 px-2.5 py-2 bg-[#120d2a]/95 border-b border-violet-400/20 cursor-grab active:cursor-grabbing" style="touch-action:none;">
        <div class="flex items-center gap-1.5 min-w-0">
          <span class="text-slate-500 shrink-0">${hIcon('grip', 'w-3.5 h-3.5')}</span>
          <span id="hudDot" class="w-2 h-2 rounded-full bg-amber-400 shrink-0"></span>
          <span id="hudStatusText" class="text-xs font-black text-amber-300 truncate">រង់ចាំ</span>
          <span id="hudGradePill" class="px-1.5 py-0.5 rounded bg-white/10 text-[9px] font-black text-slate-200 tabular-nums shrink-0">--</span>
        </div>
        <div class="flex items-center gap-1 shrink-0 tabular-nums">
          <span id="hudTfBadge" class="px-1.5 py-0.5 rounded bg-violet-500/25 border border-violet-400/35 text-[8.5px] font-black text-violet-200 uppercase">1H</span>
          <span id="hudTimer" class="px-1.5 py-0.5 rounded bg-sky-500/20 text-[9px] font-black text-sky-300">--:--</span>
          <button id="hudCollapseBtn" type="button" title="បង្រួម/ពង្រីក" class="w-6 h-6 rounded-lg bg-white/8 hover:bg-white/18 text-slate-200 flex items-center justify-center active:scale-95 transition">${hIcon('up', 'w-3.5 h-3.5')}</button>
        </div>
      </div>

      <!-- Compact Collapsed Strip -->
      <div id="hudMiniStrip" class="hidden px-2.5 py-1.5 text-[10px] font-bold tabular-nums flex items-center justify-between gap-2 bg-black/35">
        <span id="hudMiniEntry" class="text-amber-300">LIM --</span>
        <span id="hudMiniSl" class="text-rose-400">SL --</span>
        <span id="hudMiniTp" class="text-emerald-400">TP --</span>
      </div>

      <!-- Full Body -->
      <div id="hudBody" class="p-2.5 space-y-2 text-[11px]">
        <!-- Weekend Standby Section -->
        <div id="hudWeekendBox" class="hidden space-y-2">
          <div class="rounded-xl bg-amber-500/12 border border-amber-400/40 px-2.5 py-2 text-center space-y-1">
            <div class="inline-flex items-center justify-center gap-1 text-[11px] font-black text-amber-300">${hIcon('pause', 'w-3.5 h-3.5')}<span>ទីផ្សារបិទចុងសប្តាហ៍</span></div>
            <div id="hudWkndCountdown" class="text-[10px] font-black text-amber-100 tabular-nums">រង់ចាំផ្សារបើកវិញ...</div>
          </div>
          <div class="space-y-1 text-[10px] leading-snug">
            <div class="flex items-center justify-between text-slate-300 tabular-nums">
              <span>តម្លៃបិទថ្ងៃសុក្រ៖</span>
              <b id="hudWkndPrice" class="text-white font-black">--</b>
            </div>
            <div class="rounded-lg bg-white/[.04] border border-white/10 px-2 py-1.5 text-slate-200 font-semibold">
              បើកវិញថ្ងៃច័ន្ទ <b class="text-amber-300">05:00 ព្រឹក</b> | ម៉ោងមាស <b class="text-emerald-300">14:00-17:30</b> &amp; <b class="text-emerald-300">19:20-23:00</b>
            </div>
          </div>
        </div>

        <!-- Live Trading Section -->
        <div id="hudLiveBox" class="space-y-2">

          <!-- 1. INSTANT EXECUTION COMMAND BANNER (ផ្ទេរពីប្រអប់ Radar ខាងលើ + ស្តង់ដា MT5 ពិត) -->
          <div id="hudCmdBox" class="rounded-xl bg-[#130d2b] border border-amber-400/40 p-2 space-y-1.5">
            <div class="flex items-center justify-between gap-1 text-[9px] font-black tabular-nums">
              <span id="hud100bBadge" class="text-violet-200 truncate">100B: --/100 (0 VETO)</span>
              <span id="hudBiasBadge" class="text-amber-300 uppercase shrink-0">--</span>
            </div>

            <div class="flex items-center justify-between gap-1.5">
              <div id="hudActionTitle" class="inline-flex items-center gap-1 text-[11.5px] font-black text-amber-300 leading-tight truncate">
                ${hIcon('clock', 'w-3.5 h-3.5')}<span>កំពុងវិភាគចំណុចចូល...</span>
              </div>
              <span id="hudOrderTag" class="px-1.5 py-0.5 rounded bg-amber-400/20 border border-amber-400/45 text-[8.5px] font-black text-amber-200 shrink-0 uppercase">WAIT</span>
            </div>

            <div id="hudActionSub" class="text-[9.5px] font-semibold text-slate-200 leading-snug">
              កំពុងគណនាចំណុច Limit តាមម៉ោងកម្ពុជា + Quant Math...
            </div>

            <!-- 4 Institutional Gate Pills (MTF | SMC | Flow | Fill/EV) -->
            <div class="grid grid-cols-4 gap-1 text-center text-[8.5px] font-black tabular-nums pt-0.5">
              <div id="hudPillMtf" class="rounded py-0.5 px-1 bg-white/[.06] border border-white/10 text-slate-300 truncate">MTF --</div>
              <div id="hudPillSmc" class="rounded py-0.5 px-1 bg-white/[.06] border border-white/10 text-slate-300 truncate">SMC --</div>
              <div id="hudPillFlow" class="rounded py-0.5 px-1 bg-white/[.06] border border-white/10 text-slate-300 truncate">Flow --</div>
              <div id="hudPillEv" class="rounded py-0.5 px-1 bg-white/[.06] border border-white/10 text-emerald-300 truncate">EV --</div>
            </div>
          </div>

          <!-- 2. Session Clock & Live Bid/Ask/Spread Strip -->
          <div class="flex items-center justify-between gap-1 text-[9.5px] pb-1 border-b border-white/10 tabular-nums">
            <span id="hudKzBadge" class="font-black text-amber-300 truncate">--</span>
            <span id="hudLivePnl" class="font-black text-sky-300 shrink-0">--</span>
          </div>

          <!-- 3. Real MT5 Execution Ticket Rows (Click-to-Copy) -->
          <div id="hudPriceRows" class="space-y-1 tabular-nums">
            <div data-hud-copy="market_entry" title="ចុច Copy Market Price" class="flex items-center justify-between gap-1 cursor-pointer hover:bg-white/[.05] rounded px-1 py-0.5 -mx-1 transition">
              <span class="text-slate-400 text-[10px]">Market (Bid/Ask)</span>
              <div class="flex items-center gap-1.5">
                <span id="hudMarket" class="font-black text-white">--</span>
                <span id="hudSpreadTag" class="text-[8.5px] font-bold text-slate-400">Spd --</span>
              </div>
            </div>
            <div data-hud-copy="limit_entry" title="ចុច Copy Limit Entry" class="flex items-center justify-between gap-1 cursor-pointer bg-amber-400/10 hover:bg-amber-400/18 border border-amber-400/30 rounded-lg px-1.5 py-1 -mx-1 transition">
              <span id="hudLimLabel" class="text-amber-200 font-black text-[10px] inline-flex items-center gap-1">${hIcon('lock', 'w-2.5 h-2.5')}<span>LIMIT Entry</span></span>
              <div class="flex items-center gap-1.5">
                <span id="hudEntry" class="font-black text-amber-300">--</span>
                <span id="hudEntryTag" class="px-1 py-0.5 rounded text-[8.5px] font-black bg-amber-400/20 text-amber-200">--</span>
              </div>
            </div>
            <div data-hud-copy="sl" title="ចុច Copy Stop Loss" class="flex items-center justify-between gap-1 cursor-pointer hover:bg-white/[.05] rounded px-1 py-0.5 -mx-1 transition">
              <span class="text-slate-400 text-[10px]">Stop Loss</span>
              <span id="hudSl" class="font-black text-rose-400">--</span>
            </div>
            <div data-hud-copy="be" title="ចុច Copy BE (1:1 ស្មើដើម)" class="flex items-center justify-between gap-1 cursor-pointer hover:bg-white/[.05] rounded px-1 py-0.5 -mx-1 transition">
              <span class="text-sky-300/90 text-[10px]">រំកិល BE (ស្មើដើម)</span>
              <span id="hudBe" class="font-black text-sky-300">--</span>
            </div>
            <div data-hud-copy="tp1" title="ចុច Copy TP1 (កាត់ 50%)" class="flex items-center justify-between gap-1 cursor-pointer hover:bg-white/[.05] rounded px-1 py-0.5 -mx-1 transition">
              <span class="text-slate-400 text-[10px]">TP 1 (កាត់ 50%)</span>
              <span id="hudTp1" class="font-black text-emerald-400">--</span>
            </div>
            <div class="grid grid-cols-2 gap-1.5 pt-0.5">
              <div data-hud-copy="tp2" title="ចុច Copy TP2" class="flex items-center justify-between cursor-pointer bg-white/[.03] hover:bg-white/[.08] border border-white/10 rounded px-1.5 py-0.5 transition">
                <span class="text-slate-400 text-[9px]">TP2</span>
                <span id="hudTp2" class="font-black text-cyan-300 text-[10px]">--</span>
              </div>
              <div data-hud-copy="tp3" title="ចុច Copy TP3" class="flex items-center justify-between cursor-pointer bg-white/[.03] hover:bg-white/[.08] border border-white/10 rounded px-1.5 py-0.5 transition">
                <span class="text-slate-400 text-[9px]">TP3</span>
                <span id="hudTp3" class="font-black text-violet-300 text-[10px]">--</span>
              </div>
            </div>
          </div>

          <!-- 4. R:R + Cent Account ($10 / $20 / $50) Safe Lot Line -->
          <div class="rounded-lg bg-black/40 border border-white/10 px-2 py-1.5 space-y-0.5 text-[9.5px] tabular-nums">
            <div class="flex items-center justify-between gap-1">
              <span class="text-slate-400">R:R <b id="hudRr" class="text-emerald-300 ml-0.5">--</b></span>
              <span id="hudFillBadge" class="text-amber-200 font-bold">Fill --%</span>
            </div>
            <div id="hudCentLotLine" class="text-[9px] font-bold text-emerald-300/95 truncate">
              Cent Lot: $10→-- | $20→-- | $50→--
            </div>
          </div>

          <!-- 5. 1-Click Copy MT5 & Plot to Chart -->
          <div class="grid grid-cols-2 gap-1.5">
            <button id="hudCopyAllBtn" type="button" class="inline-flex items-center justify-center gap-1 py-1.5 px-2 rounded-lg bg-white/10 hover:bg-white/18 text-white text-[10px] font-black active:scale-95 transition">
              ${hIcon('copy', 'w-3 h-3')}<span>Copy MT5</span>
            </button>
            <button id="hudPlotBtn" type="button" class="inline-flex items-center justify-center gap-1 py-1.5 px-2 rounded-lg bg-violet-600 hover:bg-violet-500 text-white text-[10px] font-black active:scale-95 transition">
              ${hIcon('target', 'w-3 h-3')}<span>ដាក់លើក្រាហ្វិក</span>
            </button>
          </div>

          <!-- 6. Live SL -> TP1 Progress Bar -->
          <div class="space-y-0.5">
            <div class="relative w-full h-1.5 rounded-full bg-white/10 overflow-hidden">
              <div id="hudProgFill" class="h-full bg-sky-400 transition-all duration-150" style="width:50%"></div>
            </div>
            <div class="flex items-center justify-between text-[8.5px] font-bold text-slate-400 tabular-nums">
              <span>SL</span>
              <span id="hudProgLabel" class="text-slate-200">WAIT</span>
              <span>TP1</span>
            </div>
          </div>

          <!-- 7. Exit Shield -->
          <div id="hudShieldBox" class="rounded-xl px-2 py-1.5 border border-emerald-400/25 bg-emerald-500/10 text-[9.5px] font-bold text-emerald-200 leading-snug inline-flex items-start gap-1.5 w-full">
            ${hIcon('shield-check', 'w-3.5 h-3.5 mt-0.5')}<span>ប្រព័ន្ធការពារសកម្ម | ចុចលើលេខដើម្បី Copy</span>
          </div>
        </div>
      </div>
    `;

    $('hudCollapseBtn')?.addEventListener('click', (e) => {
      e.stopPropagation();
      this.toggleCollapse();
    });

    $('hudPriceRows')?.addEventListener('click', (e) => {
      const row = e.target.closest('[data-hud-copy]');
      if (!row) return;
      e.stopPropagation();
      this._copyField(row.dataset.hudCopy, row);
    });

    $('hudCopyAllBtn')?.addEventListener('click', (e) => {
      e.stopPropagation();
      this._copyAllMt5($('hudCopyAllBtn'));
    });

    $('hudPlotBtn')?.addEventListener('click', (e) => {
      e.stopPropagation();
      this._plotToChart();
    });
  }

  _updateWeekendCountdownTick() {
    const remStr = getTimeUntilMarketOpenKm();
    if ($('hudWkndCountdown')) $('hudWkndCountdown').textContent = `នៅសល់ ${remStr}`;
    const tEl = $('hudTimer');
    if (tEl) {
      tEl.textContent = 'ផ្សារបិទ';
      tEl.className = 'px-1.5 py-0.5 rounded bg-rose-500/20 text-[9px] font-black text-rose-300';
    }
  }

  _renderWeekendStandby(data) {
    const px = this.lastPrice ?? toNum(data?.price);
    const pxTxt = px ? `$${px.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}` : '--';

    $('hudWeekendBox')?.classList.remove('hidden');
    $('hudLiveBox')?.classList.add('hidden');

    this.el?.classList.remove('border-l-emerald-400', 'border-l-rose-500', 'border-l-rose-400');
    this.el?.classList.add('border-l-amber-400');

    if ($('hudDot')) $('hudDot').className = 'w-2 h-2 rounded-full bg-amber-400 shrink-0';
    if ($('hudStatusText')) {
      $('hudStatusText').textContent = 'ផ្សារបិទ';
      $('hudStatusText').className = 'text-xs font-black text-amber-300 truncate';
    }
    if ($('hudGradePill')) {
      $('hudGradePill').textContent = 'CLOSED';
      $('hudGradePill').className = 'px-1.5 py-0.5 rounded bg-amber-400/20 text-[9px] font-black text-amber-200 shrink-0';
    }
    if ($('hudWkndPrice')) $('hudWkndPrice').textContent = pxTxt;
    if ($('hudMiniEntry')) $('hudMiniEntry').textContent = pxTxt;
    if ($('hudMiniSl')) $('hudMiniSl').textContent = 'CLOSED';
    if ($('hudMiniTp')) $('hudMiniTp').textContent = 'ច័ន្ទ 05:00';

    this._updateWeekendCountdownTick();
  }

  _initSmartDrag() {
    const stage = $('chartStage');
    const el = this.el;
    if (!el || !stage) return;

    let dragging = false;
    let pointerId = null;
    let startX = 0;
    let startY = 0;
    let startL = 0;
    let startT = 0;

    el.addEventListener('pointerdown', (e) => {
      if (e.button !== undefined && e.button !== 0) return;
      if (e.target.closest('button, [data-hud-copy]')) return;

      const stageRect = stage.getBoundingClientRect();
      const elRect = el.getBoundingClientRect();
      startL = elRect.left - stageRect.left;
      startT = elRect.top - stageRect.top;
      startX = e.clientX;
      startY = e.clientY;
      pointerId = e.pointerId;
      dragging = true;

      el.style.right = 'auto';
      el.style.bottom = 'auto';
      el.style.left = `${Math.round(startL)}px`;
      el.style.top = `${Math.round(startT)}px`;
      try { el.setPointerCapture(e.pointerId); } catch {}
    });

    el.addEventListener('pointermove', (e) => {
      if (!dragging || e.pointerId !== pointerId) return;
      const dx = e.clientX - startX;
      const dy = e.clientY - startY;
      const maxL = Math.max(4, stage.clientWidth - el.offsetWidth - 4);
      const maxT = Math.max(4, stage.clientHeight - el.offsetHeight - 4);
      el.style.left = `${Math.round(Math.max(4, Math.min(maxL, startL + dx)))}px`;
      el.style.top = `${Math.round(Math.max(4, Math.min(maxT, startT + dy)))}px`;
    });

    const endDrag = (e) => {
      if (e.pointerId !== pointerId) return;
      dragging = false;
      pointerId = null;
      try { el.releasePointerCapture(e.pointerId); } catch {}
    };

    el.addEventListener('pointerup', endDrag);
    el.addEventListener('pointercancel', endDrag);
  }

  _clampPosition() {
    const stage = $('chartStage');
    if (!this.el || !stage || !this.visible) return;
    const stageRect = stage.getBoundingClientRect();
    const elRect = this.el.getBoundingClientRect();
    if (!elRect.width || !stageRect.width) return;

    const curL = elRect.left - stageRect.left;
    const curT = elRect.top - stageRect.top;
    const maxL = Math.max(4, stage.clientWidth - this.el.offsetWidth - 4);
    const maxT = Math.max(4, stage.clientHeight - this.el.offsetHeight - 4);

    if (curL < 4 || curL > maxL || curT < 4 || curT > maxT) {
      this.el.style.right = 'auto';
      this.el.style.bottom = 'auto';
      this.el.style.left = `${Math.round(Math.max(4, Math.min(maxL, curL)))}px`;
      this.el.style.top = `${Math.round(Math.max(4, Math.min(maxT, curT)))}px`;
    }
  }

  _bindEvents() {
    bus.on('interval:changed', ({ interval }) => {
      if (interval) {
        this.lastInterval = interval;
        if ($('hudTfBadge')) $('hudTfBadge').textContent = String(interval).toUpperCase();
      }
    });
    bus.on('market:full', ({ data }) => {
      if (data?.interval) this.lastInterval = data.interval;
      this.update(data);
    });
    bus.on('price:updated', ({ price, bid, ask, spread }) => {
      if (toNum(bid) !== null) this.lastBid = Number(bid);
      if (toNum(ask) !== null) this.lastAsk = Number(ask);
      if (toNum(spread) !== null) this.lastSpread = Number(spread);
      this._onLiveTick(price);
    });
    bus.on('candle:countdown', ({ text, remSec }) => this._updateTimer(text, remSec));
    bus.on('chart:resized', () => this._clampPosition());
    bus.on('audit:lotChanged', ({ lot }) => {
      this.auditLot = Number(lot) || 0.01;
      if (!isForexWeekendUTC() && this.lastPrice) this._onLiveTick(this.lastPrice);
    });
  }

  setVisible(flag, persist = true) {
    this.visible = Boolean(flag);
    if (persist) {
      const prefs = Store.getPrefs();
      prefs.showHud = this.visible;
      Store.savePrefs(prefs);
    }
    const chk = $('chkHud');
    if (chk) chk.checked = this.visible;
    this.el?.classList.toggle('hidden', !this.visible);
    if (this.visible) requestAnimationFrame(() => this._clampPosition());
    bus.emit('hud:toggled', { visible: this.visible });
  }

  setCollapsed(flag, persist = true) {
    this.collapsed = Boolean(flag);
    if (persist) {
      const prefs = Store.getPrefs();
      prefs.hudCollapsed = this.collapsed;
      Store.savePrefs(prefs);
    }
    $('hudBody')?.classList.toggle('hidden', this.collapsed);
    $('hudMiniStrip')?.classList.toggle('hidden', !this.collapsed);
    const btn = $('hudCollapseBtn');
    if (btn) btn.innerHTML = hIcon(this.collapsed ? 'down' : 'up', 'w-3.5 h-3.5');
    requestAnimationFrame(() => this._clampPosition());
  }

  toggleCollapse() {
    this.setCollapsed(!this.collapsed, true);
  }

  _updateTimer(text, remSec) {
    this.lastRemText = text;
    this.lastRemSec = remSec;
    if (isForexWeekendUTC()) {
      this._updateWeekendCountdownTick();
      return;
    }
    const el = $('hudTimer');
    if (!el) return;
    el.textContent = text;
    el.className = remSec <= 15
      ? 'px-1.5 py-0.5 rounded bg-rose-500/30 text-[9px] font-black text-rose-200 animate-pulse'
      : 'px-1.5 py-0.5 rounded bg-sky-500/20 text-[9px] font-black text-sky-300';
  }

  _resolveLockedPlan(data, brain) {
    const p = brain?.precision_plan || (brain?.can_trade && brain?.plan) || brain?.preview_plan || data?.setup || null;
    if (!p) return null;

    const limitEntry = toNum(p.limit_entry ?? p.entry);
    const sl = toNum(p.sl);
    const tp1 = toNum(p.tp1 ?? p.tp);
    if (limitEntry === null || sl === null || tp1 === null) return null;

    const side = (p.side === 'BUY' || p.side === 'SELL')
      ? p.side
      : ((brain?.side === 'BUY' || brain?.side === 'SELL') ? brain.side : (limitEntry > sl ? 'BUY' : 'SELL'));

    const risk = Math.max(1.0, Math.abs(limitEntry - sl));
    const be = toNum(p.be ?? p.be_trigger) ?? (side === 'BUY' ? limitEntry + risk * 0.95 : limitEntry - risk * 0.95);
    const tp2 = toNum(p.tp2) ?? (side === 'BUY' ? limitEntry + risk * 3.0 : limitEntry - risk * 3.0);
    const tp3 = toNum(p.tp3) ?? (side === 'BUY' ? limitEntry + risk * 4.2 : limitEntry - risk * 4.2);
    const mkt = this.lastPrice ?? toNum(p.market_entry ?? data?.bid ?? data?.price) ?? limitEntry;

    return {
      plan_id: p.plan_id || null,
      side,
      entry: Number(limitEntry.toFixed(2)),
      limit_entry: Number(limitEntry.toFixed(2)),
      market_entry: Number(mkt.toFixed(2)),
      sl: Number(sl.toFixed(2)),
      be: Number(be.toFixed(2)),
      tp1: Number(tp1.toFixed(2)),
      tp2: Number(tp2.toFixed(2)),
      tp3: Number(tp3.toFixed(2)),
      slPips: p.sl_pips ?? Math.round(risk * 10),
      tp1Pips: p.tp1_pips ?? Math.round(Math.abs(tp1 - limitEntry) * 10),
      rrLimit: Number(p.rr_limit ?? (Math.abs(tp1 - limitEntry) / risk)).toFixed(1),
      rrMarket: Number(p.rr_market ?? 0).toFixed(1),
      fillProb: toNum(p.fill_prob_pct),
      evR: toNum(p.ev_r),
      zoneKm: p.zone_km || '',
      limitOnly: Boolean(p.limit_only),
    };
  }

  update(data) {
    if (!this.el || !data) return;
    this.lastData = data;
    const brain = data.brain || {};
    const deck = data.session_deck || null;
    const b100 = brain.brains100 || {};
    this.lastBrain = brain;
    this.lastDeck = deck;

    if (isForexWeekendUTC()) {
      this._renderWeekendStandby(data);
      return;
    }

    $('hudWeekendBox')?.classList.add('hidden');
    $('hudLiveBox')?.classList.remove('hidden');

    if ($('hudTfBadge')) $('hudTfBadge').textContent = String(data.interval || this.lastInterval).toUpperCase();

    const lv = this._resolveLockedPlan(data, brain);
    this.lastPlan = lv;

    const execMode = deck?.exec_mode || (
      (brain.is_danger || brain.status === 'BLOCKED') ? 'HARD_BLOCK'
        : (brain.can_trade ? (lv?.limitOnly ? 'LIMIT_ONLY' : 'MARKET_OR_LIMIT') : 'WAIT')
    );
    const side = deck?.side || lv?.side || brain.side || 'WAIT';
    const isBuy = side === 'BUY';
    this.lastSide = (execMode === 'MARKET_OR_LIMIT' || execMode === 'LIMIT_ONLY') ? side : 'WAIT';

    // 1. Header & Border Styling
    const dot = $('hudDot');
    const stTxt = $('hudStatusText');
    const grPill = $('hudGradePill');
    const cmdBox = $('hudCmdBox');
    const actTitle = $('hudActionTitle');
    const ordTag = $('hudOrderTag');
    const actSub = $('hudActionSub');

    let borderCls = 'border-l-amber-400';
    const scoreShow = deck?.master_score ?? brain.confidence_score ?? 45;

    if (execMode === 'HARD_BLOCK') {
      borderCls = 'border-l-rose-500';
      if (dot) dot.className = 'w-2 h-2 rounded-full bg-rose-500 animate-pulse shrink-0';
      if (stTxt) { stTxt.textContent = 'ហាមចូល'; stTxt.className = 'text-xs font-black text-rose-400 truncate'; }
      if (grPill) { grPill.textContent = 'BLOCK'; grPill.className = 'px-1.5 py-0.5 rounded bg-rose-500/25 text-[9px] font-black text-rose-200 shrink-0'; }
      if (cmdBox) cmdBox.className = 'rounded-xl bg-rose-950/50 border border-rose-500/55 p-2 space-y-1.5';
      if (actTitle) {
        actTitle.className = 'inline-flex items-center gap-1 text-[11.5px] font-black text-rose-300 leading-tight truncate';
        actTitle.innerHTML = `${hIcon('shield-alert', 'w-3.5 h-3.5')}<span>${escHtml(deck?.headline_km || 'ហាមចូល — ការពារដើមទុន')}</span>`;
      }
      if (ordTag) { ordTag.textContent = 'BLOCKED'; ordTag.className = 'px-1.5 py-0.5 rounded bg-rose-500/25 border border-rose-400/50 text-[8.5px] font-black text-rose-200 shrink-0'; }
    } else if (execMode === 'MARKET_OR_LIMIT') {
      borderCls = isBuy ? 'border-l-emerald-400' : 'border-l-rose-400';
      if (dot) dot.className = `w-2 h-2 rounded-full ${isBuy ? 'bg-emerald-400' : 'bg-rose-400'} animate-pulse shrink-0`;
      if (stTxt) {
        stTxt.textContent = isBuy ? 'ទិញ BUY' : 'លក់ SELL';
        stTxt.className = `text-xs font-black ${isBuy ? 'text-emerald-400' : 'text-rose-400'} truncate`;
      }
      if (grPill) {
        grPill.textContent = `${brain.grade || 'A'} ${scoreShow}%`;
        grPill.className = `px-1.5 py-0.5 rounded ${isBuy ? 'bg-emerald-500/25 text-emerald-200' : 'bg-rose-500/25 text-rose-200'} text-[9px] font-black shrink-0`;
      }
      if (cmdBox) cmdBox.className = `rounded-xl ${isBuy ? 'bg-emerald-950/40 border-emerald-400/50' : 'bg-rose-950/40 border-rose-400/50'} border p-2 space-y-1.5`;
      if (actTitle) {
        actTitle.className = `inline-flex items-center gap-1 text-[11.5px] font-black ${isBuy ? 'text-emerald-300' : 'text-rose-300'} leading-tight truncate`;
        actTitle.innerHTML = `${hIcon(isBuy ? 'trending-up' : 'trending-down', 'w-3.5 h-3.5')}<span>ចូល ${side} ឥឡូវ / LIMIT $${lv ? lv.limit_entry.toFixed(2) : '--'}</span>`;
      }
      if (ordTag) {
        ordTag.textContent = `${side} NOW`;
        ordTag.className = `px-1.5 py-0.5 rounded ${isBuy ? 'bg-emerald-500/25 border-emerald-400/50 text-emerald-200' : 'bg-rose-500/25 border-rose-400/50 text-rose-200'} border text-[8.5px] font-black shrink-0`;
      }
    } else if (execMode === 'LIMIT_ONLY') {
      borderCls = 'border-l-amber-400';
      if (dot) dot.className = 'w-2 h-2 rounded-full bg-amber-400 animate-pulse shrink-0';
      if (stTxt) { stTxt.textContent = `${side} LIMIT`; stTxt.className = 'text-xs font-black text-amber-300 truncate'; }
      if (grPill) { grPill.textContent = `${brain.grade || 'A'} ${scoreShow}%`; grPill.className = 'px-1.5 py-0.5 rounded bg-amber-400/20 text-[9px] font-black text-amber-200 shrink-0'; }
      if (cmdBox) cmdBox.className = 'rounded-xl bg-amber-950/35 border border-amber-400/50 p-2 space-y-1.5';
      if (actTitle) {
        actTitle.className = 'inline-flex items-center gap-1 text-[11.5px] font-black text-amber-300 leading-tight truncate';
        actTitle.innerHTML = `${hIcon('target', 'w-3.5 h-3.5')}<span>ដាក់ ${side} LIMIT $${lv ? lv.limit_entry.toFixed(2) : '--'}</span>`;
      }
      if (ordTag) { ordTag.textContent = 'LIMIT ONLY'; ordTag.className = 'px-1.5 py-0.5 rounded bg-amber-400/25 border border-amber-400/50 text-[8.5px] font-black text-amber-200 shrink-0'; }
    } else {
      borderCls = 'border-l-sky-400';
      if (dot) dot.className = 'w-2 h-2 rounded-full bg-sky-400 shrink-0';
      if (stTxt) { stTxt.textContent = 'ត្រៀម'; stTxt.className = 'text-xs font-black text-sky-300 truncate'; }
      if (grPill) { grPill.textContent = `${scoreShow}%`; grPill.className = 'px-1.5 py-0.5 rounded bg-sky-500/20 text-[9px] font-black text-sky-200 shrink-0'; }
      if (cmdBox) cmdBox.className = 'rounded-xl bg-[#130d2b] border border-violet-400/30 p-2 space-y-1.5';
      if (actTitle) {
        actTitle.className = 'inline-flex items-center gap-1 text-[11.5px] font-black text-sky-300 leading-tight truncate';
        actTitle.innerHTML = `${hIcon('clock', 'w-3.5 h-3.5')}<span>${escHtml(deck?.headline_km || 'រង់ចាំចំណុចស្អាត')}</span>`;
      }
      if (ordTag) { ordTag.textContent = 'WAIT'; ordTag.className = 'px-1.5 py-0.5 rounded bg-white/10 text-[8.5px] font-black text-slate-300 shrink-0'; }
    }

    this.el.classList.remove('border-l-amber-400', 'border-l-emerald-400', 'border-l-rose-500', 'border-l-rose-400', 'border-l-sky-400');
    this.el.classList.add(borderCls);

    // 2. 100 Brains + 4 Pills (MTF | SMC | Flow | EV)
    if ($('hud100bBadge')) {
      const p100 = b100.pass_count ?? '--';
      const v100 = b100.veto_count ?? 0;
      $('hud100bBadge').textContent = `100B: ${p100}/100 (${v100} VETO)`;
    }
    if ($('hudBiasBadge')) {
      $('hudBiasBadge').textContent = b100.regime_label || data.smc?.bias || 'NEUTRAL';
    }
    if (actSub) {
      actSub.textContent = deck?.reason_km || (brain.reasons && brain.reasons[0]) || brain.action_km || '--';
    }

    const mtfAl = String(data.mtf?.aligned || 'MIXED').toUpperCase();
    const smcBias = String(data.smc?.bias || 'NEUTRAL').toUpperCase();
    const flowBuy = Math.round(toNum(data.order_flow?.buy_pct) ?? 50);
    const flowOk = isBuy ? flowBuy >= 52 : (100 - flowBuy) >= 52;
    const mtfOk = (isBuy && mtfAl === 'BUY') || (!isBuy && mtfAl === 'SELL');
    const smcOk = (isBuy && smcBias === 'BULLISH') || (!isBuy && smcBias === 'BEARISH');
    const evVal = lv?.evR ?? toNum(deck?.metrics?.ev_r);

    const setPill = (id, txt, ok) => {
      const el = $(id);
      if (!el) return;
      el.textContent = txt;
      el.className = ok
        ? 'rounded py-0.5 px-1 bg-emerald-500/18 border border-emerald-400/40 text-emerald-200 truncate'
        : 'rounded py-0.5 px-1 bg-white/[.06] border border-white/10 text-slate-300 truncate';
    };
    setPill('hudPillMtf', mtfOk ? 'MTF OK' : `MTF ${mtfAl.slice(0, 3)}`, mtfOk);
    setPill('hudPillSmc', smcOk ? 'SMC OK' : `SMC ${smcBias.slice(0, 4)}`, smcOk);
    setPill('hudPillFlow', `Flow ${isBuy ? flowBuy : (100 - flowBuy)}%`, flowOk);
    setPill('hudPillEv', evVal !== null ? `EV ${evVal >= 0 ? '+' : ''}${evVal.toFixed(2)}R` : `R:R ${lv?.rrLimit || '--'}`, evVal !== null ? evVal > 0.1 : true);

    // 3. Session Clock Line
    const kz = getKillzoneMini();
    const kzEl = $('hudKzBadge');
    if (kzEl) {
      const sName = deck?.session?.name_km ? `${deck.session.name_km} (${deck.session.time_kh})` : kz.label;
      kzEl.textContent = sName;
      kzEl.className = `font-black truncate ${kz.tone === 'golden' ? 'text-emerald-400' : kz.tone === 'danger' ? 'text-rose-400' : 'text-amber-300'}`;
    }

    // 4. Execution Numbers + Cent Account Tiers
    const pxNow = this.lastPrice ?? toNum(data.bid ?? data.price);
    const spd = this.lastSpread ?? toNum(data.spread) ?? directFeed.getSpread();
    if ($('hudMarket') && pxNow) $('hudMarket').textContent = `$${pxNow.toFixed(2)}`;
    if ($('hudSpreadTag')) $('hudSpreadTag').textContent = `Spd $${Number(spd).toFixed(2)}`;

    if (lv) {
      if ($('hudLimLabel')) {
        $('hudLimLabel').innerHTML = `${hIcon('lock', 'w-2.5 h-2.5')}<span>${side} LIMIT${lv.plan_id ? ` #${lv.plan_id.slice(0, 4)}` : ''}</span>`;
      }
      if ($('hudEntry')) $('hudEntry').textContent = `$${lv.limit_entry.toFixed(2)}`;
      if ($('hudEntryTag') && pxNow) {
        const dist = Math.abs(pxNow - lv.limit_entry);
        $('hudEntryTag').textContent = dist <= 1.2 ? 'IN ZONE' : `សល់ $${dist.toFixed(2)}`;
      }
      if ($('hudSl')) $('hudSl').textContent = `$${lv.sl.toFixed(2)} (-${lv.slPips}p)`;
      if ($('hudBe')) $('hudBe').textContent = `$${lv.be.toFixed(2)}`;
      if ($('hudTp1')) $('hudTp1').textContent = `$${lv.tp1.toFixed(2)} (+${lv.tp1Pips}p)`;
      if ($('hudTp2')) $('hudTp2').textContent = `$${lv.tp2.toFixed(2)}`;
      if ($('hudTp3')) $('hudTp3').textContent = `$${lv.tp3.toFixed(2)}`;
      if ($('hudRr')) $('hudRr').textContent = `${lv.rrLimit} : 1`;
      if ($('hudFillBadge')) $('hudFillBadge').textContent = lv.fillProb !== null ? `Fill ${Math.round(lv.fillProb)}%` : 'LOCKED';

      if ($('hudMiniEntry')) $('hudMiniEntry').textContent = `LIM ${lv.limit_entry.toFixed(1)}`;
      if ($('hudMiniSl')) $('hudMiniSl').textContent = `SL ${lv.sl.toFixed(1)}`;
      if ($('hudMiniTp')) $('hudMiniTp').textContent = `TP ${lv.tp1.toFixed(1)}`;

      // Cent Account ($10 / $20 / $50) Safe Lot Line
      const centTiers = deck?.cent_account?.tiers;
      const centLine = $('hudCentLotLine');
      if (centLine) {
        if (centTiers?.usd_10 && centTiers?.usd_20 && centTiers?.usd_50) {
          centLine.textContent = `Cent Lot: $10→${Number(centTiers.usd_10.cent_lot).toFixed(2)} | $20→${Number(centTiers.usd_20.cent_lot).toFixed(2)} | $50→${Number(centTiers.usd_50.cent_lot).toFixed(2)}`;
        } else {
          const eff = Math.max(1.5, Math.abs(lv.limit_entry - lv.sl) + spd);
          const l10 = Math.max(0.01, (10 * 0.02) / eff).toFixed(2);
          const l20 = Math.max(0.01, (20 * 0.02) / eff).toFixed(2);
          const l50 = Math.max(0.01, (50 * 0.02) / eff).toFixed(2);
          centLine.textContent = `Cent Lot: $10→${l10} | $20→${l20} | $50→${l50}`;
        }
      }
    }

    // 5. Exit Shield
    const shBox = $('hudShieldBox');
    if (shBox) {
      const sh = brain.exit_shield;
      if (sh?.level === 'DANGER' || execMode === 'HARD_BLOCK') {
        shBox.className = 'rounded-xl px-2 py-1.5 border border-rose-500/50 bg-rose-950/60 text-[9.5px] font-black text-rose-200 leading-snug inline-flex items-start gap-1.5 w-full';
        shBox.innerHTML = `${hIcon('shield-alert', 'w-3.5 h-3.5 mt-0.5')}<span>${escHtml(sh?.title_km || 'ផ្អាកជួញដូរ')} — ${escHtml(sh?.action_km || deck?.reason_km || '')}</span>`;
      } else if (lv && (execMode === 'MARKET_OR_LIMIT' || execMode === 'LIMIT_ONLY')) {
        shBox.className = 'rounded-xl px-2 py-1.5 border border-emerald-400/30 bg-emerald-500/10 text-[9.5px] font-bold text-emerald-200 leading-snug inline-flex items-start gap-1.5 w-full';
        shBox.innerHTML = `${hIcon('shield-check', 'w-3.5 h-3.5 mt-0.5')}<span>ដល់ $${lv.be.toFixed(2)} រំកិល BE ភ្លាម | កាត់ 50% នៅ TP1 $${lv.tp1.toFixed(2)}</span>`;
      } else {
        shBox.className = 'rounded-xl px-2 py-1.5 border border-white/10 bg-white/[.03] text-[9.5px] font-semibold text-slate-300 leading-snug inline-flex items-start gap-1.5 w-full';
        shBox.innerHTML = `${hIcon('shield-check', 'w-3.5 h-3.5 mt-0.5')}<span>${escHtml(kz.tip)}</span>`;
      }
    }

    this._onLiveTick(pxNow);
  }

  _onLiveTick(price) {
    if (!Number.isFinite(price) || price <= 0) return;
    this.lastPrice = price;

    if (isForexWeekendUTC()) {
      if ($('hudWkndPrice')) $('hudWkndPrice').textContent = `$${price.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
      return;
    }

    if ($('hudMarket')) $('hudMarket').textContent = `$${price.toFixed(2)}`;
    if ($('hudSpreadTag') && this.lastSpread !== null) {
      $('hudSpreadTag').textContent = `Spd $${this.lastSpread.toFixed(2)}`;
    }

    const pnlEl = $('hudLivePnl');
    const fillEl = $('hudProgFill');
    const lblEl = $('hudProgLabel');
    const lv = this.lastPlan;

    if (lv && $('hudEntryTag')) {
      const dist = Math.abs(price - lv.limit_entry);
      $('hudEntryTag').textContent = dist <= 1.2 ? 'IN ZONE' : `សល់ $${dist.toFixed(2)}`;
    }

    if (!lv || this.lastSide === 'WAIT') {
      if (pnlEl) { pnlEl.textContent = `$${price.toFixed(2)}`; pnlEl.className = 'font-black text-sky-300 tabular-nums shrink-0'; }
      if (fillEl) { fillEl.style.width = '50%'; fillEl.className = 'h-full bg-slate-500/60 transition-all duration-150'; }
      if (lblEl) { lblEl.textContent = this.lastDeck?.exec_mode === 'HARD_BLOCK' ? 'BLOCKED' : 'WAIT'; lblEl.className = 'text-slate-300'; }
      return;
    }

    const fav = lv.side === 'BUY' ? (price - lv.limit_entry) : (lv.limit_entry - price);
    const tpDist = Math.max(0.5, Math.abs(lv.tp1 - lv.limit_entry));
    const slDist = Math.max(0.5, Math.abs(lv.limit_entry - lv.sl));
    const costPips = (Math.max(0, this.lastSpread ?? directFeed.getSpread()) * 10.0) + COMM_PIPS;
    const netUsd = ((fav * 10.0) - costPips) * (this.auditLot * 10.0);

    const pct = fav >= 0
      ? Math.min(100, 50 + (fav / tpDist) * 50)
      : Math.max(0, 50 - ((-fav) / slDist) * 50);

    if (pnlEl) {
      pnlEl.textContent = `${netUsd >= 0 ? '+' : ''}$${netUsd.toFixed(2)}`;
      pnlEl.className = `font-black tabular-nums shrink-0 ${netUsd > 0 ? 'text-emerald-400' : netUsd < 0 ? 'text-rose-400' : 'text-slate-200'}`;
    }

    if (fillEl) {
      fillEl.style.width = `${pct.toFixed(0)}%`;
      fillEl.className = `h-full transition-all duration-150 ${fav >= 0 ? 'bg-emerald-400' : 'bg-rose-500'}`;
    }

    if (lblEl) {
      if (fav >= tpDist) {
        lblEl.textContent = 'ដល់ TP1 — កាត់ចំណេញ';
        lblEl.className = 'text-emerald-300 font-black animate-pulse';
      } else if (fav >= tpDist * 0.5) {
        lblEl.textContent = 'រំកិល SL ស្មើដើម (BE)';
        lblEl.className = 'text-sky-300 font-black';
      } else if ((-fav) >= slDist * 0.55) {
        lblEl.textContent = 'កៀក SL ប្រុងប្រយ័ត្ន';
        lblEl.className = 'text-rose-400 font-black animate-pulse';
      } else {
        lblEl.textContent = `${fav >= 0 ? '+' : ''}$${fav.toFixed(2)}`;
        lblEl.className = fav >= 0 ? 'text-emerald-300' : 'text-rose-300';
      }
    }
  }

  _plotToChart() {
    const lv = this.lastPlan;
    if (!lv) return;
    const entryPx = this.lastDeck?.exec_mode === 'MARKET_OR_LIMIT' ? (this.lastPrice || lv.market_entry) : lv.limit_entry;
    tpslTracker.openModal(-1);
    tpslTracker.setModalSide(lv.side === 'SELL' ? 'SELL' : 'BUY');
    if ($('msEntry')) $('msEntry').value = Number(entryPx).toFixed(2);
    if ($('msSl')) $('msSl').value = Number(lv.sl).toFixed(2);
    if ($('msTp')) $('msTp').value = Number(lv.tp1).toFixed(2);
  }

  async _copyAllMt5(btnEl) {
    const lv = this.lastPlan;
    if (!lv) return;
    const modeTxt = this.lastDeck?.exec_mode === 'MARKET_OR_LIMIT' ? `${lv.side} MARKET/LIMIT` : `${lv.side} LIMIT`;
    const txt = `${modeTxt} | Limit ${lv.limit_entry.toFixed(2)} | SL ${lv.sl.toFixed(2)} | BE ${lv.be.toFixed(2)} | TP1 ${lv.tp1.toFixed(2)} | TP2 ${lv.tp2.toFixed(2)} | TP3 ${lv.tp3.toFixed(2)}`;
    try {
      if (navigator.clipboard?.writeText) await navigator.clipboard.writeText(txt);
      if (btnEl) {
        const old = btnEl.innerHTML;
        btnEl.innerHTML = `${hIcon('check', 'w-3 h-3')}<span>Copied</span>`;
        setTimeout(() => { btnEl.innerHTML = old; }, 950);
      }
    } catch {}
  }

  async _copyField(field, rowEl) {
    const lv = this.lastPlan;
    if (!lv) return;
    const raw = field === 'market_entry' ? (this.lastPrice || lv.market_entry) : lv[field];
    if (raw == null) return;
    const txt = Number(raw).toFixed(2);
    try {
      if (navigator.clipboard?.writeText) await navigator.clipboard.writeText(txt);
      const valEl = rowEl.querySelector('span:last-child');
      if (valEl) {
        const old = valEl.textContent;
        valEl.textContent = `Copied ${txt}`;
        setTimeout(() => { valEl.textContent = old; }, 900);
      }
    } catch {}
  }
}

export const hudWidget = new HudWidget();