import './superCouncilWidget.js';
import { COMM_PIPS, TF_SECONDS } from '../core/config.js';
import { bus } from '../core/eventBus.js';
import { Store } from '../core/storage.js';
import { $, escHtml, toNum } from '../core/utils.js';
import { directFeed } from '../services/directFeed.js';
import { tpslTracker } from './tpslTracker.js';

const FALLBACK_TF_SEC = { '1m': 60, '5m': 300, '15m': 900, '1h': 3600, '4h': 14400, '1d': 86400 };
const ENTRY_WINDOW_SEC = { '1m': 40, '5m': 90, '15m': 180, '1h': 300, '4h': 600, '1d': 900 };
const STATE_MIN_HOLD_MS = 15000;

const RADAR_SVG = {
  layers: '<polygon points="12 2 2 7 12 12 22 7 12 2"/><polyline points="2 17 12 22 22 17"/><polyline points="2 12 12 17 22 12"/>',
  clock: '<circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/>',
  target: '<circle cx="12" cy="12" r="10"/><circle cx="12" cy="12" r="6"/><circle cx="12" cy="12" r="2"/>',
  'shield-alert': '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/>',
  'shield-check': '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="m9 12 2 2 4-4"/>',
  'trending-up': '<polyline points="23 6 13.5 15.5 8.5 10.5 1 18"/><polyline points="17 6 23 6 23 12"/>',
  'trending-down': '<polyline points="23 18 13.5 8.5 8.5 13.5 1 6"/><polyline points="17 18 23 18 23 12"/>',
  copy: '<rect x="9" y="9" width="13" height="13" rx="2" ry="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>',
  'map-pin': '<path d="M21 10c0 7-9 13-9 13s-9-6-9-13a9 9 0 0 1 18 0z"/><circle cx="12" cy="10" r="3"/>',
  pause: '<rect x="6" y="4" width="4" height="16"/><rect x="14" y="4" width="4" height="16"/>',
  check: '<polyline points="20 6 9 17 4 12"/>',
  x: '<line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/>',
  'alert-triangle': '<path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/>',
  activity: '<polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/>',
};

function renderIcon(name, cls = 'w-3 h-3') {
  const path = RADAR_SVG[name] || RADAR_SVG.activity;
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
  let add = 0;
  if (day === 5) add = 2;
  else if (day === 6) add = 1;
  target.setUTCDate(now.getUTCDate() + add);
  target.setUTCHours(22, 0, 0, 0);
  const diff = Math.max(0, Math.floor((target.getTime() - now.getTime()) / 1000));
  const h = Math.floor(diff / 3600);
  const m = Math.floor((diff % 3600) / 60);
  const s = diff % 60;
  return `${String(h).padStart(2, '0')}ម៉ោង ${String(m).padStart(2, '0')}នាទី ${String(s).padStart(2, '0')}វិ`;
}

function getCambodiaSessionTag() {
  const kh = new Date(Date.now() + 7 * 3600 * 1000);
  const hm = kh.getUTCHours() + kh.getUTCMinutes() / 60;
  if (hm >= 19.33 && hm < 23.0) return { isGolden: true, isDead: false, label: 'វគ្គមាស NY Overlap (90%)' };
  if (hm >= 14.0 && hm < 17.5) return { isGolden: true, isDead: false, label: 'វគ្គមាស London Open (78%)' };
  if (hm >= 2.5 && hm < 7.0) return { isGolden: false, isDead: true, label: 'ម៉ោងងាប់ 02:30-07:00 (Spread រីក)' };
  return { isGolden: false, isDead: false, label: 'វគ្គធម្មតា (យកតែចំណុចស្អាត)' };
}

class AiRadarWidget {
  constructor() {
    this.el = null;
    this.headerEl = null;
    this.scrollBody = null;
    this.resizeEl = null;
    this.dom = {};

    this.visible = false;
    this.minimized = false;
    this.userMoved = false;
    this.userResized = false;
    this.isCompactLandscape = false;

    this.auditLot = 0.01;
    this.lastData = null;
    this.lastBrain = null;
    this.lastSetup = null;
    this.lastPrice = null;
    this.lastInterval = '1h';
    this.lastRemSec = 60;
    this.lastRemText = '--:--';
    this.wasWeekend = isForexWeekendUTC();

    this.frozenPlan = null;
    this.lockedState = null; // 'ENTER' | 'LIMIT' | 'BLOCKED' | 'WAIT'
    this.lockedAtTs = 0;

    this.lastWaitEta = null;
    this.currentTicket = null;
    this.depth = { bidPct: 50, askPct: 50 };
    this.lastEvalTs = 0;
    this.statusTimer = null;
  }

  init(prefs = {}) {
    this.el = $('neuralScannerBox');
    this.visible = Boolean(prefs.showScanner);
    this.auditLot = Number(prefs.auditLot) || 0.01;

    // លុបផ្ទាំង Popup កណ្តាលចាស់ចេញទាំងស្រុង (ទុកឱ្យ toastManager.js គ្រប់គ្រងតែមួយកន្លែងស្តង់ដា)
    $('nsEntrySidekick')?.remove();
    $('srActionAlertBanner')?.remove();

    this._portalToViewport();
    this._buildCleanSniperUI();

    if (this.el) {
      this._initViewportDrag(this.el);
      this._initViewportResize(this.el, this.resizeEl);
    }

    this.setVisible(this.visible, false);

    bus.on('interval:changed', ({ interval }) => {
      if (!interval) return;
      this.lastInterval = interval;
      this._resetDecisionLock();
      this._renderLiveState(true);
    });

    bus.on('market:full', ({ data }) => {
      if (data?.interval) this.lastInterval = data.interval;
      this.update(data);
    });

    bus.on('price:updated', ({ price }) => this._onLiveTick(price));
    bus.on('market:depth', (d) => {
      this.depth = d || { bidPct: 50, askPct: 50 };
      if (this.visible && this.dom.bookLine && !isForexWeekendUTC()) {
        this.dom.bookLine.textContent = `Book: B ${this.depth.bidPct}% / S ${this.depth.askPct}%`;
      }
    });
    bus.on('candle:countdown', ({ text, remSec }) => {
      this.lastRemText = text;
      this.lastRemSec = remSec;
      this._updateTimersOnly();
    });
    bus.on('chart:resized', () => this._syncResponsiveLayout(false));
    bus.on('audit:lotChanged', ({ lot }) => {
      this.auditLot = Number(lot) || 0.01;
      if (this.visible) this._renderLiveState(true);
    });

    window.addEventListener('resize', () => this._syncResponsiveLayout(false), { passive: true });
    window.addEventListener('orientationchange', () => {
      this.userMoved = false;
      this.userResized = false;
      setTimeout(() => this._syncResponsiveLayout(true), 220);
    }, { passive: true });

    this.statusTimer = setInterval(() => {
      const wknd = isForexWeekendUTC();
      if (wknd) {
        this._updateWeekendTimer();
      } else if (this.wasWeekend && !wknd) {
        this.wasWeekend = false;
        this._resetDecisionLock();
        if (this.lastData) this.update(this.lastData);
      } else {
        this._updateTimersOnly();
      }
      this.wasWeekend = wknd;
    }, 1000);
  }

  _getCurrentCandleBucket() {
    const tfSec = (TF_SECONDS && TF_SECONDS[this.lastInterval]) || FALLBACK_TF_SEC[this.lastInterval] || 300;
    return Math.floor(Date.now() / 1000 / tfSec);
  }

  _resetDecisionLock() {
    this.frozenPlan = null;
    this.lockedState = null;
    this.lockedAtTs = 0;
    this.lastWaitEta = null;
  }

  _portalToViewport() {
    if (!this.el) return;
    if (this.el.parentElement !== document.body) {
      document.body.appendChild(this.el);
    }
    this.el.classList.remove('absolute', 'z-20', 'max-w-[calc(100%-16px)]');
    this.el.style.position = 'fixed';
    this.el.style.zIndex = '9999';
    this.el.style.margin = '0';
    this.el.style.maxWidth = 'calc(100vw - 16px)';
  }

