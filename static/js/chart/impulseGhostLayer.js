import { TF_SECONDS } from '../core/config.js';
import { bus } from '../core/eventBus.js';
import { toNum } from '../core/utils.js';
import { directFeed } from '../services/directFeed.js';

const AUDIT_STORAGE_KEY = 'tp_ghost_audit_v2';
const MAX_AUDIT_HISTORY = 30;

function isForexWeekendUTC() {
  const now = new Date();
  const day = now.getUTCDay();
  const hr = now.getUTCHours();
  return day === 6 || (day === 5 && hr >= 22) || (day === 0 && hr < 22);
}

/**
 * ImpulseGhostLayer V2 (Locked & Audited Pre-Candle Projection)
 * - ចាក់សោរទៀនព្យាករណ៍មិនឱ្យលោតភ្លឹបភ្លែត (Anti-Flicker Lock)
 * - ហាមគូសដេញតម្លៃហួសផ្លូវ ឬបញ្ច្រាស Order Book (Anti-Chase Filter)
 * - វាស់ភាពត្រឹមត្រូវផ្ទាល់ HIT / FAIL ដើម្បីបង្ហាញ % ត្រូវលើក្រាហ្វិក
 */
class ImpulseGhostLayer {
  constructor() {
    this.overlay = null;
    this.unregister = null;
    this.enabled = true;

    this.currentInterval = '5m';
    this.lastData = null;
    this.lastPrice = 0;
    this.lastCandleTime = 0;
    this.prevCandleTime = 0;
    this.tickHistory = [];
    this.depth = { bidPct: 50, askPct: 50 };

    // Locked Projection State
    this.lockedProj = null;
    this.cooldownUntilTs = 0;
    this.lastEvalTs = 0;
    this.flashResult = null; // { status: 'HIT'|'FAIL', until: ts, text: '' }

    this.auditHistory = this._loadAudit();
  }

  init(smcOverlay) {
    if (!smcOverlay || typeof smcOverlay.registerLayer !== 'function') return;
    if (this.unregister) this.unregister();

    this.overlay = smcOverlay;
    this.unregister = smcOverlay.registerLayer((ctx, plotW, plotH, helpers) => {
      this._draw(ctx, plotW, plotH, helpers);
    });

    this._bindEvents();
  }

  setEnabled(flag) {
    this.enabled = Boolean(flag);
    if (!this.enabled) this.lockedProj = null;
    this.overlay?.scheduleRender();
  }

  _loadAudit() {
    try {
      const raw = localStorage.getItem(AUDIT_STORAGE_KEY);
      const arr = raw ? JSON.parse(raw) : [];
      return Array.isArray(arr) ? arr.slice(-MAX_AUDIT_HISTORY) : [];
    } catch {
      return [];
    }
  }

  _saveAudit() {
    try {
      localStorage.setItem(AUDIT_STORAGE_KEY, JSON.stringify(this.auditHistory.slice(-MAX_AUDIT_HISTORY)));
    } catch {}
  }

  _recordAudit(proj, outcome) {
    if (!proj || proj.audited) return;
    proj.audited = true;
    this.auditHistory.push({
      ts: Date.now(),
      tf: proj.tf,
      side: proj.side,
      open: proj.open,
      target: proj.target,
      stop: proj.stop,
      outcome, // 'HIT' | 'FAIL'
    });
    if (this.auditHistory.length > MAX_AUDIT_HISTORY) {
      this.auditHistory = this.auditHistory.slice(-MAX_AUDIT_HISTORY);
    }
    this._saveAudit();
  }

  _getAuditStats() {
    const total = this.auditHistory.length;
    if (!total) return { total: 0, wins: 0, rate: 0 };
    const wins = this.auditHistory.filter((x) => x.outcome === 'HIT').length;
    return { total, wins, rate: Math.round((wins / total) * 100) };
  }

