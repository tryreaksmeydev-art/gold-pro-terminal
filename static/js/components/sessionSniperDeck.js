import { bus } from '../core/eventBus.js';
import { escHtml, toNum } from '../core/utils.js';
import { tpslTracker } from './tpslTracker.js';

const ROOT_ID = 'sessionSniperDeckSection';
const CENT_TIER_KEY = 'tp_cent_account_tier_v1';

const DECK_SVG = {
  clock: '<circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/>',
  target: '<circle cx="12" cy="12" r="10"/><circle cx="12" cy="12" r="6"/><circle cx="12" cy="12" r="2"/>',
  'shield-alert': '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/>',
  'shield-check': '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="m9 12 2 2 4-4"/>',
  'trending-up': '<polyline points="23 6 13.5 15.5 8.5 10.5 1 18"/><polyline points="17 6 23 6 23 12"/>',
  'trending-down': '<polyline points="23 18 13.5 8.5 8.5 13.5 1 6"/><polyline points="17 18 23 18 23 12"/>',
  copy: '<rect x="9" y="9" width="13" height="13" rx="2" ry="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>',
  check: '<polyline points="20 6 9 17 4 12"/>',
  'map-pin': '<path d="M21 10c0 7-9 13-9 13s-9-6-9-13a9 9 0 0 1 18 0z"/><circle cx="12" cy="10" r="3"/>',
  wallet: '<path d="M21 12V7H5a2 2 0 0 1 0-4h14v4"/><path d="M3 5v14a2 2 0 0 0 2 2h16v-5"/><path d="M18 12a2 2 0 0 0 0 4h4v-4Z"/>',
  layers: '<polygon points="12 2 2 7 12 12 22 7 12 2"/><polyline points="2 17 12 22 22 17"/><polyline points="2 12 12 17 22 12"/>',
  lock: '<rect x="3" y="11" width="18" height="11" rx="2" ry="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>',
  activity: '<polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/>',
};

function dIcon(name, cls = 'w-3.5 h-3.5') {
  const path = DECK_SVG[name] || DECK_SVG.activity;
  return `<svg class="${cls} inline-block shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${path}</svg>`;
}

class SessionSniperDeck {
  constructor() {
    this.root = null;
    this.initialized = false;
    this.selectedTier = this._loadTier(); // 'usd_10' | 'usd_20' | 'usd_50'
    this.lastData = null;
    this.lastPlan = null;
    this.lastDeck = null;
    this.livePrice = 0;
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
    try {
      localStorage.setItem(CENT_TIER_KEY, tierKey);
    } catch {}
    this._syncTierButtons();
    if (this.lastDeck) this._renderCentAccount(this.lastDeck);
  }

