import { bus } from '../core/eventBus.js';
import { $, escHtml, toNum } from '../core/utils.js';
import { directFeed } from '../services/directFeed.js';
import { tpslTracker } from './tpslTracker.js';

const CENT_TIER_KEY = 'tp_expert_cent_tier_v2';
const MIN_EXPERT_SCORE = 65; // ហាមបង្ហាញតារាងចូលផ្សារដាច់ខាត បើពិន្ទុរួមក្រោម 65%

const EXP_SVG = {
  grip: '<circle cx="9" cy="5" r="1"/><circle cx="9" cy="12" r="1"/><circle cx="9" cy="19" r="1"/><circle cx="15" cy="5" r="1"/><circle cx="15" cy="12" r="1"/><circle cx="15" cy="19" r="1"/>',
  x: '<line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/>',
  minus: '<line x1="5" y1="12" x2="19" y2="12"/>',
  plus: '<line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/>',
  'shield-alert': '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/>',
  'shield-check': '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="m9 12 2 2 4-4"/>',
  target: '<circle cx="12" cy="12" r="10"/><circle cx="12" cy="12" r="6"/><circle cx="12" cy="12" r="2"/>',
  clock: '<circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/>',
  'trending-up': '<polyline points="23 6 13.5 15.5 8.5 10.5 1 18"/><polyline points="17 6 23 6 23 12"/>',
  'trending-down': '<polyline points="23 18 13.5 8.5 8.5 13.5 1 6"/><polyline points="17 18 23 18 23 12"/>',
  check: '<polyline points="20 6 9 17 4 12"/>',
  copy: '<rect x="9" y="9" width="13" height="13" rx="2" ry="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>',
  lock: '<rect x="3" y="11" width="18" height="11" rx="2" ry="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>',
  unlock: '<rect x="3" y="11" width="18" height="11" rx="2" ry="2"/><path d="M7 11V7a5 5 0 0 1 9.9-1"/>',
  'map-pin': '<path d="M21 10c0 7-9 13-9 13s-9-6-9-13a9 9 0 0 1 18 0z"/><circle cx="12" cy="10" r="3"/>',
  activity: '<polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/>',
  globe: '<circle cx="12" cy="12" r="10"/><line x1="2" y1="12" x2="22" y2="12"/><path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/>',
  wallet: '<path d="M21 12V7H5a2 2 0 0 1 0-4h14v4"/><path d="M3 5v14a2 2 0 0 0 2 2h16v-5"/><path d="M18 12a2 2 0 0 0 0 4h4v-4Z"/>',
  refresh: '<polyline points="23 4 23 10 17 10"/><polyline points="1 20 1 14 7 14"/><path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0 0 20.49 15"/>',
};

function eIcon(name, cls = 'w-3.5 h-3.5') {
  const path = EXP_SVG[name] || EXP_SVG.activity;
  return `<svg class="${cls} inline-block shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${path}</svg>`;
}

class ExpertAnalystModal {
  constructor() {
    this.el = null;
    this.visible = false;
    this.minimized = false;
    this.userMoved = false;
    this._rescanning = false;
    this.selectedTier = this._loadTier();
    this.lastData = null;
    this.lastPlan = null;
    this.lastDeck = null;
    this.lastFusion = null;
    this.lastInterval = '1h';
    this.livePrice = 0;
    this.liveBid = 0;
    this.liveAsk = 0;
    this.liveSpread = 0.25;
    this._tickRaf = null;
    this._pendingPx = null;
  }

  _loadTier() {
    try {
      const saved = localStorage.getItem(CENT_TIER_KEY);
      if (saved === 'usd_10' || saved === 'usd_20' || saved === 'usd_50') return saved;
    } catch {}
    return 'usd_20';
  }

  _saveTier(tierKey) {
    this.selectedTier = tierKey;
    try { localStorage.setItem(CENT_TIER_KEY, tierKey); } catch {}
    this._syncTierBtns();
    if (this.lastDeck) this._renderCentSizing(this.lastDeck);
  }

  init() {
    this._mountShell();
    this._bindTriggerButtons();
    this._bindEvents();
    this._initDrag();
    this.setVisible(false);
  }