  _bindEvents() {
    bus.on('interval:changed', ({ interval }) => {
      if (interval) this.currentInterval = interval;
      this.lockedProj = null;
      this.flashResult = null;
      this.cooldownUntilTs = 0;
      this.tickHistory = [];
      this.overlay?.scheduleRender();
    });

    bus.on('market:full', ({ data }) => {
      if (!data) return;
      this.lastData = data;
      if (data.interval) this.currentInterval = data.interval;
      const candles = data.candles || [];
      if (candles.length >= 2) {
        this.lastCandleTime = Number(candles[candles.length - 1].time || 0);
        this.prevCandleTime = Number(candles[candles.length - 2].time || 0);
      }
      const px = toNum(data.bid) ?? toNum(data.price);
      if (px !== null && px > 1000) this.lastPrice = px;

      this._updateLockedOutcome(this.lastPrice);
      this._evaluateProjection(true);
      this.overlay?.scheduleRender();
    });

    bus.on('price:updated', ({ price, bid }) => {
      const px = toNum(bid) ?? toNum(price);
      if (!Number.isFinite(px) || px <= 1000) return;
      this.lastPrice = px;

      const now = Date.now();
      this.tickHistory.push({ ts: now, price: px });
      while (this.tickHistory.length > 2 && now - this.tickHistory[0].ts > 10000) {
        this.tickHistory.shift();
      }

      this._updateLockedOutcome(px);

      // វាយតម្លៃរកទៀនថ្មីត្រឹម 1 ដងក្នុង 800ms ដើម្បីកុំឱ្យស៊ី CPU និងកុំឱ្យលោតភ្លឹបភ្លែត
      if (!this.lockedProj && (now - this.lastEvalTs) >= 800) {
        this.lastEvalTs = now;
        this._evaluateProjection(false);
      }

      this.overlay?.scheduleRender();
    });

    bus.on('market:depth', (d) => {
      if (d) this.depth = d;
    });
  }

  _getVelocity10s() {
    if (this.tickHistory.length < 2) return 0;
    return this.tickHistory[this.tickHistory.length - 1].price - this.tickHistory[0].price;
  }

  _isCurrentCandleExhausted(atr) {
    const candles = this.lastData?.candles;
    if (!Array.isArray(candles) || !candles.length) return false;
    const last = candles[candles.length - 1];
    const hi = toNum(last?.high);
    const lo = toNum(last?.low);
    if (hi === null || lo === null) return false;
    return (hi - lo) >= atr * 1.75;
  }

  _isChasingLateMove(side, price, brain, data) {
    const plan = (brain?.can_trade && brain?.plan) ? brain.plan : (brain?.preview_plan || data?.setup);
    const entry = toNum(plan?.entry);
    const tp1 = toNum(plan?.tp ?? plan?.tp1);
    const sl = toNum(plan?.sl);
    if (entry === null || tp1 === null || sl === null) return false;

    const tpDist = Math.max(0.8, Math.abs(tp1 - entry));
    const favMove = side === 'BUY' ? (price - entry) : (entry - price);
    const progPct = (favMove / tpDist) * 100;

    const liveRew = side === 'BUY' ? (tp1 - price) : (price - tp1);
    const liveRisk = side === 'BUY' ? (price - sl) : (sl - price);
    const liveRr = (liveRew > 0 && liveRisk > 0) ? (liveRew / liveRisk) : 0;

    // បើតម្លៃរត់ហួស 35% នៃផ្លូវ TP1 ឬ R:R ធ្លាក់ក្រោម 1.15 -> ហាមគូសទៀនដេញតម្លៃ!
    return progPct >= 35 || (favMove > 1.2 && liveRr < 1.15);
  }

  _findLiquidityTarget(side, price, atr, data, brain) {
    const minReach = Math.max(2.5, atr * 1.35);
    const maxReach = Math.max(5.5, atr * 2.65);
    const candidates = [];

    const plan = (brain?.can_trade && brain?.plan) ? brain.plan : (brain?.preview_plan || data?.setup);
    const tp1 = toNum(plan?.tp ?? plan?.tp1);
    if (tp1 !== null) candidates.push({ p: tp1, tag: 'TP1' });

    const smc = data?.smc || {};
    for (const lv of (smc.levels || [])) {
      const lp = toNum(lv.price);
      if (lp !== null) candidates.push({ p: lp, tag: lv.label || 'LIQ' });
    }

    if (side === 'BUY') {
      for (const b of (smc.supply_blocks || [])) {
        if (String(b.label || 'OB').toUpperCase() === 'OB') {
          const bot = toNum(b.bottom);
          if (bot !== null) candidates.push({ p: bot - 0.35, tag: 'OB' });
        }
      }
      const valid = candidates
        .filter((c) => (c.p - price) >= minReach && (c.p - price) <= maxReach)
        .sort((a, b) => a.p - b.p);
      if (valid.length) return valid[0];
      return { p: Number((price + Math.min(maxReach, Math.max(minReach, atr * 1.75))).toFixed(2)), tag: 'ATR' };
    }

    for (const b of (smc.demand_blocks || [])) {
      if (String(b.label || 'OB').toUpperCase() === 'OB') {
        const top = toNum(b.top);
        if (top !== null) candidates.push({ p: top + 0.35, tag: 'OB' });
      }
    }
    const valid = candidates
      .filter((c) => (price - c.p) >= minReach && (price - c.p) <= maxReach)
      .sort((a, b) => b.p - a.p);
    if (valid.length) return valid[0];
    return { p: Number((price - Math.min(maxReach, Math.max(minReach, atr * 1.75))).toFixed(2)), tag: 'ATR' };
  }

