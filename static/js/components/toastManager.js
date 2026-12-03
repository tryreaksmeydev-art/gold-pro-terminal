import { bus } from '../core/eventBus.js';
import { $, escHtml, toNum, playAlertChime } from '../core/utils.js';

const SIGNAL_COOLDOWN_MS = 30 * 60 * 1000; // 30 នាទី — ផែនការតែមួយលោតតែ ១ ដងគត់
const DANGER_COOLDOWN_MS = 15 * 60 * 1000; // 15 នាទី សម្រាប់សារព្រមានព័ត៌មានក្រហម USD
const GLOBAL_AUTO_GAP_MS = 60 * 1000;      // ឃ្លាតគ្នាយ៉ាងតិច 60 វិនាទីរវាងសារស្វ័យប្រវត្តិ ២
const TF_SWITCH_QUIET_MS = 4000;           // ផ្អាក 4 វិនាទីក្រោយចុចប្តូរ Timeframe
const ALLOWED_AUTO_TFS = new Set(['1h', '4h']); // លោតសារស្វ័យប្រវត្តិតែលើ 1H & 4H ប៉ុណ្ណោះ
const HISTORY_STORAGE_KEY = 'tp_toast_seen_v3';

const TOAST_ICONS = {
  buy: '<polyline points="23 6 13.5 15.5 8.5 10.5 1 18"/><polyline points="17 6 23 6 23 12"/>',
  sell: '<polyline points="23 18 13.5 8.5 8.5 13.5 1 6"/><polyline points="17 18 23 18 23 12"/>',
  win: '<path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/><polyline points="22 4 12 14.01 9 11.01"/>',
  warn: '<path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/>',
  danger: '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/>',
  info: '<path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.73 21a2 2 0 0 1-3.46 0"/>',
};

function renderToastIcon(type) {
  const path = TOAST_ICONS[type] || TOAST_ICONS.info;
  return `<svg class="w-3 h-3 inline-block shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${path}</svg>`;
}

class ToastManager {
  constructor() {
    this.aiToastAutoHide = null;
    this.priceAlertAutoHide = null;
    this.notifiedHistory = this._loadHistory();
    this.lastAutoPopupAt = 0;
    this.tfQuietUntil = 0;
    this.isHovered = false;
    this.lastData = null;
    this.lastBrain = null;
    this.lastSetup = null;
    this.auditLot = 0.01;
  }

  _loadHistory() {
    const map = new Map();
    try {
      const raw = JSON.parse(sessionStorage.getItem(HISTORY_STORAGE_KEY) || '{}');
      const now = Date.now();
      for (const [k, ts] of Object.entries(raw)) {
        if (typeof ts === 'number' && (now - ts) < SIGNAL_COOLDOWN_MS) {
          map.set(k, ts);
        }
      }
    } catch {}
    return map;
  }

  _saveHistory() {
    try {
      const obj = {};
      for (const [k, ts] of this.notifiedHistory.entries()) obj[k] = ts;
      sessionStorage.setItem(HISTORY_STORAGE_KEY, JSON.stringify(obj));
    } catch {}
  }

