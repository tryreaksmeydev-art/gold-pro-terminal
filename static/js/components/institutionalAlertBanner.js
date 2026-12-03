import { bus } from '../core/eventBus.js';
import { $, escHtml } from '../core/utils.js';
import { tpslTracker } from './tpslTracker.js';

const MUTE_KEY = 'tp_inst_alert_muted_v1';
const AUTO_HIDE_MS = 14000;
const COOLDOWN_SAME_FP_MS = 10 * 60 * 1000; // 10 នាទី មិនឱ្យលោតផែនការដដែលឡើងវិញ

const ALERT_SVG = {
  target: '<circle cx="12" cy="12" r="10"/><circle cx="12" cy="12" r="6"/><circle cx="12" cy="12" r="2"/>',
  check: '<polyline points="20 6 9 17 4 12"/>',
  copy: '<rect x="9" y="9" width="13" height="13" rx="2" ry="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>',
  x: '<line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/>',
  bell: '<path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.73 21a2 2 0 0 1-3.46 0"/>',
  'bell-off': '<path d="M13.73 21a2 2 0 0 1-3.46 0"/><path d="M18.63 13A17.89 17.89 0 0 1 18 8"/><path d="M6.26 6.26A5.86 5.86 0 0 0 6 8c0 7-3 9-3 9h14"/><path d="M18 8a6 6 0 0 0-9.33-5"/><line x1="1" y1="1" x2="23" y2="23"/>',
  magnet: '<path d="m6 15-4-4 6.75-6.77a7.79 7.79 0 0 1 11 11L13 22l-4-4 6.39-6.36a2.14 2.14 0 0 0-3-3L6 15"/>',
  'arrow-right': '<line x1="5" y1="12" x2="19" y2="12"/><polyline points="12 5 19 12 12 19"/>',
};

function aIcon(name, cls = 'w-3.5 h-3.5') {
  return `<svg class="${cls} inline-block shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ALERT_SVG[name] || ''}</svg>`;
}

class InstitutionalAlertBanner {
  constructor() {
    this.el = null;
    this.muted = this._loadMuted();
    this.seenFingerprints = new Map();
    this.currentCard = null;
    this.currentPlan = null;
    this.hideTimer = null;
    this.isHovered = false;
  }

  _loadMuted() {
    try { return localStorage.getItem(MUTE_KEY) === '1'; } catch { return false; }
  }

  _saveMuted(val) {
    this.muted = Boolean(val);
    try { localStorage.setItem(MUTE_KEY, this.muted ? '1' : '0'); } catch {}
  }

  init() {
    this._mount();
    this._bindEvents();
  }