  _buildCleanSniperUI() {
    if (!this.el) return;

    const closeBtn = this.el.querySelector('#btnCloseRadar');
    this.resizeEl = this.el.querySelector('#nsResizeHandle');
    this.headerEl = Array.from(this.el.children).find((c) => closeBtn && c.contains(closeBtn)) || this.el.children[0];

    this.el.classList.add('ns-radar-shell');
    if (this.headerEl) {
      this.headerEl.classList.add('ns-radar-header');
      this.headerEl.style.cursor = 'grab';
      this.headerEl.style.touchAction = 'none';
      this.headerEl.style.userSelect = 'none';
    }
    if (this.resizeEl) this.resizeEl.style.touchAction = 'none';

    if (closeBtn && closeBtn.parentElement && !$('srHeaderTimers')) {
      const strip = document.createElement('div');
      strip.id = 'srHeaderTimers';
      strip.className = 'flex items-center gap-1 ml-auto mr-1 tabular-nums shrink-0';
      strip.innerHTML = `
        <span id="srMiniDecision" class="hidden max-w-[130px] truncate px-1.5 py-0.5 rounded bg-amber-400/20 border border-amber-400/40 text-[9px] font-black text-amber-200">--</span>
        <span id="srTfBadge" class="px-1.5 py-0.5 rounded bg-yellow-400/15 border border-yellow-400/35 text-[9px] font-black text-yellow-300 uppercase">1H</span>
        <span id="srCandleTimer" class="px-1.5 py-0.5 rounded bg-sky-500/20 border border-sky-400/35 text-[9px] font-black text-sky-300">--:--</span>
        <button id="srBtnMin" type="button" title="បង្រួម ឬពង្រីក" class="w-5 h-5 rounded-md bg-white/10 hover:bg-white/20 text-gray-200 text-[11px] font-black flex items-center justify-center transition">-</button>
      `;
      closeBtn.parentElement.insertBefore(strip, closeBtn);
    }

    for (const ch of Array.from(this.el.children)) {
      if (ch === this.headerEl || ch === this.resizeEl) continue;
      if (!ch.textContent.trim() && ch.offsetHeight <= 10) continue;
      ch.classList.add('hidden');
    }

    $('nsScrollBody')?.remove();
    const body = document.createElement('div');
    body.id = 'nsScrollBody';
    body.className = 'ns-scroll-body p-2 space-y-2 text-[10.5px] overflow-y-auto';
    body.style.overscrollBehavior = 'contain';
    body.innerHTML = `
      <div id="srMainGrid" class="grid grid-cols-1 gap-2">
        <!-- STATUS & 100 BRAINS -->
        <div class="space-y-1.5 min-w-0">
          <div id="srStatusCard" class="rounded-xl bg-black/50 border border-white/15 p-2 space-y-1.5">
            <div class="flex items-center justify-between gap-1 text-[9px] tabular-nums pb-1 border-b border-white/10">
              <span id="srBrains100Badge" class="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-purple-500/20 border border-purple-400/40 font-black text-purple-200">${renderIcon('layers', 'w-2.5 h-2.5')}<span>100B: --/100</span></span>
              <span id="srBrains100Regime" class="font-black text-cyan-300 truncate">SYNC</span>
            </div>

            <div class="flex items-center justify-between gap-1.5">
              <div id="srDecision" class="inline-flex items-center gap-1.5 text-[12px] font-black text-yellow-300 leading-tight">${renderIcon('clock', 'w-3.5 h-3.5')}<span>កំពុងវិភាគ 100 Brains...</span></div>
              <span id="srPrepBadge" class="shrink-0 px-1.5 py-0.5 rounded-lg bg-white/10 text-[9px] font-black text-gray-200 tabular-nums">SYNC</span>
            </div>
            <div id="srWhenLine" class="flex items-center gap-1 text-[10px] font-bold text-cyan-300 tabular-nums leading-snug">${renderIcon('clock', 'w-3 h-3')}<span>រង់ចាំទិន្នន័យផ្ទាល់...</span></div>
            <div id="srEtaLine" class="flex items-center gap-1.5 rounded-lg bg-sky-500/12 border border-sky-400/30 px-2 py-1 text-[9.5px] font-black text-sky-200 tabular-nums leading-snug">${renderIcon('target', 'w-3 h-3')}<span>ប៉ាន់ស្មានពេលចូល៖ កំពុងគណនា...</span></div>

            <div id="srProofBar" class="grid grid-cols-4 gap-1 text-center text-[8.5px] font-black tabular-nums pt-0.5">
              <div id="srProofMtf" class="rounded-md bg-white/[.05] border border-white/10 py-0.5 text-gray-400">MTF --</div>
              <div id="srProofSmc" class="rounded-md bg-white/[.05] border border-white/10 py-0.5 text-gray-400">OB --</div>
              <div id="srProofFlow" class="rounded-md bg-white/[.05] border border-white/10 py-0.5 text-gray-400">Flow --</div>
              <div id="srProofRr" class="rounded-md bg-white/[.05] border border-white/10 py-0.5 text-gray-400">R:R --</div>
            </div>

            <div id="srStopLine" class="flex items-center gap-1 pt-1 border-t border-white/10 text-[9.5px] font-bold text-amber-200 leading-snug">${renderIcon('shield-alert', 'w-3 h-3')}<span>SL / BE៖ --</span></div>
          </div>

          <div id="srReasonCard" class="rounded-xl bg-white/[.035] border border-white/10 p-2 space-y-1">
            <div id="srReasonTitle" class="inline-flex items-center gap-1 text-[9.5px] font-black text-sky-300">${renderIcon('layers', 'w-3 h-3')}<span>មូលហេតុស្នូល (V8 + 100 Brains)</span></div>
            <ul id="srReasonList" class="space-y-0.5 text-[10px] font-semibold text-gray-200 leading-snug"></ul>
          </div>
        </div>

        <!-- PRECISION MT5 TICKET -->
        <div id="srTicketBox" class="rounded-xl bg-[#071020] border border-white/15 p-2 space-y-1.5 flex flex-col justify-between min-w-0">
          <div class="space-y-1">
            <div class="flex items-center justify-between gap-1 text-[9px] tabular-nums">
              <span id="srOrderType" class="px-1.5 py-0.5 rounded bg-sky-500/20 text-sky-300 font-black truncate">ORDER PLAN</span>
              <span id="srRrNet" class="font-black text-gray-200 truncate">R:R --</span>
            </div>
            <div id="srZoneLine" class="flex items-center gap-1 text-[9px] font-bold text-amber-200/90 truncate">${renderIcon('map-pin', 'w-3 h-3')}<span>តំបន់ Limit៖ --</span></div>
          </div>

          <!-- Row 1: Market Entry & Limit Entry -->
          <div class="grid grid-cols-2 gap-1.5 tabular-nums">
            <button type="button" data-sr-copy="market_entry" title="ចុច Copy តម្លៃចូល Market ឥឡូវ" class="rounded-lg bg-emerald-500/12 hover:bg-emerald-500/22 border border-emerald-400/45 px-2 py-1 text-left active:scale-95 transition">
              <div id="srLblMarket" class="text-[8px] font-bold text-emerald-200">MARKET (ចូលឥឡូវ)</div>
              <div id="srValMarket" class="text-[11px] font-black text-white">--</div>
            </button>
            <button type="button" data-sr-copy="limit_entry" title="ចុច Copy តម្លៃ Limit ដាក់ចាំ" class="rounded-lg bg-yellow-400/12 hover:bg-yellow-400/22 border border-yellow-400/45 px-2 py-1 text-left active:scale-95 transition">
              <div id="srLblLimit" class="text-[8px] font-bold text-yellow-200/90">LIMIT (ដាក់ចាំ)</div>
              <div id="srValLimit" class="text-[11px] font-black text-yellow-300">--</div>
            </button>
          </div>

          <!-- Row 2: SL & BE -->
          <div class="grid grid-cols-2 gap-1.5 tabular-nums">
            <button type="button" data-sr-copy="sl" title="ចុច Copy Stop Loss" class="rounded-lg bg-rose-500/14 hover:bg-rose-500/24 border border-rose-400/45 px-2 py-1 text-left active:scale-95 transition">
              <div class="text-[8px] font-bold text-rose-200/85">SL (ឈប់ខាត)</div>
              <div id="srValSl" class="text-[11px] font-black text-rose-300">--</div>
            </button>
            <button type="button" data-sr-copy="be" title="ចុច Copy Breakeven" class="rounded-lg bg-sky-500/12 hover:bg-sky-500/22 border border-sky-400/40 px-2 py-1 text-left active:scale-95 transition">
              <div class="text-[8px] font-bold text-sky-200/85">BE (ស្មើដើម)</div>
              <div id="srValBe" class="text-[11px] font-black text-sky-300">--</div>
            </button>
          </div>

          <!-- Row 3: TP1, TP2, TP3 -->
          <div class="grid grid-cols-3 gap-1 tabular-nums">
            <button type="button" data-sr-copy="tp1" title="ចុច Copy TP1" class="rounded-lg bg-emerald-500/14 hover:bg-emerald-500/24 border border-emerald-400/45 px-1.5 py-1 text-left active:scale-95 transition">
              <div class="text-[7.5px] font-bold text-emerald-200/85">TP 1 (50%)</div>
              <div id="srValTp1" class="text-[10.5px] font-black text-emerald-300">--</div>
            </button>
            <button type="button" data-sr-copy="tp2" title="ចុច Copy TP2" class="rounded-lg bg-cyan-500/12 hover:bg-cyan-500/22 border border-cyan-400/40 px-1.5 py-1 text-left active:scale-95 transition">
              <div class="text-[7.5px] font-bold text-cyan-200/85">TP 2</div>
              <div id="srValTp2" class="text-[10.5px] font-black text-cyan-300">--</div>
            </button>
            <button type="button" data-sr-copy="tp3" title="ចុច Copy TP3" class="rounded-lg bg-purple-500/14 hover:bg-purple-500/24 border border-purple-400/40 px-1.5 py-1 text-left active:scale-95 transition">
              <div class="text-[7.5px] font-bold text-purple-200/85">TP 3 (Max)</div>
              <div id="srValTp3" class="text-[10.5px] font-black text-purple-300">--</div>
            </button>
          </div>

          <div class="grid grid-cols-2 gap-1.5 pt-0.5">
            <button id="srBtnCopyAll" type="button" class="inline-flex items-center justify-center gap-1 py-1.5 px-2 rounded-lg bg-white/10 hover:bg-white/20 text-[9.5px] font-black text-white active:scale-95 transition">${renderIcon('copy', 'w-3 h-3')}<span>Copy MT5</span></button>
            <button id="srBtnPlotChart" type="button" class="inline-flex items-center justify-center gap-1 py-1.5 px-2 rounded-lg bg-yellow-400 hover:bg-yellow-300 text-[#070b13] text-[9.5px] font-black active:scale-95 transition">${renderIcon('map-pin', 'w-3 h-3')}<span>ដាក់លើក្រាហ្វិក</span></button>
          </div>
        </div>
      </div>

      <div class="pt-1 border-t border-white/10 space-y-1">
        <div class="flex items-center justify-between text-[8.5px] text-gray-400 tabular-nums">
          <span id="srBookLine">Book 50/50</span>
          <span id="srBestTf" class="font-black text-gray-300">--</span>
        </div>
        <div id="srTfBar" class="grid grid-cols-5 gap-1"></div>
      </div>
    `;

    if (this.resizeEl) this.el.insertBefore(body, this.resizeEl);
    else this.el.appendChild(body);
    this.scrollBody = body;

    this.dom = {
      mainGrid: $('srMainGrid'),
      miniDecision: $('srMiniDecision'),
      btnMin: $('srBtnMin'),
      tfBadge: $('srTfBadge'),
      candleTimer: $('srCandleTimer'),
      statusCard: $('srStatusCard'),
      brains100Badge: $('srBrains100Badge'),
      brains100Regime: $('srBrains100Regime'),
      decision: $('srDecision'),
      prepBadge: $('srPrepBadge'),
      whenLine: $('srWhenLine'),
      etaLine: $('srEtaLine'),
      proofMtf: $('srProofMtf'),
      proofSmc: $('srProofSmc'),
      proofFlow: $('srProofFlow'),
      proofRr: $('srProofRr'),
      stopLine: $('srStopLine'),
      ticketBox: $('srTicketBox'),
      orderType: $('srOrderType'),
      rrNet: $('srRrNet'),
      zoneLine: $('srZoneLine'),
      lblMarket: $('srLblMarket'),
      lblLimit: $('srLblLimit'),
      valMarket: $('srValMarket'),
      valLimit: $('srValLimit'),
      valSl: $('srValSl'),
      valBe: $('srValBe'),
      valTp1: $('srValTp1'),
      valTp2: $('srValTp2'),
      valTp3: $('srValTp3'),
      btnCopyAll: $('srBtnCopyAll'),
      btnPlotChart: $('srBtnPlotChart'),
      reasonCard: $('srReasonCard'),
      reasonTitle: $('srReasonTitle'),
      reasonList: $('srReasonList'),
      bookLine: $('srBookLine'),
      bestTf: $('srBestTf'),
      tfBar: $('srTfBar'),
    };

    this.dom.btnMin?.addEventListener('click', (e) => {
      e.stopPropagation();
      this.setMinimized(!this.minimized);
    });

    body.querySelectorAll('[data-sr-copy]').forEach((btn) => {
      btn.addEventListener('click', (e) => {
        e.stopPropagation();
        if (!this.currentTicket) return;
        const val = this.currentTicket[btn.dataset.srCopy];
        if (val != null) this._copyText(Number(val).toFixed(2), btn.querySelector('div:last-child'));
      });
    });

    this.dom.btnCopyAll?.addEventListener('click', (e) => {
      e.stopPropagation();
      const t = this.currentTicket;
      if (!t || t.sl == null) return;
      const txt = `${t.orderType} | Market ${t.market_entry.toFixed(2)} | Limit ${t.limit_entry.toFixed(2)} | SL ${t.sl.toFixed(2)} | BE ${t.be.toFixed(2)} | TP1 ${t.tp1.toFixed(2)} | TP2 ${t.tp2.toFixed(2)} | TP3 ${t.tp3.toFixed(2)}`;
      this._copyText(txt, this.dom.btnCopyAll);
    });

    this.dom.btnPlotChart?.addEventListener('click', (e) => {
      e.stopPropagation();
      const t = this.currentTicket;
      if (!t || t.entry == null || t.sl == null || t.tp1 == null) return;
      tpslTracker.openModal(-1);
      tpslTracker.setModalSide(t.side);
      if ($('msEntry')) $('msEntry').value = t.entry.toFixed(2);
      if ($('msSl')) $('msSl').value = t.sl.toFixed(2);
      if ($('msTp')) $('msTp').value = t.tp1.toFixed(2);
      if ($('msLot')) $('msLot').value = this.auditLot.toFixed(2);
    });

    this.dom.tfBar?.addEventListener('click', (e) => {
      const btn = e.target.closest('button[data-scan-tf]');
      if (!btn) return;
      e.stopPropagation();
      const tf = btn.dataset.scanTf;
      const target = document.querySelector(`button[data-tf="${tf}"]`);
      if (target) target.click();
      else bus.emit('interval:changed', { interval: tf });
    });

    this._syncResponsiveLayout(true);
  }