  init() {
    if (this.initialized) return;
    this.initialized = true;

    const mountNow = () => {
      this._ensureMounted();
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
      const px = toNum(bid) ?? toNum(price);
      if (px === null || px <= 1000) return;
      this.livePrice = px;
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
  }

  _ensureMounted() {
    if (this.root && document.body.contains(this.root)) return;
    document.getElementById(ROOT_ID)?.remove();

    const mainEl = document.querySelector('main') || document.querySelector('.max-w-6xl') || document.body;
    const chartCard = document.getElementById('chartCard');

    const sec = document.createElement('section');
    sec.id = ROOT_ID;
    sec.className = 'w-full my-2.5';
    sec.innerHTML = `
      <div class="desk-card rounded-2xl overflow-hidden border border-violet-500/28">
        <!-- 1. Top Session Clock & Master Consensus Header -->
        <div class="flex flex-wrap items-center justify-between gap-2 px-3.5 py-2.5 bg-gradient-to-r from-[#130d2e]/95 via-[#0e0a24]/95 to-[#09061a]/95 border-b border-violet-500/20">
          <div class="flex items-center gap-2 min-w-0">
            <span id="ssdModeDot" class="w-2.5 h-2.5 rounded-full bg-amber-400 shrink-0"></span>
            <div class="min-w-0">
              <div class="flex items-center gap-1.5 flex-wrap">
                <h2 class="text-xs sm:text-sm font-black text-white tracking-wide uppercase">SESSION SNIPER &amp; CENT DECK</h2>
                <span id="ssdTfTag" class="px-1.5 py-0.5 rounded bg-violet-500/25 border border-violet-400/40 text-[9px] font-black text-violet-200 uppercase">1H</span>
                <span id="ssdExecBadge" class="px-2 py-0.5 rounded-full bg-sky-500/20 border border-sky-400/40 text-[9.5px] font-black text-sky-200 uppercase">SYNC</span>
              </div>
              <div id="ssdNextGolden" class="text-[10px] text-slate-400 truncate mt-0.5">កំពុងពិនិត្យម៉ោងមាសកម្ពុជា...</div>
            </div>
          </div>

          <div class="flex items-center gap-2 shrink-0 tabular-nums text-[10px] font-black">
            <span id="ssdSessionPill" class="inline-flex items-center gap-1 px-2.5 py-1 rounded-xl bg-white/[.06] border border-white/12 text-slate-200">
              ${dIcon('clock', 'w-3 h-3 text-amber-300')}<span id="ssdSessionName">--</span>
            </span>
            <span id="ssdMasterScore" class="px-2.5 py-1 rounded-xl bg-violet-500/20 border border-violet-400/40 text-violet-100">SCORE --%</span>
          </div>
        </div>

        <!-- 2. Main 2-Column Body: Left = Decision + Cent Account ($10/$20/$50) | Right = Instant MT5 Limit Ticket -->
        <div class="grid grid-cols-1 lg:grid-cols-12 gap-3 p-3 sm:p-3.5 items-stretch">

          <!-- LEFT: MASTER CONSENSUS & CENT ACCOUNT RISK CALCULATOR -->
          <div class="lg:col-span-5 flex flex-col justify-between space-y-2.5 min-w-0">
            <!-- Verdict Card -->
            <div id="ssdVerdictBox" class="rounded-xl bg-black/45 border border-violet-400/30 p-3 space-y-1.5">
              <div id="ssdHeadline" class="inline-flex items-center gap-1.5 text-xs sm:text-sm font-black text-amber-300 leading-snug">
                ${dIcon('clock', 'w-4 h-4')}<span>កំពុងសំយោគខួរក្បាលទាំងអស់...</span>
              </div>
              <div id="ssdReason" class="text-[11px] text-slate-200 leading-relaxed">
                កំពុងគណនាចំណុច Limit តាមម៉ោងកម្ពុជា + 100 Brains + Quant Math...
              </div>
              <!-- 4-Brain Consensus Strip -->
              <div class="grid grid-cols-4 gap-1 pt-1.5 border-t border-white/10 text-center text-[9px] font-black tabular-nums">
                <div class="rounded-lg bg-white/[.04] border border-white/10 py-1">
                  <div class="text-slate-400 text-[7.5px]">100 BRAINS</div>
                  <div id="ssdStat100b" class="text-violet-200">--/100</div>
                </div>
                <div class="rounded-lg bg-white/[.04] border border-white/10 py-1">
                  <div class="text-slate-400 text-[7.5px]">HURST</div>
                  <div id="ssdStatHurst" class="text-sky-300">--</div>
                </div>
                <div class="rounded-lg bg-white/[.04] border border-white/10 py-1">
                  <div class="text-slate-400 text-[7.5px]">FILL PROB</div>
                  <div id="ssdStatFill" class="text-amber-300">--%</div>
                </div>
                <div class="rounded-lg bg-white/[.04] border border-white/10 py-1">
                  <div class="text-slate-400 text-[7.5px]">MATH EV</div>
                  <div id="ssdStatEv" class="text-emerald-300">--</div>
                </div>
              </div>
            </div>

            <!-- Cent Account ($10 / $20 / $50 USC) Selector & Risk Output -->
            <div class="rounded-xl bg-[#0b081e] border border-emerald-400/28 p-3 space-y-2">
              <div class="flex items-center justify-between gap-2">
                <span class="inline-flex items-center gap-1 text-[10px] font-black text-emerald-300 uppercase">
                  ${dIcon('wallet', 'w-3.5 h-3.5')}<span>គណនី Cent (XAUUSDc)</span>
                </span>
                <div class="inline-flex bg-black/50 p-0.5 rounded-lg border border-white/10 gap-0.5 text-[10px] font-black tabular-nums">
                  <button type="button" data-cent-tier="usd_10" class="ssd-tier-btn px-2 py-0.5 rounded-md transition cursor-pointer">$10</button>
                  <button type="button" data-cent-tier="usd_20" class="ssd-tier-btn px-2 py-0.5 rounded-md transition cursor-pointer">$20</button>
                  <button type="button" data-cent-tier="usd_50" class="ssd-tier-btn px-2 py-0.5 rounded-md transition cursor-pointer">$50</button>
                </div>
              </div>

              <div class="grid grid-cols-3 gap-1.5 text-center tabular-nums">
                <div class="rounded-lg bg-black/40 border border-white/10 py-1.5 px-1">
                  <div class="text-[8px] text-slate-400 font-bold">CENT LOT ណែនាំ</div>
                  <div id="ssdCentLot" class="text-xs sm:text-sm font-black text-amber-300 mt-0.5">--</div>
                  <div id="ssdCentBal" class="text-[8px] text-slate-400">-- USC</div>
                </div>
                <div class="rounded-lg bg-rose-500/10 border border-rose-400/25 py-1.5 px-1">
                  <div class="text-[8px] text-rose-200/80 font-bold">ហានិភ័យ (SL)</div>
                  <div id="ssdCentRisk" class="text-xs sm:text-sm font-black text-rose-300 mt-0.5">--</div>
                  <div id="ssdCentRiskPct" class="text-[8px] text-rose-200/75">--%</div>
                </div>
                <div class="rounded-lg bg-emerald-500/10 border border-emerald-400/25 py-1.5 px-1">
                  <div class="text-[8px] text-emerald-200/80 font-bold">ចំណេញ (TP1)</div>
                  <div id="ssdCentWin" class="text-xs sm:text-sm font-black text-emerald-300 mt-0.5">--</div>
                  <div id="ssdCentWinUsc" class="text-[8px] text-emerald-200/75">-- USC</div>
                </div>
              </div>
            </div>
          </div>

          <!-- RIGHT: INSTANT MT5 LIMIT / MARKET EXECUTION TICKET -->
          <div id="ssdTicketWrap" class="lg:col-span-7 rounded-xl bg-[#0a071b] border border-violet-400/30 p-3 flex flex-col justify-between space-y-2.5 min-w-0">
            <div class="space-y-1">
              <div class="flex flex-wrap items-center justify-between gap-1.5 text-[10px] tabular-nums">
                <div class="flex items-center gap-1.5 min-w-0">
                  <span id="ssdOrderTag" class="px-2 py-0.5 rounded-md bg-amber-400/20 border border-amber-400/45 text-amber-200 font-black">LIMIT PLAN</span>
                  <span id="ssdLockTag" class="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-white/8 border border-white/12 text-sky-300 text-[9px] font-bold">
                    ${dIcon('lock', 'w-2.5 h-2.5')}<span id="ssdPlanId">LOCKED</span>
                  </span>
                </div>
                <span id="ssdRrBadge" class="font-black text-emerald-300">R:R --</span>
              </div>
              <div id="ssdZoneLine" class="flex items-center gap-1 text-[10px] font-bold text-amber-200/90 truncate">
                ${dIcon('map-pin', 'w-3 h-3')}<span>តំបន់ Limit៖ --</span>
              </div>
            </div>

            <!-- Row 1: Market vs Optimal Limit -->
            <div class="grid grid-cols-2 gap-2 tabular-nums">
              <button type="button" data-ssd-copy="market_entry" id="ssdBtnMkt" class="rounded-xl bg-white/[.04] hover:bg-white/[.10] border border-white/15 px-3 py-2 text-left active:scale-95 transition cursor-pointer">
                <div class="flex items-center justify-between text-[8.5px] font-bold text-slate-300">
                  <span id="ssdLblMkt">MARKET (ឥឡូវ)</span>
                  <span id="ssdMktHint" class="text-sky-300">--</span>
                </div>
                <div id="ssdValMkt" class="text-sm sm:text-base font-black text-white mt-0.5">--</div>
              </button>

              <button type="button" data-ssd-copy="limit_entry" id="ssdBtnLim" class="rounded-xl bg-amber-400/15 hover:bg-amber-400/25 border-2 border-amber-400/55 px-3 py-2 text-left active:scale-95 transition cursor-pointer">
                <div class="flex items-center justify-between text-[8.5px] font-bold text-amber-200">
                  <span id="ssdLblLim">OPTIMAL LIMIT</span>
                  <span id="ssdLimDist" class="text-amber-300">--</span>
                </div>
                <div id="ssdValLim" class="text-sm sm:text-base font-black text-amber-300 mt-0.5">--</div>
              </button>
            </div>

            <!-- Row 2: SL, BE, TP1, TP2, TP3 -->
            <div class="grid grid-cols-2 sm:grid-cols-5 gap-1.5 tabular-nums">
              <button type="button" data-ssd-copy="sl" class="rounded-xl bg-rose-500/14 hover:bg-rose-500/24 border border-rose-400/45 px-2.5 py-1.5 text-left active:scale-95 transition cursor-pointer">
                <div class="flex items-center justify-between text-[8px] font-bold text-rose-200"><span>SL</span><span id="ssdSlPips">--p</span></div>
                <div id="ssdValSl" class="text-xs sm:text-sm font-black text-rose-300 mt-0.5">--</div>
              </button>
              <button type="button" data-ssd-copy="be" class="rounded-xl bg-sky-500/12 hover:bg-sky-500/22 border border-sky-400/40 px-2.5 py-1.5 text-left active:scale-95 transition cursor-pointer">
                <div class="text-[8px] font-bold text-sky-200">BE (ស្មើដើម)</div>
                <div id="ssdValBe" class="text-xs sm:text-sm font-black text-sky-300 mt-0.5">--</div>
              </button>
              <button type="button" data-ssd-copy="tp1" class="rounded-xl bg-emerald-500/14 hover:bg-emerald-500/24 border border-emerald-400/45 px-2.5 py-1.5 text-left active:scale-95 transition cursor-pointer">
                <div class="text-[8px] font-bold text-emerald-200">TP 1 (50%)</div>
                <div id="ssdValTp1" class="text-xs sm:text-sm font-black text-emerald-300 mt-0.5">--</div>
              </button>
              <button type="button" data-ssd-copy="tp2" class="rounded-xl bg-cyan-500/12 hover:bg-cyan-500/22 border border-cyan-400/40 px-2.5 py-1.5 text-left active:scale-95 transition cursor-pointer">
                <div class="text-[8px] font-bold text-cyan-200">TP 2</div>
                <div id="ssdValTp2" class="text-xs sm:text-sm font-black text-cyan-300 mt-0.5">--</div>
              </button>
              <button type="button" data-ssd-copy="tp3" class="col-span-2 sm:col-span-1 rounded-xl bg-violet-500/14 hover:bg-violet-500/24 border border-violet-400/40 px-2.5 py-1.5 text-left active:scale-95 transition cursor-pointer">
                <div class="text-[8px] font-bold text-violet-200">TP 3 (Max)</div>
                <div id="ssdValTp3" class="text-xs sm:text-sm font-black text-violet-200 mt-0.5">--</div>
              </button>
            </div>

            <!-- Row 3: Quick Actions -->
            <div class="grid grid-cols-2 gap-2 pt-0.5">
              <button id="ssdCopyAllBtn" type="button" class="inline-flex items-center justify-center gap-1.5 py-2 px-3 rounded-xl bg-white/10 hover:bg-white/18 text-white text-[11px] font-black active:scale-95 transition cursor-pointer">
                ${dIcon('copy', 'w-3.5 h-3.5')}<span>Copy MT5 ទាំងអស់</span>
              </button>
              <button id="ssdPlotBtn" type="button" class="inline-flex items-center justify-center gap-1.5 py-2 px-3 rounded-xl bg-violet-600 hover:bg-violet-500 text-white text-[11px] font-black active:scale-95 transition cursor-pointer">
                ${dIcon('target', 'w-3.5 h-3.5')}<span>ដាក់លើក្រាហ្វិក</span>
              </button>
            </div>
          </div>
        </div>
      </div>
    `;

    // ដាក់ជាប់ក្រោម #chartCard ផ្ទាល់ (នៅពីលើ Second Brain) ដើម្បីមើលឃើញច្បាស់ភ្លាមៗ
    if (chartCard && chartCard.parentElement === mainEl) {
      if (chartCard.nextSibling) mainEl.insertBefore(sec, chartCard.nextSibling);
      else mainEl.appendChild(sec);
    } else {
      mainEl.appendChild(sec);
    }

    this.root = sec;
    this._syncTierButtons();
    this._bindEvents(sec);
  }

  _syncTierButtons() {
    if (!this.root) return;
    this.root.querySelectorAll('[data-cent-tier]').forEach((btn) => {
      const active = btn.dataset.centTier === this.selectedTier;
      btn.className = active
        ? 'ssd-tier-btn px-2 py-0.5 rounded-md bg-emerald-500 text-[#070b13] font-black transition cursor-pointer'
        : 'ssd-tier-btn px-2 py-0.5 rounded-md text-slate-300 hover:text-white transition cursor-pointer';
    });
  }

  _bindEvents(sec) {
    sec.addEventListener('click', (e) => {
      const tierBtn = e.target.closest('[data-cent-tier]');
      if (tierBtn) {
        this._saveTier(tierBtn.dataset.centTier);
        return;
      }

      const copyOne = e.target.closest('[data-ssd-copy]');
      if (copyOne && this.lastPlan) {
        const key = copyOne.dataset.ssdCopy;
        const val = key === 'market_entry'
          ? (this.livePrice || this.lastPlan.market_entry || this.lastPlan.entry)
          : this.lastPlan[key];
        if (val != null && Number(val) > 0) {
          this._copyText(Number(val).toFixed(2), copyOne.querySelector('div:last-child'));
        }
        return;
      }

      if (e.target.closest('#ssdCopyAllBtn') && this.lastPlan) {
        const p = this.lastPlan;
        const tier = this.lastDeck?.cent_account?.tiers?.[this.selectedTier];
        const lotNote = tier ? ` | CentLot ${tier.cent_lot.toFixed(2)}` : '';
        const modeTxt = this.lastDeck?.exec_mode === 'MARKET_OR_LIMIT' ? `${p.side} MARKET/LIMIT` : `${p.side} LIMIT`;
        const txt = `${modeTxt} | Limit ${Number(p.limit_entry).toFixed(2)} | SL ${Number(p.sl).toFixed(2)} | BE ${Number(p.be || p.be_trigger).toFixed(2)} | TP1 ${Number(p.tp1).toFixed(2)} | TP2 ${Number(p.tp2).toFixed(2)} | TP3 ${Number(p.tp3).toFixed(2)}${lotNote}`;
        this._copyText(txt, e.target.closest('#ssdCopyAllBtn'));
        return;
      }

      if (e.target.closest('#ssdPlotBtn') && this.lastPlan) {
        const p = this.lastPlan;
        if (!p.limit_entry || !p.sl || !p.tp1) return;
        const entryPx = this.lastDeck?.exec_mode === 'MARKET_OR_LIMIT'
          ? (this.livePrice || p.market_entry || p.limit_entry)
          : p.limit_entry;
        tpslTracker.openModal(-1);
        tpslTracker.setModalSide(p.side === 'SELL' ? 'SELL' : 'BUY');
        const setV = (id, v) => { const el = document.getElementById(id); if (el) el.value = v; };
        setV('msEntry', Number(entryPx).toFixed(2));
        setV('msSl', Number(p.sl).toFixed(2));
        setV('msTp', Number(p.tp1).toFixed(2));
      }
    });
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
        targetEl.innerHTML = `${dIcon('check', 'w-3 h-3 mr-1')}Copied`;
        setTimeout(() => { targetEl.innerHTML = old; }, 950);
      }
    } catch {}
  }

  _onLiveTick(px) {
    if (!this.root) return;
    const mktEl = document.getElementById('ssdValMkt');
    if (mktEl) mktEl.textContent = `$${px.toFixed(2)}`;

    const lim = toNum(this.lastPlan?.limit_entry);
    const distEl = document.getElementById('ssdLimDist');
    if (distEl && lim !== null) {
      distEl.textContent = `សល់ $${Math.abs(px - lim).toFixed(2)}`;
    }
  }

  _renderCentAccount(deck) {
    const tier = deck?.cent_account?.tiers?.[this.selectedTier];
    const set = (id, txt) => { const el = document.getElementById(id); if (el) el.textContent = txt; };
    if (!tier) return;

    set('ssdCentLot', `${Number(tier.cent_lot).toFixed(2)} Lot`);
    set('ssdCentBal', `${Number(tier.balance_usc).toLocaleString()} USC`);
    set('ssdCentRisk', `-$${Number(tier.risk_usd).toFixed(2)}`);
    set('ssdCentRiskPct', `${Number(tier.risk_pct).toFixed(1)}% (-${tier.risk_usc} USC)`);
    set('ssdCentWin', `+$${Number(tier.tp1_usd).toFixed(2)}`);
    set('ssdCentWinUsc', `+${tier.tp1_usc} USC`);
  }

  update(data) {
    if (!data) return;
    this.lastData = data;
    this._ensureMounted();

    const deck = data.session_deck;
    const plan = data.brain?.precision_plan || data.brain?.plan || data.brain?.preview_plan || null;
    if (!deck) return;

    this.lastDeck = deck;
    this.lastPlan = plan;

    const sess = deck.session || {};
    const met = deck.metrics || {};
    const mode = String(deck.exec_mode || 'WAIT');
    const side = String(deck.side || 'NONE');
    const isBuy = side === 'BUY';

    const set = (id, txt) => { const el = document.getElementById(id); if (el) el.textContent = txt; };

    set('ssdTfTag', String(data.interval || '1h').toUpperCase());
    set('ssdSessionName', `${sess.name_km || '--'} (${sess.time_kh || '--'})`);
    set('ssdNextGolden', sess.next_golden_km || '');
    set('ssdMasterScore', `SCORE ${deck.master_score ?? 0}%`);

    const modeDot = document.getElementById('ssdModeDot');
    const execBadge = document.getElementById('ssdExecBadge');
    const verdictBox = document.getElementById('ssdVerdictBox');
    const headlineEl = document.getElementById('ssdHeadline');
    const ticketWrap = document.getElementById('ssdTicketWrap');

    let hIcon = 'clock';
    if (mode === 'HARD_BLOCK') {
      hIcon = 'shield-alert';
      if (modeDot) modeDot.className = 'w-2.5 h-2.5 rounded-full bg-rose-500 shrink-0';
      if (execBadge) {
        execBadge.textContent = 'HARD BLOCK';
        execBadge.className = 'px-2 py-0.5 rounded-full bg-rose-500/25 border border-rose-400/50 text-[9.5px] font-black text-rose-200 uppercase';
      }
      if (verdictBox) verdictBox.className = 'rounded-xl bg-rose-950/45 border border-rose-500/60 p-3 space-y-1.5';
      if (headlineEl) headlineEl.className = 'inline-flex items-center gap-1.5 text-xs sm:text-sm font-black text-rose-300 leading-snug';
    } else if (mode === 'MARKET_OR_LIMIT') {
      hIcon = isBuy ? 'trending-up' : 'trending-down';
      if (modeDot) modeDot.className = `w-2.5 h-2.5 rounded-full ${isBuy ? 'bg-emerald-400' : 'bg-rose-400'} animate-pulse shrink-0`;
      if (execBadge) {
        execBadge.textContent = `${side} READY`;
        execBadge.className = isBuy
          ? 'px-2 py-0.5 rounded-full bg-emerald-500/25 border border-emerald-400/55 text-[9.5px] font-black text-emerald-200 uppercase'
          : 'px-2 py-0.5 rounded-full bg-rose-500/25 border border-rose-400/55 text-[9.5px] font-black text-rose-200 uppercase';
      }
      if (verdictBox) verdictBox.className = `rounded-xl ${isBuy ? 'bg-emerald-950/40 border-emerald-400/55' : 'bg-rose-950/40 border-rose-400/55'} border p-3 space-y-1.5`;
      if (headlineEl) headlineEl.className = `inline-flex items-center gap-1.5 text-xs sm:text-sm font-black ${isBuy ? 'text-emerald-300' : 'text-rose-300'} leading-snug`;
    } else if (mode === 'LIMIT_ONLY') {
      hIcon = 'target';
      if (modeDot) modeDot.className = 'w-2.5 h-2.5 rounded-full bg-amber-400 shrink-0';
      if (execBadge) {
        execBadge.textContent = `${side} LIMIT ONLY`;
        execBadge.className = 'px-2 py-0.5 rounded-full bg-amber-400/20 border border-amber-400/50 text-[9.5px] font-black text-amber-200 uppercase';
      }
      if (verdictBox) verdictBox.className = 'rounded-xl bg-amber-950/35 border border-amber-400/45 p-3 space-y-1.5';
      if (headlineEl) headlineEl.className = 'inline-flex items-center gap-1.5 text-xs sm:text-sm font-black text-amber-300 leading-snug';
    } else {
      hIcon = 'clock';
      if (modeDot) modeDot.className = 'w-2.5 h-2.5 rounded-full bg-sky-400 shrink-0';
      if (execBadge) {
        execBadge.textContent = 'WAIT';
        execBadge.className = 'px-2 py-0.5 rounded-full bg-sky-500/20 border border-sky-400/40 text-[9.5px] font-black text-sky-200 uppercase';
      }
      if (verdictBox) verdictBox.className = 'rounded-xl bg-black/45 border border-violet-400/30 p-3 space-y-1.5';
      if (headlineEl) headlineEl.className = 'inline-flex items-center gap-1.5 text-xs sm:text-sm font-black text-sky-300 leading-snug';
    }

    if (headlineEl) headlineEl.innerHTML = `${dIcon(hIcon, 'w-4 h-4')}<span>${escHtml(deck.headline_km || '--')}</span>`;
    set('ssdReason', deck.reason_km || sess.strategy_km || '--');

    set('ssdStat100b', `${met.pass_100 ?? '--'}/100`);
    set('ssdStatHurst', `${Number(met.hurst || 0.5).toFixed(2)}`);
    set('ssdStatFill', `${Number(met.fill_prob_pct || 0).toFixed(0)}%`);
    const evVal = Number(met.ev_r || 0);
    set('ssdStatEv', `${evVal >= 0 ? '+' : ''}${evVal.toFixed(2)}R`);

    this._renderCentAccount(deck);

    // Render Right Ticket (លាក់តែពេល HARD_BLOCK ឬគ្មាន Plan ពិតប្រាកដ — មិនលាក់ពេល ANTI-CHASE ទេ!)
    if (!plan || !plan.sl || mode === 'HARD_BLOCK') {
      if (ticketWrap) ticketWrap.style.opacity = '0.45';
      set('ssdOrderTag', mode === 'HARD_BLOCK' ? 'BLOCKED' : 'NO PLAN');
      set('ssdValLim', '--');
      set('ssdValSl', '--');
      set('ssdValBe', '--');
      set('ssdValTp1', '--');
      set('ssdValTp2', '--');
      set('ssdValTp3', '--');
      return;
    }

    if (ticketWrap) ticketWrap.style.opacity = '1';
    const pxNow = this.livePrice || Number(plan.market_entry || data.price || 0);

    set('ssdOrderTag', mode === 'MARKET_OR_LIMIT' ? `${side} MARKET / LIMIT` : `${side} LIMIT (PULLBACK)`);
    set('ssdPlanId', plan.plan_id ? `LOCK #${plan.plan_id}` : 'LOCKED');
    set('ssdRrBadge', `R:R ${Number(plan.rr_limit || 0).toFixed(1)}:1`);

    const zoneEl = document.getElementById('ssdZoneLine');
    if (zoneEl) {
      zoneEl.innerHTML = `${dIcon('map-pin', 'w-3 h-3')}<span>${escHtml(plan.zone_km || '--')}</span>`;
    }

    const btnMkt = document.getElementById('ssdBtnMkt');
    const btnLim = document.getElementById('ssdBtnLim');
    if (btnMkt) {
      btnMkt.className = mode === 'MARKET_OR_LIMIT'
        ? 'rounded-xl bg-emerald-500/15 hover:bg-emerald-500/25 border-2 border-emerald-400/55 px-3 py-2 text-left active:scale-95 transition cursor-pointer'
        : 'rounded-xl bg-white/[.04] hover:bg-white/[.10] border border-white/15 px-3 py-2 text-left active:scale-95 transition cursor-pointer';
    }
    if (btnLim) {
      btnLim.className = mode !== 'MARKET_OR_LIMIT'
        ? 'rounded-xl bg-amber-400/16 hover:bg-amber-400/26 border-2 border-amber-400/60 px-3 py-2 text-left active:scale-95 transition cursor-pointer'
        : 'rounded-xl bg-amber-400/10 hover:bg-amber-400/18 border border-amber-400/35 px-3 py-2 text-left active:scale-95 transition cursor-pointer';
    }

    set('ssdLblMkt', `MARKET (${side})`);
    set('ssdMktHint', mode === 'MARKET_OR_LIMIT' ? `R:R ${Number(plan.rr_market || 0).toFixed(1)}:1` : 'ហាមដេញ');
    set('ssdValMkt', pxNow > 1000 ? `$${pxNow.toFixed(2)}` : '--');

    set('ssdLblLim', `${side} LIMIT (ណែនាំ)`);
    set('ssdLimDist', `សល់ $${Math.abs(pxNow - Number(plan.limit_entry)).toFixed(2)}`);
    set('ssdValLim', `$${Number(plan.limit_entry).toFixed(2)}`);

    set('ssdSlPips', `${plan.sl_pips || '--'}p`);
    set('ssdValSl', `$${Number(plan.sl).toFixed(2)}`);
    set('ssdValBe', `$${Number(plan.be || plan.be_trigger).toFixed(2)}`);
    set('ssdValTp1', `$${Number(plan.tp1).toFixed(2)}`);
    set('ssdValTp2', `$${Number(plan.tp2).toFixed(2)}`);
    set('ssdValTp3', `$${Number(plan.tp3).toFixed(2)}`);
  }
}

// Global Singleton Guard
const GLOBAL_KEY = '__tpSessionSniperDeckSingleton';
const singleton = (typeof window !== 'undefined' && window[GLOBAL_KEY])
  ? window[GLOBAL_KEY]
  : new SessionSniperDeck();

if (typeof window !== 'undefined' && !window[GLOBAL_KEY]) {
  window[GLOBAL_KEY] = singleton;
  singleton.init();
}

export const sessionSniperDeck = singleton;