  init({ auditLot = 0.01 } = {}) {
    this.auditLot = Number(auditLot) || 0.01;
    this.dismissOppPill();

    // ផ្អាករាប់ម៉ោងបិទស្វ័យប្រវត្តិ ពេលដាក់ Mouse លើសារ
    const box = $('aiSignalToast');
    if (box && !box.dataset.hoverBound) {
      box.dataset.hoverBound = '1';
      box.addEventListener('mouseenter', () => {
        this.isHovered = true;
        clearTimeout(this.aiToastAutoHide);
      });
      box.addEventListener('mouseleave', () => {
        this.isHovered = false;
        this.aiToastAutoHide = setTimeout(() => this.dismissPopup(), 3000);
      });
    }

    bus.on('audit:lotChanged', ({ lot }) => {
      this.auditLot = Number(lot) || 0.01;
    });

    bus.on('interval:changed', () => {
      this.tfQuietUntil = Date.now() + TF_SWITCH_QUIET_MS;
    });

    bus.on('market:full', ({ data, fromCache, interval }) => {
      this.lastData = data || null;
      this.lastBrain = data?.brain || null;
      this.lastSetup = data?.setup || null;
      if (!fromCache && this.lastBrain) {
        this._evaluateBrainAlerts(data, this.lastBrain, interval || data?.interval);
      }
    });

    // សារពិតប្រាកដពី tpslTracker.js (ជើងដែលដាក់តាមដានផ្ទាល់) ឬការចុចដោយដៃ -> អនុញ្ញាតឱ្យបង្ហាញជានិច្ច
    bus.on('toast:popup', (opts) => this.showPopup(opts));
    bus.on('toast:priceAlert', ({ message }) => this.showPriceAlert(message));
    bus.on('signal:openLatest', () => this.openLatestSignal());
  }

  _canNotifyAuto(key, cooldownMs = SIGNAL_COOLDOWN_MS) {
    const now = Date.now();
    if (now < this.tfQuietUntil) return false;
    if ((now - this.lastAutoPopupAt) < GLOBAL_AUTO_GAP_MS) return false;
    if (!key) return false;

    const prev = this.notifiedHistory.get(key) || 0;
    if ((now - prev) < cooldownMs) return false;

    this.notifiedHistory.set(key, now);
    this.lastAutoPopupAt = now;
    if (this.notifiedHistory.size > 40) {
      const oldestKey = this.notifiedHistory.keys().next().value;
      if (oldestKey) this.notifiedHistory.delete(oldestKey);
    }
    this._saveHistory();
    return true;
  }

  showOppPill() {
    this.dismissOppPill();
  }

  dismissOppPill() {
    $('liveOppPill')?.classList.add('hidden');
  }

  showPriceAlert(message) {
    const box = $('alertToast');
    const msgEl = $('alertToastMsg');
    if (!box || !msgEl) return;

    box.style.position = 'fixed';
    box.style.top = '58px';
    box.style.right = '12px';
    box.style.left = 'auto';
    box.style.bottom = 'auto';
    box.style.zIndex = '10040';
    box.style.maxWidth = 'min(90vw, 330px)';

    msgEl.textContent = message;
    box.classList.remove('hidden');
    playAlertChime('win');

    clearTimeout(this.priceAlertAutoHide);
    this.priceAlertAutoHide = setTimeout(() => this.dismissPriceAlert(), 7000);
  }

  dismissPriceAlert() {
    clearTimeout(this.priceAlertAutoHide);
    $('alertToast')?.classList.add('hidden');
  }

  dismissPopup() {
    clearTimeout(this.aiToastAutoHide);
    $('aiSignalToast')?.classList.add('hidden');
  }