  _updateBrains100Bar(b100) {
    if (!this.dom.brains100Badge || !this.dom.brains100Regime) return;
    if (!b100) {
      this.dom.brains100Badge.innerHTML = `${renderIcon('layers', 'w-2.5 h-2.5')}<span>100B: SYNC</span>`;
      this.dom.brains100Badge.className = 'inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-white/10 border border-white/15 font-black text-gray-300';
      this.dom.brains100Regime.textContent = '--';
      return;
    }

    const pass = Number(b100.pass_count || 0);
    const veto = Number(b100.veto_count || 0);
    const regime = String(b100.regime_label || 'NEUTRAL');

    if (veto > 0) {
      this.dom.brains100Badge.innerHTML = `${renderIcon('shield-alert', 'w-2.5 h-2.5')}<span>100B: ${pass}/100 | ${veto} VETO</span>`;
      this.dom.brains100Badge.className = 'inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-rose-500/25 border border-rose-400/50 font-black text-rose-200';
    } else if (pass >= 62) {
      this.dom.brains100Badge.innerHTML = `${renderIcon('shield-check', 'w-2.5 h-2.5')}<span>100B: ${pass}/100 (0 VETO)</span>`;
      this.dom.brains100Badge.className = 'inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-emerald-500/20 border border-emerald-400/50 font-black text-emerald-200';
    } else {
      this.dom.brains100Badge.innerHTML = `${renderIcon('layers', 'w-2.5 h-2.5')}<span>100B: ${pass}/100 | 0 VETO</span>`;
      this.dom.brains100Badge.className = 'inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-purple-500/20 border border-purple-400/40 font-black text-purple-200';
    }

    this.dom.brains100Regime.textContent = regime;
    this.dom.brains100Regime.className = regime.includes('UP') || regime.includes('BUY')
      ? 'font-black text-emerald-300 truncate'
      : (regime.includes('DOWN') || regime.includes('SELL')
        ? 'font-black text-rose-300 truncate'
        : 'font-black text-amber-300 truncate');
  }

