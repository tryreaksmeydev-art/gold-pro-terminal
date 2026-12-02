import { MAX_TPSL_SLOTS } from '../core/config.js';
import { bus } from '../core/eventBus.js';
import { Store } from '../core/storage.js';
import { $, escHtml, toNum } from '../core/utils.js';
import { chartEngine } from '../chart/chartEngine.js';
import { hudWidget } from './hudWidget.js';
import { auditScorecard } from './auditScorecard.js';

class TpSlTracker {
  constructor() {
    const raw = Store.get(Store.KEYS.TPSL, []);
    this.trackers = (Array.isArray(raw) ? raw : []).filter(
      (t) => t && Number.isFinite(Number(t.entry)) && Number.isFinite(Number(t.sl)) && Number.isFinite(Number(t.tp))
    );
    this.selectedIdx = -1;
    this.modalSide = 'BUY';
    this.hitBoxes = [];
    this.lastPrice = null;
    this._tickRaf = null;
    this._pendingPrice = null;
  }

  init() {
    chartEngine.registerOverlayLayer((ctx, plotW, plotH, helpers) => {
      this._drawZones(ctx, plotW, plotH, helpers);
    });

    const container = chartEngine.getContainer();
    if (container) {
      container.addEventListener('click', (e) => {
        if (!this.hitBoxes.length) return;
        const rc = container.getBoundingClientRect();
        const cx = e.clientX - rc.left;
        const cy = e.clientY - rc.top;
        for (let i = this.hitBoxes.length - 1; i >= 0; i--) {
          const b = this.hitBoxes[i];
          if (cx >= b.x1 && cx <= b.x2 && cy >= b.y1 && cy <= b.y2) {
            this.openModal(b.idx);
            break;
          }
        }
      });
    }

    bus.on('price:updated', ({ price }) => {
      if (!Number.isFinite(price) || price <= 0) return;
      this.lastPrice = price;
      this._pendingPrice = price;
      if (!this._tickRaf) {
        this._tickRaf = requestAnimationFrame(() => {
          this._tickRaf = null;
          if (this._pendingPrice !== null) {
            this._onPriceTick(this._pendingPrice);
            this._pendingPrice = null;
          }
        });
      }
    });

    this.renderSlotBar();
  }

  _save() {
    Store.set(Store.KEYS.TPSL, this.trackers);
  }

  _calcPnl(tr, px) {
    if (!Number.isFinite(px) || !tr) return { usd: 0, pips: 0 };
    const diff = tr.side === 'BUY' ? (px - tr.entry) : (tr.entry - px);
    return { usd: diff * (tr.lot || 0.01) * 100, pips: Math.round(diff * 10) };
  }

  renderSlotBar() {
    const bar = $('tpSlSlotBar');
    if (!bar) return;

    // លាក់របារទាំងស្រុងពេលគ្មានជើងតាមដាន (គ្មានប៊ូតុងទទេ + #1 + #2 + #3 រញ៉េរញ៉ៃ)
    const activeItems = this.trackers
      .map((tr, idx) => ({ tr, idx }))
      .filter((item) => Boolean(item.tr));

    if (!activeItems.length) {
      bar.innerHTML = '';
      bar.classList.add('hidden');
      return;
    }

    bar.classList.remove('hidden');
    bar.innerHTML = activeItems.map(({ tr, idx }) => {
      const r = this._calcPnl(tr, this.lastPrice || tr.entry);
      const isTp = tr.status === 'HIT_TP';
      const isSl = tr.status === 'HIT_SL';
      const pillTone = isTp
        ? 'border-emerald-400/60 bg-emerald-500/18 text-emerald-200'
        : isSl
          ? 'border-rose-400/60 bg-rose-500/18 text-rose-200'
          : tr.side === 'BUY'
            ? 'border-emerald-400/30 bg-emerald-500/10 text-slate-200 hover:border-emerald-400/55'
            : 'border-rose-400/30 bg-rose-500/10 text-slate-200 hover:border-rose-400/55';
      const dotCol = isTp || tr.side === 'BUY' ? 'bg-emerald-400' : 'bg-rose-400';
      const lbl = isTp ? 'TP' : isSl ? 'SL' : tr.side;
      const pnlCol = r.usd >= 0 ? 'text-emerald-300' : 'text-rose-300';

      return `<button type="button" data-tpsl-slot="${idx}" title="ចុចកែ ឬលុបជើង #${idx + 1}" class="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-lg border ${pillTone} text-[10px] font-bold whitespace-nowrap transition active:scale-95">
        <span class="w-1.5 h-1.5 rounded-full ${dotCol} shrink-0"></span>
        <span>#${idx + 1} ${escHtml(lbl)}</span>
        <span id="slot-pnl-${idx}" class="${pnlCol} tabular-nums font-black">${r.usd >= 0 ? '+' : ''}$${r.usd.toFixed(2)}</span>
      </button>`;
    }).join('');

    bar.querySelectorAll('[data-tpsl-slot]').forEach((btn) => {
      btn.addEventListener('click', () => this.openModal(Number(btn.dataset.tpslSlot)));
    });
  }