  showPopup({
    type = 'info',
    badge = 'AI',
    title = '',
    body = '',
    plan = null,
    showTrackBtn = false,
    playSound = true,
    autoHideMs = 5500,
  } = {}) {
    const box = $('aiSignalToast');
    const badgeEl = $('sigToastBadge');
    if (!box || !badgeEl) return;

    this.dismissOppPill();

    const borderMap = {
      buy: 'border-l-emerald-400',
      sell: 'border-l-rose-500',
      win: 'border-l-emerald-400',
      warn: 'border-l-amber-400',
      danger: 'border-l-rose-500',
      info: 'border-l-sky-400',
    };
    const badgeMap = {
      buy: 'bg-emerald-500 text-[#070b13]',
      sell: 'bg-rose-500 text-white',
      win: 'bg-emerald-400 text-[#070b13]',
      warn: 'bg-amber-400 text-[#070b13]',
      danger: 'bg-rose-600 text-white',
      info: 'bg-sky-500/25 text-sky-300 border border-sky-400/35',
    };

    box.className = `fixed z-[10050] rounded-xl bg-[#0c0820]/96 backdrop-blur-xl border border-violet-400/30 border-l-4 ${borderMap[type] || borderMap.info} shadow-[0_14px_38px_rgba(0,0,0,.85)] p-2.5 space-y-1.5`;
    box.style.top = 'auto';
    box.style.left = 'auto';
    box.style.right = '12px';
    box.style.bottom = '12px';
    box.style.width = 'min(92vw, 326px)';

    badgeEl.className = `inline-flex items-center gap-1 shrink-0 text-[9.5px] px-1.5 py-0.5 rounded-md font-black ${badgeMap[type] || badgeMap.info}`;
    badgeEl.innerHTML = `${renderToastIcon(type)}<span>${escHtml(badge)}</span>`;

    if ($('sigToastTitle')) $('sigToastTitle').textContent = title;
    if ($('sigToastBody')) $('sigToastBody').textContent = body;

    const gridEl = $('sigToastGrid');
    if (gridEl) {
      const entryVal = toNum(plan?.limit_entry ?? plan?.entry);
      const slVal = toNum(plan?.sl);
      if (plan && entryVal !== null && slVal !== null) {
        const tp1 = toNum(plan.tp1 ?? plan.tp);
        const tp2 = toNum(plan.tp2);
        if ($('stEntry')) $('stEntry').textContent = `$${entryVal.toFixed(2)}`;
        if ($('stSl')) $('stSl').textContent = `$${slVal.toFixed(2)}`;
        if ($('stTp1')) $('stTp1').textContent = tp1 !== null ? `$${tp1.toFixed(2)}` : '--';
        if ($('stTp2')) $('stTp2').textContent = tp2 !== null ? `$${tp2.toFixed(2)}` : '--';
        gridEl.classList.remove('hidden');
      } else {
        gridEl.classList.add('hidden');
      }
    }

    $('sigToastTrackBtn')?.classList.toggle('hidden', !showTrackBtn);
    box.classList.remove('hidden');

    if (playSound) playAlertChime(type === 'danger' || type === 'warn' ? 'warn' : 'win');
    clearTimeout(this.aiToastAutoHide);
    if (autoHideMs > 0) {
      this.aiToastAutoHide = setTimeout(() => {
        if (!this.isHovered) box.classList.add('hidden');
      }, autoHideMs);
    }
  }

  openLatestSignal() {
    const b = this.lastBrain;
    const card = this.lastData?.alert_card || this.lastData?.master_fusion?.alert_card;
    if (!b) return;

    const canTrade = Boolean(b.can_trade && (b.side === 'BUY' || b.side === 'SELL'));
    const isDanger = Boolean(b.status === 'BLOCKED' || b.is_danger);
    const p = canTrade ? (b.precision_plan || b.plan) : (b.precision_plan || b.preview_plan || this.lastSetup);

    if (canTrade) {
      const checks = Array.isArray(card?.badges) && card.badges.length
        ? card.badges.join(' • ')
        : (b.reasons?.[0] || 'ដាក់ SL ដាច់ខាតតាមផែនការ');
      this.showPopup({
        type: b.side === 'BUY' ? 'buy' : 'sell',
        badge: `${b.side} ${b.confidence_score || ''}% (${b.grade || ''})`,
        title: card?.title_km || b.action_km || `សញ្ញា ${b.side}`,
        body: checks,
        plan: p,
        showTrackBtn: true,
        playSound: false,
        autoHideMs: 8500,
      });
    } else if (isDanger) {
      this.showPopup({
        type: 'danger',
        badge: 'BLOCKED',
        title: b.action_km || 'ហានិភ័យខ្ពស់ — ហាមចូល',
        body: b.reasons?.[0] || 'សូមផ្អាកចូល Order សិន',
        playSound: false,
        autoHideMs: 6500,
      });
    } else {
      this.showPopup({
        type: 'info',
        badge: 'WAIT',
        title: b.action_km || 'កំពុងរង់ចាំចំណុចបញ្ជាក់',
        body: b.reasons?.[0] || 'រង់ចាំ Valid OB / FVG និងពិន្ទុ >= 68%',
        plan: p,
        playSound: false,
        autoHideMs: 6500,
      });
    }
  }