  _updateProofStrip(side, b, planRr) {
    const setPill = (el, txt, state) => {
      if (!el) return;
      el.textContent = txt;
      if (state === 'ok') {
        el.className = 'rounded-md bg-emerald-500/20 border border-emerald-400/45 py-0.5 text-emerald-300';
      } else if (state === 'bad') {
        el.className = 'rounded-md bg-rose-500/20 border border-rose-400/45 py-0.5 text-rose-300';
      } else {
        el.className = 'rounded-md bg-white/[.05] border border-white/10 py-0.5 text-gray-400';
      }
    };

    if (!side || !b) {
      const mtfAl = String(this.lastData?.mtf?.aligned || 'MIXED').toUpperCase();
      setPill(this.dom.proofMtf, mtfAl === 'MIXED' ? 'MTF --' : `MTF ${mtfAl[0]}`, mtfAl === 'MIXED' ? 'mid' : 'ok');
      const smcBias = String(this.lastData?.smc?.bias || 'NEUTRAL').toUpperCase();
      setPill(this.dom.proofSmc, smcBias === 'NEUTRAL' ? 'SMC --' : (smcBias === 'BULLISH' ? 'SMC UP' : 'SMC DN'), smcBias === 'NEUTRAL' ? 'mid' : 'ok');
      setPill(this.dom.proofFlow, `B${this.depth.bidPct}%`, 'mid');
      setPill(this.dom.proofRr, planRr > 0 ? `${planRr.toFixed(1)}:1` : 'R:R --', planRr >= 1.5 ? 'ok' : 'mid');
      return;
    }

    const mtfAl = String(this.lastData?.mtf?.aligned || 'MIXED').toUpperCase();
    const mtfOk = mtfAl === side || (b.pillars?.structure_smc?.[side.toLowerCase()] >= 24);
    const mtfBad = (side === 'BUY' && mtfAl === 'SELL') || (side === 'SELL' && mtfAl === 'BUY');
    setPill(this.dom.proofMtf, mtfOk ? 'MTF OK' : (mtfBad ? 'MTF NO' : 'MTF --'), mtfOk ? 'ok' : (mtfBad ? 'bad' : 'mid'));

    const smcBias = String(this.lastData?.smc?.bias || 'NEUTRAL').toUpperCase();
    const smcOk = (side === 'BUY' && smcBias === 'BULLISH') || (side === 'SELL' && smcBias === 'BEARISH');
    const smcBad = (side === 'BUY' && smcBias === 'BEARISH') || (side === 'SELL' && smcBias === 'BULLISH');
    setPill(this.dom.proofSmc, smcOk ? 'SMC OK' : (smcBad ? 'SMC NO' : 'SMC --'), smcOk ? 'ok' : (smcBad ? 'bad' : 'mid'));

    const favPct = side === 'BUY' ? this.depth.bidPct : this.depth.askPct;
    const flowState = favPct >= 54 ? 'ok' : (favPct <= 40 ? 'bad' : 'mid');
    setPill(this.dom.proofFlow, `Flow ${favPct}%`, flowState);

    const rrVal = Number(planRr || 0);
    setPill(this.dom.proofRr, rrVal > 0 ? `${rrVal.toFixed(1)}:1` : 'R:R --', rrVal >= 1.5 ? 'ok' : (rrVal > 0 && rrVal < 1.2 ? 'bad' : 'mid'));
  }

  _computeEntryEta(price, atr, b, targetPx = null, targetSide = null) {
    const tfSec = (TF_SECONDS && TF_SECONDS[this.lastInterval]) || FALLBACK_TF_SEC[this.lastInterval] || 300;
    const tfMin = Math.max(1, Math.round(tfSec / 60));
    const speedPerBar = Math.max(0.9, atr * 0.65);

    if (targetPx !== null && price > 0) {
      const dist = Math.abs(price - targetPx);
      const barsEst = Math.max(1, Math.min(6, Math.ceil(dist / speedPerBar)));
      const minLow = Math.max(1, Math.round((barsEst - 1) * tfMin + Math.ceil(this.lastRemSec / 60)));
      const minHigh = Math.max(minLow + tfMin, barsEst * tfMin + tfMin);
      const sideKm = targetSide === 'BUY' ? 'ទិញ (BUY)' : 'លក់ (SELL)';
      const near = dist <= Math.max(1.8, atr * 0.85);
      return {
        near,
        side: targetSide,
        levelPx: targetPx,
        dist,
        text: near
          ? `ជិតដល់ Limit ហើយ (~1-${tfMin} នាទី) | ${sideKm} $${targetPx.toFixed(2)} (សល់ $${dist.toFixed(2)})`
          : `ប៉ាន់ស្មាន ~${minLow}-${minHigh} នាទីទៀត | ចាំ${sideKm} Limit $${targetPx.toFixed(2)} (សល់ $${dist.toFixed(2)})`,
      };
    }

    return {
      near: false,
      side: null,
      levelPx: null,
      dist: null,
      text: `ប៉ាន់ស្មាន៖ រង់ចាំ ~${tfMin}-${tfMin * 2} នាទីទៀត (បិទទៀន ${this.lastRemText})`,
    };
  }

  setMinimized(flag) {
    this.minimized = Boolean(flag);
    if (this.scrollBody) this.scrollBody.classList.toggle('hidden', this.minimized);
    if (this.resizeEl) this.resizeEl.classList.toggle('hidden', this.minimized);
    if (this.dom.miniDecision) this.dom.miniDecision.classList.toggle('hidden', !this.minimized);
    if (this.dom.btnMin) this.dom.btnMin.textContent = this.minimized ? '+' : '-';

    if (this.el) {
      if (this.minimized) this.el.style.width = 'auto';
      else this._syncResponsiveLayout(false);
      requestAnimationFrame(() => this._clampToViewport());
    }
  }

  _syncResponsiveLayout(resetPos = false) {
    if (!this.el) return;
    const vw = window.innerWidth || 390;
    const vh = window.innerHeight || 700;
    const landscapeMobile = vh <= 520 && vw >= 500;
    this.isCompactLandscape = landscapeMobile;

    const ticketHidden = this.dom.ticketBox?.classList.contains('hidden');
    if (this.dom.mainGrid) {
      this.dom.mainGrid.className = (landscapeMobile && !ticketHidden)
        ? 'grid grid-cols-2 gap-2 items-stretch'
        : 'grid grid-cols-1 gap-2';
    }

    if (!this.minimized && !this.userResized) {
      const targetW = (landscapeMobile && !ticketHidden)
        ? Math.min(540, Math.max(440, vw - 44))
        : Math.min(340, Math.max(276, vw - 20));
      this.el.style.width = `${Math.round(targetW)}px`;
    }

    const maxBodyH = Math.max(160, vh - 54);
    this.el.style.maxHeight = `${Math.max(200, vh - 12)}px`;
    if (this.scrollBody) this.scrollBody.style.maxHeight = `${maxBodyH}px`;

    if (resetPos && !this.userMoved) {
      const w = parseFloat(this.el.style.width) || 332;
      const safeLeft = landscapeMobile ? Math.max(24, Math.round((vw - w) / 2)) : Math.max(8, vw - w - 12);
      const safeTop = landscapeMobile ? 8 : Math.min(84, Math.max(10, Math.round(vh * 0.12)));
      this.el.style.right = 'auto';
      this.el.style.bottom = 'auto';
      this.el.style.left = `${safeLeft}px`;
      this.el.style.top = `${safeTop}px`;
    }

    requestAnimationFrame(() => this._clampToViewport());
  }

  _clampToViewport() {
    if (!this.el || !this.visible) return;
    const vw = window.innerWidth || 390;
    const vh = window.innerHeight || 700;
    const r = this.el.getBoundingClientRect();
    if (!r.width || !r.height) return;

    const pad = 6;
    const maxL = Math.max(pad, vw - r.width - pad);
    const maxT = Math.max(pad, vh - r.height - pad);
    this.el.style.right = 'auto';
    this.el.style.bottom = 'auto';
    this.el.style.left = `${Math.round(Math.max(pad, Math.min(maxL, r.left)))}px`;
    this.el.style.top = `${Math.round(Math.max(pad, Math.min(maxT, r.top)))}px`;
  }

  _initViewportDrag(el) {
    let tracking = false, dragging = false, pointerId = null, fromBody = false, isTouch = false;
    let startX = 0, startY = 0, startLeft = 0, startTop = 0;

    const beginDrag = (e) => {
      const r = el.getBoundingClientRect();
      startLeft = r.left;
      startTop = r.top;
      el.style.right = 'auto';
      el.style.bottom = 'auto';
      el.style.left = `${Math.round(startLeft)}px`;
      el.style.top = `${Math.round(startTop)}px`;
      dragging = true;
      this.userMoved = true;
      if (this.headerEl) this.headerEl.style.cursor = 'grabbing';
      try { el.setPointerCapture(e.pointerId); } catch {}
    };

    el.addEventListener('pointerdown', (e) => {
      if (e.button !== undefined && e.button !== 0) return;
      if (e.target.closest('button, input, a, #nsResizeHandle')) return;
      const inBody = Boolean(e.target.closest('#nsScrollBody'));
      if (inBody && e.pointerType === 'mouse' && this.scrollBody) {
        const sb = this.scrollBody.getBoundingClientRect();
        if (e.clientX >= sb.right - 12) return;
      }
      tracking = true;
      dragging = false;
      pointerId = e.pointerId;
      fromBody = inBody;
      isTouch = e.pointerType === 'touch' || e.pointerType === 'pen';
      startX = e.clientX;
      startY = e.clientY;
      if (!fromBody) beginDrag(e);
    });

    el.addEventListener('pointermove', (e) => {
      if (!tracking || e.pointerId !== pointerId) return;
      const dx = e.clientX - startX;
      const dy = e.clientY - startY;
      if (!dragging) {
        if (Math.hypot(dx, dy) < 6) return;
        if (fromBody && isTouch && Math.abs(dy) >= Math.abs(dx) * 1.1) { tracking = false; return; }
        beginDrag(e);
      }
      if (dragging) {
        const vw = window.innerWidth || 390;
        const vh = window.innerHeight || 700;
        const maxL = Math.max(4, vw - el.offsetWidth - 4);
        const maxT = Math.max(4, vh - el.offsetHeight - 4);
        el.style.left = `${Math.round(Math.max(4, Math.min(maxL, startLeft + dx)))}px`;
        el.style.top = `${Math.round(Math.max(4, Math.min(maxT, startTop + dy)))}px`;
      }
    });

    const endDrag = (e) => {
      if (e.pointerId !== pointerId) return;
      if (dragging) { try { el.releasePointerCapture(e.pointerId); } catch {} }
      if (this.headerEl) this.headerEl.style.cursor = 'grab';
      tracking = false;
      dragging = false;
      pointerId = null;
    };
    el.addEventListener('pointerup', endDrag);
    el.addEventListener('pointercancel', endDrag);
  }