  _hasImmediateWall(side, price, atr, data) {
    const wallDist = Math.max(1.5, atr * 0.85);
    const smc = data?.smc || {};
    if (side === 'BUY') {
      return (smc.supply_blocks || []).some((b) => {
        if (String(b.label || 'OB').toUpperCase() !== 'OB') return false;
        const bot = toNum(b.bottom);
        return bot !== null && bot > price && (bot - price) < wallDist;
      });
    }
    return (smc.demand_blocks || []).some((b) => {
      if (String(b.label || 'OB').toUpperCase() !== 'OB') return false;
      const top = toNum(b.top);
      return top !== null && top < price && (price - top) < wallDist;
    });
  }

  _updateLockedOutcome(price) {
    const p = this.lockedProj;
    if (!p || !Number.isFinite(price) || price <= 1000) return;

    const isBuy = p.side === 'BUY';
    const hitTarget = isBuy ? price >= (p.target - 0.25) : price <= (p.target + 0.25);
    const hitStop = isBuy ? price <= p.stop : price >= p.stop;

    const tfSec = TF_SECONDS[this.currentInterval] || 300;
    const maxHoldMs = Math.max(120000, tfSec * 2 * 1000);
    const expired = (Date.now() - p.createdAt) > maxHoldMs;

    if (hitTarget) {
      this._recordAudit(p, 'HIT');
      this.flashResult = {
        status: 'HIT',
        until: Date.now() + 5000,
        price: p.target,
        text: `✓ ត្រូវគោលដៅ $${p.target.toFixed(1)}!`,
      };
      this.lockedProj = null;
      this.cooldownUntilTs = Date.now() + 20000;
    } else if (hitStop) {
      this._recordAudit(p, 'FAIL');
      this.flashResult = {
        status: 'FAIL',
        until: Date.now() + 3500,
        price: p.stop,
        text: `✕ បែក SL $${p.stop.toFixed(1)}`,
      };
      this.lockedProj = null;
      // សម្រាក 45s ក្រោយខុស ដើម្បីកុំឱ្យគូសទៀនខុសជាប់ៗគ្នា
      this.cooldownUntilTs = Date.now() + 45000;
    } else if (expired) {
      this.lockedProj = null;
      this.cooldownUntilTs = Date.now() + 10000;
    }
  }

