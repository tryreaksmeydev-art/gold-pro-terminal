import './superCouncilWidget.js';
import { COMM_PIPS } from '../core/config.js';
import { bus } from '../core/eventBus.js';
import { Store } from '../core/storage.js';
import { $, escHtml, toNum } from '../core/utils.js';
import { directFeed } from '../services/directFeed.js';
import { tpslTracker } from './tpslTracker.js';

const RADAR_SVG = {
  layers: '<polygon points="12 2 2 7 12 12 22 7 12 2"/><polyline points="2 17 12 22 22 17"/><polyline points="2 12 12 17 22 12"/>',
  clock: '<circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/>',
  target: '<circle cx="12" cy="12" r="10"/><circle cx="12" cy="12" r="6"/><circle cx="12" cy="12" r="2"/>',
  lock: '<rect x="3" y="11" width="18" height="11" rx="2" ry="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>',
  unlock: '<rect x="3" y="11" width="18" height="11" rx="2" ry="2"/><path d="M7 11V7a5 5 0 0 1 9.9-1"/>',
  link: '<path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>',
  'shield-alert': '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/>',
  'shield-check': '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="m9 12 2 2 4-4"/>',
  'trending-up': '<polyline points="23 6 13.5 15.5 8.5 10.5 1 18"/><polyline points="17 6 23 6 23 12"/>',
  'trending-down': '<polyline points="23 18 13.5 8.5 8.5 13.5 1 6"/><polyline points="17 18 23 18 23 12"/>',
  copy: '<rect x="9" y="9" width="13" height="13" rx="2" ry="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>',
  'map-pin': '<path d="M21 10c0 7-9 13-9 13s-9-6-9-13a9 9 0 0 1 18 0z"/><circle cx="12" cy="10" r="3"/>',
  pause: '<rect x="6" y="4" width="4" height="16"/><rect x="14" y="4" width="4" height="16"/>',
  check: '<polyline points="20 6 9 17 4 12"/>',
  globe: '<circle cx="12" cy="12" r="10"/><line x1="2" y1="12" x2="22" y2="12"/><path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/>',
  refresh: '<polyline points="23 4 23 10 17 10"/><polyline points="1 20 1 14 7 14"/><path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0 0 20.49 15"/>',
  search: '<circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/>',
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
    this._rescanning = false;

    this.auditLot = 0.01;
    this.lastData = null;
    this.lastBrain = null;
    this.lastDeck = null;
    this.lastFusion = null;
    this.lastDeepStudy = null;
    this.lastSetup = null;
    this.lastPrice = null;
    this.lastBid = null;
    this.lastAsk = null;
    this.lastSpread = null;
    this.lastInterval = '1h';
    this.lastRemSec = 60;
    this.lastRemText = '--:--';
    this.wasWeekend = isForexWeekendUTC();

    this.currentTicket = null;
    this.depth = { bidPct: 50, askPct: 50 };
    this._tickRaf = null;
    this._pendingPx = null;
    this.statusTimer = null;
  }

  init(prefs = {}) {
    this.el = $('neuralScannerBox');
    this.visible = Boolean(prefs.showScanner);
    this.auditLot = Number(prefs.auditLot) || 0.01;

    $('nsEntrySidekick')?.remove();
    $('srActionAlertBanner')?.remove();

    this._portalToViewport();
    this._buildUnifiedRadarUI();

    if (this.el) {
      this._initViewportDrag(this.el);
      this._initViewportResize(this.el, this.resizeEl);
    }

    this.setVisible(this.visible, false);

    bus.on('interval:changed', ({ interval }) => {
      if (!interval) return;
      this.lastInterval = interval;
      this._updateTimersOnly();
      this._renderLiveState();
    });

    bus.on('market:full', ({ data }) => {
      if (data?.interval) this.lastInterval = data.interval;
      this.update(data);
    });

    bus.on('price:updated', ({ price, bid, ask, spread }) => {
      if (toNum(bid) !== null) this.lastBid = Number(bid);
      if (toNum(ask) !== null) this.lastAsk = Number(ask);
      if (toNum(spread) !== null) this.lastSpread = Number(spread);
      const px = toNum(bid) ?? toNum(price);
      if (px === null || px <= 1000) return;
      this.lastPrice = px;
      this._pendingPx = px;
      if (!this._tickRaf) {
        this._tickRaf = requestAnimationFrame(() => {
          this._tickRaf = null;
          if (this._pendingPx !== null) {
            this._onLiveTick(this._pendingPx);
            this._pendingPx = null;
          }
        });
      }
    });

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
      if (this.visible) this._renderLiveState();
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
        if (this.lastData) this.update(this.lastData);
      } else {
        this._updateTimersOnly();
      }
      this.wasWeekend = wknd;
    }, 1000);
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

  _buildUnifiedRadarUI() {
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
        <span id="srMiniDecision" class="hidden max-w-[120px] truncate px-1.5 py-0.5 rounded bg-amber-400/20 border border-amber-400/40 text-[9px] font-black text-amber-200">--</span>
        <span id="srTfBadge" class="px-1.5 py-0.5 rounded bg-violet-500/25 border border-violet-400/40 text-[9px] font-black text-violet-200 uppercase">1H</span>
        <span id="srCandleTimer" class="px-1.5 py-0.5 rounded bg-sky-500/20 border border-sky-400/35 text-[9px] font-black text-sky-300">--:--</span>
        <button id="srBtnHeaderRescan" type="button" title="វិភាគទិន្នន័យផ្សារថ្មីភ្លាមៗ (Rescan)" class="w-5 h-5 rounded-md bg-emerald-500/20 hover:bg-emerald-500/35 border border-emerald-400/40 text-emerald-200 flex items-center justify-center active:scale-95 transition">${renderIcon('refresh', 'w-3 h-3')}</button>
        <button id="srBtnMin" type="button" title="បង្រួម ឬពង្រីក" class="w-5 h-5 rounded-md bg-white/10 hover:bg-white/20 text-slate-200 text-[11px] font-black flex items-center justify-center transition">-</button>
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
    body.className = 'ns-scroll-body p-2.5 space-y-2 text-[10.5px] overflow-y-auto';
    body.style.overscrollBehavior = 'contain';

    body.innerHTML = `
      <!-- 1. UNIFIED MASTER FUSION CARD -->
      <div id="srMasterCard" class="rounded-xl bg-[#120c2b] border border-violet-400/40 p-2 space-y-1.5">
        <div class="flex items-center justify-between gap-1.5 tabular-nums">
          <div id="srMasterHeadline" class="inline-flex items-center gap-1 text-[11.5px] font-black text-amber-300 leading-tight truncate">
            ${renderIcon('clock', 'w-3.5 h-3.5')}<span>កំពុងសំយោគសភា AI ៨ អង្គភាព...</span>
          </div>
          <span id="srMasterScorePill" class="px-1.5 py-0.5 rounded bg-violet-500/25 border border-violet-400/45 text-[9px] font-black text-violet-100 shrink-0">--%</span>
        </div>

        <div id="srMasterReason" class="text-[9.5px] font-semibold text-slate-200 leading-snug">
          កំពុងផ្ទៀងផ្ទាត់ សភា AI + 100 Brains + Final Auditor...
        </div>

        <!-- 4 Institutional Brain Pills -->
        <div class="grid grid-cols-4 gap-1 text-center text-[8px] font-black tabular-nums">
          <div id="srPillCouncil" class="rounded py-0.5 px-1 bg-white/[.06] border border-white/10 text-slate-300 truncate">AI --%</div>
          <div id="srPill100b" class="rounded py-0.5 px-1 bg-white/[.06] border border-white/10 text-slate-300 truncate">100B --</div>
          <div id="srPillAudit" class="rounded py-0.5 px-1 bg-white/[.06] border border-white/10 text-slate-300 truncate">AUD --</div>
          <div id="srPillDoc" class="rounded py-0.5 px-1 bg-white/[.06] border border-white/10 text-slate-300 truncate">DOC --</div>
        </div>

        <!-- Macro + API Plan Lock Strip -->
        <div class="flex items-center justify-between gap-1.5 pt-1 border-t border-white/10 text-[8.5px] font-bold tabular-nums">
          <span id="srMacroStrip" class="inline-flex items-center gap-1 text-sky-300/95 truncate">
            ${renderIcon('globe', 'w-2.5 h-2.5')}<span id="srMacroTxt">Macro: SYNC</span>
          </span>
          <span id="srLockPill" class="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-emerald-500/15 border border-emerald-400/35 text-emerald-300 shrink-0">
            ${renderIcon('lock', 'w-2.5 h-2.5')}<span id="srPlanIdTxt">API SYNC</span>
          </span>
        </div>
      </div>

      <!-- 2. Hard Block / Weekend Banner + 1-Click Unlock Daily DD Lock -->
      <div id="srBlockBox" class="hidden rounded-xl bg-rose-950/60 border border-rose-500/60 px-2.5 py-2 space-y-1.5">
        <div id="srBlockTitle" class="inline-flex items-center gap-1.5 text-[11px] font-black text-rose-300">
          ${renderIcon('shield-alert', 'w-3.5 h-3.5')}<span>ផ្អាកជួញដូរ — ការពារដើមទុន</span>
        </div>
        <div id="srBlockMsg" class="text-[9.5px] font-semibold text-rose-200/90 leading-snug">--</div>
        <button id="srBtnUnlockDd" type="button" class="hidden w-full py-1 px-2 rounded-lg bg-rose-500/30 hover:bg-rose-500/45 border border-rose-400/55 text-rose-100 text-[9.5px] font-black inline-flex items-center justify-center gap-1 active:scale-95 transition">
          ${renderIcon('unlock', 'w-3 h-3')}<span>ដោះសោរ Daily DD Lock</span>
        </button>
      </div>

      <!-- 3. Standardized MT5 Execution Ticket -->
      <div id="srTicketBox" class="rounded-xl bg-[#0a071d] border border-violet-400/35 p-2.5 space-y-2">
        <div class="space-y-1">
          <div class="flex items-center justify-between gap-1.5 text-[9.5px] tabular-nums">
            <div class="flex items-center gap-1.5 min-w-0">
              <span id="srOrderType" class="px-1.5 py-0.5 rounded bg-amber-400/20 border border-amber-400/45 text-amber-200 font-black uppercase truncate">LIMIT PLAN</span>
              <span id="srLimitState" class="text-[8.5px] font-bold text-sky-300 truncate">WAITING</span>
            </div>
            <span id="srRrNet" class="font-black text-emerald-300 shrink-0">R:R --</span>
          </div>
          <div id="srZoneLine" class="flex items-center gap-1 text-[9.5px] font-bold text-amber-200/90 truncate">
            ${renderIcon('map-pin', 'w-3 h-3')}<span>តំបន់ Limit៖ --</span>
          </div>
        </div>

        <!-- Row 1: Market vs Server-Locked Optimal Limit -->
        <div class="grid grid-cols-2 gap-1.5 tabular-nums">
          <button type="button" data-sr-copy="market_entry" id="srBtnMarket" title="ចុច Copy តម្លៃ Market ផ្ទាល់" class="rounded-xl bg-white/[.04] hover:bg-white/[.10] border border-white/15 px-2.5 py-1.5 text-left active:scale-95 transition">
            <div class="flex items-center justify-between text-[8px] font-bold text-slate-300">
              <span id="srLblMarket">MARKET</span>
              <span id="srSpreadTxt" class="text-slate-400">Spd --</span>
            </div>
            <div id="srValMarket" class="text-[12px] font-black text-white mt-0.5">--</div>
          </button>

          <button type="button" data-sr-copy="limit_entry" id="srBtnLimit" title="ចុច Copy តម្លៃ Limit ដាក់ចាំ" class="rounded-xl bg-amber-400/14 hover:bg-amber-400/24 border-2 border-amber-400/55 px-2.5 py-1.5 text-left active:scale-95 transition">
            <div class="flex items-center justify-between text-[8px] font-bold text-amber-200">
              <span id="srLblLimit">LIMIT</span>
              <span id="srLimDistTxt" class="text-amber-300">--</span>
            </div>
            <div id="srValLimit" class="text-[12px] font-black text-amber-300 mt-0.5">--</div>
          </button>
        </div>

        <!-- Row 2: SL & BE -->
        <div class="grid grid-cols-2 gap-1.5 tabular-nums">
          <button type="button" data-sr-copy="sl" title="ចុច Copy Stop Loss" class="rounded-xl bg-rose-500/14 hover:bg-rose-500/24 border border-rose-400/45 px-2.5 py-1.5 text-left active:scale-95 transition">
            <div class="flex items-center justify-between text-[8px] font-bold text-rose-200/90">
              <span>SL (ឈប់ខាត)</span>
              <span id="srSlPips">--p</span>
            </div>
            <div id="srValSl" class="text-[11.5px] font-black text-rose-300 mt-0.5">--</div>
          </button>

          <button type="button" data-sr-copy="be" title="ចុច Copy Breakeven" class="rounded-xl bg-sky-500/12 hover:bg-sky-500/22 border border-sky-400/40 px-2.5 py-1.5 text-left active:scale-95 transition">
            <div class="flex items-center justify-between text-[8px] font-bold text-sky-200/90">
              <span>BE (ស្មើដើម)</span>
              <span>1:1</span>
            </div>
            <div id="srValBe" class="text-[11.5px] font-black text-sky-300 mt-0.5">--</div>
          </button>
        </div>

        <!-- Row 3: TP1, TP2, TP3 -->
        <div class="grid grid-cols-3 gap-1 tabular-nums">
          <button type="button" data-sr-copy="tp1" title="ចុច Copy TP1" class="rounded-lg bg-emerald-500/14 hover:bg-emerald-500/24 border border-emerald-400/45 px-1.5 py-1 text-left active:scale-95 transition">
            <div class="text-[7.5px] font-bold text-emerald-200/90">TP1 (50%)</div>
            <div id="srValTp1" class="text-[10.5px] font-black text-emerald-300 mt-0.5">--</div>
          </button>
          <button type="button" data-sr-copy="tp2" title="ចុច Copy TP2" class="rounded-lg bg-cyan-500/12 hover:bg-cyan-500/22 border border-cyan-400/40 px-1.5 py-1 text-left active:scale-95 transition">
            <div class="text-[7.5px] font-bold text-cyan-200/90">TP2</div>
            <div id="srValTp2" class="text-[10.5px] font-black text-cyan-300 mt-0.5">--</div>
          </button>
          <button type="button" data-sr-copy="tp3" title="ចុច Copy TP3" class="rounded-lg bg-violet-500/14 hover:bg-violet-500/24 border border-violet-400/40 px-1.5 py-1 text-left active:scale-95 transition">
            <div class="text-[7.5px] font-bold text-violet-200/90">TP3 (Max)</div>
            <div id="srValTp3" class="text-[10.5px] font-black text-violet-200 mt-0.5">--</div>
          </button>
        </div>

        <!-- Cent Account Safe Lot Guide -->
        <div id="srCentLine" class="rounded-lg bg-black/45 border border-white/10 px-2 py-1 text-[9px] font-bold text-emerald-300/95 tabular-nums truncate">
          Cent Lot: $10→-- | $20→-- | $50→--
        </div>

        <!-- Quick Actions -->
        <div class="grid grid-cols-12 gap-1.5 pt-0.5">
          <button id="srBtnCopyAll" type="button" class="col-span-5 inline-flex items-center justify-center gap-1 py-1.5 px-2 rounded-lg bg-white/10 hover:bg-white/20 text-[9.5px] font-black text-white active:scale-95 transition">${renderIcon('copy', 'w-3 h-3')}<span>Copy MT5</span></button>
          <button id="srBtnPlotChart" type="button" class="col-span-5 inline-flex items-center justify-center gap-1 py-1.5 px-2 rounded-lg bg-amber-400 hover:bg-amber-300 text-[#070b13] text-[9.5px] font-black active:scale-95 transition">${renderIcon('target', 'w-3 h-3')}<span>ដាក់ក្រាហ្វិក</span></button>
          <button id="srBtnCopyApi" type="button" title="Copy Mobile API URL (/api/mobile/signal)" class="col-span-2 inline-flex items-center justify-center py-1.5 px-1 rounded-lg bg-violet-600/80 hover:bg-violet-500 text-white active:scale-95 transition">${renderIcon('link', 'w-3.5 h-3.5')}</button>
        </div>
      </div>

      <!-- 4. Multi-Timeframe Scanner Bar -->
      <div class="pt-1 border-t border-white/10 space-y-1">
        <div class="flex items-center justify-between text-[8.5px] text-slate-400 tabular-nums">
          <span id="srBookLine">Book: B 50% / S 50%</span>
          <span id="srBestTf" class="font-black text-slate-300">--</span>
        </div>
        <div id="srTfBar" class="grid grid-cols-5 gap-1"></div>
      </div>

      <!-- 5. DEEP STUDY & REAL-DATA REASONING + MANUAL RESCAN (នៅខាងក្រោមគេនៃប្រអប់) -->
      <div id="srDeepStudyBox" class="rounded-xl bg-[#0e0924] border border-sky-400/35 p-2.5 space-y-1.5">
        <div class="flex items-center justify-between gap-1.5">
          <div class="inline-flex items-center gap-1 text-[10px] font-black text-sky-300 truncate">
            ${renderIcon('search', 'w-3 h-3')}<span>សិក្សាលម្អិត &amp; មូលហេតុពិត</span>
          </div>
          <button id="srBtnRescan" type="button" class="inline-flex items-center gap-1 px-2 py-0.5 rounded-lg bg-emerald-500/20 hover:bg-emerald-500/35 border border-emerald-400/50 text-emerald-200 text-[9px] font-black active:scale-95 transition cursor-pointer shrink-0">
            ${renderIcon('refresh', 'w-2.5 h-2.5')}<span id="srBtnRescanTxt">វិភាគថ្មី</span>
          </button>
        </div>

        <div id="srRescanStatus" class="hidden text-[8.5px] font-bold text-emerald-300 tabular-nums"></div>

        <div class="space-y-1 text-[9.5px] leading-snug">
          <div class="rounded-lg bg-black/40 border border-white/8 px-2 py-1">
            <span class="font-black text-amber-300">សភាពផ្សារ៖ </span>
            <span id="srDsState" class="text-slate-200">កំពុងវាស់កម្លាំងទៀន 3 ដើម &amp; រចនាសម្ព័ន្ធ...</span>
          </div>
          <div class="rounded-lg bg-black/40 border border-white/8 px-2 py-1">
            <span class="font-black text-emerald-300">មូលហេតុ Limit៖ </span>
            <span id="srDsLimit" class="text-slate-200">--</span>
          </div>
          <div class="rounded-lg bg-black/40 border border-white/8 px-2 py-1">
            <span class="font-black text-rose-300">ជញ្ជាំង &amp; R:R៖ </span>
            <span id="srDsWall" class="text-slate-200">--</span>
          </div>
          <div class="rounded-lg bg-black/40 border border-white/8 px-2 py-1">
            <span class="font-black text-sky-300">ម៉ាក្រូ &amp; 5m៖ </span>
            <span id="srDsMacro" class="text-slate-200">--</span>
          </div>
          <div class="rounded-lg bg-amber-400/10 border border-amber-400/35 px-2 py-1">
            <span class="font-black text-amber-200">ជំហានបន្ទាប់៖ </span>
            <span id="srDsNext" class="text-amber-100 font-semibold">--</span>
          </div>
        </div>
      </div>
    `;

    if (this.resizeEl) this.el.insertBefore(body, this.resizeEl);
    else this.el.appendChild(body);
    this.scrollBody = body;

    this.dom = {
      miniDecision: $('srMiniDecision'),
      btnMin: $('srBtnMin'),
      btnHeaderRescan: $('srBtnHeaderRescan'),
      tfBadge: $('srTfBadge'),
      candleTimer: $('srCandleTimer'),
      masterCard: $('srMasterCard'),
      masterHeadline: $('srMasterHeadline'),
      masterScorePill: $('srMasterScorePill'),
      masterReason: $('srMasterReason'),
      pillCouncil: $('srPillCouncil'),
      pill100b: $('srPill100b'),
      pillAudit: $('srPillAudit'),
      pillDoc: $('srPillDoc'),
      macroTxt: $('srMacroTxt'),
      planIdTxt: $('srPlanIdTxt'),
      blockBox: $('srBlockBox'),
      blockTitle: $('srBlockTitle'),
      blockMsg: $('srBlockMsg'),
      btnUnlockDd: $('srBtnUnlockDd'),
      ticketBox: $('srTicketBox'),
      orderType: $('srOrderType'),
      limitState: $('srLimitState'),
      rrNet: $('srRrNet'),
      zoneLine: $('srZoneLine'),
      btnMarket: $('srBtnMarket'),
      btnLimit: $('srBtnLimit'),
      lblMarket: $('srLblMarket'),
      lblLimit: $('srLblLimit'),
      spreadTxt: $('srSpreadTxt'),
      limDistTxt: $('srLimDistTxt'),
      valMarket: $('srValMarket'),
      valLimit: $('srValLimit'),
      slPips: $('srSlPips'),
      valSl: $('srValSl'),
      valBe: $('srValBe'),
      valTp1: $('srValTp1'),
      valTp2: $('srValTp2'),
      valTp3: $('srValTp3'),
      centLine: $('srCentLine'),
      btnCopyAll: $('srBtnCopyAll'),
      btnPlotChart: $('srBtnPlotChart'),
      btnCopyApi: $('srBtnCopyApi'),
      bookLine: $('srBookLine'),
      bestTf: $('srBestTf'),
      tfBar: $('srTfBar'),
      btnRescan: $('srBtnRescan'),
      btnRescanTxt: $('srBtnRescanTxt'),
      rescanStatus: $('srRescanStatus'),
      dsState: $('srDsState'),
      dsLimit: $('srDsLimit'),
      dsWall: $('srDsWall'),
      dsMacro: $('srDsMacro'),
      dsNext: $('srDsNext'),
    };

    this.dom.btnMin?.addEventListener('click', (e) => {
      e.stopPropagation();
      this.setMinimized(!this.minimized);
    });

    this.dom.btnHeaderRescan?.addEventListener('click', (e) => {
      e.stopPropagation();
      this._triggerRescan();
    });

    this.dom.btnRescan?.addEventListener('click', (e) => {
      e.stopPropagation();
      this._triggerRescan();
    });

    this.dom.btnUnlockDd?.addEventListener('click', (e) => {
      e.stopPropagation();
      this._unlockDailyDd(this.dom.btnUnlockDd);
    });

    body.querySelectorAll('[data-sr-copy]').forEach((btn) => {
      btn.addEventListener('click', (e) => {
        e.stopPropagation();
        if (!this.currentTicket) return;
        const key = btn.dataset.srCopy;
        const val = key === 'market_entry'
          ? (this.lastPrice || this.currentTicket.market_entry)
          : this.currentTicket[key];
        if (val != null && Number(val) > 0) {
          this._copyText(Number(val).toFixed(2), btn.querySelector('div:last-child'));
        }
      });
    });

    this.dom.btnCopyAll?.addEventListener('click', (e) => {
      e.stopPropagation();
      const t = this.currentTicket;
      if (!t || t.sl == null) return;
      const txt = `${t.orderType} | Limit ${t.limit_entry.toFixed(2)} | SL ${t.sl.toFixed(2)} | BE ${t.be.toFixed(2)} | TP1 ${t.tp1.toFixed(2)} | TP2 ${t.tp2.toFixed(2)} | TP3 ${t.tp3.toFixed(2)}${t.plan_id ? ` | #${t.plan_id}` : ''}`;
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

    this.dom.btnCopyApi?.addEventListener('click', (e) => {
      e.stopPropagation();
      const origin = window.location.origin || 'http://127.0.0.1:8000';
      const apiUrl = `${origin}/api/mobile/signal?tf=${encodeURIComponent(this.lastInterval)}&balance=20&risk_pct=2.0&account_type=cent&mode=auto`;
      this._copyText(apiUrl, this.dom.btnCopyApi);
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

  async _triggerRescan() {
    if (this._rescanning) return;
    this._rescanning = true;

    const btn = this.dom.btnRescan;
    const hBtn = this.dom.btnHeaderRescan;
    const txt = this.dom.btnRescanTxt;
    const stEl = this.dom.rescanStatus;

    if (btn) btn.disabled = true;
    if (hBtn) { hBtn.disabled = true; hBtn.classList.add('animate-spin'); }
    if (txt) txt.textContent = 'កំពុងវិភាគ...';
    if (stEl) {
      stEl.classList.remove('hidden');
      stEl.className = 'text-[8.5px] font-bold text-sky-300 tabular-nums';
      stEl.textContent = `កំពុងទាញទិន្នន័យផ្សារថ្មី (${this.lastInterval.toUpperCase()}) មិនទាយស្មាន...`;
    }

    try {
      const res = await fetch(`/api/mobile/rescan?tf=${encodeURIComponent(this.lastInterval)}`, {
        method: 'POST',
      });
      const json = await res.json();

      if (res.ok && json?.ok && json.payload) {
        this.update(json.payload);
        bus.emit('market:full', { data: json.payload, fromCache: false, interval: this.lastInterval });
        if (stEl) {
          stEl.className = 'text-[8.5px] font-bold text-emerald-300 tabular-nums';
          stEl.textContent = json.rate_limited
            ? `ទើបវិភាគរួច (រង់ចាំ ${json.cooldown_sec}វិ ដើម្បីវិភាគថ្មីម្តងទៀត)`
            : `បានវិភាគទិន្នន័យថ្មីជោគជ័យ @ ${json.server_time_kh || ''}`;
        }
      } else if (stEl) {
        stEl.className = 'text-[8.5px] font-bold text-amber-300';
        stEl.textContent = json?.message || 'មិនអាចវិភាគថ្មីបានទេ — សូមព្យាយាមម្តងទៀត';
      }
    } catch {
      if (stEl) {
        stEl.className = 'text-[8.5px] font-bold text-rose-300';
        stEl.textContent = 'ដាច់ការភ្ជាប់ Server មួយភ្លែត — សូមចុចម្តងទៀត';
      }
    } finally {
      this._rescanning = false;
      if (btn) btn.disabled = false;
      if (hBtn) { hBtn.disabled = false; hBtn.classList.remove('animate-spin'); }
      if (txt) txt.textContent = 'វិភាគថ្មី';
      setTimeout(() => {
        if (!this._rescanning) this.dom.rescanStatus?.classList.add('hidden');
      }, 6500);
    }
  }

  async _unlockDailyDd(btn) {
    if (!btn) return;
    const old = btn.innerHTML;
    btn.disabled = true;
    btn.textContent = 'កំពុងដោះសោរ...';
    try {
      const res = await fetch('/api/mobile/audit/reset-lock', { method: 'POST' });
      if (res.ok) {
        btn.textContent = 'ដោះសោរជោគជ័យ — កំពុងវិភាគថ្មី...';
        setTimeout(() => {
          btn.classList.add('hidden');
          btn.disabled = false;
          btn.innerHTML = old;
          this._triggerRescan();
        }, 700);
      } else {
        btn.textContent = 'ត្រូវការ API Key ដើម្បីដោះសោរ';
        setTimeout(() => { btn.disabled = false; btn.innerHTML = old; }, 1600);
      }
    } catch {
      btn.disabled = false;
      btn.innerHTML = old;
    }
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

    if (!this.minimized && !this.userResized) {
      const targetW = Math.min(352, Math.max(288, vw - 20));
      this.el.style.width = `${Math.round(targetW)}px`;
    }

    this.el.style.maxHeight = `${Math.max(200, vh - 14)}px`;
    if (this.scrollBody) this.scrollBody.style.maxHeight = `${Math.max(160, vh - 56)}px`;

    if (resetPos && !this.userMoved) {
      const w = parseFloat(this.el.style.width) || 346;
      const safeLeft = Math.max(8, vw - w - 12);
      const safeTop = Math.max(64, vh - 540);
      this.el.style.right = 'auto';
      this.el.style.bottom = 'auto';
      this.el.style.left = `${safeLeft}px`;
      this.el.style.top = `${Math.min(safeTop, Math.max(12, vh - 360))}px`;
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
    let resizing = false, pointerId = null, startX = 0, startW = 346;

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
      const maxW = Math.min(480, Math.max(276, vw - r.left - 8));
      const nextW = Math.max(276, Math.min(maxW, startW + (e.clientX - startX)));
      el.style.width = `${Math.round(nextW)}px`;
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
        el.innerHTML = `${renderIcon('check', 'w-3 h-3')}`;
        setTimeout(() => { el.innerHTML = old; }, 900);
      }
    } catch {}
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
  }

  _updateWeekendTimer() {
    if (this.dom.candleTimer) {
      this.dom.candleTimer.textContent = 'ផ្សារបិទ';
      this.dom.candleTimer.className = 'px-1.5 py-0.5 rounded bg-rose-500/25 border border-rose-400/45 text-[9px] font-black text-rose-200';
    }
    if (this.dom.blockMsg && isForexWeekendUTC()) {
      this.dom.blockMsg.textContent = `នៅសល់ ${getTimeUntilMarketOpenKm()} ទៀតផ្សារបើកវិញ (ច័ន្ទ 05:00 ព្រឹក)`;
    }
  }

  _onLiveTick(px) {
    if (!this.visible || isForexWeekendUTC()) return;
    if (this.dom.valMarket) this.dom.valMarket.textContent = `$${px.toFixed(2)}`;
    if (this.dom.spreadTxt && this.lastSpread !== null) {
      this.dom.spreadTxt.textContent = `Spd $${this.lastSpread.toFixed(2)}`;
    }
    const lim = toNum(this.currentTicket?.limit_entry);
    if (lim !== null && this.dom.limDistTxt) {
      const dist = Math.abs(px - lim);
      this.dom.limDistTxt.textContent = dist <= 0.8 ? 'IN ZONE' : `សល់ $${dist.toFixed(2)}`;
    }
  }

  _getServerLockedPlan(b, price) {
    const raw = b?.precision_plan || b?.plan || b?.preview_plan || this.lastSetup || null;
    if (!raw) return null;

    const sl = toNum(raw.sl);
    const tp1 = toNum(raw.tp1 ?? raw.tp);
    const limitEntry = toNum(raw.limit_entry ?? raw.entry);
    if (sl === null || tp1 === null || limitEntry === null) return null;

    const side = (raw.side === 'BUY' || raw.side === 'SELL')
      ? raw.side
      : ((b?.side === 'BUY' || b?.side === 'SELL') ? b.side : (limitEntry > sl ? 'BUY' : 'SELL'));

    const risk = Math.max(1.0, Math.abs(limitEntry - sl));
    const mktEntry = price > 1000 ? price : (toNum(raw.market_entry) ?? limitEntry);
    const be = toNum(raw.be ?? raw.be_trigger) ?? (side === 'BUY' ? limitEntry + risk * 0.95 : limitEntry - risk * 0.95);
    const tp2 = toNum(raw.tp2) ?? (side === 'BUY' ? limitEntry + risk * 3.0 : limitEntry - risk * 3.0);
    const tp3 = toNum(raw.tp3) ?? (side === 'BUY' ? limitEntry + risk * 4.2 : limitEntry - risk * 4.2);

    return {
      plan_id: raw.plan_id || null,
      locked: Boolean(raw.locked),
      limit_status: String(raw.limit_status || 'WAITING_LIMIT').toUpperCase(),
      side,
      entry: +limitEntry.toFixed(2),
      limit_entry: +limitEntry.toFixed(2),
      market_entry: +mktEntry.toFixed(2),
      sl: +sl.toFixed(2),
      be: +be.toFixed(2),
      tp1: +tp1.toFixed(2),
      tp2: +tp2.toFixed(2),
      tp3: +tp3.toFixed(2),
      sl_pips: raw.sl_pips ?? Math.round(risk * 10),
      rr_limit: Number(raw.rr_limit ?? (Math.abs(tp1 - limitEntry) / risk)),
      rr_market: Number(raw.rr_market ?? 0),
      ev_r: toNum(raw.ev_r),
      zone_km: raw.zone_km || `Optimal Limit ($${limitEntry.toFixed(2)})`,
    };
  }

  _setPill(el, txt, tone) {
    if (!el) return;
    el.textContent = txt;
    if (tone === 'ok') {
      el.className = 'rounded py-0.5 px-1 bg-emerald-500/18 border border-emerald-400/40 text-emerald-200 truncate';
    } else if (tone === 'bad') {
      el.className = 'rounded py-0.5 px-1 bg-rose-500/20 border border-rose-400/45 text-rose-200 truncate';
    } else if (tone === 'warn') {
      el.className = 'rounded py-0.5 px-1 bg-amber-400/18 border border-amber-400/45 text-amber-200 truncate';
    } else {
      el.className = 'rounded py-0.5 px-1 bg-white/[.06] border border-white/10 text-slate-300 truncate';
    }
  }

  _renderDeepStudy() {
    const ds = this.lastDeepStudy;
    if (!ds) return;
    if (this.dom.dsState) this.dom.dsState.textContent = ds.state_km || '--';
    if (this.dom.dsLimit) this.dom.dsLimit.textContent = ds.why_limit_km || '--';
    if (this.dom.dsWall) this.dom.dsWall.textContent = ds.wall_km || '--';
    if (this.dom.dsMacro) this.dom.dsMacro.textContent = ds.macro_km || '--';
    if (this.dom.dsNext) this.dom.dsNext.textContent = ds.next_step_km || '--';
  }

  _renderLiveState() {
    if (!this.dom.ticketBox) return;

    this._renderDeepStudy();

    if (isForexWeekendUTC()) {
      this.dom.ticketBox.classList.add('hidden');
      this.dom.blockBox?.classList.remove('hidden');
      this.dom.btnUnlockDd?.classList.add('hidden');
      if (this.dom.blockTitle) {
        this.dom.blockTitle.innerHTML = `${renderIcon('pause', 'w-3.5 h-3.5')}<span>ទីផ្សារបិទចុងសប្តាហ៍</span>`;
      }
      if (this.dom.miniDecision) this.dom.miniDecision.textContent = 'CLOSED';
      if (this.dom.bookLine) this.dom.bookLine.textContent = 'Book: CLOSED';
      this.currentTicket = null;
      this._updateWeekendTimer();
      return;
    }

    const b = this.lastBrain;
    const deck = this.lastDeck;
    const mf = this.lastFusion || {};
    const b100 = b?.brains100 || {};
    const cb = this.lastData?.shadow_audit?.circuit_breaker || deck?.circuit_breaker || {};
    const price = this.lastPrice ?? toNum(this.lastData?.bid ?? this.lastData?.price) ?? 0;

    if (!b || price <= 0) {
      this.dom.ticketBox.classList.add('hidden');
      return;
    }

    const plan = this._getServerLockedPlan(b, price);
    const execMode = String(mf.exec_mode || deck?.exec_mode || (b.is_danger ? 'HARD_BLOCK' : (b.can_trade ? 'LIMIT_ONLY' : 'WAIT'))).toUpperCase();
    const masterScore = Number(mf.master_score ?? deck?.master_score ?? b.confidence_score ?? 0);
    const grade = mf.grade || b.grade || 'WAIT';
    const side = plan?.side || deck?.side || b.side || 'WAIT';
    const isBuy = side === 'BUY';

    const cScore = Number(mf.council_score ?? 0);
    const uPass = Number(mf.units_pass ?? 0);
    const uTot = Number(mf.units_total ?? 8);
    const p100 = Number(b100.pass_count ?? 0);
    const audOk = mf.auditor_ok !== false;
    const docOk = mf.doctor_ok !== false;
    const docSc = Number(mf.doctor_score ?? 100);

    this._setPill(this.dom.pillCouncil, cScore > 0 ? `សភា ${cScore}% (${uPass}/${uTot})` : 'សភា SYNC', cScore >= 68 ? 'ok' : (cScore >= 52 ? 'warn' : 'mid'));
    this._setPill(this.dom.pill100b, `100B ${p100}`, p100 >= 62 ? 'ok' : (p100 >= 50 ? 'warn' : 'mid'));
    this._setPill(this.dom.pillAudit, mf.auditor_text || (audOk ? 'AUD OK' : 'AUD NO'), audOk ? 'ok' : 'bad');
    this._setPill(this.dom.pillDoc, `DOC ${docSc}%`, docOk ? 'ok' : 'bad');

    if (this.dom.macroTxt) {
      this.dom.macroTxt.textContent = mf.macro_line_km || this.lastData?.intermarket_1h?.summary_km || 'Macro: SYNC';
    }
    if (this.dom.planIdTxt) {
      this.dom.planIdTxt.textContent = plan?.plan_id ? `LOCK #${plan.plan_id}` : 'API SYNC';
    }
    if (this.dom.masterScorePill) {
      this.dom.masterScorePill.textContent = `${grade} ${masterScore}%`;
    }

    const headTxt = mf.headline_km || deck?.headline_km || b.action_km || 'កំពុងវិភាគ...';
    const reasonTxt = mf.reason_km || deck?.reason_km || b.reasons?.[0] || '--';

    if (execMode === 'HARD_BLOCK') {
      if (this.dom.masterCard) this.dom.masterCard.className = 'rounded-xl bg-rose-950/55 border border-rose-500/60 p-2 space-y-1.5';
      if (this.dom.masterHeadline) {
        this.dom.masterHeadline.className = 'inline-flex items-center gap-1 text-[11px] font-black text-rose-300 leading-tight truncate';
        this.dom.masterHeadline.innerHTML = `${renderIcon('shield-alert', 'w-3.5 h-3.5')}<span>${escHtml(headTxt)}</span>`;
      }
      if (this.dom.masterScorePill) this.dom.masterScorePill.className = 'px-1.5 py-0.5 rounded bg-rose-500/30 border border-rose-400/50 text-[9px] font-black text-rose-100 shrink-0';
    } else if (execMode === 'MARKET_OR_LIMIT') {
      if (this.dom.masterCard) this.dom.masterCard.className = `rounded-xl ${isBuy ? 'bg-emerald-950/50 border-emerald-400/60' : 'bg-rose-950/50 border-rose-400/60'} border p-2 space-y-1.5`;
      if (this.dom.masterHeadline) {
        this.dom.masterHeadline.className = `inline-flex items-center gap-1 text-[11px] font-black ${isBuy ? 'text-emerald-300' : 'text-rose-300'} leading-tight truncate`;
        this.dom.masterHeadline.innerHTML = `${renderIcon(isBuy ? 'trending-up' : 'trending-down', 'w-3.5 h-3.5')}<span>${escHtml(headTxt)}</span>`;
      }
      if (this.dom.masterScorePill) {
        this.dom.masterScorePill.className = `px-1.5 py-0.5 rounded ${isBuy ? 'bg-emerald-500/25 border-emerald-400/50 text-emerald-100' : 'bg-rose-500/25 border-rose-400/50 text-rose-100'} border text-[9px] font-black shrink-0`;
      }
    } else if (execMode === 'LIMIT_ONLY') {
      if (this.dom.masterCard) this.dom.masterCard.className = 'rounded-xl bg-amber-950/40 border border-amber-400/55 p-2 space-y-1.5';
      if (this.dom.masterHeadline) {
        this.dom.masterHeadline.className = 'inline-flex items-center gap-1 text-[11px] font-black text-amber-300 leading-tight truncate';
        this.dom.masterHeadline.innerHTML = `${renderIcon('target', 'w-3.5 h-3.5')}<span>${escHtml(headTxt)}</span>`;
      }
      if (this.dom.masterScorePill) this.dom.masterScorePill.className = 'px-1.5 py-0.5 rounded bg-amber-400/25 border border-amber-400/50 text-[9px] font-black text-amber-100 shrink-0';
    } else {
      if (this.dom.masterCard) this.dom.masterCard.className = 'rounded-xl bg-[#120c2b] border border-sky-400/35 p-2 space-y-1.5';
      if (this.dom.masterHeadline) {
        this.dom.masterHeadline.className = 'inline-flex items-center gap-1 text-[11px] font-black text-sky-300 leading-tight truncate';
        this.dom.masterHeadline.innerHTML = `${renderIcon('clock', 'w-3.5 h-3.5')}<span>${escHtml(headTxt)}</span>`;
      }
      if (this.dom.masterScorePill) this.dom.masterScorePill.className = 'px-1.5 py-0.5 rounded bg-sky-500/20 border border-sky-400/40 text-[9px] font-black text-sky-200 shrink-0';
    }

    if (this.dom.masterReason) {
      const agr = mf.agreement_pct != null ? ` | ស្របទិស ${mf.agreement_pct}%` : '';
      this.dom.masterReason.textContent = `${reasonTxt}${reasonTxt.includes('ស្របទិស') ? '' : agr}`;
    }

    if (execMode === 'HARD_BLOCK' || !plan) {
      this.dom.ticketBox.classList.add('hidden');
      this.dom.blockBox?.classList.remove('hidden');
      this.dom.btnUnlockDd?.classList.toggle('hidden', !cb.locked);
      if (this.dom.blockTitle) {
        this.dom.blockTitle.innerHTML = `${renderIcon('shield-alert', 'w-3.5 h-3.5')}<span>${escHtml(headTxt)}</span>`;
      }
      if (this.dom.blockMsg) this.dom.blockMsg.textContent = reasonTxt;
      if (this.dom.miniDecision) this.dom.miniDecision.textContent = 'BLOCKED';
      this.currentTicket = null;
      return;
    }

    this.dom.blockBox?.classList.add('hidden');
    this.dom.ticketBox.classList.remove('hidden');

    const isMarketReady = execMode === 'MARKET_OR_LIMIT';
    const orderType = isMarketReady
      ? `${plan.side} MARKET / LIMIT`
      : (execMode === 'LIMIT_ONLY' ? `${plan.side} LIMIT ONLY` : `PREVIEW ${plan.side} LIMIT`);

    this.dom.ticketBox.className = isMarketReady
      ? `rounded-xl bg-[#0a071d] border-2 ${isBuy ? 'border-emerald-400/60' : 'border-rose-400/60'} p-2.5 space-y-2`
      : (execMode === 'LIMIT_ONLY'
        ? 'rounded-xl bg-[#0a071d] border-2 border-amber-400/55 p-2.5 space-y-2'
        : 'rounded-xl bg-[#0a071d] border border-white/15 p-2.5 space-y-2 opacity-90');

    const spd = this.lastSpread ?? toNum(this.lastData?.spread) ?? directFeed.getSpread();
    const costPips = (Math.max(0, spd) * 10.0) + COMM_PIPS;
    const mult = this.auditLot * 10.0;
    const refEntry = isMarketReady ? price : plan.limit_entry;
    const planRew = Math.abs(plan.tp1 - refEntry);
    const planRisk = Math.max(0.5, Math.abs(refEntry - plan.sl));
    const planRr = plan.rr_limit > 0 ? plan.rr_limit : (planRew / planRisk);
    const netWin = Math.max(0, ((planRew * 10) - costPips) * mult);
    const netLoss = Math.max(0.1, ((planRisk * 10) + costPips) * mult);

    this.currentTicket = {
      plan_id: plan.plan_id,
      side: plan.side,
      orderType,
      entry: isMarketReady ? +price.toFixed(2) : plan.limit_entry,
      market_entry: +price.toFixed(2),
      limit_entry: plan.limit_entry,
      sl: plan.sl,
      be: plan.be,
      tp1: plan.tp1,
      tp2: plan.tp2,
      tp3: plan.tp3,
    };

    if (this.dom.miniDecision) {
      this.dom.miniDecision.textContent = `${plan.side} $${plan.limit_entry.toFixed(1)} (${masterScore}%)`;
    }
    if (this.dom.orderType) {
      this.dom.orderType.textContent = orderType;
      this.dom.orderType.className = isMarketReady
        ? (isBuy
          ? 'px-1.5 py-0.5 rounded bg-emerald-500/25 border border-emerald-400/50 text-emerald-200 font-black uppercase truncate'
          : 'px-1.5 py-0.5 rounded bg-rose-500/25 border border-rose-400/50 text-rose-200 font-black uppercase truncate')
        : (execMode === 'LIMIT_ONLY'
          ? 'px-1.5 py-0.5 rounded bg-amber-400/25 border border-amber-400/50 text-amber-200 font-black uppercase truncate'
          : 'px-1.5 py-0.5 rounded bg-white/10 text-slate-300 font-black uppercase truncate');
    }
    if (this.dom.limitState) {
      this.dom.limitState.textContent = plan.limit_status === 'FILLED_ACTIVE'
        ? 'IN ZONE'
        : (plan.limit_status === 'NEAR_LIMIT' ? 'NEAR LIMIT' : 'WAITING');
    }
    if (this.dom.rrNet) {
      this.dom.rrNet.textContent = `+$${netWin.toFixed(1)} / -$${netLoss.toFixed(1)} (${planRr.toFixed(1)}:1)`;
      this.dom.rrNet.className = planRr >= 1.6 ? 'font-black text-emerald-300 shrink-0' : 'font-black text-amber-300 shrink-0';
    }
    if (this.dom.zoneLine) {
      this.dom.zoneLine.innerHTML = `${renderIcon('map-pin', 'w-3 h-3')}<span>${escHtml(plan.zone_km)}</span>`;
    }

    if (this.dom.btnMarket) {
      this.dom.btnMarket.className = isMarketReady
        ? 'rounded-xl bg-emerald-500/14 hover:bg-emerald-500/24 border-2 border-emerald-400/55 px-2.5 py-1.5 text-left active:scale-95 transition'
        : 'rounded-xl bg-white/[.04] hover:bg-white/[.10] border border-white/15 px-2.5 py-1.5 text-left active:scale-95 transition';
    }
    if (this.dom.btnLimit) {
      this.dom.btnLimit.className = execMode === 'LIMIT_ONLY'
        ? 'rounded-xl bg-amber-400/16 hover:bg-amber-400/26 border-2 border-amber-400/60 px-2.5 py-1.5 text-left active:scale-95 transition'
        : 'rounded-xl bg-amber-400/10 hover:bg-amber-400/18 border border-amber-400/35 px-2.5 py-1.5 text-left active:scale-95 transition';
    }

    if (this.dom.lblMarket) this.dom.lblMarket.textContent = `MARKET (${plan.side})`;
    if (this.dom.lblLimit) this.dom.lblLimit.textContent = `${plan.side} LIMIT`;
    if (this.dom.spreadTxt) this.dom.spreadTxt.textContent = `Spd $${Number(spd).toFixed(2)}`;
    if (this.dom.limDistTxt) {
      const dist = Math.abs(price - plan.limit_entry);
      this.dom.limDistTxt.textContent = dist <= 0.8 ? 'IN ZONE' : `សល់ $${dist.toFixed(2)}`;
    }

    if (this.dom.valMarket) this.dom.valMarket.textContent = `$${price.toFixed(2)}`;
    if (this.dom.valLimit) this.dom.valLimit.textContent = `$${plan.limit_entry.toFixed(2)}`;
    if (this.dom.slPips) this.dom.slPips.textContent = `${plan.sl_pips}p`;
    if (this.dom.valSl) this.dom.valSl.textContent = `$${plan.sl.toFixed(2)}`;
    if (this.dom.valBe) this.dom.valBe.textContent = `$${plan.be.toFixed(2)}`;
    if (this.dom.valTp1) this.dom.valTp1.textContent = `$${plan.tp1.toFixed(2)}`;
    if (this.dom.valTp2) this.dom.valTp2.textContent = `$${plan.tp2.toFixed(2)}`;
    if (this.dom.valTp3) this.dom.valTp3.textContent = `$${plan.tp3.toFixed(2)}`;

    if (this.dom.centLine) {
      const tiers = deck?.cent_account?.tiers;
      if (tiers?.usd_10 && tiers?.usd_20 && tiers?.usd_50) {
        this.dom.centLine.textContent = `Cent Lot: $10→${Number(tiers.usd_10.cent_lot).toFixed(2)} | $20→${Number(tiers.usd_20.cent_lot).toFixed(2)} | $50→${Number(tiers.usd_50.cent_lot).toFixed(2)}`;
      } else {
        const eff = Math.max(1.5, Math.abs(plan.limit_entry - plan.sl) + spd);
        const l10 = Math.max(0.01, (10 * 0.02) / eff).toFixed(2);
        const l20 = Math.max(0.01, (20 * 0.02) / eff).toFixed(2);
        const l50 = Math.max(0.01, (50 * 0.02) / eff).toFixed(2);
        this.dom.centLine.textContent = `Cent Lot: $10→${l10} | $20→${l20} | $50→${l50}`;
      }
    }

    if (this.dom.bookLine) {
      this.dom.bookLine.textContent = `Book: B ${this.depth.bidPct}% / S ${this.depth.askPct}%`;
    }
  }

  _renderTfScanner(scanner) {
    if (!this.dom.tfBar || !scanner?.items?.length) return;
    const curTf = String(this.lastInterval).toLowerCase();

    this.dom.tfBar.innerHTML = scanner.items.map((it) => {
      const isCur = String(it.tf).toLowerCase() === curTf;
      const active = isCur ? 'ring-1 ring-amber-300' : '';

      let side = it.side;
      let grade = it.grade;
      if (isCur && this.lastFusion) {
        if (this.lastFusion.verdict === 'BUY' || this.lastFusion.verdict === 'SELL') {
          side = this.lastFusion.verdict;
          grade = this.lastFusion.grade || grade || 'A+';
        } else {
          side = 'WAIT';
          grade = '';
        }
      }

      let cls = 'bg-white/[.05] border-white/10 text-slate-300';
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
      const best = scanner.best;
      this.dom.bestTf.textContent = best ? `ល្អបំផុត៖ ${best.label} ${best.side}` : 'រង់ចាំសញ្ញា';
      this.dom.bestTf.className = best
        ? `font-black ${best.side === 'BUY' ? 'text-emerald-400' : 'text-rose-400'}`
        : 'font-bold text-slate-400';
    }
  }

  update(data) {
    if (!data?.brain) return;
    this.lastData = data;
    this.lastBrain = data.brain;
    this.lastDeck = data.session_deck || null;
    this.lastFusion = data.master_fusion || null;
    this.lastDeepStudy = data.deep_study || null;
    this.lastSetup = data.setup || null;
    if (toNum(data.bid ?? data.price)) this.lastPrice = toNum(data.bid ?? data.price);
    if (toNum(data.spread) !== null) this.lastSpread = toNum(data.spread);

    if (data.tf_scanner) this._renderTfScanner(data.tf_scanner);
    this._updateTimersOnly();
    this._renderLiveState();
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
      this._renderLiveState();
      requestAnimationFrame(() => this._clampToViewport());
    }
    bus.emit('radar:toggled', { visible: this.visible });
  }
}

export const aiRadarWidget = new AiRadarWidget();