  _initViewportResize(el, handle) {
    if (!el || !handle) return;
    let resizing = false, pointerId = null, startX = 0, startW = 320;

    handle.addEventListener('pointerdown', (e) => {
      e.stopPropagation();
      resizing = true;
      pointerId = e.pointerId;
      startX = e.clientX;
      startW = el.getBoundingClientRect().width;
      this.userResized = true;
      try { handle.setPointerCapture(e.pointerId); } catch {}
    });

    handle.addEventListener('pointermove', (e) => {
      if (!resizing || e.pointerId !== pointerId) return;
      const vw = window.innerWidth || 390;
      const r = el.getBoundingClientRect();
      const maxW = Math.min(580, Math.max(264, vw - r.left - 8));
      const nextW = Math.max(260, Math.min(maxW, startW + (e.clientX - startX)));
      el.style.width = `${Math.round(nextW)}px`;
      const ticketHidden = this.dom.ticketBox?.classList.contains('hidden');
      if (this.dom.mainGrid) {
        this.dom.mainGrid.className = (nextW >= 440 && !ticketHidden)
          ? 'grid grid-cols-2 gap-2 items-stretch'
          : 'grid grid-cols-1 gap-2';
      }
    });

    const endResize = (e) => {
      if (e.pointerId !== pointerId) return;
      if (resizing) { try { handle.releasePointerCapture(e.pointerId); } catch {} }
      resizing = false;
      pointerId = null;
      this._clampToViewport();
    };
    handle.addEventListener('pointerup', endResize);
    handle.addEventListener('pointercancel', endResize);
  }