  _evaluateProjection(force) {
    if (!this.enabled || isForexWeekendUTC() || !this.lastData || this.lastPrice <= 1000) {
      this.lockedProj = null;
      return;
    }

    const data = this.lastData;
    const brain = data.brain || {};
    const news = data.news || {};

    // បើមានព័ត៌មានក្រហម ឬខួរក្បាលប្លុក -> បិទភ្លាម
    if (news.danger || brain.is_danger || brain.status === 'BLOCKED') {
      this.lockedProj = null;
      return;
    }

    // បើកំពុងចាក់សោរទៀនរួចហើយ ឬកំពុង Cooldown -> មិនបាច់គូសជាន់ថ្មីទេ (រក្សាស្ថេរភាព ១០០%)
    if (this.lockedProj || (!force && Date.now() < this.cooldownUntilTs)) return;

    const price = this.lastPrice;
    const atr = Math.max(0.8, toNum(data.atr) ?? 2.0);
    if (this._isCurrentCandleExhausted(atr)) return;

    const quant = data.quant || brain.quant || {};
    const smt = data.smt || brain.smt || {};
    const mtf = data.mtf || {};
    const ema20 = toNum(data.ema20) ?? price;
    const ema50 = toNum(data.ema50) ?? price;
    const vwap = toNum(quant.vwap) ?? price;
    const cvdPct = toNum(quant.cvd_pct) ?? 50;
    const cvdDiv = String(quant.cvd_divergence || 'NONE');
    const squeeze = String(quant.squeeze_state || 'NORMAL');
    const smtSig = String(smt.signal || 'NONE');
    const mtfAl = String(mtf.aligned || 'MIXED');
    const vel = this._getVelocity10s();
    const depth = this.depth || directFeed.getDepth();

    // កំណត់ទិសដៅបេក្ខជន (អាទិភាពតាម AI Brain ជាធំ)
    let side = null;
    if (brain.can_trade && (brain.side === 'BUY' || brain.side === 'SELL')) {
      side = brain.side;
    } else if (brain.score_breakdown?.candidate_side === 'BUY' || brain.score_breakdown?.candidate_side === 'SELL') {
      side = brain.score_breakdown.candidate_side;
    } else if (price > ema20 && ema20 > ema50 && vel >= 0.55) {
      side = 'BUY';
    } else if (price < ema20 && ema20 < ema50 && vel <= -0.55) {
      side = 'SELL';
    }
    if (!side) return;

    // តម្រងការពារសំខាន់បំផុត ៣៖
    // 1) ហាមដេញតម្លៃដែលរត់ហួសផ្លូវហើយ
    if (this._isChasingLateMove(side, price, brain, data)) return;

    // 2) ហាមគូសបញ្ច្រាស Order Book ខ្លាំង (ឧ. អ្នកទិញឈ្នះ >= 60% តែគូសចុះ)
    const oppBook = side === 'BUY' ? depth.askPct : depth.bidPct;
    if (oppBook >= 60) return;

    // 3) ហាមគូសបុកជញ្ជាំង OB ជិតមុខ
    if (this._hasImmediateWall(side, price, atr, data)) return;

    // គណនាពិន្ទុតឹង (ត្រូវការ Score >= 76 និងឆ្លងកាត់យ៉ាងតិច 4 កត្តា)
    let score = 0;
    let gates = 0;

    const bConf = Number(brain.confidence_score || 0);
    if (brain.can_trade && brain.side === side) {
      score += (brain.grade === 'A+' || brain.grade === 'A') ? 32 : 24;
      gates += 1;
    } else if (bConf >= 68 && brain.score_breakdown?.candidate_side === side) {
      score += 18;
      gates += 1;
    }

    const velFav = side === 'BUY' ? vel : -vel;
    if (squeeze === 'FIRING' || velFav >= 0.45) {
      score += 22;
      gates += 1;
    } else if (squeeze === 'COILING' && velFav >= 0.20) {
      score += 12;
    }

    const bookFav = side === 'BUY' ? depth.bidPct : depth.askPct;
    const cvdFav = side === 'BUY' ? (cvdPct >= 56 || cvdDiv === 'BULL_DIV') : (cvdPct <= 44 || cvdDiv === 'BEAR_DIV');
    if (bookFav >= 56 || cvdFav) {
      score += 20;
      gates += 1;
    }

    const trendFav = side === 'BUY' ? (price >= vwap && price >= ema20) : (price <= vwap && price <= ema20);
    const smtFav = (side === 'BUY' && smtSig === 'BULL_SMT') || (side === 'SELL' && smtSig === 'BEAR_SMT');
    const smtAgainst = (side === 'BUY' && smtSig === 'BEAR_SMT') || (side === 'SELL' && smtSig === 'BULL_SMT');
    if (smtAgainst) return;
    if (trendFav && (mtfAl === side || smtFav)) {
      score += 20;
      gates += 1;
    } else if (trendFav || mtfAl === side) {
      score += 12;
    }

    const targetObj = this._findLiquidityTarget(side, price, atr, data, brain);
    const reachUsd = Math.abs(targetObj.p - price);
    const minImpulseUsd = Math.max(2.5, atr * 1.35);
    if (reachUsd >= minImpulseUsd) {
      score += 10;
      gates += 1;
    }

    score = Math.max(0, Math.min(98, score));
    if (score < 76 || gates < 4 || reachUsd < minImpulseUsd) return;

    // កំណត់ SL ការពារដើមទុនច្បាស់លាស់ (យកតាម Plan ឬ 0.9x ATR)
    const planSl = toNum(brain?.plan?.sl ?? brain?.preview_plan?.sl);
    const defaultStopDist = Math.max(1.8, Math.min(reachUsd * 0.65, atr * 0.95));
    let stopPx = side === 'BUY' ? (price - defaultStopDist) : (price + defaultStopDist);
    if (planSl !== null) {
      const distPlanSl = side === 'BUY' ? (price - planSl) : (planSl - price);
      if (distPlanSl >= 1.2 && distPlanSl <= reachUsd * 0.85) stopPx = planSl;
    }

    // ចាក់សោរទៀនព្យាករណ៍ (Locked!)
    this.lockedProj = {
      tf: this.currentInterval,
      side,
      open: Number(price.toFixed(2)),
      target: Number(targetObj.p.toFixed(2)),
      stop: Number(stopPx.toFixed(2)),
      reachUsd: Number(reachUsd.toFixed(2)),
      score: Math.round(score),
      tag: targetObj.tag,
      wickTip: Number((side === 'BUY' ? targetObj.p + atr * 0.25 : targetObj.p - atr * 0.25).toFixed(2)),
      createdAt: Date.now(),
      audited: false,
    };
  }