  _onPriceTick(price) {
    if (!Number.isFinite(price) || !this.trackers.length) return;
    let changed = false;

    this.trackers.forEach((tr, i) => {
      if (!tr) return;
      const r = this._calcPnl(tr, price);
      const el = $(`slot-pnl-${i}`);
      if (el) {
        const nextTxt = `${r.usd >= 0 ? '+' : ''}$${r.usd.toFixed(2)}`;
        if (el.textContent !== nextTxt) {
          el.textContent = nextTxt;
          el.className = `${r.usd >= 0 ? 'text-emerald-300' : 'text-rose-300'} tabular-nums font-black`;
        }
      }

      if (tr.status === 'ACTIVE') {
        const td = Math.abs(tr.tp - tr.entry);
        const sd = Math.abs(tr.entry - tr.sl);
        const fav = tr.side === 'BUY' ? (price - tr.entry) : (tr.entry - price);

        if (tr.side === 'BUY' ? price >= tr.tp : price <= tr.tp) {
          tr.status = 'HIT_TP';
          changed = true;
          bus.emit('toast:popup', {
            type: 'win',
            badge: `TP #${i + 1}`,
            title: `ជើង #${i + 1} ដល់ TP $${tr.tp.toFixed(2)}`,
            body: `ចំណេញ +$${Math.abs(r.usd).toFixed(2)}`,
            playSound: true,
            autoHideMs: 12000,
          });
        } else if (tr.side === 'BUY' ? price <= tr.sl : price >= tr.sl) {
          tr.status = 'HIT_SL';
          changed = true;
          bus.emit('toast:popup', {
            type: 'danger',
            badge: `SL #${i + 1}`,
            title: `ជើង #${i + 1} ប៉ះ SL $${tr.sl.toFixed(2)}`,
            body: `ខាត -$${Math.abs(r.usd).toFixed(2)} — បញ្ឈប់ភ្លាម`,
            playSound: true,
            autoHideMs: 12000,
          });
        } else if (!tr.beAlerted && td > 0.3 && fav >= td * 0.5) {
          tr.beAlerted = true;
          changed = true;
          bus.emit('toast:popup', {
            type: 'win',
            badge: `BE #${i + 1}`,
            title: `ជើង #${i + 1} ចំណេញ +$${r.usd.toFixed(2)}`,
            body: `រំកិល SL ស្មើដើម ($${tr.entry.toFixed(2)}) ដើម្បីការពារដើមទុន`,
            playSound: true,
            autoHideMs: 10000,
          });
        } else if (!tr.warnSlAlerted && sd > 0.3 && (-fav) >= sd * 0.55) {
          tr.warnSlAlerted = true;
          changed = true;
          bus.emit('toast:popup', {
            type: 'warn',
            badge: `SL WARN #${i + 1}`,
            title: `ជើង #${i + 1} ខាត -$${Math.abs(r.usd).toFixed(2)}`,
            body: `តម្លៃកៀក SL ($${tr.sl.toFixed(2)}) — ត្រៀមកាត់ខាតលឿន`,
            playSound: true,
            autoHideMs: 10000,
          });
        }
      }
    });

    if (changed) {
      this._save();
      this.renderSlotBar();
    }

    if (this.selectedIdx >= 0 && !$('tpSlModal')?.classList.contains('hidden')) {
      this._updateModalLiveStats(this.trackers[this.selectedIdx]);
    }
  }