  _mount() {
    $('instAlertBanner')?.remove();
    const el = document.createElement('div');
    el.id = 'instAlertBanner';
    el.className = 'hidden fixed top-3 left-1/2 -translate-x-1/2 z-[10020] w-[min(460px,calc(100vw-16px))] rounded-2xl bg-[#0c0820]/96 backdrop-blur-2xl border border-amber-400/50 shadow-[0_20px_60px_rgba(0,0,0,.85)] overflow-hidden transition-all duration-200 select-none';

    el.innerHTML = `
      <div class="p-2.5 space-y-2 text-[10.5px]">
        <!-- Row 1: Header (TF + Grade + Title + Controls) -->
        <div class="flex items-center justify-between gap-2">
          <div class="flex items-center gap-1.5 min-w-0">
            <span id="iabSideDot" class="w-2.5 h-2.5 rounded-full bg-emerald-400 animate-pulse shrink-0"></span>
            <span id="iabSetupBadge" class="px-1.5 py-0.5 rounded bg-amber-400/20 border border-amber-400/50 text-[9px] font-black text-amber-200 uppercase shrink-0">VALID OB</span>
            <span id="iabTitle" class="text-[12px] font-black text-white truncate">--</span>
          </div>
          <div class="flex items-center gap-1 shrink-0">
            <span id="iabTime" class="text-[9px] font-bold text-slate-400 tabular-nums mr-0.5">--:--</span>
            <button id="iabBtnMute" type="button" title="បិទ/បើកសំឡេងជូនដំណឹង" class="w-6 h-6 rounded-lg bg-white/8 hover:bg-white/18 text-slate-200 flex items-center justify-center active:scale-95 transition cursor-pointer">${aIcon('bell', 'w-3 h-3')}</button>
            <button id="iabBtnClose" type="button" title="បិទ" class="w-6 h-6 rounded-lg bg-rose-500/20 hover:bg-rose-500/35 text-rose-200 flex items-center justify-center active:scale-95 transition cursor-pointer">${aIcon('x', 'w-3.5 h-3.5')}</button>
          </div>
        </div>

        <!-- Row 2: Institutional SMC/ICT Checklist Badges -->
        <div id="iabBadges" class="flex flex-wrap items-center gap-1 text-[9px] font-black"></div>

        <!-- Row 3: Exact MT5 Entry / SL / TP1 + Quick Actions -->
        <div class="flex flex-wrap items-center justify-between gap-1.5 rounded-xl bg-black/50 border border-white/10 px-2.5 py-1.5 tabular-nums">
          <div id="iabLevels" class="text-[10.5px] font-black text-amber-300 truncate">E: -- | SL: -- | TP1: --</div>
          <div class="flex items-center gap-1 shrink-0">
            <button id="iabBtnCopy" type="button" class="inline-flex items-center gap-1 px-2 py-1 rounded-lg bg-white/10 hover:bg-white/20 text-white text-[9.5px] font-black active:scale-95 transition cursor-pointer">${aIcon('copy', 'w-3 h-3')}<span>Copy</span></button>
            <button id="iabBtnPlot" type="button" class="inline-flex items-center gap-1 px-2 py-1 rounded-lg bg-amber-400 hover:bg-amber-300 text-[#070b13] text-[9.5px] font-black active:scale-95 transition cursor-pointer">${aIcon('target', 'w-3 h-3')}<span>ដាក់ក្រាហ្វ</span></button>
            <button id="iabBtnGoTf" type="button" class="hidden inline-flex items-center gap-1 px-2 py-1 rounded-lg bg-emerald-500/25 hover:bg-emerald-500/40 border border-emerald-400/50 text-emerald-200 text-[9.5px] font-black active:scale-95 transition cursor-pointer"><span>មើល TF</span>${aIcon('arrow-right', 'w-3 h-3')}</button>
          </div>
        </div>

        <!-- Row 4: 1-Line Institutional Context (Magnet + DOL + Macro) -->
        <div id="iabContext" class="flex items-center justify-between gap-2 text-[9px] font-bold text-slate-300 truncate">
          <span id="iabMagnetDol" class="inline-flex items-center gap-1 text-sky-300 truncate"></span>
          <span id="iabMacroSess" class="text-slate-400 truncate shrink-0"></span>
        </div>
      </div>

      <!-- Auto-hide progress bar -->
      <div class="h-0.5 w-full bg-white/10">
        <div id="iabProgress" class="h-full bg-amber-400 w-full transition-all ease-linear"></div>
      </div>
    `;

    document.body.appendChild(el);
    this.el = el;
    this._syncMuteIcon();
  }

  _bindEvents() {
    if (!this.el) return;

    this.el.addEventListener('mouseenter', () => {
      this.isHovered = true;
      clearTimeout(this.hideTimer);
    });
    this.el.addEventListener('mouseleave', () => {
      this.isHovered = false;
      this._scheduleAutoHide(5000);
    });

    $('iabBtnClose')?.addEventListener('click', () => this.hide());
    $('iabBtnMute')?.addEventListener('click', () => {
      this._saveMuted(!this.muted);
      this._syncMuteIcon();
    });

    $('iabBtnCopy')?.addEventListener('click', () => {
      if (!this.currentCard) return;
      this._copy(this.currentCard.levels_line, $('iabBtnCopy'));
    });

    $('iabBtnPlot')?.addEventListener('click', () => {
      const p = this.currentPlan;
      if (!p || !p.limit_entry || !p.sl || !p.tp1) return;
      const isMkt = this.currentCard?.exec_mode === 'MARKET_OR_LIMIT';
      const ent = isMkt ? (p.market_entry || p.limit_entry) : p.limit_entry;
      tpslTracker.openModal(-1);
      tpslTracker.setModalSide(p.side === 'SELL' ? 'SELL' : 'BUY');
      if ($('msEntry')) $('msEntry').value = Number(ent).toFixed(2);
      if ($('msSl')) $('msSl').value = Number(p.sl).toFixed(2);
      if ($('msTp')) $('msTp').value = Number(p.tp1).toFixed(2);
      this.hide();
    });

    $('iabBtnGoTf')?.addEventListener('click', () => {
      const tf = String(this.currentCard?.tf || '1h').toLowerCase();
      const btn = document.querySelector(`button[data-tf="${tf}"]`);
      if (btn) btn.click();
      else bus.emit('interval:changed', { interval: tf });
      this.hide();
    });

    bus.on('market:full', ({ data }) => {
      if (!data) return;
      const card = data.alert_card || data.master_fusion?.alert_card;
      const plan = data.brain?.precision_plan || data.brain?.plan || null;
      if (!card || !card.should_alert) return;
      this.showIfNew(card, plan, String(data.interval || '1h').toLowerCase());
    });
  }

  _syncMuteIcon() {
    const btn = $('iabBtnMute');
    if (!btn) return;
    btn.innerHTML = aIcon(this.muted ? 'bell-off' : 'bell', 'w-3 h-3');
    btn.className = this.muted
      ? 'w-6 h-6 rounded-lg bg-rose-500/20 text-rose-300 flex items-center justify-center active:scale-95 transition cursor-pointer'
      : 'w-6 h-6 rounded-lg bg-white/8 hover:bg-white/18 text-slate-200 flex items-center justify-center active:scale-95 transition cursor-pointer';
  }