  _draw(ctx, plotW, plotH, helpers) {
    if (!this.enabled || !this.overlay?.chart || isForexWeekendUTC()) return;

    const tsScale = this.overlay.chart.timeScale();
    const xLast = this.lastCandleTime ? tsScale.timeToCoordinate(this.lastCandleTime) : null;
    const xPrev = this.prevCandleTime ? tsScale.timeToCoordinate(this.prevCandleTime) : null;

    // បង្ហាញស្លាកលទ្ធផល HIT / FAIL មួយភ្លែតពេលចប់ជើង
    if (!this.lockedProj && this.flashResult && Date.now() < this.flashResult.until && xLast !== null) {
      const yF = helpers.priceToCoordinate(this.flashResult.price);
      if (yF !== null) {
        const isHit = this.flashResult.status === 'HIT';
        ctx.save();
        ctx.font = '800 10px system-ui, sans-serif';
        const tw = ctx.measureText(this.flashResult.text).width;
        const bw = tw + 14;
        const bx = Math.max(6, Math.min(plotW - bw - 6, xLast - bw / 2));
        const by = Math.max(8, Math.min(plotH - 26, yF - 10));
        helpers.drawRoundRect(ctx, bx, by, bw, 20, 5);
        ctx.fillStyle = isHit ? 'rgba(16, 185, 129, 0.92)' : 'rgba(225, 29, 72, 0.90)';
        ctx.fill();
        ctx.fillStyle = '#ffffff';
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        ctx.fillText(this.flashResult.text, bx + bw / 2, by + 10.5);
        ctx.restore();
      }
      return;
    }

    if (!this.lockedProj || xLast === null) return;
    const p = this.lockedProj;

    const yOpen = helpers.priceToCoordinate(p.open);
    const yTarget = helpers.priceToCoordinate(p.target);
    const yStop = helpers.priceToCoordinate(p.stop);
    const yWick = helpers.priceToCoordinate(p.wickTip);
    if (yOpen === null || yTarget === null) return;

    const barGap = (xPrev !== null && xLast > xPrev) ? Math.max(8, Math.min(26, xLast - xPrev)) : 12;
    const ghostW = Math.max(8, Math.min(16, barGap * 0.7));
    const xGhost = Math.min(plotW - 24, xLast + Math.max(barGap * 1.15, ghostW + 6));
    if (xGhost < 10 || xGhost > plotW - 10) return;

    const isBuy = p.side === 'BUY';
    const strokeCol = isBuy ? '#22d3ee' : '#f472b6';
    const fillTop = isBuy ? 'rgba(34, 211, 238, 0.26)' : 'rgba(244, 114, 182, 0.08)';
    const fillBot = isBuy ? 'rgba(34, 211, 238, 0.06)' : 'rgba(244, 114, 182, 0.26)';
    const textCol = isBuy ? '#cffafe' : '#fce7f3';

    const bodyTop = Math.min(yOpen, yTarget);
    const bodyH = Math.max(12, Math.abs(yTarget - yOpen));

    // គណនា % ដែលតម្លៃពិតកំពុងរត់តាមទៀន Ghost
    const fav = isBuy ? (this.lastPrice - p.open) : (p.open - this.lastPrice);
    const progPct = Math.max(0, Math.min(100, Math.round((fav / Math.max(0.5, p.reachUsd)) * 100)));
    const stats = this._getAuditStats();

    ctx.save();

    // 1) សរសៃទៀនព្យាករណ៍
    if (yWick !== null) {
      ctx.strokeStyle = strokeCol;
      ctx.lineWidth = 1.2;
      ctx.setLineDash([3, 3]);
      ctx.beginPath();
      ctx.moveTo(xGhost, yTarget);
      ctx.lineTo(xGhost, yWick);
      ctx.stroke();
      ctx.setLineDash([]);
    }

    // 2) តួទៀន Locked Ghost Body
    const grad = ctx.createLinearGradient(xGhost, bodyTop, xGhost, bodyTop + bodyH);
    grad.addColorStop(0, fillTop);
    grad.addColorStop(1, fillBot);
    ctx.fillStyle = grad;
    helpers.drawRoundRect(ctx, xGhost - ghostW / 2, bodyTop, ghostW, bodyH, 3);
    ctx.fill();

    ctx.strokeStyle = strokeCol;
    ctx.lineWidth = 1.6;
    ctx.setLineDash([4, 3]);
    ctx.stroke();
    ctx.setLineDash([]);

    // 3) ខ្សែគោលដៅ TP និងខ្សែ SL ការពារ
    ctx.strokeStyle = isBuy ? 'rgba(34, 211, 238, 0.78)' : 'rgba(244, 114, 182, 0.78)';
    ctx.lineWidth = 1.1;
    ctx.setLineDash([4, 4]);
    ctx.beginPath();
    ctx.moveTo(xGhost + ghostW / 2 + 2, yTarget);
    ctx.lineTo(plotW - 4, yTarget);
    ctx.stroke();
    ctx.setLineDash([]);

    if (yStop !== null && yStop > 8 && yStop < plotH - 8) {
      ctx.strokeStyle = 'rgba(251, 113, 133, 0.75)';
      ctx.lineWidth = 1.1;
      ctx.setLineDash([2, 3]);
      ctx.beginPath();
      ctx.moveTo(xGhost - ghostW, yStop);
      ctx.lineTo(xGhost + ghostW + 18, yStop);
      ctx.stroke();
      ctx.setLineDash([]);

      ctx.font = '800 8.5px system-ui, sans-serif';
      ctx.fillStyle = '#fda4af';
      ctx.textAlign = 'left';
      ctx.textBaseline = 'middle';
      ctx.fillText(`SL ${p.stop.toFixed(1)}`, xGhost + ghostW + 20, yStop);
    }

    // 4) ផ្លាកប្រាប់គោលដៅ + ភាពត្រូវផ្ទាល់ (Audit Win Rate)
    const auditTxt = stats.total > 0 ? ` • ត្រូវ ${stats.rate}% (${stats.wins}/${stats.total})` : ' • LOCKED';
    const progTxt = progPct > 0 ? ` • រត់ ${progPct}%` : '';
    const label = `🔒 ${isBuy ? '▲' : '▼'} $${p.target.toFixed(1)} (${isBuy ? '+' : '-'}$${p.reachUsd.toFixed(1)}${progTxt}${auditTxt})`;

    ctx.font = '800 9.5px system-ui, sans-serif';
    const tw = ctx.measureText(label).width;
    const bw = tw + 14;
    const bh = 19;
    const bx = Math.max(6, Math.min(plotW - bw - 6, xGhost - bw / 2));
    const by = isBuy
      ? Math.max(6, bodyTop - bh - 12)
      : Math.min(plotH - bh - 6, bodyTop + bodyH + 12);

    helpers.drawRoundRect(ctx, bx, by, bw, bh, 5);
    ctx.fillStyle = 'rgba(7, 13, 26, 0.92)';
    ctx.fill();
    ctx.strokeStyle = strokeCol;
    ctx.lineWidth = 1.2;
    ctx.stroke();

    ctx.fillStyle = textCol;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(label, bx + bw / 2, by + bh / 2 + 0.5);

    ctx.restore();
  }
}

export const impulseGhostLayer = new ImpulseGhostLayer();