import { COMM_PIPS, TF_SECONDS } from '../core/config.js';
import { bus } from '../core/eventBus.js';
import { Store } from '../core/storage.js';
import { $, escHtml, toNum } from '../core/utils.js';
import { directFeed } from '../services/directFeed.js';
import { tpslTracker } from './tpslTracker.js';

const FALLBACK_TF_SEC = { '1m': 60, '5m': 300, '15m': 900, '1h': 3600, '4h': 14400, '1d': 86400 };
const ENTRY_WINDOW_SEC = { '1m': 40, '5m': 90, '15m': 180, '1h': 300, '4h': 600, '1d': 900 };
const STATE_MIN_HOLD_MS = 18000;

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
  if (hm >= 2.5 && hm < 7.0) return { isGolden: false, isDead: true, label: 'ម៉ោងងាប់ 02:30–07:00 (Spread រីក)' };
  return { isGolden: false, isDead: false, label: 'វគ្គធម្មតា (យកតែចំណុចស្អាត)' };
}

function playAlertChime(isBuy) {
  try {
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) return;
    const ctx = new AudioCtx();
    const notes = isBuy ? [587.33, 880] : [659.25, 440];
    notes.forEach((freq, idx) => {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = 'sine';
      osc.frequency.value = freq;
      const start = ctx.currentTime + idx * 0.14;
      gain.gain.setValueAtTime(0.001, start);
      gain.gain.exponentialRampToValueAtTime(0.14, start + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.001, start + 0.24);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start(start);
      osc.stop(start + 0.26);
    });
  } catch {}
}