  async _copyText(text, el) {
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
      if (el) {
        const old = el.innerHTML;
        el.innerHTML = `${renderIcon('check', 'w-3 h-3 mr-1')}Copied`;
        setTimeout(() => { el.innerHTML = old; }, 900);
      }
    } catch {}
  }

  _onLiveTick(price) {
    if (!Number.isFinite(price) || price <= 0) return;
    this.lastPrice = price;
    if (isForexWeekendUTC()) return;

    const now = Date.now();
    if (now - this.lastEvalTs >= 2000) {
      this.lastEvalTs = now;
      this._renderLiveState(false);
    }
  }

  _extractPrecisionPlan(b, price) {
    const raw = b?.precision_plan || b?.plan || b?.preview_plan || this.lastSetup || null;
    if (!raw) return null;

    const sl = toNum(raw.sl);
    const tp1 = toNum(raw.tp1 ?? raw.tp);
    const limitEntry = toNum(raw.limit_entry ?? raw.entry);
    if (sl === null || tp1 === null || limitEntry === null) return null;

    const side = (raw.side === 'BUY' || raw.side === 'SELL')
      ? raw.side
      : ((b?.side === 'BUY' || b?.side === 'SELL')
        ? b.side
        : (limitEntry > sl ? 'BUY' : 'SELL'));

    const risk = Math.max(1.2, Math.abs(limitEntry - sl));
    const mktEntry = (price > 1000 ? price : (toNum(raw.market_entry) ?? limitEntry));
    const be = toNum(raw.be ?? raw.be_trigger) ?? (side === 'BUY' ? limitEntry + risk * 0.9 : limitEntry - risk * 0.9);
    const tp2 = toNum(raw.tp2) ?? (side === 'BUY' ? limitEntry + risk * 2.8 : limitEntry - risk * 2.8);
    const tp3 = toNum(raw.tp3) ?? (side === 'BUY' ? limitEntry + risk * 4.0 : limitEntry - risk * 4.0);

    return {
      side,
      entry: +limitEntry.toFixed(2),
      limit_entry: +limitEntry.toFixed(2),
      market_entry: +mktEntry.toFixed(2),
      sl: +sl.toFixed(2),
      be: +be.toFixed(2),
      tp1: +tp1.toFixed(2),
      tp2: +tp2.toFixed(2),
      tp3: +tp3.toFixed(2),
      poi_type: raw.poi_type || '',
      sl_anchor_type: raw.sl_anchor_type || '',
      zone_km: raw.zone_km || `EMA20 / OB ($${limitEntry.toFixed(2)})`,
    };
  }

  _syncFrozenPlan(b, price) {
    const bucket = this._getCurrentCandleBucket();
    const isDanger = Boolean(b?.is_danger || b?.status === 'BLOCKED' || (b?.brains100?.veto_count || 0) > 0);
    const serverApproved = Boolean(
      !isDanger &&
      b?.can_trade &&
      (b.side === 'BUY' || b.side === 'SELL')
    );

    if (!serverApproved) {
      this.frozenPlan = null;
      return null;
    }

    if (this.frozenPlan && this.frozenPlan.tf === this.lastInterval) {
      const fp = this.frozenPlan;
      const slBroken = fp.side === 'BUY' ? (price <= fp.sl) : (price >= fp.sl);
      if (!slBroken && fp.bucket === bucket && b.side === fp.side) {
        return { ...fp, market_entry: +(price > 1000 ? price : fp.market_entry).toFixed(2) };
      }
      this.frozenPlan = null;
    }

    const tg = this._extractPrecisionPlan(b, price);
    if (!tg) return null;

    const now = Date.now();
    this.frozenPlan = {
      bucket,
      tf: this.lastInterval,
      grade: b.grade || 'A',
      conf: Number(b.confidence_score || 70),
      ...tg,
      createdAt: now,
      windowEndsAt: now + (ENTRY_WINDOW_SEC[this.lastInterval] || 90) * 1000,
    };
    return this.frozenPlan;
  }

  _updateTimersOnly() {
    if (isForexWeekendUTC()) {
      this._updateWeekendTimer();
      return;
    }
    if (this.dom.tfBadge) this.dom.tfBadge.textContent = this.lastInterval.toUpperCase();
    if (this.dom.candleTimer) {
      this.dom.candleTimer.textContent = `ទៀន ${this.lastRemText}`;
      this.dom.candleTimer.className = this.lastRemSec <= 15
        ? 'px-1.5 py-0.5 rounded bg-rose-500/30 border border-rose-400/60 text-[9px] font-black text-rose-200 animate-pulse'
        : 'px-1.5 py-0.5 rounded bg-sky-500/20 border border-sky-400/35 text-[9px] font-black text-sky-300';
    }

    if (!this.visible || !this.dom.whenLine) return;

    if (this.lockedState === 'ENTER' && this.frozenPlan) {
      const remWin = Math.max(0, Math.ceil((this.frozenPlan.windowEndsAt - Date.now()) / 1000));
      if (this.dom.prepBadge) {
        this.dom.prepBadge.textContent = remWin > 0 ? `ចូល ${remWin}s` : `ទៀន ${this.lastRemText}`;
      }
      const txt = remWin > 0
        ? `ត្រៀមចុច ${this.frozenPlan.side} | វិនាទីចូលល្អនៅសល់ ${remWin}s (ទៀន ${this.lastRemText})`
        : `ក្នុងតំបន់ចូល ${this.frozenPlan.side} | បិទទៀន ${this.lastInterval} (${this.lastRemText})`;
      this.dom.whenLine.innerHTML = `${renderIcon('clock', 'w-3 h-3')}<span>${escHtml(txt)}</span>`;
    } else if (this.lockedState === 'WAIT') {
      const txt = this.lastWaitEta?.near
        ? `ត្រៀមខ្លួន | បិទទៀន ${this.lastInterval} ក្នុង ${this.lastRemText} (កៀកដល់ Limit)`
        : `រង់ចាំបិទទៀន ${this.lastInterval} (${this.lastRemText}) ឬដាក់ Limit តាមតារាង`;
      this.dom.whenLine.innerHTML = `${renderIcon('clock', 'w-3 h-3')}<span>${escHtml(txt)}</span>`;
    }
  }

  _updateWeekendTimer() {
    if (this.dom.candleTimer) {
      this.dom.candleTimer.textContent = 'ផ្សារបិទ';
      this.dom.candleTimer.className = 'px-1.5 py-0.5 rounded bg-rose-500/25 border border-rose-400/45 text-[9px] font-black text-rose-200';
    }
    if (this.dom.whenLine) {
      this.dom.whenLine.innerHTML = `${renderIcon('clock', 'w-3 h-3')}<span>នៅសល់ ${escHtml(getTimeUntilMarketOpenKm())} ទៀតផ្សារបើក (ច័ន្ទ 05:00 ព្រឹក)</span>`;
    }
  }

  _renderWeekendStandby() {
    const px = this.lastPrice ?? toNum(this.lastData?.price);
    const pxTxt = px ? `$${px.toFixed(2)}` : '--';

    this._updateBrains100Bar(null);
    this.dom.statusCard.className = 'rounded-xl bg-amber-500/12 border border-amber-400/45 p-2 space-y-1.5';
    this.dom.decision.className = 'inline-flex items-center gap-1.5 text-[12px] font-black text-amber-300';
    this.dom.decision.innerHTML = `${renderIcon('pause', 'w-3.5 h-3.5')}<span>ទីផ្សារបិទចុងសប្តាហ៍</span>`;
    if (this.dom.miniDecision) this.dom.miniDecision.textContent = 'CLOSED';
    this.dom.prepBadge.className = 'shrink-0 px-1.5 py-0.5 rounded-lg bg-rose-500/20 text-[9px] font-black text-rose-300';
    this.dom.prepBadge.textContent = 'CLOSED';
    if (this.dom.etaLine) {
      this.dom.etaLine.innerHTML = `${renderIcon('clock', 'w-3 h-3')}<span>បើកវិញថ្ងៃច័ន្ទ ម៉ោង 05:00 ព្រឹក (ម៉ោងកម្ពុជា)</span>`;
      this.dom.etaLine.className = 'flex items-center gap-1.5 rounded-lg bg-amber-500/15 border border-amber-400/35 px-2 py-1 text-[9.5px] font-black text-amber-200 tabular-nums leading-snug';
    }
    this._updateProofStrip(null, null, 0);
    this.dom.stopLine.innerHTML = `${renderIcon('map-pin', 'w-3 h-3')}<span>តម្លៃបិទថ្ងៃសុក្រ៖ ${escHtml(pxTxt)} | ផ្អាកការដាក់ Order</span>`;
    this.dom.ticketBox.classList.add('hidden');
    this.currentTicket = null;
    this.dom.reasonTitle.innerHTML = `${renderIcon('clock', 'w-3 h-3')}<span>ផែនការត្រៀមថ្ងៃច័ន្ទ</span>`;
    this.dom.reasonList.innerHTML = `
      <li>- ផ្សារបើកវិញម៉ោង <b>05:00 ព្រឹក</b> (ប្រយ័ត្ន Spread រីកម៉ោង 05:00-06:30)</li>
      <li>- ម៉ោងចំណេញធំ៖ <b>14:00-17:30 (London)</b> និង <b>19:20-23:00 (NY)</b></li>
    `;
    this.dom.bookLine.textContent = 'Book: CLOSED';
    this.dom.bestTf.textContent = 'រង់ចាំផ្សារបើក';
    this._updateWeekendTimer();
  }

  _buildProfitReasons(side, b, planRr) {
    const out = [];
    const sess = getCambodiaSessionTag();
    const b100 = b?.brains100;
    if (b100 && b100.pass_count >= 58) {
      out.push(`<b>100 Brains (${b100.pass_count}/100)</b> + V8 ស្របទិស <b>${side}</b> (${escHtml(b100.regime_label || 'TREND')})`);
    } else if (b?.reasons?.[0]) {
      out.push(escHtml(b.reasons[0]));
    }
    const bookWin = side === 'BUY' ? this.depth.bidPct >= 54 : this.depth.askPct >= 54;
    if (bookWin) {
      const pct = side === 'BUY' ? this.depth.bidPct : this.depth.askPct;
      out.push(`Order Book <b>${side === 'BUY' ? 'ទិញ' : 'លក់'}ឈ្នះ ${pct}%</b> | R:R <b>${planRr.toFixed(1)}:1</b>`);
    } else {
      out.push(`ប្រៀបចំណេញ <b>R:R ${planRr.toFixed(1)}:1</b> | ${sess.isGolden ? '<b class="text-amber-300">' + sess.label + '</b>' : sess.label}`);
    }
    return out.slice(0, 2);
  }

  _renderTicketBox({ plan, orderType, isPreview, displayEntry }) {
    if (!plan || !this.dom.ticketBox) {
      this.dom.ticketBox?.classList.add('hidden');
      this.currentTicket = null;
      return;
    }

    this.dom.ticketBox.classList.remove('hidden');
    this.dom.ticketBox.className = isPreview
      ? 'rounded-xl bg-[#071020] border border-sky-400/35 p-2 space-y-1.5 flex flex-col justify-between min-w-0'
      : (plan.side === 'BUY'
        ? 'rounded-xl bg-[#071020] border-2 border-emerald-400/55 p-2 space-y-1.5 flex flex-col justify-between min-w-0'
        : 'rounded-xl bg-[#071020] border-2 border-rose-400/55 p-2 space-y-1.5 flex flex-col justify-between min-w-0');

    const costPips = (Math.max(0, directFeed.getSpread()) * 10.0) + COMM_PIPS;
    const mult = this.auditLot * 10.0;
    const refEntry = displayEntry ?? plan.limit_entry;
    const planRew = Math.abs(plan.tp1 - refEntry);
    const planRisk = Math.max(0.5, Math.abs(refEntry - plan.sl));
    const planRr = planRew / planRisk;
    const netWin = Math.max(0, ((planRew * 10) - costPips) * mult);
    const netLoss = Math.max(0.1, ((planRisk * 10) + costPips) * mult);

    this.currentTicket = {
      side: plan.side,
      orderType,
      entry: refEntry,
      market_entry: plan.market_entry,
      limit_entry: plan.limit_entry,
      sl: plan.sl,
      be: plan.be,
      tp1: plan.tp1,
      tp2: plan.tp2,
      tp3: plan.tp3,
    };

    this.dom.orderType.textContent = orderType;
    this.dom.orderType.className = isPreview
      ? 'px-1.5 py-0.5 rounded bg-sky-500/20 text-sky-200 font-black truncate'
      : (plan.side === 'BUY'
        ? 'px-1.5 py-0.5 rounded bg-emerald-500/20 text-emerald-300 font-black truncate'
        : 'px-1.5 py-0.5 rounded bg-rose-500/20 text-rose-300 font-black truncate');

    this.dom.rrNet.textContent = `+$${netWin.toFixed(1)} / -$${netLoss.toFixed(1)} (${planRr.toFixed(1)}:1)`;
    this.dom.rrNet.className = planRr >= 1.5 ? 'font-black text-emerald-300 truncate' : 'font-black text-amber-300 truncate';

    if (this.dom.zoneLine) {
      const anchorTag = plan.sl_anchor_type ? ` | SL: ${plan.sl_anchor_type}` : '';
      this.dom.zoneLine.innerHTML = `${renderIcon('map-pin', 'w-3 h-3')}<span>តំបន់ Limit៖ ${escHtml(plan.zone_km)}${escHtml(anchorTag)}</span>`;
    }
    if (this.dom.lblMarket) {
      this.dom.lblMarket.textContent = `MARKET (${plan.side} ឥឡូវ)`;
    }
    if (this.dom.lblLimit) {
      this.dom.lblLimit.textContent = `${plan.side} LIMIT (ដាក់ចាំ)`;
    }

    if (this.dom.valMarket) this.dom.valMarket.textContent = `$${plan.market_entry.toFixed(2)}`;
    if (this.dom.valLimit) this.dom.valLimit.textContent = `$${plan.limit_entry.toFixed(2)}`;
    if (this.dom.valSl) this.dom.valSl.textContent = `$${plan.sl.toFixed(2)}`;
    if (this.dom.valBe) this.dom.valBe.textContent = `$${plan.be.toFixed(2)}`;
    if (this.dom.valTp1) this.dom.valTp1.textContent = `$${plan.tp1.toFixed(2)}`;
    if (this.dom.valTp2) this.dom.valTp2.textContent = `$${plan.tp2.toFixed(2)}`;
    if (this.dom.valTp3) this.dom.valTp3.textContent = `$${plan.tp3.toFixed(2)}`;
  }

  _renderLiveState(forceUnlock = false) {
    if (!this.dom.statusCard) return;
    if (isForexWeekendUTC()) {
      this._renderWeekendStandby();
      return;
    }

    const b = this.lastBrain;
    const price = this.lastPrice ?? toNum(this.lastData?.price) ?? 0;
    if (!b || price <= 0) {
      this.dom.decision.innerHTML = `${renderIcon('clock', 'w-3.5 h-3.5')}<span>កំពុងភ្ជាប់ទិន្នន័យ...</span>`;
      this.dom.ticketBox.classList.add('hidden');
      return;
    }

    const b100 = b.brains100 || null;
    this._updateBrains100Bar(b100);

    const now = Date.now();
    const atr = Math.max(0.8, toNum(this.lastData?.atr) ?? 2.0);
    const isDanger = Boolean(b.is_danger || b.status === 'BLOCKED' || (b100?.veto_count || 0) > 0);
    const fp = this._syncFrozenPlan(b, price);
    const activePlan = fp || this._extractPrecisionPlan(b, price);

    let nextMode = 'WAIT';
    let displayEntry = activePlan?.limit_entry ?? null;
    let liveRr = 0;
    let distAbs = 0;

    if (isDanger) {
      nextMode = 'BLOCKED';
    } else if (!fp) {
      nextMode = 'WAIT';
    } else {
      distAbs = Math.abs(price - fp.limit_entry);
      const liveRew = fp.side === 'BUY' ? (fp.tp1 - price) : (price - fp.tp1);
      const liveRisk = fp.side === 'BUY' ? (price - fp.sl) : (fp.sl - price);
      liveRr = (liveRew > 0 && liveRisk > 0) ? (liveRew / liveRisk) : 0;

      if (liveRr >= 1.25) {
        nextMode = 'ENTER';
        displayEntry = Number(price.toFixed(2));
      } else {
        nextMode = 'LIMIT';
        displayEntry = fp.limit_entry;
      }
    }

    const urgentChange = isDanger || nextMode === 'BLOCKED' || forceUnlock || !this.lockedState;
    const holdExpired = (now - this.lockedAtTs) >= STATE_MIN_HOLD_MS;
    if (!urgentChange && !holdExpired && nextMode !== this.lockedState) {
      if (activePlan && this.dom.valMarket) {
        this.dom.valMarket.textContent = `$${price.toFixed(2)}`;
      }
      return;
    }

    if (nextMode !== this.lockedState) {
      this.lockedState = nextMode;
      this.lockedAtTs = now;
    }

    let orderType = '';
    let decIcon = 'clock';
    let decisionTxt = '';
    let miniTxt = '';
    let whenTxt = '';
    let etaTxt = '';
    let etaCls = 'flex items-center gap-1.5 rounded-lg bg-sky-500/12 border border-sky-400/30 px-2 py-1 text-[9.5px] font-black text-sky-200 tabular-nums leading-snug';
    let stopTxt = 'ពិនិត្យលេខ MARKET / LIMIT / SL / TP ខាងក្រោម';
    let badgeTxt = 'SYNC';
    let cardCls = 'rounded-xl bg-black/50 border border-white/15 p-2 space-y-1.5';
    let decCls = 'inline-flex items-center gap-1.5 text-[12px] font-black text-sky-300';
    let badgeCls = 'shrink-0 px-1.5 py-0.5 rounded-lg bg-white/10 text-[9px] font-black text-gray-200 tabular-nums';
    let reasonIcon = 'clock';
    let reasonTitle = 'មូលហេតុរង់ចាំ';
    let reasonTone = 'text-sky-300';
    let reasons = [];
    const proofSide = activePlan?.side || null;
    let proofRr = 0;

    if (nextMode === 'BLOCKED') {
      const tfMin = Math.max(1, Math.round(((TF_SECONDS && TF_SECONDS[this.lastInterval]) || 300) / 60));
      decIcon = 'shield-alert';
      decisionTxt = 'ហាមចូល — 100 Brains VETO ការពារអន្ទាក់';
      miniTxt = 'VETO';
      whenTxt = `រង់ចាំបិទទៀន ${this.lastInterval} (${this.lastRemText}) ផុតអន្ទាក់`;
      etaTxt = `ប៉ាន់ស្មានជុំថ្មី៖ ~${tfMin}-${tfMin * 3} នាទីទៀត`;
      etaCls = 'flex items-center gap-1.5 rounded-lg bg-rose-500/15 border border-rose-400/35 px-2 py-1 text-[9.5px] font-black text-rose-200 tabular-nums leading-snug';
      stopTxt = 'បិទលេខចូលជាបណ្តោះអាសន្ន — ការពារដើមទុនពី VETO';
      badgeTxt = 'VETO';
      cardCls = 'rounded-xl bg-rose-950/65 border-2 border-rose-500/75 p-2 space-y-1.5';
      decCls = 'inline-flex items-center gap-1.5 text-[12px] font-black text-rose-300';
      badgeCls = 'shrink-0 px-1.5 py-0.5 rounded-lg bg-rose-500/30 text-[9px] font-black text-rose-100';
      reasonIcon = 'shield-alert';
      reasonTitle = 'មូលហេតុប្លុក (Hard VETO)';
      reasonTone = 'text-rose-300';
      const vetoReasons = (b100?.vetoes || []).map((v) => `${v.id}: ${v.msg}`);
      reasons = (vetoReasons.length ? vetoReasons : (b.reasons?.length ? b.reasons : ['ទីផ្សារជាប់អន្ទាក់ ឬមានព័ត៌មានក្រហម'])).slice(0, 2).map((r) => escHtml(r));
      this._renderTicketBox({ plan: null });
    } else if (nextMode === 'WAIT') {
      const eta = activePlan
        ? this._computeEntryEta(price, atr, b, activePlan.limit_entry, activePlan.side)
        : this._computeEntryEta(price, atr, b);
      this.lastWaitEta = eta;
      etaTxt = eta.text;
      if (eta.near) {
        etaCls = 'flex items-center gap-1.5 rounded-lg bg-amber-500/20 border border-amber-400/50 px-2 py-1 text-[9.5px] font-black text-amber-200 tabular-nums leading-snug animate-pulse';
      }
      const waitWhy = b.reasons?.[0] || b100?.summary_km || 'លក្ខខណ្ឌ V8 + 100 Brains កំពុងរង់ចាំបញ្ជាក់';
      decIcon = eta.near ? 'target' : 'clock';
      decisionTxt = eta.near && activePlan
        ? `ជិតដល់ ${activePlan.side} LIMIT — ត្រៀមដាក់លើ MT5`
        : 'រង់ចាំបញ្ជាក់ (WAIT) | មានផែនការត្រៀមខាងក្រោម';
      miniTxt = activePlan ? `WAIT ${activePlan.side}` : 'WAIT';
      whenTxt = `បិទទៀន ${this.lastInterval} ក្នុង ${this.lastRemText} | 100B ${b100?.pass_count ?? '--'}/100`;
      badgeTxt = eta.near ? 'READY' : 'WAIT';
      cardCls = eta.near
        ? 'rounded-xl bg-amber-950/45 border-2 border-amber-400/60 p-2 space-y-1.5'
        : 'rounded-xl bg-black/55 border border-sky-400/35 p-2 space-y-1.5';
      decCls = eta.near
        ? 'inline-flex items-center gap-1.5 text-[12px] font-black text-amber-300'
        : 'inline-flex items-center gap-1.5 text-[11.5px] font-black text-sky-300';
      badgeCls = eta.near
        ? 'shrink-0 px-1.5 py-0.5 rounded-lg bg-amber-400 text-[#070b13] text-[9px] font-black'
        : 'shrink-0 px-1.5 py-0.5 rounded-lg bg-sky-500/20 text-[9px] font-black text-sky-200';
      reasonIcon = 'layers';
      reasonTitle = 'ផែនការត្រៀម (V8 + 100 Brains)';
      reasonTone = 'text-sky-300';
      reasons = [
        escHtml(waitWhy),
        activePlan
          ? `អាចដាក់ <b>${activePlan.side} LIMIT $${activePlan.limit_entry.toFixed(2)}</b> ត្រៀមទុក ឬរង់ចាំសញ្ញាបញ្ជាក់ចូល Market`
          : 'ពេល 100 Brains និង V8 ស្របគ្នា ប្រព័ន្ធនឹងជូនដំណឹងភ្លាម',
      ];
      if (activePlan) {
        proofRr = Math.abs(activePlan.tp1 - activePlan.limit_entry) / Math.max(0.5, Math.abs(activePlan.limit_entry - activePlan.sl));
        stopTxt = `ផែនការត្រៀម៖ SL $${activePlan.sl.toFixed(2)} | BE $${activePlan.be.toFixed(2)} | TP1 $${activePlan.tp1.toFixed(2)}`;
        this._renderTicketBox({
          plan: activePlan,
          orderType: `PREVIEW ${activePlan.side} PLAN`,
          isPreview: true,
          displayEntry: activePlan.limit_entry,
        });
      } else {
        this._renderTicketBox({ plan: null });
      }
    } else if (nextMode === 'ENTER') {
      const isBuy = fp.side === 'BUY';
      const remWin = Math.max(0, Math.ceil((fp.windowEndsAt - now) / 1000));
      proofRr = liveRr;
      orderType = `${fp.side} MARKET / LIMIT`;
      decIcon = isBuy ? 'trending-up' : 'trending-down';
      decisionTxt = isBuy ? `ចូល BUY ឥឡូវ (${fp.grade} | ${fp.conf}%)` : `ចូល SELL ឥឡូវ (${fp.grade} | ${fp.conf}%)`;
      miniTxt = `${fp.side} $${displayEntry.toFixed(1)}`;
      whenTxt = remWin > 0
        ? `ចូល ${fp.side} Market ឥឡូវ ឬដាក់ Limit $${fp.limit_entry.toFixed(2)} (ទៀន ${this.lastRemText})`
        : `ក្នុងតំបន់ចូលល្អ | បិទទៀន ${this.lastRemText}`;
      etaTxt = `ដល់ចំណុចចូលហើយ | ចូល ${fp.side} @ $${displayEntry.toFixed(2)} (R:R ${liveRr.toFixed(1)}:1)`;
      etaCls = isBuy
        ? 'flex items-center gap-1.5 rounded-lg bg-emerald-500/22 border border-emerald-400/60 px-2 py-1 text-[9.5px] font-black text-emerald-200 tabular-nums leading-snug'
        : 'flex items-center gap-1.5 rounded-lg bg-rose-500/22 border border-rose-400/60 px-2 py-1 text-[9.5px] font-black text-rose-200 tabular-nums leading-snug';
      stopTxt = `SL $${fp.sl.toFixed(2)} | ដល់ $${fp.be.toFixed(2)} រំកិល BE ស្មើដើម`;
      badgeTxt = remWin > 0 ? `ចូល ${remWin}s` : 'ENTRY';
      cardCls = isBuy
        ? 'rounded-xl bg-emerald-950/60 border-2 border-emerald-400/80 p-2 space-y-1.5'
        : 'rounded-xl bg-rose-950/60 border-2 border-rose-400/80 p-2 space-y-1.5';
      decCls = isBuy
        ? 'inline-flex items-center gap-1.5 text-[12px] font-black text-emerald-300'
        : 'inline-flex items-center gap-1.5 text-[12px] font-black text-rose-300';
      badgeCls = isBuy
        ? 'shrink-0 px-1.5 py-0.5 rounded-lg bg-emerald-400 text-[#070b13] text-[9px] font-black animate-pulse'
        : 'shrink-0 px-1.5 py-0.5 rounded-lg bg-rose-500 text-white text-[9px] font-black animate-pulse';
      reasonIcon = 'shield-check';
      reasonTitle = 'មូលហេតុដែលមានប្រៀបចំណេញ';
      reasonTone = 'text-emerald-300';
      reasons = this._buildProfitReasons(fp.side, b, liveRr);

      this._renderTicketBox({ plan: fp, orderType, isPreview: false, displayEntry });
    } else {
      const eta = this._computeEntryEta(price, atr, b, fp.limit_entry, fp.side);
      const planRr = Math.abs(fp.tp1 - fp.limit_entry) / Math.max(0.5, Math.abs(fp.limit_entry - fp.sl));
      proofRr = planRr;
      orderType = `${fp.side} LIMIT (PULLBACK)`;
      decIcon = 'target';
      decisionTxt = `ដាក់ ${fp.side} LIMIT $${fp.limit_entry.toFixed(2)} (${fp.grade})`;
      miniTxt = `LIM ${fp.side} $${fp.limit_entry.toFixed(1)}`;
      whenTxt = `តម្លៃផ្សារ $${price.toFixed(2)} — ដាក់ Limit ចាំនៅ $${fp.limit_entry.toFixed(2)} (សល់ $${distAbs.toFixed(2)})`;
      etaTxt = eta.text;
      etaCls = 'flex items-center gap-1.5 rounded-lg bg-amber-500/18 border border-amber-400/45 px-2 py-1 text-[9.5px] font-black text-amber-200 tabular-nums leading-snug';
      stopTxt = `SL $${fp.sl.toFixed(2)} | ដល់ $${fp.be.toFixed(2)} រំកិល BE ស្មើដើម`;
      badgeTxt = 'LIMIT';
      cardCls = 'rounded-xl bg-amber-950/50 border-2 border-amber-400/70 p-2 space-y-1.5';
      decCls = 'inline-flex items-center gap-1.5 text-[11.5px] font-black text-amber-300';
      badgeCls = 'shrink-0 px-1.5 py-0.5 rounded-lg bg-amber-400 text-[#070b13] text-[9px] font-black';
      reasonIcon = 'shield-check';
      reasonTitle = 'ហេតុអ្វីដាក់ Limit ចាំ (SL ខ្លី & R:R ខ្ពស់)';
      reasonTone = 'text-emerald-300';
      reasons = [
        `ដាក់ <b>${fp.side} Limit @ $${fp.limit_entry.toFixed(2)}</b> (${escHtml(fp.zone_km)}) បាន R:R <b>${planRr.toFixed(1)}:1</b>`,
        ...this._buildProfitReasons(fp.side, b, planRr).slice(0, 1),
      ];

      this._renderTicketBox({ plan: fp, orderType, isPreview: false, displayEntry: fp.limit_entry });
    }

    this.dom.statusCard.className = cardCls;
    this.dom.decision.className = decCls;
    this.dom.decision.innerHTML = `${renderIcon(decIcon, 'w-3.5 h-3.5')}<span>${escHtml(decisionTxt)}</span>`;
    if (this.dom.miniDecision) this.dom.miniDecision.textContent = miniTxt;
    this.dom.prepBadge.className = badgeCls;
    this.dom.prepBadge.textContent = badgeTxt;
    this.dom.whenLine.innerHTML = `${renderIcon('clock', 'w-3 h-3')}<span>${escHtml(whenTxt)}</span>`;
    if (this.dom.etaLine) {
      this.dom.etaLine.innerHTML = `${renderIcon('target', 'w-3 h-3')}<span>${escHtml(etaTxt)}</span>`;
      this.dom.etaLine.className = etaCls;
    }
    this._updateProofStrip(proofSide, b, proofRr);
    this.dom.stopLine.innerHTML = `${renderIcon('shield-alert', 'w-3 h-3')}<span>${escHtml(stopTxt)}</span>`;

    this.dom.reasonTitle.innerHTML = `${renderIcon(reasonIcon, 'w-3 h-3')}<span>${escHtml(reasonTitle)}</span>`;
    this.dom.reasonTitle.className = `inline-flex items-center gap-1 text-[9.5px] font-black ${reasonTone}`;
    this.dom.reasonList.innerHTML = reasons.map((r) => `<li>- ${r}</li>`).join('');
    this.dom.bookLine.textContent = `Book: B ${this.depth.bidPct}% / S ${this.depth.askPct}%`;

    if (this.visible) this._syncResponsiveLayout(false);
  }

  _renderTfScanner(scanner) {
    if (!this.dom.tfBar || !scanner?.items?.length) return;
    const curTf = String(this.lastInterval).toLowerCase();

    this.dom.tfBar.innerHTML = scanner.items.map((it) => {
      const isCur = String(it.tf).toLowerCase() === curTf;
      const active = isCur ? 'ring-1 ring-yellow-300' : '';

      let side = it.side;
      let grade = it.grade;
      if (isCur && this.lastBrain) {
        if (this.lastBrain.can_trade && (this.lastBrain.side === 'BUY' || this.lastBrain.side === 'SELL')) {
          side = this.lastBrain.side;
          grade = this.lastBrain.grade || grade;
        } else {
          side = 'WAIT';
          grade = '';
        }
      }

      let cls = 'bg-white/[.05] border-white/10 text-gray-300';
      let tag = 'WAIT';
      if (side === 'BUY') {
        cls = 'bg-emerald-500/20 border-emerald-400/50 text-emerald-200';
        tag = `B-${grade}`;
      } else if (side === 'SELL') {
        cls = 'bg-rose-500/20 border-rose-400/50 text-rose-200';
        tag = `S-${grade}`;
      }
      return `<button type="button" data-scan-tf="${escHtml(it.tf)}" class="rounded-lg border px-1 py-0.5 text-center leading-tight active:scale-95 transition ${cls} ${active}">
        <div class="text-[8px] font-black">${escHtml(it.label)}</div>
        <div class="text-[7.5px] font-bold">${escHtml(tag)}</div>
      </button>`;
    }).join('');

    if (this.dom.bestTf) {
      let best = scanner.best;
      if (best && String(best.tf).toLowerCase() === curTf && !(this.lastBrain?.can_trade)) {
        best = scanner.items.find(
          (it) => String(it.tf).toLowerCase() !== curTf && (it.side === 'BUY' || it.side === 'SELL')
        ) || null;
      }
      this.dom.bestTf.textContent = best ? `ល្អបំផុត៖ ${best.label} ${best.side}` : 'គ្មានសញ្ញាខ្លាំង';
      this.dom.bestTf.className = best
        ? `font-black ${best.side === 'BUY' ? 'text-emerald-400' : 'text-rose-400'}`
        : 'font-bold text-gray-400';
    }
  }

  update(data) {
    if (!data?.brain) return;
    this.lastData = data;
    this.lastBrain = data.brain;
    this.lastSetup = data.setup || null;
    if (toNum(data.price)) this.lastPrice = toNum(data.price);

    if (data.tf_scanner) this._renderTfScanner(data.tf_scanner);
    this._updateTimersOnly();
    this._renderLiveState(false);
  }

  setVisible(flag, persist = true) {
    this.visible = Boolean(flag);
    if (persist) {
      const prefs = Store.getPrefs();
      prefs.showScanner = this.visible;
      Store.savePrefs(prefs);
    }
    const chk = $('chkScanner');
    if (chk) chk.checked = this.visible;
    this.el?.classList.toggle('hidden', !this.visible);

    if (this.visible) {
      this._portalToViewport();
      this._syncResponsiveLayout(!this.userMoved);
      if (this.scrollBody) this.scrollBody.scrollTop = 0;
      this.depth = directFeed.getDepth() || this.depth;
      this._renderLiveState(true);
      requestAnimationFrame(() => this._clampToViewport());
    }
    bus.emit('radar:toggled', { visible: this.visible });
  }
}

export const aiRadarWidget = new AiRadarWidget();