  _drawZones(ctx, plotW, plotH, { priceToCoordinate, drawRoundRect }) {
    this.hitBoxes = [];
    if (!this.trackers.length) return;
    const boxW = Math.min(150, Math.max(104, plotW * 0.28));

    this.trackers.forEach((tr, i) => {
      if (!tr) return;
      const yE = priceToCoordinate(tr.entry);
      const yT = priceToCoordinate(tr.tp);
      const yS = priceToCoordinate(tr.sl);
      if (yE === null || yT === null || yS === null) return;

      const xR = plotW - 10 - i * 12;
      const xL = Math.max(8, xR - boxW);

      // ពណ៌ស្រទន់ការពារភ្នែក (Soft Translucent TP/SL Zones)
      ctx.fillStyle = 'rgba(16, 185, 129, 0.14)';
      ctx.fillRect(xL, Math.min(yE, yT), xR - xL, Math.max(Math.abs(yT - yE), 3));
      ctx.strokeStyle = 'rgba(52, 211, 153, 0.72)';
      ctx.lineWidth = 1.1;
      ctx.setLineDash([4, 3]);
      ctx.beginPath(); ctx.moveTo(xL, yT); ctx.lineTo(xR, yT); ctx.stroke();
      ctx.setLineDash([]);

      ctx.fillStyle = 'rgba(244, 63, 94, 0.14)';
      ctx.fillRect(xL, Math.min(yE, yS), xR - xL, Math.max(Math.abs(yS - yE), 3));
      ctx.strokeStyle = 'rgba(251, 113, 133, 0.72)';
      ctx.lineWidth = 1.1;
      ctx.setLineDash([4, 3]);
      ctx.beginPath(); ctx.moveTo(xL, yS); ctx.lineTo(xR, yS); ctx.stroke();
      ctx.setLineDash([]);

      ctx.strokeStyle = 'rgba(250, 204, 21, 0.85)';
      ctx.lineWidth = 1.2;
      ctx.beginPath(); ctx.moveTo(xL, yE); ctx.lineTo(xR, yE); ctx.stroke();

      const r = this._calcPnl(tr, this.lastPrice || tr.entry);
      ctx.font = '700 9px system-ui, sans-serif';
      ctx.textAlign = 'left';
      ctx.textBaseline = 'middle';
      ctx.fillStyle = '#6ee7b7';
      ctx.fillText(`TP #${i + 1}: $${tr.tp.toFixed(2)}`, xL + 5, yT + (yT < yE ? 9 : -9));
      ctx.fillStyle = '#fda4af';
      ctx.fillText(`SL #${i + 1}: $${tr.sl.toFixed(2)}`, xL + 5, yS + (yS > yE ? -9 : 9));

      drawRoundRect(ctx, xL + 2, yE - 9, Math.min(xR - xL - 4, 132), 18, 4.5);
      ctx.fillStyle = 'rgba(10, 7, 24, 0.92)';
      ctx.fill();
      ctx.strokeStyle = r.usd >= 0 ? 'rgba(52, 211, 153, 0.8)' : 'rgba(251, 113, 133, 0.8)';
      ctx.lineWidth = 1;
      ctx.stroke();

      ctx.fillStyle = r.usd >= 0 ? '#6ee7b7' : '#fda4af';
      ctx.fillText(`#${i + 1} ${tr.side} ${r.usd >= 0 ? '+' : ''}$${r.usd.toFixed(2)}`, xL + 7, yE + 0.5);

      this.hitBoxes.push({
        idx: i,
        x1: xL,
        y1: Math.min(yE, yT, yS) - 8,
        x2: xR,
        y2: Math.max(yE, yT, yS) + 8,
      });
    });
  }