  _evaluateBrainAlerts(data, brain, interval) {
    const tf = String(interval || '1h').toLowerCase();

    // ១) លោតព្រមានព័ត៌មានក្រហម USD ពិតប្រាកដ (តែ ១ ដងក្នុង ១៥ នាទី)
    const newsSh = data?.news_shield || brain?.news_shield;
    if (newsSh?.blocked && newsSh?.event_title) {
      const newsKey = `USD_NEWS|${newsSh.event_title}`;
      if (this._canNotifyAuto(newsKey, DANGER_COOLDOWN_MS)) {
        this.showPopup({
          type: 'danger',
          badge: 'USD NEWS',
          title: `ផ្អាកជួញដូរ — ${newsSh.event_title}`,
          body: newsSh.reason_km || 'ជិតម៉ោងព័ត៌មានធំ USD — ការពារទៀនបោស SL',
          playSound: true,
          autoHideMs: 6500,
        });
      }
      return;
    }

    if (brain.exit_shield?.state === 'EXIT_NOW' && brain.exit_shield?.level === 'DANGER') {
      const dangerKey = `EXIT_NOW|${brain.exit_shield.title_km}`;
      if (this._canNotifyAuto(dangerKey, DANGER_COOLDOWN_MS)) {
        this.showPopup({
          type: 'danger',
          badge: 'DANGER',
          title: brain.exit_shield.title_km,
          body: brain.exit_shield.action_km || 'ផ្អាកជួញដូរជាបណ្តោះអាសន្ន',
          playSound: true,
          autoHideMs: 6500,
        });
      }
      return;
    }

    // ២) បើមានផ្ទាំង institutionalAlertBanner នៅខាងលើរួចហើយ -> មិនបាច់លោតសារសញ្ញាស្ទួននៅជ្រុងក្រោមស្តាំទេ!
    if ($('instAlertBanner')) return;

    // ៣) សារសញ្ញាស្វ័យប្រវត្តិ៖ លោតតែលើ 1H/4H + ពិន្ទុ >= 70% + មាន plan_id ថេរ (មិនលោតដដែលៗ)
    if (!ALLOWED_AUTO_TFS.has(tf)) return;

    const card = data?.alert_card || data?.master_fusion?.alert_card;
    const canTrade = Boolean(brain.can_trade && (brain.side === 'BUY' || brain.side === 'SELL'));
    const plan = canTrade ? (brain.precision_plan || brain.plan) : null;
    const score = Number(data?.master_fusion?.master_score ?? brain.confidence_score ?? 0);
    const isHighGrade = ['S+', 'A++', 'A+'].includes(String(brain.grade || ''));

    if (!canTrade || !isHighGrade || score < 70 || !plan?.plan_id || !plan.valid_poi || !plan.path_clear) {
      return;
    }

    const sigKey = card?.fingerprint || `PLAN|${tf}|${brain.side}|${plan.plan_id}`;
    if (!this._canNotifyAuto(sigKey, SIGNAL_COOLDOWN_MS)) return;

    const checks = Array.isArray(card?.badges) && card.badges.length
      ? card.badges.slice(0, 4).join(' • ')
      : (plan.zone_km || '');

    this.showPopup({
      type: brain.side === 'BUY' ? 'buy' : 'sell',
      badge: `${brain.side} ${tf.toUpperCase()} (${brain.grade})`,
      title: card?.title_km || `${brain.side} LIMIT @ $${Number(plan.limit_entry).toFixed(2)} (${score}%)`,
      body: checks,
      plan,
      showTrackBtn: true,
      playSound: true,
      autoHideMs: 6000,
    });
  }
}

export const toastManager = new ToastManager();