  _mountShell() {
    const existing = $('expertAnalystModal') || $('expertModal');
    if (existing) {
      this.el = existing;
      if (this.el.parentElement !== document.body) document.body.appendChild(this.el);
    } else {
      const div = document.createElement('div');
      div.id = 'expertAnalystModal';
      document.body.appendChild(div);
      this.el = div;
    }

    this.el.className = 'hidden fixed z-[9998] w-[min(395px,calc(100vw-16px))] max-h-[calc(100vh-24px)] rounded-2xl bg-[#09061a]/96 backdrop-blur-2xl border border-violet-400/40 shadow-[0_24px_64px_rgba(0,0,0,.85)] overflow-hidden flex flex-col select-none';
    this.el.style.right = '14px';
    this.el.style.top = '72px';

    this.el.innerHTML = `
      <!-- 1. Draggable Header -->
      <div id="expDragBar" class="flex items-center justify-between gap-2 px-3 py-2.5 bg-gradient-to-r from-[#181038] via-[#120c2c] to-[#0c0820] border-b border-violet-400/25 cursor-grab active:cursor-grabbing" style="touch-action:none;">
        <div class="flex items-center gap-1.5 min-w-0">
          <span class="text-slate-500 shrink-0">${eIcon('grip', 'w-3.5 h-3.5')}</span>
          <span id="expHeadDot" class="w-2.5 h-2.5 rounded-full bg-amber-400 shrink-0"></span>
          <div class="min-w-0">
            <div class="text-xs font-black text-amber-300 truncate">អ្នកជំនាញវិភាគកម្រិតខ្ពស់ (<span id="expTfLabel">1H</span>)</div>
            <div class="text-[9px] text-slate-400 truncate">Master Fusion V3 | ICT/SMC &amp; News Shield</div>
          </div>
        </div>
        <div class="flex items-center gap-1 shrink-0 tabular-nums">
          <span id="expCandleTimer" class="px-1.5 py-0.5 rounded bg-sky-500/20 border border-sky-400/35 text-[9px] font-black text-sky-300">--:--</span>
          <button id="expBtnRescan" type="button" title="វិភាគទិន្នន័យផ្សារថ្មីភ្លាមៗ (Rescan)" class="w-6 h-6 rounded-lg bg-emerald-500/20 hover:bg-emerald-500/35 border border-emerald-400/40 text-emerald-200 flex items-center justify-center active:scale-95 transition cursor-pointer">${eIcon('refresh', 'w-3 h-3')}</button>
          <button id="expBtnMin" type="button" title="បង្រួម/ពង្រីក" class="w-6 h-6 rounded-lg bg-white/8 hover:bg-white/18 text-slate-200 flex items-center justify-center active:scale-95 transition cursor-pointer">${eIcon('minus', 'w-3.5 h-3.5')}</button>
          <button id="expBtnClose" type="button" title="បិទ" class="w-6 h-6 rounded-lg bg-rose-500/20 hover:bg-rose-500/35 text-rose-200 flex items-center justify-center active:scale-95 transition cursor-pointer">${eIcon('x', 'w-3.5 h-3.5')}</button>
        </div>
      </div>

      <!-- 2. Scrollable Body -->
      <div id="expBody" class="p-3 space-y-2.5 overflow-y-auto text-[11px]" style="overscroll-behavior:contain;">

        <!-- Live Quote & Shadow Audit Win-Rate Strip -->
        <div class="flex items-center justify-between gap-2 pb-2 border-b border-white/10 tabular-nums">
          <div>
            <div id="expPriceNow" class="text-xl font-black text-white leading-none">$--</div>
            <div id="expBidAsk" class="text-[9.5px] text-slate-400 mt-1">Bid -- | Ask -- | Spd --</div>
          </div>
          <div class="text-right">
            <div id="expScorePill" class="inline-flex items-center gap-1 px-2 py-0.5 rounded-lg bg-violet-500/20 border border-violet-400/40 text-[10px] font-black text-violet-100">SCORE --%</div>
            <div id="expAuditMini" class="text-[9px] font-bold text-slate-400 mt-1">30d Audit: --</div>
          </div>
        </div>

        <!-- Master Verdict Banner -->
        <div id="expVerdictCard" class="rounded-xl bg-black/50 border border-violet-400/30 p-2.5 space-y-1.5">
          <div class="flex items-center justify-between gap-1.5">
            <span id="expModeTag" class="px-2 py-0.5 rounded-md bg-sky-500/20 border border-sky-400/40 text-[9px] font-black text-sky-200 uppercase">ANALYZING</span>
            <span id="expGateCount" class="text-[9.5px] font-black text-slate-300 tabular-nums">ឆ្លងកាត់ --/6</span>
          </div>
          <div id="expHeadline" class="inline-flex items-center gap-1.5 text-xs sm:text-[13px] font-black text-amber-300 leading-snug">
            ${eIcon('clock', 'w-4 h-4')}<span>កំពុងវិភាគរចនាសម្ព័ន្ធក្រាហ្វពិត...</span>
          </div>
          <div id="expReason" class="text-[10.5px] text-slate-200 leading-relaxed">--</div>
          <button id="expUnlockDdBtn" type="button" class="hidden w-full mt-1 py-1.5 px-2.5 rounded-lg bg-rose-500/25 hover:bg-rose-500/40 border border-rose-400/50 text-rose-100 text-[10px] font-black inline-flex items-center justify-center gap-1.5 active:scale-95 transition cursor-pointer">
            ${eIcon('unlock', 'w-3.5 h-3.5')}<span>ដោះសោរ Daily Drawdown Lock (ចាប់ផ្តើមរាប់ 1H/4H ថ្មី)</span>
          </button>
        </div>

        <!-- 6-Gate Institutional Checklist -->
        <div class="rounded-xl bg-white/[.03] border border-white/10 p-2.5 space-y-1.5">
          <div class="flex items-center justify-between text-[9.5px] font-black text-slate-300 uppercase">
            <span>ការត្រួតពិនិត្យស្ថាប័ន ៦ ជាន់</span>
            <span id="expSessionLabel" class="text-amber-300 font-bold normal-case truncate max-w-[180px]">--</span>
          </div>
          <div id="expGatesGrid" class="grid grid-cols-2 gap-1.5 text-[9.5px] font-bold"></div>
          <div id="expMacroLine" class="flex items-center gap-1.5 pt-1.5 border-t border-white/10 text-[9.5px] font-semibold text-slate-300">
            ${eIcon('globe', 'w-3 h-3 text-sky-300')}<span id="expMacroTxt">ម៉ាក្រូ 1H (DXY/US10Y)៖ កំពុងទាញទិន្នន័យ...</span>
          </div>
        </div>

        <!-- Standardized Execution Ticket (បង្ហាញតែពេលឆ្លងតម្រង >= 65% និងគ្មាន Block) -->
        <div id="expTicketSection" class="hidden rounded-xl bg-[#0c0822] border-2 border-emerald-400/50 p-2.5 space-y-2">
          <div class="flex items-center justify-between gap-1.5 text-[9.5px] tabular-nums">
            <div class="flex items-center gap-1.5 min-w-0">
              <span id="expOrderBadge" class="px-2 py-0.5 rounded bg-amber-400/20 border border-amber-400/50 text-amber-200 font-black uppercase">LIMIT</span>
              <span id="expLockBadge" class="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-emerald-500/15 border border-emerald-400/35 text-emerald-300 text-[8.5px] font-black">
                ${eIcon('lock', 'w-2.5 h-2.5')}<span id="expPlanId">LOCKED</span>
              </span>
            </div>
            <span id="expRrBadge" class="font-black text-emerald-300">R:R --</span>
          </div>

          <div id="expZoneTxt" class="flex items-center gap-1 text-[9.5px] font-bold text-amber-200/95 truncate">
            ${eIcon('map-pin', 'w-3 h-3')}<span>--</span>
          </div>

          <!-- Market & Optimal Limit -->
          <div class="grid grid-cols-2 gap-1.5 tabular-nums">
            <button type="button" data-exp-copy="market_entry" id="expBtnMkt" class="rounded-xl bg-white/[.04] hover:bg-white/[.10] border border-white/15 px-2.5 py-1.5 text-left active:scale-95 transition cursor-pointer">
              <div class="flex items-center justify-between text-[8px] font-bold text-slate-300">
                <span id="expLblMkt">MARKET</span>
                <span id="expMktRr" class="text-sky-300">--</span>
              </div>
              <div id="expValMkt" class="text-sm font-black text-white mt-0.5">--</div>
            </button>
            <button type="button" data-exp-copy="limit_entry" id="expBtnLim" class="rounded-xl bg-amber-400/15 hover:bg-amber-400/25 border-2 border-amber-400/60 px-2.5 py-1.5 text-left active:scale-95 transition cursor-pointer">
              <div class="flex items-center justify-between text-[8px] font-bold text-amber-200">
                <span id="expLblLim">OPTIMAL LIMIT</span>
                <span id="expLimDist" class="text-amber-300">--</span>
              </div>
              <div id="expValLim" class="text-sm font-black text-amber-300 mt-0.5">--</div>
            </button>
          </div>

          <!-- SL & BE -->
          <div class="grid grid-cols-2 gap-1.5 tabular-nums">
            <button type="button" data-exp-copy="sl" class="rounded-xl bg-rose-500/14 hover:bg-rose-500/24 border border-rose-400/45 px-2.5 py-1.5 text-left active:scale-95 transition cursor-pointer">
              <div class="flex items-center justify-between text-[8px] font-bold text-rose-200">
                <span>STOP LOSS</span><span id="expSlPips">--p</span>
              </div>
              <div id="expValSl" class="text-xs font-black text-rose-300 mt-0.5">--</div>
            </button>
            <button type="button" data-exp-copy="be" class="rounded-xl bg-sky-500/12 hover:bg-sky-500/22 border border-sky-400/40 px-2.5 py-1.5 text-left active:scale-95 transition cursor-pointer">
              <div class="flex items-center justify-between text-[8px] font-bold text-sky-200">
                <span>រំកិល BE</span><span>ស្មើដើម</span>
              </div>
              <div id="expValBe" class="text-xs font-black text-sky-300 mt-0.5">--</div>
            </button>
          </div>

          <!-- TP1, TP2, TP3 -->
          <div class="grid grid-cols-3 gap-1.5 tabular-nums">
            <button type="button" data-exp-copy="tp1" class="rounded-lg bg-emerald-500/14 hover:bg-emerald-500/24 border border-emerald-400/45 px-2 py-1 text-left active:scale-95 transition cursor-pointer">
              <div class="text-[7.5px] font-bold text-emerald-200">TP1 (50%)</div>
              <div id="expValTp1" class="text-[11px] font-black text-emerald-300 mt-0.5">--</div>
            </button>
            <button type="button" data-exp-copy="tp2" class="rounded-lg bg-cyan-500/12 hover:bg-cyan-500/22 border border-cyan-400/40 px-2 py-1 text-left active:scale-95 transition cursor-pointer">
              <div class="text-[7.5px] font-bold text-cyan-200">TP2</div>
              <div id="expValTp2" class="text-[11px] font-black text-cyan-300 mt-0.5">--</div>
            </button>
            <button type="button" data-exp-copy="tp3" class="rounded-lg bg-violet-500/14 hover:bg-violet-500/24 border border-violet-400/40 px-2 py-1 text-left active:scale-95 transition cursor-pointer">
              <div class="text-[7.5px] font-bold text-violet-200">TP3</div>
              <div id="expValTp3" class="text-[11px] font-black text-violet-200 mt-0.5">--</div>
            </button>
          </div>

          <!-- Cent Account ($10 / $20 / $50) Sizing Box -->
          <div class="rounded-lg bg-black/45 border border-emerald-400/25 p-2 space-y-1.5">
            <div class="flex items-center justify-between gap-1">
              <span class="inline-flex items-center gap-1 text-[9px] font-black text-emerald-300 uppercase">
                ${eIcon('wallet', 'w-3 h-3')}<span>គណនី Cent (XAUUSDc)</span>
              </span>
              <div class="inline-flex bg-black/60 p-0.5 rounded-md border border-white/10 gap-0.5 text-[9px] font-black tabular-nums">
                <button type="button" data-exp-tier="usd_10" class="exp-tier-btn px-1.5 py-0.5 rounded cursor-pointer">$10</button>
                <button type="button" data-exp-tier="usd_20" class="exp-tier-btn px-1.5 py-0.5 rounded cursor-pointer">$20</button>
                <button type="button" data-exp-tier="usd_50" class="exp-tier-btn px-1.5 py-0.5 rounded cursor-pointer">$50</button>
              </div>
            </div>
            <div id="expCentSummary" class="text-[9.5px] font-bold text-slate-200 tabular-nums">
              Lot: -- | SL: -- | TP1: --
            </div>
          </div>

          <!-- Actions -->
          <div class="grid grid-cols-2 gap-1.5 pt-0.5">
            <button id="expCopyAllBtn" type="button" class="inline-flex items-center justify-center gap-1 py-1.5 px-2 rounded-lg bg-white/10 hover:bg-white/18 text-white text-[10px] font-black active:scale-95 transition cursor-pointer">
              ${eIcon('copy', 'w-3 h-3')}<span>Copy MT5 ទាំងអស់</span>
            </button>
            <button id="expPlotBtn" type="button" class="inline-flex items-center justify-center gap-1 py-1.5 px-2 rounded-lg bg-amber-400 hover:bg-amber-300 text-[#070b13] text-[10px] font-black active:scale-95 transition cursor-pointer">
              ${eIcon('target', 'w-3 h-3')}<span>ដាក់លើក្រាហ្វិក</span>
            </button>
          </div>
        </div>

        <!-- Stand-Down Notice (បង្ហាញជំនួសតារាង ពេលមិនទាន់ដល់ស្តង់ដា >= 65% ឬជាប់ Block) -->
        <div id="expStandDownBox" class="rounded-xl bg-black/40 border border-white/10 p-3 text-center space-y-1">
          <div class="text-[11px] font-black text-slate-200">បិទតារាងចូលផ្សារជាបណ្តោះអាសន្ន — ការពារដើមទុន</div>
          <div id="expStandDownSub" class="text-[9.5px] text-slate-400 leading-relaxed">
            ប្រព័ន្ធអ្នកជំនាញបើកតារាង Limit/SL/TP តែពេលពិន្ទុរួម >= 65%, រចនាសម្ព័ន្ធក្រាហ្វច្បាស់ និងគ្មានព័ត៌មានធំ USD។
          </div>
        </div>
      </div>
    `;

    this._syncTierBtns();
  }