  trackCurrentAiSignal() {
    const p = hudWidget.getActivePlan() || hudWidget.getPreviewPlan();
    const rawSide = hudWidget.getActiveSide();
    const side = (rawSide === 'BUY' || rawSide === 'SELL') ? rawSide : 'BUY';
    if (!p || toNum(p.entry) === null || toNum(p.sl) === null) return;

    let idx = this.trackers.findIndex((t) => !t || t.status !== 'ACTIVE');
    if (idx === -1) idx = this.trackers.length < MAX_TPSL_SLOTS ? this.trackers.length : 0;

    const lot = auditScorecard.getLot();
    this.trackers[idx] = {
      side,
      entry: Number(p.entry),
      sl: Number(p.sl),
      tp: Number(p.tp ?? p.tp1),
      lot,
      status: 'ACTIVE',
      beAlerted: false,
      warnSlAlerted: false,
    };
    this._save();
    this.renderSlotBar();
    chartEngine.scheduleOverlay();

    bus.emit('toast:popup', {
      type: 'info',
      badge: `TRACK #${idx + 1}`,
      title: `បានដាក់តាមដាន ${side} (${lot.toFixed(2)} Lot) លើក្រាហ្វិក`,
      body: 'ប្រព័ន្ធនឹងជូនដំណឹងពេលដល់ BE, ដល់ TP1 ឬពេលកៀក SL',
      playSound: false,
      autoHideMs: 5500,
    });
  }

  setModalSide(side) {
    this.modalSide = side;
    if ($('msBtnBuy')) {
      $('msBtnBuy').className = side === 'BUY'
        ? 'py-2 rounded-xl text-xs font-black border border-emerald-400 bg-emerald-500 text-[#070b13]'
        : 'py-2 rounded-xl text-xs font-bold border border-white/10 bg-white/5 text-slate-300';
    }
    if ($('msBtnSell')) {
      $('msBtnSell').className = side === 'SELL'
        ? 'py-2 rounded-xl text-xs font-black border border-rose-400 bg-rose-500 text-white'
        : 'py-2 rounded-xl text-xs font-bold border border-white/10 bg-white/5 text-slate-300';
    }
  }

  _updateModalLiveStats(tr) {
    if (!tr || !this.lastPrice) return;
    const r = this._calcPnl(tr, this.lastPrice);
    if ($('msStatus')) {
      $('msStatus').textContent = tr.status === 'HIT_TP' ? 'HIT TP' : tr.status === 'HIT_SL' ? 'HIT SL' : 'ACTIVE';
    }
    if ($('msPnl')) {
      $('msPnl').textContent = `${r.usd >= 0 ? '+' : ''}$${r.usd.toFixed(2)} (${r.pips >= 0 ? '+' : ''}${r.pips}p)`;
      $('msPnl').className = `text-sm font-black tabular-nums ${r.usd >= 0 ? 'text-emerald-400' : 'text-rose-400'}`;
    }
    if ($('msToTp')) $('msToTp').textContent = `${Math.round((tr.side === 'BUY' ? tr.tp - this.lastPrice : this.lastPrice - tr.tp) * 10)}p`;
    if ($('msToSl')) $('msToSl').textContent = `${Math.round((tr.side === 'BUY' ? this.lastPrice - tr.sl : tr.sl - this.lastPrice) * 10)}p`;
  }