  _playSoftChime() {
    if (this.muted) return;
    try {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtx) return;
      const ctx = new AudioCtx();
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = 'sine';
      osc.frequency.setValueAtTime(880, ctx.currentTime);
      osc.frequency.exponentialRampToValueAtTime(1174.66, ctx.currentTime + 0.14);
      gain.gain.setValueAtTime(0.06, ctx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.28);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start();
      osc.stop(ctx.currentTime + 0.28);
    } catch {}
  }

  async _copy(text, btn) {
    try {
      if (navigator.clipboard?.writeText) await navigator.clipboard.writeText(text);
      if (btn) {
        const old = btn.innerHTML;
        btn.innerHTML = `${aIcon('check', 'w-3 h-3')}<span>Copied</span>`;
        setTimeout(() => { btn.innerHTML = old; }, 900);
      }
    } catch {}
  }

  showIfNew(card, plan, activeTf) {
    const fp = String(card.fingerprint || '');
    if (!fp) return;

    const now = Date.now();
    const lastSeen = this.seenFingerprints.get(fp) || 0;
    if ((now - lastSeen) < COOLDOWN_SAME_FP_MS) return;

    this.seenFingerprints.set(fp, now);
    if (this.seenFingerprints.size > 40) {
      const oldestKey = this.seenFingerprints.keys().next().value;
      this.seenFingerprints.delete(oldestKey);
    }

    this.currentCard = card;
    this.currentPlan = plan;

    const isBuy = card.side === 'BUY';
    if (this.el) {
      this.el.className = `fixed top-3 left-1/2 -translate-x-1/2 z-[10020] w-[min(460px,calc(100vw-16px))] rounded-2xl bg-[#0c0820]/96 backdrop-blur-2xl border-2 ${isBuy ? 'border-emerald-400/65' : 'border-rose-400/65'} shadow-[0_20px_60px_rgba(0,0,0,.88)] overflow-hidden transition-all duration-200 select-none`;
    }
    if ($('iabSideDot')) {
      $('iabSideDot').className = `w-2.5 h-2.5 rounded-full ${isBuy ? 'bg-emerald-400' : 'bg-rose-400'} animate-pulse shrink-0`;
    }
    if ($('iabSetupBadge')) $('iabSetupBadge').textContent = card.setup_badge || 'SMC POI';
    if ($('iabTitle')) $('iabTitle').textContent = card.title_km || '--';
    if ($('iabTime')) {
      const d = new Date();
      $('iabTime').textContent = `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}:${String(d.getSeconds()).padStart(2, '0')}`;
    }

    if ($('iabBadges')) {
      const badges = Array.isArray(card.badges) ? card.badges : [];
      $('iabBadges').innerHTML = badges.map((b) => `
        <span class="px-1.5 py-0.5 rounded-md bg-emerald-500/15 border border-emerald-400/35 text-emerald-200">${escHtml(b)}</span>
      `).join('');
    }

    if ($('iabLevels')) $('iabLevels').textContent = card.levels_line || '--';

    const goTfBtn = $('iabBtnGoTf');
    if (goTfBtn) {
      const cardTf = String(card.tf || '').toLowerCase();
      goTfBtn.classList.toggle('hidden', !cardTf || cardTf === activeTf);
    }

    const leftParts = [card.magnet_km, card.dol_km].filter(Boolean);
    if ($('iabMagnetDol')) {
      $('iabMagnetDol').innerHTML = leftParts.length
        ? `${aIcon('magnet', 'w-3 h-3')}<span>${escHtml(leftParts.join(' • '))}</span>`
        : '<span>SMC/ICT Institutional Setup</span>';
    }
    const rightParts = [card.macro_km, card.session_km].filter(Boolean);
    if ($('iabMacroSess')) $('iabMacroSess').textContent = rightParts.join(' | ');

    this._playSoftChime();
    this._scheduleAutoHide(AUTO_HIDE_MS);
  }

  _scheduleAutoHide(ms) {
    clearTimeout(this.hideTimer);
    const bar = $('iabProgress');
    if (bar) {
      bar.style.transitionDuration = '0ms';
      bar.style.width = '100%';
      requestAnimationFrame(() => {
        bar.style.transitionDuration = `${ms}ms`;
        bar.style.width = '0%';
      });
    }
    this.hideTimer = setTimeout(() => {
      if (!this.isHovered) this.hide();
    }, ms);
  }

  hide() {
    clearTimeout(this.hideTimer);
    this.el?.classList.add('hidden');
  }
}

export const institutionalAlertBanner = new InstitutionalAlertBanner();