  _bindTriggerButtons() {
    let btn = ['btnExpertAnalyst', 'btnExpertModal', 'btnProAnalyst', 'expertAnalystBtn']
      .map((id) => $(id))
      .find(Boolean);

    // បង្កើតប៊ូតុងពណ៌លឿង "អ្នកជំនាញវិភាគកម្រិតខ្ពស់" នៅជាប់ប៊ូតុង "បង្ហាញ AI" ដោយស្វ័យប្រវត្តិ
    if (!btn) {
      const anchor = $('chkAiPanel')?.closest('label')
        || $('chkScanner')?.closest('label')
        || document.querySelector('button[data-tf="1d"]')?.parentElement;
      const bar = anchor?.parentElement;
      if (bar) {
        btn = document.createElement('button');
        btn.id = 'btnExpertAnalyst';
        btn.type = 'button';
        btn.className = 'inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-gradient-to-r from-amber-400 to-yellow-300 hover:from-amber-300 hover:to-yellow-200 text-[#070b13] text-[10.5px] font-black shadow-[0_0_16px_rgba(251,191,36,.35)] active:scale-95 transition cursor-pointer shrink-0';
        btn.innerHTML = `${eIcon('target', 'w-3.5 h-3.5')}<span>អ្នកជំនាញវិភាគកម្រិតខ្ពស់ (<span id="expBtnTf">${this.lastInterval.toUpperCase()}</span>)</span>`;
        bar.appendChild(btn);
      }
    }

    if (btn && !btn.dataset.expBound) {
      btn.dataset.expBound = '1';
      btn.addEventListener('click', (e) => {
        e.preventDefault();
        this.toggle();
      });
    }
  }