  openModal(idx = -1) {
    if (idx === -1) {
      idx = this.trackers.findIndex((t) => !t);
      if (idx === -1) idx = this.trackers.length < MAX_TPSL_SLOTS ? this.trackers.length : 0;
    }
    this.selectedIdx = idx;
    const tr = this.trackers[idx];

    if ($('tpSlModalTitle')) {
      $('tpSlModalTitle').textContent = tr ? `តាមដាន / កែ TP & SL (#${idx + 1})` : `បន្ថែម TP & SL (#${idx + 1})`;
    }
    $('msDeleteBtn')?.classList.toggle('hidden', !tr);
    $('tpSlLiveStats')?.classList.toggle('hidden', !tr);

    if (tr) {
      this.setModalSide(tr.side);
      if ($('msEntry')) $('msEntry').value = tr.entry.toFixed(2);
      if ($('msSl')) $('msSl').value = tr.sl.toFixed(2);
      if ($('msTp')) $('msTp').value = tr.tp.toFixed(2);
      if ($('msLot')) $('msLot').value = (tr.lot || 0.01).toFixed(2);
      this._updateModalLiveStats(tr);
    } else {
      this.setModalSide(hudWidget.getActiveSide() === 'SELL' ? 'SELL' : 'BUY');
      if ($('msEntry')) $('msEntry').value = (this.lastPrice || 3650).toFixed(2);
      if ($('msLot')) $('msLot').value = auditScorecard.getLot().toFixed(2);
      this.quickSlTp(4, 8);
    }

    $('tpSlModal')?.classList.remove('hidden');
  }

  closeModal() {
    $('tpSlModal')?.classList.add('hidden');
  }

  quickSlTp(slDist, tpDist) {
    const e = parseFloat($('msEntry')?.value) || this.lastPrice || 3650;
    if ($('msSl')) $('msSl').value = (this.modalSide === 'BUY' ? e - slDist : e + slDist).toFixed(2);
    if ($('msTp')) $('msTp').value = (this.modalSide === 'BUY' ? e + tpDist : e - tpDist).toFixed(2);
  }

  autoFillFromAI() {
    const p = hudWidget.getActivePlan() || hudWidget.getPreviewPlan();
    if (!p) return;
    const e = toNum(p.entry ?? this.lastPrice);
    const s = toNum(p.sl);
    const t = toNum(p.tp ?? p.tp1);
    if (e === null || s === null || t === null) return;

    const side = hudWidget.getActiveSide();
    this.setModalSide(side === 'SELL' ? 'SELL' : (side === 'BUY' ? 'BUY' : (t >= e ? 'BUY' : 'SELL')));
    if ($('msEntry')) $('msEntry').value = e.toFixed(2);
    if ($('msSl')) $('msSl').value = s.toFixed(2);
    if ($('msTp')) $('msTp').value = t.toFixed(2);
  }

  save() {
    const e = parseFloat($('msEntry')?.value);
    const s = parseFloat($('msSl')?.value);
    const t = parseFloat($('msTp')?.value);
    const l = Math.max(0.01, parseFloat($('msLot')?.value) || 0.01);
    if (!e || !s || !t) return;

    if (this.modalSide === 'BUY' && (s >= e || t <= e)) {
      bus.emit('toast:popup', {
        type: 'warn',
        badge: 'INVALID SL/TP',
        title: 'លេខ BUY មិនត្រឹមត្រូវ',
        body: 'សម្រាប់ BUY៖ SL ត្រូវទាបជាង Entry ហើយ TP ត្រូវខ្ពស់ជាង Entry',
        playSound: false,
        autoHideMs: 5000,
      });
      return;
    }
    if (this.modalSide === 'SELL' && (s <= e || t >= e)) {
      bus.emit('toast:popup', {
        type: 'warn',
        badge: 'INVALID SL/TP',
        title: 'លេខ SELL មិនត្រឹមត្រូវ',
        body: 'សម្រាប់ SELL៖ SL ត្រូវខ្ពស់ជាង Entry ហើយ TP ត្រូវទាបជាង Entry',
        playSound: false,
        autoHideMs: 5000,
      });
      return;
    }

    this.trackers[this.selectedIdx] = {
      side: this.modalSide, entry: e, sl: s, tp: t, lot: l,
      status: 'ACTIVE', beAlerted: false, warnSlAlerted: false,
    };
    this._save();
    this.renderSlotBar();
    chartEngine.scheduleOverlay();
    this.closeModal();
  }

  removeSelected() {
    if (this.selectedIdx >= 0) {
      this.trackers.splice(this.selectedIdx, 1);
      this._save();
      this.renderSlotBar();
      chartEngine.scheduleOverlay();
    }
    this.closeModal();
  }
}

export const tpslTracker = new TpSlTracker();