class AiRadarWidget {
  constructor() {
    this.el = null;
    this.headerEl = null;
    this.scrollBody = null;
    this.resizeEl = null;
    this.alertBannerEl = null;
    this.alertBannerTimer = null;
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
    this.lastInterval = '5m';
    this.lastRemSec = 60;
    this.lastRemText = '--:--';
    this.wasWeekend = isForexWeekendUTC();

    this.frozenPlan = null;
    this.lockedState = null; // 'ENTER' | 'LIMIT' | 'LATE' | 'BLOCKED' | 'WAIT'
    this.lockedAtTs = 0;

    this.lastAlertedBucketKey = '';
    this.lastAlertTicket = null;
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

    $('nsEntrySidekick')?.remove();

    this._portalToViewport();
    this._buildCleanSniperUI();
    this._injectActionAlertBanner();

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

  _injectActionAlertBanner() {
    $('srActionAlertBanner')?.remove();
    const banner = document.createElement('div');
    banner.id = 'srActionAlertBanner';
    banner.style.cssText = 'position:fixed;top:calc(0.75rem + env(safe-area-inset-top));left:50%;transform:translateX(-50%);z-index:10050;width:min(94vw, 390px);';
    banner.className = 'hidden rounded-2xl bg-[#091224]/96 backdrop-blur-2xl border-2 border-emerald-400 shadow-[0_20px_60px_rgba(0,0,0,.92)] p-3 space-y-2 text-xs';
    banner.innerHTML = `
      <div class="flex items-start justify-between gap-2">
        <div class="flex items-center gap-2 min-w-0">
          <span id="srAlertIcon" class="w-7 h-7 rounded-xl bg-emerald-500/25 border border-emerald-400/50 flex items-center justify-center text-sm shrink-0">🟢</span>
          <div class="min-w-0">
            <div id="srAlertTitle" class="text-[13px] font-black text-emerald-300 leading-tight truncate">--</div>
            <div id="srAlertSub" class="text-[10.5px] font-bold text-cyan-200 tabular-nums mt-0.5">--</div>
          </div>
        </div>
        <button id="srAlertClose" type="button" class="w-6 h-6 rounded-lg bg-white/10 hover:bg-white/20 text-gray-200 font-black flex items-center justify-center shrink-0">✕</button>
      </div>
      <div class="grid grid-cols-3 gap-1.5 bg-black/45 border border-white/10 rounded-xl p-2 text-center tabular-nums">
        <div><div id="srAlertEntryLbl" class="text-[8.5px] text-yellow-200/80 font-bold">ENTRY / LIMIT</div><div id="srAlertEntry" class="text-[11.5px] font-black text-yellow-300">--</div></div>
        <div><div class="text-[8.5px] text-rose-300/80 font-bold">SL (ឈប់ខាត)</div><div id="srAlertSl" class="text-[11.5px] font-black text-rose-400">--</div></div>
        <div><div class="text-[8.5px] text-emerald-300/80 font-bold">TP 1</div><div id="srAlertTp" class="text-[11.5px] font-black text-emerald-400">--</div></div>
      </div>
      <div class="flex items-center gap-1.5">
        <button id="srAlertCopy" type="button" class="flex-1 py-1.5 rounded-xl bg-white/10 hover:bg-white/20 text-[10.5px] font-black text-white active:scale-95 transition">📋 Copy លេខ</button>
        <button id="srAlertPlot" type="button" class="flex-1 py-1.5 rounded-xl bg-yellow-400 hover:bg-yellow-300 text-[#070b13] text-[10.5px] font-black active:scale-95 transition">📌 ដាក់លើក្រាហ្វិក</button>
      </div>
    `;
    document.body.appendChild(banner);
    this.alertBannerEl = banner;

    $('srAlertClose')?.addEventListener('click', () => this._hideActionAlert());
    $('srAlertCopy')?.addEventListener('click', () => {
      const t = this.lastAlertTicket;
      if (!t) return;
      const txt = `${t.orderType} ${t.entry.toFixed(2)} | SL ${t.sl.toFixed(2)} | TP1 ${t.tp1.toFixed(2)}`;
      this._copyText(txt, $('srAlertCopy'));
    });
    $('srAlertPlot')?.addEventListener('click', () => {
      const t = this.lastAlertTicket;
      if (!t) return;
      this._hideActionAlert();
      tpslTracker.openModal(-1);
      tpslTracker.setModalSide(t.side);
      if ($('msEntry')) $('msEntry').value = t.entry.toFixed(2);
      if ($('msSl')) $('msSl').value = t.sl.toFixed(2);
      if ($('msTp')) $('msTp').value = t.tp1.toFixed(2);
      if ($('msLot')) $('msLot').value = this.auditLot.toFixed(2);
    });
  }

  _hideActionAlert() {
    clearTimeout(this.alertBannerTimer);
    this.alertBannerEl?.classList.add('hidden');
  }

  _fireTradeAlert({ bucketKey, mode, side, ticket, subtitle }) {
    if (!bucketKey || bucketKey === this.lastAlertedBucketKey || !ticket) return;
    this.lastAlertedBucketKey = bucketKey;
    this.lastAlertTicket = ticket;

    const isBuy = side === 'BUY';
    const isEnter = mode === 'ENTER';
    const title = isEnter
      ? (isBuy ? `🟢 ចូល BUY ឥឡូវ! (${this.lastInterval.toUpperCase()})` : `🔴 ចូល SELL ឥឡូវ! (${this.lastInterval.toUpperCase()})`)
      : (isBuy ? `🟡 ដាក់ BUY LIMIT ចាំ! (${this.lastInterval.toUpperCase()})` : `🟡 ដាក់ SELL LIMIT ចាំ! (${this.lastInterval.toUpperCase()})`);

    playAlertChime(isBuy);

    if (this.alertBannerEl) {
      const borderCls = isEnter
        ? (isBuy ? 'border-emerald-400' : 'border-rose-500')
        : 'border-amber-400';
      this.alertBannerEl.className = `rounded-2xl bg-[#091224]/96 backdrop-blur-2xl border-2 ${borderCls} shadow-[0_20px_60px_rgba(0,0,0,.92)] p-3 space-y-2 text-xs`;

      if ($('srAlertIcon')) {
        $('srAlertIcon').textContent = isEnter ? (isBuy ? '🟢' : '🔴') : '🟡';
        $('srAlertIcon').className = isBuy
          ? 'w-7 h-7 rounded-xl bg-emerald-500/25 border border-emerald-400/50 flex items-center justify-center text-sm shrink-0'
          : 'w-7 h-7 rounded-xl bg-rose-500/25 border border-rose-400/50 flex items-center justify-center text-sm shrink-0';
      }
      if ($('srAlertTitle')) {
        $('srAlertTitle').textContent = title;
        $('srAlertTitle').className = `text-[13px] font-black leading-tight truncate ${isEnter ? (isBuy ? 'text-emerald-300' : 'text-rose-300') : 'text-amber-300'}`;
      }
      if ($('srAlertSub')) $('srAlertSub').textContent = subtitle;
      if ($('srAlertEntryLbl')) $('srAlertEntryLbl').textContent = isEnter ? `ENTRY (${side})` : `${side} LIMIT`;
      if ($('srAlertEntry')) $('srAlertEntry').textContent = `$${ticket.entry.toFixed(2)}`;
      if ($('srAlertSl')) $('srAlertSl').textContent = `$${ticket.sl.toFixed(2)}`;
      if ($('srAlertTp')) $('srAlertTp').textContent = `$${ticket.tp1.toFixed(2)}`;

      clearTimeout(this.alertBannerTimer);
      this.alertBannerTimer = setTimeout(() => this._hideActionAlert(), 18000);
    }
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
        <span id="srTfBadge" class="px-1.5 py-0.5 rounded bg-yellow-400/15 border border-yellow-400/35 text-[9px] font-black text-yellow-300 uppercase">5m</span>
        <span id="srCandleTimer" class="px-1.5 py-0.5 rounded bg-sky-500/20 border border-sky-400/35 text-[9px] font-black text-sky-300">--:--</span>
        <button id="srBtnMin" type="button" title="បង្រួម/ពង្រីក" class="w-5 h-5 rounded-md bg-white/10 hover:bg-white/20 text-gray-200 text-[11px] font-black flex items-center justify-center transition">−</button>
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
        <div class="space-y-1.5 min-w-0">
          <div id="srStatusCard" class="rounded-xl bg-black/50 border border-white/15 p-2 space-y-1.5">
            <div class="flex items-center justify-between gap-1.5">
              <div id="srDecision" class="text-[12.5px] font-black text-yellow-300 leading-tight">⏳ កំពុងវិភាគទីផ្សារ...</div>
              <span id="srPrepBadge" class="shrink-0 px-1.5 py-0.5 rounded-lg bg-white/10 text-[9px] font-black text-gray-200 tabular-nums">SYNC</span>
            </div>
            <div id="srWhenLine" class="text-[10px] font-bold text-cyan-300 tabular-nums leading-snug">⏱️ រង់ចាំទិន្នន័យផ្ទាល់...</div>
            <div id="srEtaLine" class="rounded-lg bg-sky-500/12 border border-sky-400/30 px-2 py-1 text-[9.5px] font-black text-sky-200 tabular-nums leading-snug">🕒 ប៉ាន់ស្មានពេលចូល៖ កំពុងគណនា...</div>

            <div id="srProofBar" class="grid grid-cols-4 gap-1 text-center text-[8.5px] font-black tabular-nums pt-0.5">
              <div id="srProofMtf" class="rounded-md bg-white/[.05] border border-white/10 py-0.5 text-gray-400">MTF --</div>
              <div id="srProofSmc" class="rounded-md bg-white/[.05] border border-white/10 py-0.5 text-gray-400">OB --</div>
              <div id="srProofFlow" class="rounded-md bg-white/[.05] border border-white/10 py-0.5 text-gray-400">Flow --</div>
              <div id="srProofRr" class="rounded-md bg-white/[.05] border border-white/10 py-0.5 text-gray-400">R:R --</div>
            </div>

            <div id="srStopLine" class="pt-1 border-t border-white/10 text-[9.5px] font-bold text-amber-200 leading-snug">🛑 ឈប់/កាត់ចេញ៖ --</div>
          </div>

          <div id="srReasonCard" class="rounded-xl bg-white/[.035] border border-white/10 p-2 space-y-1">
            <div id="srReasonTitle" class="text-[9.5px] font-black text-sky-300">📌 មូលហេតុស្នូល</div>
            <ul id="srReasonList" class="space-y-0.5 text-[10px] font-semibold text-gray-200 leading-snug"></ul>
          </div>
        </div>

        <div id="srTicketBox" class="rounded-xl bg-[#071020] border border-white/12 p-2 space-y-1.5 flex flex-col justify-between min-w-0">
          <div class="flex items-center justify-between gap-1 text-[9px] tabular-nums">
            <span id="srOrderType" class="px-1.5 py-0.5 rounded bg-sky-500/20 text-sky-300 font-black truncate">ORDER PLAN</span>
            <span id="srRrNet" class="font-black text-gray-200 truncate">R:R --</span>
          </div>

          <div class="grid grid-cols-2 gap-1.5 tabular-nums">
            <button type="button" data-sr-copy="entry" class="rounded-lg bg-yellow-400/10 hover:bg-yellow-400/20 border border-yellow-400/35 px-2 py-1 text-left active:scale-95 transition">
              <div id="srLblEntry" class="text-[8px] font-bold text-yellow-200/80">LIMIT / ENTRY</div>
              <div id="srValEntry" class="text-[11.5px] font-black text-yellow-300">--</div>
            </button>
            <button type="button" data-sr-copy="sl" class="rounded-lg bg-rose-500/12 hover:bg-rose-500/22 border border-rose-400/40 px-2 py-1 text-left active:scale-95 transition">
              <div class="text-[8px] font-bold text-rose-200/80">SL (ឈប់ខាត)</div>
              <div id="srValSl" class="text-[11.5px] font-black text-rose-300">--</div>
            </button>
            <button type="button" data-sr-copy="tp1" class="rounded-lg bg-emerald-500/12 hover:bg-emerald-500/22 border border-emerald-400/40 px-2 py-1 text-left active:scale-95 transition">
              <div class="text-[8px] font-bold text-emerald-200/80">TP 1 (កាត់ 60%)</div>
              <div id="srValTp1" class="text-[11.5px] font-black text-emerald-300">--</div>
            </button>
            <button type="button" data-sr-copy="tp2" class="rounded-lg bg-cyan-500/12 hover:bg-cyan-500/22 border border-cyan-400/35 px-2 py-1 text-left active:scale-95 transition">
              <div class="text-[8px] font-bold text-cyan-200/80">TP 2 (អតិបរមា)</div>
              <div id="srValTp2" class="text-[11.5px] font-black text-cyan-300">--</div>
            </button>
          </div>

          <div class="grid grid-cols-2 gap-1.5">
            <button id="srBtnCopyAll" type="button" class="py-1.5 px-2 rounded-lg bg-white/10 hover:bg-white/20 text-[9.5px] font-black text-white active:scale-95 transition">📋 Copy MT5</button>
            <button id="srBtnPlotChart" type="button" class="py-1.5 px-2 rounded-lg bg-yellow-400 hover:bg-yellow-300 text-[#070b13] text-[9.5px] font-black active:scale-95 transition">📌 ដាក់លើក្រាហ្វិក</button>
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
      lblEntry: $('srLblEntry'),
      valEntry: $('srValEntry'),
      valSl: $('srValSl'),
      valTp1: $('srValTp1'),
      valTp2: $('srValTp2'),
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
      if (!t || t.entry == null) return;
      const txt = `${t.orderType} ${t.entry.toFixed(2)} | SL ${t.sl.toFixed(2)} | TP1 ${t.tp1.toFixed(2)} | TP2 ${t.tp2.toFixed(2)}`;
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
      setPill(this.dom.proofMtf, mtfAl === 'MIXED' ? 'MTF ~' : `MTF ${mtfAl[0]}`, mtfAl === 'MIXED' ? 'mid' : 'ok');
      const smcBias = String(this.lastData?.smc?.bias || 'NEUTRAL').toUpperCase();
      setPill(this.dom.proofSmc, smcBias === 'NEUTRAL' ? 'OB ~' : (smcBias === 'BULLISH' ? 'OB ▲' : 'OB ▼'), smcBias === 'NEUTRAL' ? 'mid' : 'ok');
      setPill(this.dom.proofFlow, `B${this.depth.bidPct}%`, 'mid');
      setPill(this.dom.proofRr, 'R:R --', 'mid');
      return;
    }

    const mtfAl = String(this.lastData?.mtf?.aligned || 'MIXED').toUpperCase();
    const mtfOk = mtfAl === side || (b.pillars?.structure_smc?.[side.toLowerCase()] >= 24);
    const mtfBad = (side === 'BUY' && mtfAl === 'SELL') || (side === 'SELL' && mtfAl === 'BUY');
    setPill(this.dom.proofMtf, mtfOk ? 'MTF ✓' : (mtfBad ? 'MTF ✕' : 'MTF ~'), mtfOk ? 'ok' : (mtfBad ? 'bad' : 'mid'));

    const smcBias = String(this.lastData?.smc?.bias || 'NEUTRAL').toUpperCase();
    const smcOk = (side === 'BUY' && smcBias === 'BULLISH') || (side === 'SELL' && smcBias === 'BEARISH');
    const smcBad = (side === 'BUY' && smcBias === 'BEARISH') || (side === 'SELL' && smcBias === 'BULLISH');
    setPill(this.dom.proofSmc, smcOk ? 'OB ✓' : (smcBad ? 'OB ✕' : 'OB ~'), smcOk ? 'ok' : (smcBad ? 'bad' : 'mid'));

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
          ? `⚡ ជិតដល់ Limit ហើយ (~1–${tfMin} នាទី)! ${sideKm} $${targetPx.toFixed(2)} (សល់ $${dist.toFixed(2)})`
          : `🕒 ប៉ាន់ស្មាន ~${minLow}–${minHigh} នាទីទៀត • ចាំ${sideKm} Limit $${targetPx.toFixed(2)} (សល់ $${dist.toFixed(2)})`,
      };
    }

    const whyTxt = String((b?.reasons && b.reasons.join(' ')) || '');
    const nums = (whyTxt.match(/\$(\d{4}(?:\.\d+)?)/g) || [])
      .map((s) => Number(s.slice(1)))
      .filter((n) => Number.isFinite(n) && n > 1000);

    let buyTrig = null;
    let sellTrig = null;
    if (nums.length >= 2) {
      buyTrig = Math.max(nums[0], nums[1]);
      sellTrig = Math.min(nums[0], nums[1]);
    } else if (toNum(b?.preview_plan?.entry) !== null) {
      const pe = Number(b.preview_plan.entry);
      if (pe >= price) buyTrig = pe;
      else sellTrig = pe;
    }

    if (buyTrig !== null && price >= buyTrig) {
      const bookWarn = this.depth.askPct >= 58 ? ` • ប្រយ័ត្នលក់ទប់ ${this.depth.askPct}%` : '';
      return {
        near: true,
        side: 'BUY',
        levelPx: buyTrig,
        dist: 0,
        text: `🔥 បែកលើ $${buyTrig.toFixed(2)} ហើយ! ចាំបិទទៀន (${this.lastRemText}) បញ្ជាក់ BUY${bookWarn}`,
      };
    }
    if (sellTrig !== null && price <= sellTrig) {
      const bookWarn = this.depth.bidPct >= 58 ? ` • ប្រយ័ត្នទិញទប់ ${this.depth.bidPct}%` : '';
      return {
        near: true,
        side: 'SELL',
        levelPx: sellTrig,
        dist: 0,
        text: `🔥 បែកក្រោម $${sellTrig.toFixed(2)} ហើយ! ចាំបិទទៀន (${this.lastRemText}) បញ្ជាក់ SELL${bookWarn}`,
      };
    }

    const dBuy = (buyTrig !== null && buyTrig > price) ? (buyTrig - price) : Infinity;
    const dSell = (sellTrig !== null && price > sellTrig) ? (price - sellTrig) : Infinity;

    let dist = null;
    let side = null;
    let levelPx = null;
    if (dBuy <= dSell && Number.isFinite(dBuy)) {
      dist = dBuy;
      side = 'BUY';
      levelPx = buyTrig;
    } else if (Number.isFinite(dSell)) {
      dist = dSell;
      side = 'SELL';
      levelPx = sellTrig;
    }

    if (dist === null) {
      return {
        near: false,
        side: null,
        levelPx: null,
        dist: null,
        text: `🕒 ប៉ាន់ស្មាន៖ រង់ចាំ ~${tfMin}–${tfMin * 2} នាទីទៀត (បិទទៀន ${this.lastRemText})`,
      };
    }

    const barsEst = Math.max(1, Math.min(6, Math.ceil(dist / speedPerBar)));
    const minLow = Math.max(1, Math.round((barsEst - 1) * tfMin + Math.ceil(this.lastRemSec / 60)));
    const minHigh = Math.max(minLow + tfMin, barsEst * tfMin + tfMin);
    const sideKm = side === 'BUY' ? 'ទិញ (BUY)' : 'លក់ (SELL)';
    const near = dist <= Math.max(1.8, atr * 0.85);

    return {
      near,
      side,
      levelPx,
      dist,
      text: near
        ? `⚡ ជិតដល់ហើយ (~1–${tfMin} នាទី)! កៀក${sideKm} $${levelPx.toFixed(2)} (សល់ $${dist.toFixed(2)})`
        : `🕒 ប៉ាន់ស្មាន ~${minLow}–${minHigh} នាទីទៀត • កៀក${sideKm} $${levelPx.toFixed(2)} (សល់ $${dist.toFixed(2)})`,
    };
  }

  setMinimized(flag) {
    this.minimized = Boolean(flag);
    if (this.scrollBody) this.scrollBody.classList.toggle('hidden', this.minimized);
    if (this.resizeEl) this.resizeEl.classList.toggle('hidden', this.minimized);
    if (this.dom.miniDecision) this.dom.miniDecision.classList.toggle('hidden', !this.minimized);
    if (this.dom.btnMin) this.dom.btnMin.textContent = this.minimized ? '+' : '−';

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
        ? Math.min(520, Math.max(430, vw - 44))
        : Math.min(320, Math.max(264, vw - 20));
      this.el.style.width = `${Math.round(targetW)}px`;
    }

    const maxBodyH = Math.max(150, vh - 54);
    this.el.style.maxHeight = `${Math.max(190, vh - 12)}px`;
    if (this.scrollBody) this.scrollBody.style.maxHeight = `${maxBodyH}px`;

    if (resetPos && !this.userMoved) {
      const w = parseFloat(this.el.style.width) || 312;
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
    let resizing = false, pointerId = null, startX = 0, startW = 300;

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
      const maxW = Math.min(560, Math.max(260, vw - r.left - 8));
      const nextW = Math.max(250, Math.min(maxW, startW + (e.clientX - startX)));
      el.style.width = `${Math.round(nextW)}px`;
      const ticketHidden = this.dom.ticketBox?.classList.contains('hidden');
      if (this.dom.mainGrid) {
        this.dom.mainGrid.className = (nextW >= 430 && !ticketHidden)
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
        const old = el.textContent;
        el.textContent = '✓ បាន Copy!';
        setTimeout(() => { el.textContent = old; }, 900);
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

  _computeTargets(plan, side) {
    if (!plan) return null;
    const entry = toNum(plan.entry);
    const sl = toNum(plan.sl);
    const rawTp1 = toNum(plan.tp ?? plan.tp1);
    if (entry === null || sl === null || rawTp1 === null) return null;

    const risk = Math.max(1.2, Math.abs(entry - sl));
    const atr = Math.max(0.8, toNum(this.lastData?.atr) ?? 2.0);
    const ema20 = toNum(this.lastData?.ema20) ?? entry;
    const price = this.lastPrice ?? toNum(this.lastData?.price) ?? entry;
    const smc = this.lastData?.smc || {};
    const tp2 = toNum(plan.tp2) ?? (side === 'BUY' ? entry + risk * 2.5 : entry - risk * 2.5);

    if (side === 'BUY') {
      const be = entry + risk * 0.9;
      const bearObs = (smc.supply_blocks || []).filter((x) => String(x.label || 'OB').toUpperCase() === 'OB' && toNum(x.bottom) > entry + risk * 0.9);
      const nearestBear = bearObs.length ? Math.min(...bearObs.map((x) => Number(x.bottom))) : null;
      const tp1 = (nearestBear && nearestBear < rawTp1) ? (nearestBear - 0.35) : rawTp1;
      const trail = Math.max(ema20 - atr * 0.45, price - atr * 1.15);
      return { entry: +entry.toFixed(2), sl: +sl.toFixed(2), tp1: +tp1.toFixed(2), tp2: +tp2.toFixed(2), be: +be.toFixed(2), trail: +trail.toFixed(2) };
    }

    const be = entry - risk * 0.9;
    const bullObs = (smc.demand_blocks || []).filter((x) => String(x.label || 'OB').toUpperCase() === 'OB' && toNum(x.top) < entry - risk * 0.9);
    const nearestBull = bullObs.length ? Math.max(...bullObs.map((x) => Number(x.top))) : null;
    const tp1 = (nearestBull && nearestBull > rawTp1) ? (nearestBull + 0.35) : rawTp1;
    const trail = Math.min(ema20 + atr * 0.45, price + atr * 1.15);
    return { entry: +entry.toFixed(2), sl: +sl.toFixed(2), tp1: +tp1.toFixed(2), tp2: +tp2.toFixed(2), be: +be.toFixed(2), trail: +trail.toFixed(2) };
  }

  /**
   * លុប Zombie Plan ភ្លាមៗពេលខួរក្បាលប្តូរទៅ WAIT ឬ BLOCKED (មិនបង្កកសញ្ញាចាស់ងាប់ទុកបញ្ឆោតភ្នែកទេ!)
   */
  _syncFrozenPlan(b, price) {
    const bucket = this._getCurrentCandleBucket();
    const isDanger = Boolean(b?.is_danger || b?.status === 'BLOCKED');
    const serverApproved = Boolean(
      !isDanger &&
      b?.can_trade &&
      (b.side === 'BUY' || b.side === 'SELL') &&
      b.plan &&
      toNum(b.plan.entry) !== null &&
      toNum(b.plan.sl) !== null
    );

    // បើខួរក្បាលលែងអនុម័ត (WAIT ឬ BLOCKED) -> លុបផែនការចាស់ចោលភ្លាម 100%!
    if (!serverApproved) {
      this.frozenPlan = null;
      return null;
    }

    // បើនៅក្នុងទៀនដដែល និងខួរក្បាលនៅតែអនុម័តទិសដដែល -> រក្សាលេខ Entry/SL/TP ដើមឱ្យមានលំនឹង
    if (this.frozenPlan && this.frozenPlan.tf === this.lastInterval) {
      const fp = this.frozenPlan;
      const slBroken = fp.side === 'BUY' ? (price <= fp.sl) : (price >= fp.sl);
      const sameCandle = fp.bucket === bucket;
      const sameSide = b.side === fp.side;

      if (!slBroken && sameCandle && sameSide) {
        return fp;
      }
      this.frozenPlan = null;
    }

    const tg = this._computeTargets(b.plan, b.side);
    if (!tg) return null;

    const now = Date.now();
    this.frozenPlan = {
      bucket,
      tf: this.lastInterval,
      side: b.side,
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
      this.dom.whenLine.textContent = remWin > 0
        ? `🔥 ត្រៀមចុច ${this.frozenPlan.side}! វិនាទីចូលល្អនៅសល់ ${remWin} វិនាទី (ទៀន ${this.lastRemText})`
        : `✅ ក្នុងតំបន់ចូល ${this.frozenPlan.side} • បិទទៀន ${this.lastInterval} (${this.lastRemText})`;
    } else if (this.lockedState === 'WAIT') {
      this.dom.whenLine.textContent = this.lastWaitEta?.near
        ? `⚡ ត្រៀមខ្លួន! បិទទៀន ${this.lastInterval} ក្នុង ${this.lastRemText} (កៀកបំបែកទិស)`
        : `⏱️ រង់ចាំបិទទៀន ${this.lastInterval} (${this.lastRemText}) បញ្ជាក់ទិសច្បាស់`;
    }
  }

  _updateWeekendTimer() {
    if (this.dom.candleTimer) {
      this.dom.candleTimer.textContent = 'ផ្សារបិទ';
      this.dom.candleTimer.className = 'px-1.5 py-0.5 rounded bg-rose-500/25 border border-rose-400/45 text-[9px] font-black text-rose-200';
    }
    if (this.dom.whenLine) {
      this.dom.whenLine.textContent = `⏳ នៅសល់ ${getTimeUntilMarketOpenKm()} ទៀតផ្សារបើក (ច័ន្ទ 05:00 ព្រឹក)`;
    }
  }

  _renderWeekendStandby() {
    const px = this.lastPrice ?? toNum(this.lastData?.price);
    const pxTxt = px ? `$${px.toFixed(2)}` : '--';

    this.dom.statusCard.className = 'rounded-xl bg-amber-500/12 border border-amber-400/45 p-2 space-y-1.5';
    this.dom.decision.className = 'text-[12px] font-black text-amber-300';
    this.dom.decision.textContent = '⏸️ ទីផ្សារបិទចុងសប្តាហ៍';
    if (this.dom.miniDecision) this.dom.miniDecision.textContent = '⏸️ ផ្សារបិទ';
    this.dom.prepBadge.className = 'shrink-0 px-1.5 py-0.5 rounded-lg bg-rose-500/20 text-[9px] font-black text-rose-300';
    this.dom.prepBadge.textContent = 'CLOSED';
    if (this.dom.etaLine) {
      this.dom.etaLine.textContent = '🕒 បើកវិញថ្ងៃច័ន្ទ ម៉ោង 05:00 ព្រឹក (ម៉ោងកម្ពុជា)';
      this.dom.etaLine.className = 'rounded-lg bg-amber-500/15 border border-amber-400/35 px-2 py-1 text-[9.5px] font-black text-amber-200 tabular-nums leading-snug';
    }
    this._updateProofStrip(null, null, 0);
    this.dom.stopLine.textContent = `📌 តម្លៃបិទថ្ងៃសុក្រ៖ ${pxTxt} • ផ្អាកការដាក់ Order`;
    this.dom.ticketBox.classList.add('hidden');
    this.currentTicket = null;
    this.dom.reasonTitle.textContent = '⏳ ផែនការត្រៀមថ្ងៃច័ន្ទ';
    this.dom.reasonList.innerHTML = `
      <li>• ផ្សារបើកវិញម៉ោង <b>05:00 ព្រឹក</b> — ប្រយ័ត្ន Spread រីកម៉ោង 05:00–06:30។</li>
      <li>• ម៉ោងចំណេញធំ៖ <b>14:00–17:30 (London)</b> & <b>19:20–23:00 (NY)</b>។</li>
    `;
    this.dom.bookLine.textContent = 'Book: CLOSED';
    this.dom.bestTf.textContent = 'រង់ចាំផ្សារបើក';
    this._updateWeekendTimer();
  }

  _buildProfitReasons(side, b, planRr) {
    const out = [];
    const sess = getCambodiaSessionTag();
    if (b?.mtf_aligned || b?.score_breakdown?.mtf_ok) {
      out.push(`ទិសដៅ MTF ធំស្របទិស <b>${side}</b> + តំបន់ OB ស្ថាប័នគាំទ្រ`);
    } else if (b?.reasons?.[0]) {
      out.push(escHtml(b.reasons[0]));
    }
    const bookWin = side === 'BUY' ? this.depth.bidPct >= 54 : this.depth.askPct >= 54;
    if (bookWin) {
      const pct = side === 'BUY' ? this.depth.bidPct : this.depth.askPct;
      out.push(`Order Book <b>${side === 'BUY' ? 'ទិញ' : 'លក់'}ឈ្នះ ${pct}%</b> + R:R <b>${planRr.toFixed(1)}:1</b>`);
    } else {
      out.push(`ប្រៀបចំណេញ <b>R:R ${planRr.toFixed(1)}:1</b> • ${sess.isGolden ? '<b class="text-amber-300">' + sess.label + '</b>' : sess.label}`);
    }
    return out.slice(0, 2);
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
      this.dom.decision.textContent = '⏳ កំពុងភ្ជាប់ទិន្នន័យ...';
      this.dom.ticketBox.classList.add('hidden');
      return;
    }

    const now = Date.now();
    const atr = Math.max(0.8, toNum(this.lastData?.atr) ?? 2.0);
    const isDanger = Boolean(b.is_danger || b.status === 'BLOCKED');
    const fp = this._syncFrozenPlan(b, price);

    let nextMode = 'WAIT';
    let showTicket = false;
    let displayEntry = fp?.entry ?? null;
    let progPct = 0;
    let liveRr = 0;
    let distAbs = 0;
    let entryWin = Math.max(0.85, Math.min(1.50, atr * 0.35));

    if (isDanger) {
      nextMode = 'BLOCKED';
      showTicket = false;
    } else if (!fp) {
      nextMode = 'WAIT';
      showTicket = false;
    } else {
      const favMove = fp.side === 'BUY' ? (price - fp.entry) : (fp.entry - price);
      const tpDist = Math.max(0.5, Math.abs(fp.tp1 - fp.entry));
      progPct = (favMove / tpDist) * 100;
      distAbs = Math.abs(price - fp.entry);

      const liveRew = fp.side === 'BUY' ? (fp.tp1 - price) : (price - fp.tp1);
      const liveRisk = fp.side === 'BUY' ? (price - fp.sl) : (fp.sl - price);
      liveRr = (liveRew > 0 && liveRisk > 0) ? (liveRew / liveRisk) : 0;

      // ហួស 38% នៃផ្លូវ TP1 ហើយ -> ហាមដេញចូលដាច់ខាត (បង្ហាញប្រអប់ក្រហម មិនដាក់ពណ៌បៃតងបញ្ឆោតទេ!)
      if (progPct >= 38) {
        nextMode = 'LATE';
        showTicket = false;
      } else if (distAbs <= entryWin && liveRr >= 1.40) {
        nextMode = 'ENTER';
        displayEntry = Number(price.toFixed(2));
        showTicket = true;
      } else {
        nextMode = 'LIMIT';
        displayEntry = fp.entry;
        showTicket = true;
      }
    }

    // ផ្លាស់ប្តូរភ្លាមៗពេល BLOCKED / WAIT / LATE ដើម្បីការពារដើមទុន • ចាក់សោរ 18s តែរវាង ENTER ↔ LIMIT
    const urgentChange = isDanger || nextMode === 'BLOCKED' || nextMode === 'WAIT' || nextMode === 'LATE' || forceUnlock || !this.lockedState;
    const holdExpired = (now - this.lockedAtTs) >= STATE_MIN_HOLD_MS;
    if (!urgentChange && !holdExpired && nextMode !== this.lockedState) {
      return;
    }

    if (nextMode !== this.lockedState) {
      this.lockedState = nextMode;
      this.lockedAtTs = now;
    }

    let orderType = '';
    let decisionTxt = '';
    let miniTxt = '';
    let whenTxt = '';
    let etaTxt = '';
    let etaCls = 'rounded-lg bg-sky-500/12 border border-sky-400/30 px-2 py-1 text-[9.5px] font-black text-sky-200 tabular-nums leading-snug';
    let stopTxt = '🛑 មិនទាន់មានជើងត្រូវចូល — រក្សាដើមទុនឱ្យមានសុវត្ថិភាព';
    let badgeTxt = 'SYNC';
    let cardCls = 'rounded-xl bg-black/50 border border-white/15 p-2 space-y-1.5';
    let decCls = 'text-[12px] font-black text-sky-300';
    let badgeCls = 'shrink-0 px-1.5 py-0.5 rounded-lg bg-white/10 text-[9px] font-black text-gray-200 tabular-nums';
    let reasonTitle = '⏳ មូលហេតុរង់ចាំ';
    let reasons = [];
    let proofSide = fp?.side || null;
    let proofRr = 0;

    if (nextMode === 'BLOCKED') {
      const tfMin = Math.max(1, Math.round(((TF_SECONDS && TF_SECONDS[this.lastInterval]) || 300) / 60));
      decisionTxt = '⛔ ហាមចូល — ការពារអន្ទាក់ទីផ្សារ';
      miniTxt = '⛔ ហាមចូល';
      whenTxt = `⏱️ រង់ចាំបិទទៀន ${this.lastInterval} (${this.lastRemText}) ផុតអន្ទាក់`;
      etaTxt = `🕒 ប៉ាន់ស្មានជុំថ្មី៖ ~${tfMin}–${tfMin * 3} នាទីទៀត`;
      etaCls = 'rounded-lg bg-rose-500/15 border border-rose-400/35 px-2 py-1 text-[9.5px] font-black text-rose-200 tabular-nums leading-snug';
      badgeTxt = 'BLOCKED';
      cardCls = 'rounded-xl bg-rose-950/65 border-2 border-rose-500/75 p-2 space-y-1.5';
      decCls = 'text-[12px] font-black text-rose-300';
      badgeCls = 'shrink-0 px-1.5 py-0.5 rounded-lg bg-rose-500/30 text-[9px] font-black text-rose-100';
      reasonTitle = '❌ មូលហេតុមិនចូលភ្លាម';
      reasons = (b.reasons?.length ? b.reasons.slice(0, 2) : ['ទីផ្សារបញ្ច្រាសរចនាសម្ព័ន្ធ ឬមានហានិភ័យ']).map((r) => escHtml(r));
    } else if (nextMode === 'LATE') {
      const tfMin = Math.max(1, Math.round(((TF_SECONDS && TF_SECONDS[this.lastInterval]) || 300) / 60));
      decisionTxt = `🚫 ហួសចំណុចចូល ${fp.side} (${Math.round(progPct)}%) — ហាមដេញ!`;
      miniTxt = `🚫 ហួស ${Math.round(progPct)}%`;
      whenTxt = `⏱️ តម្លៃរត់ឆ្ងាយពីចំណុចដើម $${fp.entry.toFixed(2)} ហើយ — ចាំជុំថ្មី (${this.lastRemText})`;
      etaTxt = `🕒 ប៉ាន់ស្មានជុំថ្មី៖ ~${tfMin}–${tfMin * 2} នាទីទៀត (កុំដេញពាក់កណ្តាលផ្លូវ)`;
      etaCls = 'rounded-lg bg-rose-500/15 border border-rose-400/40 px-2 py-1 text-[9.5px] font-black text-rose-200 tabular-nums leading-snug';
      stopTxt = `🛑 បើមានជើងចាស់៖ ឈប់បើបិទ${fp.side === 'BUY' ? 'ក្រោម' : 'លើ'} $${fp.sl.toFixed(2)}`;
      badgeTxt = `${Math.round(progPct)}% ហួស`;
      cardCls = 'rounded-xl bg-rose-950/65 border-2 border-rose-500/75 p-2 space-y-1.5';
      decCls = 'text-[11.5px] font-black text-rose-300';
      badgeCls = 'shrink-0 px-1.5 py-0.5 rounded-lg bg-rose-500/35 text-[9px] font-black text-rose-100';
      reasonTitle = '❌ មូលហេតុបិទមិនឱ្យចូល';
      reasons = [
        `តម្លៃរត់បាន <b>${Math.round(progPct)}%</b> នៃ TP1 ហើយ — បើចូលឥឡូវ R:R សល់តែ <b>${liveRr.toFixed(2)}:1</b> (ខាតប្រៀប)`,
        `រក្សាដើមទុនរង់ចាំទៀន ${this.lastInterval} ថ្មី ល្អជាងដេញចូលនាំខាត`,
      ];
    } else if (nextMode === 'WAIT') {
      const eta = this._computeEntryEta(price, atr, b);
      this.lastWaitEta = eta;
      etaTxt = eta.text;
      if (eta.near) {
        etaCls = 'rounded-lg bg-amber-500/20 border border-amber-400/50 px-2 py-1 text-[9.5px] font-black text-amber-200 tabular-nums leading-snug animate-pulse';
      }
      const waitWhy = b.reasons?.[0] || b.action_km || 'លក្ខខណ្ឌ MTF + OB + Flow មិនទាន់ស្របគ្នា ១០០%';
      decisionTxt = eta.near
        ? `⚡ ជិតមានសញ្ញា${eta.side === 'BUY' ? 'ទិញ (BUY)' : 'លក់ (SELL)'} — ត្រៀមខ្លួន!`
        : '⏳ រង់ចាំ (WAIT) — កុំទាន់ចូល';
      miniTxt = eta.near ? `⚡ ត្រៀម ${eta.side}` : '⏳ រង់ចាំ';
      whenTxt = eta.near
        ? `⚡ ត្រៀមខ្លួន! បិទទៀន ${this.lastInterval} ក្នុង ${this.lastRemText} (សារនឹងលោតប្រាប់ភ្លាម)`
        : `⏱️ រង់ចាំបិទទៀន ${this.lastInterval} (${this.lastRemText}) បញ្ជាក់ទិសច្បាស់`;
      badgeTxt = eta.near ? '⚡ ត្រៀម' : 'WAIT';
      cardCls = eta.near
        ? 'rounded-xl bg-amber-950/45 border-2 border-amber-400/60 p-2 space-y-1.5'
        : 'rounded-xl bg-black/55 border border-sky-400/35 p-2 space-y-1.5';
      decCls = eta.near ? 'text-[12px] font-black text-amber-300' : 'text-[12px] font-black text-sky-300';
      badgeCls = eta.near
        ? 'shrink-0 px-1.5 py-0.5 rounded-lg bg-amber-400 text-[#070b13] text-[9px] font-black'
        : 'shrink-0 px-1.5 py-0.5 rounded-lg bg-sky-500/20 text-[9px] font-black text-sky-200';
      reasonTitle = '❌ មូលហេតុមិនទាន់ចូល';
      reasons = [
        escHtml(waitWhy),
        'ពេលបំបែកត្រូវលក្ខខណ្ឌ ប្រព័ន្ធនឹងលោតសារប្រាប់ច្បាស់ភ្លាមថាត្រូវ <b>ទិញ ឬ លក់</b>',
      ];
    } else if (nextMode === 'ENTER') {
      const isBuy = fp.side === 'BUY';
      const remWin = Math.max(0, Math.ceil((fp.windowEndsAt - now) / 1000));
      proofRr = liveRr;
      orderType = `${fp.side} MARKET`;
      decisionTxt = isBuy ? `🟢 ចូល BUY ឥឡូវ (${fp.grade} • ${fp.conf}%)` : `🔴 ចូល SELL ឥឡូវ (${fp.grade} • ${fp.conf}%)`;
      miniTxt = `${isBuy ? '🟢 BUY' : '🔴 SELL'} $${displayEntry.toFixed(1)}`;
      whenTxt = remWin > 0
        ? `🔥 ត្រៀមចុច ${fp.side}! វិនាទីចូលល្អនៅសល់ ${remWin} វិនាទី (ទៀន ${this.lastRemText})`
        : `✅ ក្នុងតំបន់ចូលល្អ • បិទទៀន ${this.lastRemText}`;
      etaTxt = `🟢 ដល់ចំណុចចូលហើយ! ចូល ${isBuy ? 'ទិញ (BUY)' : 'លក់ (SELL)'} @ $${displayEntry.toFixed(2)} (R:R ពិត ${liveRr.toFixed(1)}:1)`;
      etaCls = isBuy
        ? 'rounded-lg bg-emerald-500/22 border border-emerald-400/60 px-2 py-1 text-[9.5px] font-black text-emerald-200 tabular-nums leading-snug'
        : 'rounded-lg bg-rose-500/22 border border-rose-400/60 px-2 py-1 text-[9.5px] font-black text-rose-200 tabular-nums leading-snug';
      stopTxt = `🛑 ឈប់ខាត៖ $${fp.sl.toFixed(2)} • ដល់ $${fp.be.toFixed(2)} រំកិល SL ស្មើដើម`;
      badgeTxt = remWin > 0 ? `ចូល ${remWin}s` : 'ចូលបាន';
      cardCls = isBuy
        ? 'rounded-xl bg-emerald-950/60 border-2 border-emerald-400/80 p-2 space-y-1.5'
        : 'rounded-xl bg-rose-950/60 border-2 border-rose-400/80 p-2 space-y-1.5';
      decCls = isBuy ? 'text-[12.5px] font-black text-emerald-300' : 'text-[12.5px] font-black text-rose-300';
      badgeCls = isBuy
        ? 'shrink-0 px-1.5 py-0.5 rounded-lg bg-emerald-400 text-[#070b13] text-[9px] font-black animate-pulse'
        : 'shrink-0 px-1.5 py-0.5 rounded-lg bg-rose-500 text-white text-[9px] font-black animate-pulse';
      reasonTitle = '✅ មូលហេតុដែលមានប្រៀបចំណេញ';
      reasons = this._buildProfitReasons(fp.side, b, liveRr);
    } else {
      const eta = this._computeEntryEta(price, atr, b, fp.entry, fp.side);
      const planRr = Math.abs(fp.tp1 - fp.entry) / Math.max(0.5, Math.abs(fp.entry - fp.sl));
      proofRr = planRr;
      orderType = `${fp.side} LIMIT`;
      decisionTxt = `🟡 ដាក់ ${fp.side} LIMIT $${fp.entry.toFixed(2)} (${fp.grade})`;
      miniTxt = `🟡 ${fp.side} $${fp.entry.toFixed(1)}`;
      whenTxt = `⏱️ តម្លៃផ្សារ $${price.toFixed(2)} — ដាក់ Limit ចាំថយមក $${fp.entry.toFixed(2)} (សល់ $${distAbs.toFixed(2)})`;
      etaTxt = eta.text;
      etaCls = 'rounded-lg bg-amber-500/18 border border-amber-400/45 px-2 py-1 text-[9.5px] font-black text-amber-200 tabular-nums leading-snug';
      stopTxt = `🛑 ឈប់ខាត៖ $${fp.sl.toFixed(2)} • ដល់ $${fp.be.toFixed(2)} រំកិល SL ស្មើដើម`;
      badgeTxt = 'LIMIT';
      cardCls = 'rounded-xl bg-amber-950/50 border-2 border-amber-400/70 p-2 space-y-1.5';
      decCls = 'text-[11.5px] font-black text-amber-300';
      badgeCls = 'shrink-0 px-1.5 py-0.5 rounded-lg bg-amber-400 text-[#070b13] text-[9px] font-black';
      reasonTitle = '✅ ហេតុអ្វីដាក់ Limit ចាំ (មិនដេញ Market)';
      reasons = [
        `ដាក់ <b>${fp.side} Limit @ $${fp.entry.toFixed(2)}</b> ដើម្បីបានប្រៀប <b>R:R ${planRr.toFixed(1)}:1</b> (កាត់បន្ថយ SL)`,
        ...this._buildProfitReasons(fp.side, b, planRr).slice(0, 1),
      ];
    }

    this.dom.statusCard.className = cardCls;
    this.dom.decision.className = decCls;
    this.dom.decision.textContent = decisionTxt;
    if (this.dom.miniDecision) this.dom.miniDecision.textContent = miniTxt;
    this.dom.prepBadge.className = badgeCls;
    this.dom.prepBadge.textContent = badgeTxt;
    this.dom.whenLine.textContent = whenTxt;
    if (this.dom.etaLine) {
      this.dom.etaLine.textContent = etaTxt;
      this.dom.etaLine.className = etaCls;
    }
    this._updateProofStrip(proofSide, b, proofRr);
    this.dom.stopLine.textContent = stopTxt;

    if (showTicket && fp && displayEntry !== null) {
      this.dom.ticketBox.classList.remove('hidden');
      const costPips = (Math.max(0, directFeed.getSpread()) * 10.0) + COMM_PIPS;
      const mult = this.auditLot * 10.0;
      const planRew = Math.abs(fp.tp1 - displayEntry);
      const planRisk = Math.max(0.5, Math.abs(displayEntry - fp.sl));
      const planRr = planRew / planRisk;
      const netWin = Math.max(0, ((planRew * 10) - costPips) * mult);
      const netLoss = Math.max(0.1, ((planRisk * 10) + costPips) * mult);

      this.currentTicket = {
        side: fp.side,
        orderType,
        entry: displayEntry,
        sl: fp.sl,
        tp1: fp.tp1,
        tp2: fp.tp2,
      };

      this.dom.orderType.textContent = orderType;
      this.dom.orderType.className = fp.side === 'BUY'
        ? 'px-1.5 py-0.5 rounded bg-emerald-500/20 text-emerald-300 font-black truncate'
        : 'px-1.5 py-0.5 rounded bg-rose-500/20 text-rose-300 font-black truncate';
      this.dom.rrNet.textContent = `+$${netWin.toFixed(1)} / -$${netLoss.toFixed(1)} (${planRr.toFixed(1)}:1)`;
      this.dom.rrNet.className = planRr >= 1.5 ? 'font-black text-emerald-300 truncate' : 'font-black text-amber-300 truncate';

      this.dom.lblEntry.textContent = nextMode === 'ENTER' ? `ENTRY (${fp.side})` : `${fp.side} LIMIT`;
      this.dom.valEntry.textContent = `$${displayEntry.toFixed(2)}`;
      this.dom.valSl.textContent = `$${fp.sl.toFixed(2)}`;
      this.dom.valTp1.textContent = `$${fp.tp1.toFixed(2)}`;
      this.dom.valTp2.textContent = `$${fp.tp2.toFixed(2)}`;

      const alertBucketKey = `${fp.bucket}|${this.lastInterval}|${fp.side}|${nextMode}`;
      if (nextMode === 'ENTER' || (nextMode === 'LIMIT' && distAbs <= Math.max(4.5, atr * 1.8))) {
        this._fireTradeAlert({
          bucketKey: alertBucketKey,
          mode: nextMode,
          side: fp.side,
          ticket: this.currentTicket,
          subtitle: nextMode === 'ENTER'
            ? `R:R ពិត ${planRr.toFixed(1)}:1 • ដាក់ SL $${fp.sl.toFixed(2)} ដាច់ខាត`
            : `ដាក់ ${fp.side} Limit ចាំនៅ $${fp.entry.toFixed(2)} (កុំដេញតម្លៃ)`,
        });
      }
    } else {
      this.dom.ticketBox.classList.add('hidden');
      this.currentTicket = null;
    }

    this.dom.reasonTitle.textContent = reasonTitle;
    this.dom.reasonTitle.className = reasonTitle.startsWith('✅')
      ? 'text-[9.5px] font-black text-emerald-300'
      : 'text-[9.5px] font-black text-rose-300';
    this.dom.reasonList.innerHTML = reasons.map((r) => `<li>• ${r}</li>`).join('');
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
        tag = `B•${grade}`;
      } else if (side === 'SELL') {
        cls = 'bg-rose-500/20 border-rose-400/50 text-rose-200';
        tag = `S•${grade}`;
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