  _bindEvents() {
    if (!this.el) return;

    $('expBtnClose')?.addEventListener('click', () => this.close());
    $('expBtnMin')?.addEventListener('click', () => this.setMinimized(!this.minimized));
    $('expBtnRescan')?.addEventListener('click', () => this._triggerRescan());

    this.el.addEventListener('click', (e) => {
      const tBtn = e.target.closest('[data-exp-tier]');
      if (tBtn) {
        this._saveTier(tBtn.dataset.expTier);
        return;
      }

      const cBtn = e.target.closest('[data-exp-copy]');
      if (cBtn && this.lastPlan) {
        const k = cBtn.dataset.expCopy;
        const val = k === 'market_entry' ? (this.livePrice || this.lastPlan.market_entry) : this.lastPlan[k];
        if (val != null && Number(val) > 0) {
          this._copyText(Number(val).toFixed(2), cBtn.querySelector('div:last-child'));
        }
        return;
      }

      if (e.target.closest('#expCopyAllBtn') && this.lastPlan) {
        const p = this.lastPlan;
        const tier = this.lastDeck?.cent_account?.tiers?.[this.selectedTier];
        const lotTxt = tier ? ` | CentLot ${Number(tier.cent_lot).toFixed(2)}` : '';
        const mode = this.lastFusion?.exec_mode || this.lastDeck?.exec_mode;
        const modeTxt = mode === 'MARKET_OR_LIMIT' ? `${p.side} MARKET/LIMIT` : `${p.side} LIMIT`;
        const txt = `${modeTxt} | Limit ${Number(p.limit_entry).toFixed(2)} | SL ${Number(p.sl).toFixed(2)} | BE ${Number(p.be || p.be_trigger).toFixed(2)} | TP1 ${Number(p.tp1).toFixed(2)} | TP2 ${Number(p.tp2).toFixed(2)} | TP3 ${Number(p.tp3).toFixed(2)}${lotTxt}`;
        this._copyText(txt, e.target.closest('#expCopyAllBtn'));
        return;
      }

      if (e.target.closest('#expPlotBtn') && this.lastPlan) {
        const p = this.lastPlan;
        const mode = this.lastFusion?.exec_mode || this.lastDeck?.exec_mode;
        const entryPx = mode === 'MARKET_OR_LIMIT'
          ? (this.livePrice || p.market_entry || p.limit_entry)
          : p.limit_entry;
        tpslTracker.openModal(-1);
        tpslTracker.setModalSide(p.side === 'SELL' ? 'SELL' : 'BUY');
        if ($('msEntry')) $('msEntry').value = Number(entryPx).toFixed(2);
        if ($('msSl')) $('msSl').value = Number(p.sl).toFixed(2);
        if ($('msTp')) $('msTp').value = Number(p.tp1).toFixed(2);
        return;
      }

      if (e.target.closest('#expUnlockDdBtn')) {
        this._resetDailyDdLock(e.target.closest('#expUnlockDdBtn'));
      }
    });

    bus.on('interval:changed', ({ interval }) => {
      if (interval) {
        this.lastInterval = interval;
        const up = String(interval).toUpperCase();
        if ($('expTfLabel')) $('expTfLabel').textContent = up;
        if ($('expBtnTf')) $('expBtnTf').textContent = up;
      }
    });

    bus.on('market:full', ({ data }) => {
      if (!data) return;
      this.update(data);
    });

    bus.on('price:updated', ({ price, bid, ask, spread }) => {
      const px = toNum(bid) ?? toNum(price);
      if (px === null || px <= 1000) return;
      this.livePrice = px;
      this.liveBid = toNum(bid) ?? px;
      this.liveAsk = toNum(ask) ?? (px + 0.25);
      if (toNum(spread) !== null) this.liveSpread = Number(spread);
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

    bus.on('candle:countdown', ({ text, remSec }) => {
      const tEl = $('expCandleTimer');
      if (!tEl) return;
      tEl.textContent = text;
      tEl.className = remSec <= 15
        ? 'px-1.5 py-0.5 rounded bg-rose-500/30 border border-rose-400/55 text-[9px] font-black text-rose-200 animate-pulse'
        : 'px-1.5 py-0.5 rounded bg-sky-500/20 border border-sky-400/35 text-[9px] font-black text-sky-300';
    });

    window.addEventListener('resize', () => this._clampToViewport(), { passive: true });
  }

  async _triggerRescan() {
    if (this._rescanning) return;
    this._rescanning = true;
    const btn = $('expBtnRescan');
    if (btn) { btn.disabled = true; btn.classList.add('animate-spin'); }
    try {
      const res = await fetch(`/api/mobile/rescan?tf=${encodeURIComponent(this.lastInterval)}`, { method: 'POST' });
      const json = await res.json();
      if (res.ok && json?.ok && json.payload) {
        this.update(json.payload);
        bus.emit('market:full', { data: json.payload, fromCache: false, interval: this.lastInterval });
      }
    } catch {} finally {
      this._rescanning = false;
      if (btn) { btn.disabled = false; btn.classList.remove('animate-spin'); }
    }
  }

  async _resetDailyDdLock(btn) {
    if (!btn) return;
    const old = btn.innerHTML;
    btn.disabled = true;
    btn.textContent = 'កំពុងដោះសោរ...';
    try {
      const res = await fetch('/api/mobile/audit/reset-lock', { method: 'POST' });
      if (res.ok) {
        btn.textContent = 'ដោះសោរជោគជ័យ — កំពុងផ្ទុកទិន្នន័យថ្មី...';
        setTimeout(() => {
          btn.classList.add('hidden');
          btn.disabled = false;
          btn.innerHTML = old;
          this._triggerRescan();
        }, 800);
      } else {
        btn.textContent = 'មិនអាចដោះសោរបាន (ពិនិត្យ API Key)';
        setTimeout(() => { btn.disabled = false; btn.innerHTML = old; }, 1800);
      }
    } catch {
      btn.disabled = false;
      btn.innerHTML = old;
    }
  }

  _initDrag() {
    const bar = $('expDragBar');
    const el = this.el;
    if (!bar || !el) return;
    let dragging = false, pid = null, sx = 0, sy = 0, sl = 0, st = 0;

    bar.addEventListener('pointerdown', (e) => {
      if (e.target.closest('button')) return;
      const r = el.getBoundingClientRect();
      sl = r.left; st = r.top; sx = e.clientX; sy = e.clientY;
      el.style.right = 'auto';
      el.style.left = `${Math.round(sl)}px`;
      el.style.top = `${Math.round(st)}px`;
      dragging = true;
      this.userMoved = true;
      pid = e.pointerId;
      try { bar.setPointerCapture(pid); } catch {}
    });

    bar.addEventListener('pointermove', (e) => {
      if (!dragging || e.pointerId !== pid) return;
      const vw = window.innerWidth || 390;
      const vh = window.innerHeight || 700;
      const maxL = Math.max(6, vw - el.offsetWidth - 6);
      const maxT = Math.max(6, vh - el.offsetHeight - 6);
      el.style.left = `${Math.round(Math.max(6, Math.min(maxL, sl + (e.clientX - sx))))}px`;
      el.style.top = `${Math.round(Math.max(6, Math.min(maxT, st + (e.clientY - sy))))}px`;
    });

    const end = (e) => {
      if (e.pointerId !== pid) return;
      dragging = false;
      try { bar.releasePointerCapture(pid); } catch {}
      pid = null;
    };
    bar.addEventListener('pointerup', end);
    bar.addEventListener('pointercancel', end);
  }

  _clampToViewport() {
    if (!this.el || !this.visible) return;
    const vw = window.innerWidth || 390;
    const vh = window.innerHeight || 700;
    const r = this.el.getBoundingClientRect();
    if (!r.width || !r.height) return;
    const maxL = Math.max(6, vw - r.width - 6);
    const maxT = Math.max(6, vh - r.height - 6);
    this.el.style.right = 'auto';
    this.el.style.left = `${Math.round(Math.max(6, Math.min(maxL, r.left)))}px`;
    this.el.style.top = `${Math.round(Math.max(6, Math.min(maxT, r.top)))}px`;
  }

  _syncTierBtns() {
    if (!this.el) return;
    this.el.querySelectorAll('[data-exp-tier]').forEach((b) => {
      const act = b.dataset.expTier === this.selectedTier;
      b.className = act
        ? 'exp-tier-btn px-1.5 py-0.5 rounded bg-emerald-500 text-[#070b13] font-black cursor-pointer'
        : 'exp-tier-btn px-1.5 py-0.5 rounded text-slate-300 hover:text-white cursor-pointer';
    });
  }

  _renderCentSizing(deck) {
    const tier = deck?.cent_account?.tiers?.[this.selectedTier];
    const el = $('expCentSummary');
    if (!el || !tier) return;
    el.textContent = `Lot: ${Number(tier.cent_lot).toFixed(2)} (${tier.balance_usc} USC) | SL: -$${Number(tier.risk_usd).toFixed(2)} (${tier.risk_pct}%) | TP1: +$${Number(tier.tp1_usd).toFixed(2)}`;
  }

  async _copyText(text, targetEl) {
    try {
      if (navigator.clipboard?.writeText) await navigator.clipboard.writeText(text);
      else {
        const ta = document.createElement('textarea');
        ta.value = text;
        ta.style.cssText = 'position:fixed;opacity:0';
        document.body.appendChild(ta);
        ta.select();
        document.execCommand('copy');
        ta.remove();
      }
      if (targetEl) {
        const old = targetEl.innerHTML;
        targetEl.innerHTML = `${eIcon('check', 'w-3 h-3 mr-1')}Copied`;
        setTimeout(() => { targetEl.innerHTML = old; }, 900);
      }
    } catch {}
  }

  _onLiveTick(px) {
    if (!this.visible) return;
    if ($('expPriceNow')) $('expPriceNow').textContent = `$${px.toFixed(2)}`;
    if ($('expBidAsk')) {
      $('expBidAsk').textContent = `Bid $${this.liveBid.toFixed(2)} | Ask $${this.liveAsk.toFixed(2)} | Spd $${this.liveSpread.toFixed(2)}`;
    }
    if ($('expValMkt')) $('expValMkt').textContent = `$${px.toFixed(2)}`;
    if (this.lastPlan?.limit_entry && $('expLimDist')) {
      const dist = Math.abs(px - Number(this.lastPlan.limit_entry));
      $('expLimDist').textContent = dist <= 0.8 ? 'IN ZONE' : `សល់ $${dist.toFixed(2)}`;
    }
  }

  open() { this.setVisible(true); }
  close() { this.setVisible(false); }
  toggle() { this.setVisible(!this.visible); }

  setVisible(flag) {
    this.visible = Boolean(flag);
    this.el?.classList.toggle('hidden', !this.visible);
    if (this.visible) {
      if (this.lastData) this.update(this.lastData);
      requestAnimationFrame(() => this._clampToViewport());
    }
  }

  setMinimized(flag) {
    this.minimized = Boolean(flag);
    $('expBody')?.classList.toggle('hidden', this.minimized);
    const btn = $('expBtnMin');
    if (btn) btn.innerHTML = eIcon(this.minimized ? 'plus' : 'minus', 'w-3.5 h-3.5');
    requestAnimationFrame(() => this._clampToViewport());
  }

  update(data) {
    if (!data) return;
    this.lastData = data;
    this.lastInterval = String(data.interval || this.lastInterval).toLowerCase();

    const brain = data.brain || {};
    const deck = data.session_deck || null;
    const mf = data.master_fusion || null;
    const ict = data.ict_smc || brain.ict_smc || {};
    const plan = brain.precision_plan || brain.plan || brain.preview_plan || null;
    const struct = data.chart_structure || brain.chart_structure || {};
    const newsSh = data.news_shield || brain.news_shield || {};
    const inter = data.intermarket_1h || brain.intermarket_1h || {};
    const ts2 = data.two_stage || brain.two_stage || {};
    const audit = data.shadow_audit || {};
    const cb = audit.circuit_breaker || deck?.circuit_breaker || {};

    this.lastDeck = deck;
    this.lastFusion = mf;
    this.lastPlan = plan;

    const px = this.livePrice || toNum(data.bid ?? data.price) || 0;
    const spd = toNum(data.spread) ?? this.liveSpread ?? directFeed.getSpread();
    this.liveBid = toNum(data.bid) ?? px;
    this.liveAsk = toNum(data.ask) ?? (px + spd);
    this.liveSpread = spd;

    const tfUp = this.lastInterval.toUpperCase();
    if ($('expTfLabel')) $('expTfLabel').textContent = tfUp;
    if ($('expBtnTf')) $('expBtnTf').textContent = tfUp;
    if ($('expPriceNow') && px > 1000) $('expPriceNow').textContent = `$${px.toFixed(2)}`;
    if ($('expBidAsk') && px > 1000) {
      $('expBidAsk').textContent = `Bid $${this.liveBid.toFixed(2)} | Ask $${this.liveAsk.toFixed(2)} | Spd $${spd.toFixed(2)}`;
    }

    const score = Number(mf?.master_score ?? deck?.master_score ?? brain.confidence_score ?? 0);
    if ($('expScorePill')) $('expScorePill').textContent = `SCORE ${score}%`;

    if ($('expAuditMini')) {
      const tot = Number(audit.total_trades || 0);
      const wr = audit.win_rate_pct != null ? `${audit.win_rate_pct}%` : '--';
      const netR = Number(audit.net_r || 0);
      $('expAuditMini').textContent = tot > 0
        ? `30d Audit: ${wr} (${tot}T | ${netR >= 0 ? '+' : ''}${netR.toFixed(1)}R)`
        : '30d Audit: កំពុងកត់ត្រា 1H/4H';
    }

    // 1. 6-Gate Institutional Checklist
    const side = String(plan?.side || mf?.verdict || deck?.side || brain.side || 'NONE').toUpperCase();
    const g1 = Boolean(struct.ready && !struct.whip_spike_detected && (struct.blocked_side !== side));
    const g2 = !newsSh.blocked;
    const g3 = !(inter.hard_block_side && inter.hard_block_side === side);
    const g4 = Boolean(plan?.valid_poi && plan?.path_clear);
    const g5 = Boolean(!ts2.falling_knife && ts2.stage !== 'ARMED_HOLD');
    const g6 = Boolean(!deck?.session?.is_dead && !cb.locked && Number(plan?.ev_r || 0) > 0 && score >= MIN_EXPERT_SCORE);

    const ictTag = ict.ready && ict.setup_badge && ict.setup_badge !== 'NO_SMC_POI' ? ict.setup_badge : `POI (${plan?.confluence_count || 1}x)`;
    const gates = [
      { ok: g1, lbl: `ក្រាហ្វ៖ ${struct.structure === 'BULLISH_STRUCTURE' ? 'ឡើង HH/HL' : (struct.structure === 'BEARISH_STRUCTURE' ? 'ចុះ LH/LL' : `${struct.zone || 'RANGE'} ${Math.round(struct.range_pos_pct || 50)}%`)}` },
      { ok: g2, lbl: g2 ? 'ព័ត៌មាន USD៖ ស្រឡះ' : `News: ${newsSh.event_title || 'FREEZE'}` },
      { ok: g3, lbl: inter.ready ? `DXY ${inter.dxy_dir} | 10Y ${inter.us10y_dir}` : 'DXY/10Y: ស្មើ' },
      { ok: g4, lbl: g4 ? ictTag : 'គ្មាន POI / ជាប់ជញ្ជាំង' },
      { ok: g5, lbl: ts2.confirmed ? `5m OK (${ts2.trigger_type})` : (ts2.falling_knife ? '5m Falling Knife' : '5m Standby') },
      { ok: g6, lbl: cb.locked ? 'Daily DD Lock' : `EV ${Number(plan?.ev_r || 0) >= 0 ? '+' : ''}${Number(plan?.ev_r || 0).toFixed(2)}R` },
    ];
    const passCnt = gates.filter((g) => g.ok).length;

    if ($('expGateCount')) $('expGateCount').textContent = `ឆ្លងកាត់ ${passCnt}/6`;
    if ($('expSessionLabel')) $('expSessionLabel').textContent = deck?.session?.name_km || '--';
    if ($('expGatesGrid')) {
      $('expGatesGrid').innerHTML = gates.map((g) => `
        <div class="rounded-lg px-2 py-1 border truncate ${g.ok ? 'bg-emerald-500/12 border-emerald-400/35 text-emerald-200' : 'bg-rose-500/12 border-rose-400/35 text-rose-200'}">
          ${eIcon(g.ok ? 'check' : 'x', 'w-3 h-3 mr-1')}${escHtml(g.lbl)}
        </div>
      `).join('');
    }
    if ($('expMacroTxt')) {
      $('expMacroTxt').textContent = mf?.macro_line_km || inter.summary_km || 'ម៉ាក្រូ 1H (DXY/US10Y)៖ គ្មានសម្ពាធខ្លាំង';
    }

    // 2. សម្រេចចិត្តបើកឬបិទតារាងចូលផ្សារ (ហាមបើកតារាងដាច់ខាតបើ < 65% ឬជាប់ Block/WAIT)
    const execMode = String(mf?.exec_mode || deck?.exec_mode || 'WAIT').toUpperCase();
    const canShowTicket = Boolean(
      (execMode === 'LIMIT_ONLY' || execMode === 'MARKET_OR_LIMIT')
      && score >= MIN_EXPERT_SCORE
      && plan
      && plan.valid_poi
      && plan.path_clear
      && !newsSh.blocked
      && !cb.locked
      && !struct.whip_spike_detected
    );

    const vCard = $('expVerdictCard');
    const hDot = $('expHeadDot');
    const modeTag = $('expModeTag');
    const headEl = $('expHeadline');
    const reasonEl = $('expReason');
    const unlockBtn = $('expUnlockDdBtn');
    const headlineKm = mf?.headline_km || deck?.headline_km || brain.action_km || '';
    const reasonKm = mf?.reason_km || deck?.reason_km || '';

    if (unlockBtn) unlockBtn.classList.toggle('hidden', !cb.locked);

    if (execMode === 'HARD_BLOCK' || newsSh.blocked || cb.locked) {
      if (vCard) vCard.className = 'rounded-xl bg-rose-950/55 border border-rose-500/60 p-2.5 space-y-1.5';
      if (hDot) hDot.className = 'w-2.5 h-2.5 rounded-full bg-rose-500 animate-pulse shrink-0';
      if (modeTag) { modeTag.textContent = 'HARD BLOCK'; modeTag.className = 'px-2 py-0.5 rounded-md bg-rose-500/25 border border-rose-400/50 text-[9px] font-black text-rose-200 uppercase'; }
      if (headEl) { headEl.className = 'inline-flex items-center gap-1.5 text-xs sm:text-[13px] font-black text-rose-300 leading-snug'; headEl.innerHTML = `${eIcon('shield-alert', 'w-4 h-4')}<span>${escHtml(headlineKm || 'ផ្អាកជួញដូរ — ការពារដើមទុន')}</span>`; }
      if (reasonEl) reasonEl.textContent = reasonKm || newsSh.reason_km || cb.reason_km || 'ជាប់លក្ខខណ្ឌការពារគណនី';
    } else if (canShowTicket) {
      const isBuy = side === 'BUY';
      const isMkt = execMode === 'MARKET_OR_LIMIT';
      if (vCard) vCard.className = `rounded-xl ${isBuy ? 'bg-emerald-950/45 border-emerald-400/55' : 'bg-rose-950/45 border-rose-400/55'} border p-2.5 space-y-1.5`;
      if (hDot) hDot.className = `w-2.5 h-2.5 rounded-full ${isBuy ? 'bg-emerald-400' : 'bg-rose-400'} animate-pulse shrink-0`;
      if (modeTag) {
        modeTag.textContent = isMkt ? `${side} READY` : `${side} LIMIT ONLY`;
        modeTag.className = isMkt
          ? `px-2 py-0.5 rounded-md ${isBuy ? 'bg-emerald-500/25 border-emerald-400/50 text-emerald-200' : 'bg-rose-500/25 border-rose-400/50 text-rose-200'} border text-[9px] font-black uppercase`
          : 'px-2 py-0.5 rounded-md bg-amber-400/20 border border-amber-400/50 text-[9px] font-black text-amber-200 uppercase';
      }
      if (headEl) {
        headEl.className = `inline-flex items-center gap-1.5 text-xs sm:text-[13px] font-black ${isMkt ? (isBuy ? 'text-emerald-300' : 'text-rose-300') : 'text-amber-300'} leading-snug`;
        headEl.innerHTML = `${eIcon(isMkt ? (isBuy ? 'trending-up' : 'trending-down') : 'target', 'w-4 h-4')}<span>${escHtml(headlineKm || `${side} LIMIT @ $${Number(plan.limit_entry).toFixed(2)}`)}</span>`;
      }
      if (reasonEl) reasonEl.textContent = reasonKm || struct.summary_km || '--';
    } else {
      if (vCard) vCard.className = 'rounded-xl bg-black/50 border border-sky-400/35 p-2.5 space-y-1.5';
      if (hDot) hDot.className = 'w-2.5 h-2.5 rounded-full bg-sky-400 shrink-0';
      if (modeTag) { modeTag.textContent = 'WAIT / STAND DOWN'; modeTag.className = 'px-2 py-0.5 rounded-md bg-sky-500/20 border border-sky-400/40 text-[9px] font-black text-sky-200 uppercase'; }
      if (headEl) { headEl.className = 'inline-flex items-center gap-1.5 text-xs sm:text-[13px] font-black text-sky-300 leading-snug'; headEl.innerHTML = `${eIcon('clock', 'w-4 h-4')}<span>${escHtml(headlineKm || `រង់ចាំចំណុចស្អាត (${tfUp})`)}</span>`; }
      if (reasonEl) {
        reasonEl.textContent = score < MIN_EXPERT_SCORE
          ? `ពិន្ទុរួមត្រឹម ${score}% (ទាបជាងស្តង់ដា ${MIN_EXPERT_SCORE}%) — ហាមចូលជើងខ្សោយ`
          : (reasonKm || plan?.struct_block_km || struct.summary_km || 'កំពុងរង់ចាំចំណុចបញ្ជាក់ស្ថាប័ន');
      }
    }

    // 3. បង្ហាញឬលាក់តារាង MT5 Ticket
    const ticketSec = $('expTicketSection');
    const standDown = $('expStandDownBox');
    if (!canShowTicket) {
      ticketSec?.classList.add('hidden');
      standDown?.classList.remove('hidden');
      if ($('expStandDownSub')) {
        $('expStandDownSub').textContent = reasonEl?.textContent || 'រង់ចាំសញ្ញាឆ្លងកាត់តម្រងស្ថាប័ន ៦ ជាន់ និងពិន្ទុ >= 65%។';
      }
      return;
    }

    ticketSec?.classList.remove('hidden');
    standDown?.classList.add('hidden');

    const isMkt = execMode === 'MARKET_OR_LIMIT';
    if ($('expOrderBadge')) $('expOrderBadge').textContent = isMkt ? `${side} MARKET / LIMIT` : `${side} LIMIT ONLY`;
    if ($('expPlanId')) $('expPlanId').textContent = plan.plan_id ? `LOCK #${plan.plan_id}` : 'LOCKED';
    if ($('expRrBadge')) $('expRrBadge').textContent = `R:R ${Number(plan.rr_limit || 0).toFixed(1)}:1`;
    if ($('expZoneTxt')) $('expZoneTxt').innerHTML = `${eIcon('map-pin', 'w-3 h-3')}<span>${escHtml(plan.zone_km || '--')}</span>`;

    if ($('expLblMkt')) $('expLblMkt').textContent = `MARKET (${side})`;
    if ($('expMktRr')) $('expMktRr').textContent = isMkt ? `R:R ${Number(plan.rr_market || 0).toFixed(1)}:1` : 'ហាមដេញ';
    if ($('expValMkt')) $('expValMkt').textContent = px > 1000 ? `$${px.toFixed(2)}` : '--';

    if ($('expLblLim')) $('expLblLim').textContent = `${side} LIMIT`;
    if ($('expLimDist') && px > 1000) {
      const dist = Math.abs(px - Number(plan.limit_entry));
      $('expLimDist').textContent = dist <= 0.8 ? 'IN ZONE' : `សល់ $${dist.toFixed(2)}`;
    }
    if ($('expValLim')) $('expValLim').textContent = `$${Number(plan.limit_entry).toFixed(2)}`;
    if ($('expSlPips')) $('expSlPips').textContent = `${plan.sl_pips || '--'}p`;
    if ($('expValSl')) $('expValSl').textContent = `$${Number(plan.sl).toFixed(2)}`;
    if ($('expValBe')) $('expValBe').textContent = `$${Number(plan.be || plan.be_trigger).toFixed(2)}`;
    if ($('expValTp1')) $('expValTp1').textContent = `$${Number(plan.tp1).toFixed(2)}`;
    if ($('expValTp2')) $('expValTp2').textContent = `$${Number(plan.tp2).toFixed(2)}`;
    if ($('expValTp3')) $('expValTp3').textContent = `$${Number(plan.tp3).toFixed(2)}`;

    this._renderCentSizing(deck);
  }
}

export const expertAnalystModal = new ExpertAnalystModal();