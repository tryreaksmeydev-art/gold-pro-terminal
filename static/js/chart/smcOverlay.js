import { bus } from '../core/eventBus.js';

const LAYER_PREFS_KEY = 'tp_smc_extra_layers_v2';

function isForexWeekendUTC() {
  const now = new Date();
  const day = now.getUTCDay();
  const hr = now.getUTCHours();
  return day === 6 || (day === 5 && hr >= 22) || (day === 0 && hr < 22);
}

function smoothExp(cur, target, speed, dt) {
  if (!Number.isFinite(cur) || cur <= 0) return target;
  if (!Number.isFinite(target) || target <= 0) return cur;
  if (Math.abs(target - cur) < 0.002) return target;
  return cur + (target - cur) * (1 - Math.exp(-speed * dt));
}

function loadLayerPrefs() {
  try {
    const raw = JSON.parse(localStorage.getItem(LAYER_PREFS_KEY) || '{}');
    return {
      showTrendlines: raw.showTrendlines !== false,
      showPositionBox: raw.showPositionBox !== false,
      showSmoothCandles: raw.showSmoothCandles !== false,
    };
  } catch {
    return { showTrendlines: true, showPositionBox: true, showSmoothCandles: true };
  }
}

function saveLayerPrefs(prefs) {
  try {
    localStorage.setItem(LAYER_PREFS_KEY, JSON.stringify(prefs));
  } catch {}
}

export class SmcOverlay {
  constructor(chartContainer, canvasEl, chart, candleSeries) {
    this.container = chartContainer;
    this.canvas = canvasEl;
    this.ctx = canvasEl ? canvasEl.getContext('2d') : null;
    this.chart = chart;
    this.series = candleSeries;

    const saved = loadLayerPrefs();
    this.rafId = null;
    this.loopRafId = null;
    this._lastFrameTs = performance.now();

    this.showZones = true;
    this.showSignals = true;
    this.showTrendlines = saved.showTrendlines;
    this.showPositionBox = saved.showPositionBox;
    this.showSmoothCandles = saved.showSmoothCandles;

    this.smcData = null;
    this.signalsData = [];
    this.quantData = null;
    this.candlesData = [];
    this.trendlinesData = null;
    this.positionPlan = null;
    this.execMode = 'WAIT';
    this.lastCandleTime = null;
    this.lastInterval = '5m';
    this.customLayers = new Set();

    // MT5 60fps Anti-Glitch & Critically-Damped Price Smoother
    this.targetPx = 0;
    this.dispPx = 0;
    this.dispHigh = 0;
    this.dispLow = 0;
    this.tickDir = 0;
    this.lastTickFlashTs = 0;
    this._lastValidTickTs = 0;
    this._glitchCand = 0;
    this._glitchConfirmCnt = 0;
    this._recentTicks = [];

    this._syncNativeCandleStyle();

    bus.on('interval:changed', ({ interval }) => {
      if (interval && interval !== this.lastInterval) {
        this.lastInterval = interval;
        this.dispHigh = 0;
        this.dispLow = 0;
        this._glitchCand = 0;
        this._glitchConfirmCnt = 0;
        this._recentTicks = [];
      }
    });

    // ទទួលទិន្នន័យពេញពី market:full ដោយរក្សាភាពរលូននៃទៀនចុងក្រោយ (Zero Snap-Back)
    bus.on('market:full', ({ data }) => {
      if (!data) return;
      if (data.interval) this.lastInterval = String(data.interval).toLowerCase();
      this.trendlinesData = data.ict_smc?.trendlines || data.brain?.ict_smc?.trendlines || null;
      this.positionPlan = data.brain?.precision_plan || data.brain?.plan || data.brain?.preview_plan || null;
      this.execMode = String(data.master_fusion?.exec_mode || data.session_deck?.exec_mode || 'WAIT').toUpperCase();

      if (Array.isArray(data.candles) && data.candles.length) {
        const prevLast = this.candlesData.length ? this.candlesData[this.candlesData.length - 1] : null;
        const cleaned = [];

        for (let i = 0; i < data.candles.length; i++) {
          const c = data.candles[i];
          const o = Number(c.open);
          const h = Number(c.high);
          const l = Number(c.low);
          const cl = Number(c.close);
          if (![o, h, l, cl].every((v) => Number.isFinite(v) && v > 1000)) continue;

          // ការពារទៀន Glitch ដែលមានប្រវែងខុសប្រក្រតី (> $35 ក្នុង ១ ទៀន 5m)
          const safeH = Math.max(h, o, cl);
          const safeL = Math.min(l, o, cl);
          cleaned.push({ time: c.time, open: o, high: safeH, low: safeL, close: cl });
        }

        if (cleaned.length) {
          const newLast = cleaned[cleaned.length - 1];
          const serverPx = Number(data.bid || data.price || newLast.close || 0);

          // រក្សាភាពរលូនបើជាទៀនដដែល និងមាន Live Tick កំពុងរត់ស្រាប់
          const sameBar = prevLast && prevLast.time === newLast.time;
          const liveFresh = (performance.now() - this._lastValidTickTs) < 2500 && this.targetPx > 1000;

          if (sameBar && liveFresh) {
            const diffFromLive = Math.abs(newLast.close - this.targetPx);
            if (diffFromLive <= 5.0) {
              newLast.close = this.targetPx;
              newLast.high = Math.max(newLast.high, prevLast.high, this.targetPx);
              newLast.low = Math.min(newLast.low, prevLast.low, this.targetPx);
            }
          } else if (serverPx > 1000) {
            // ច្រោះករណី serverPx លោតខុសប្រភពមួយភ្លែត
            if (!this.targetPx || Math.abs(serverPx - this.targetPx) <= 10.0 || !liveFresh) {
              this.targetPx = serverPx;
              if (!this.dispPx || Math.abs(serverPx - this.dispPx) > 35) this.dispPx = serverPx;
            }
          }

          // ធានាថាទៀនចុងក្រោយមិនលោតហក់/ធ្លាក់ខុសពីតម្លៃពិត (Anti-Spike Guard)
          if (this.targetPx > 1000 && Math.abs(newLast.low - this.targetPx) > 9.0 && (newLast.open - newLast.low) > 10.0) {
            const refPrev = cleaned.length >= 2 ? cleaned[cleaned.length - 2] : newLast;
            const normalSpan = Math.max(3.5, Math.abs(refPrev.high - refPrev.low) * 2.4);
            if ((newLast.open - newLast.low) > normalSpan * 2.2) {
              newLast.low = Math.min(newLast.open, this.targetPx);
            }
          }

          this.candlesData = cleaned;
          this.lastCandleTime = newLast.time;
          if (!sameBar || !this.dispHigh || !this.dispLow) {
            this.dispHigh = newLast.high;
            this.dispLow = newLast.low;
          }
        }
      }
      if (!this.showSmoothCandles) this.scheduleRender();
    });

    // ទទួល Tick ផ្ទាល់ + ច្រោះ 3-Tick Anti-Spike (បំបាត់ទៀនក្រហមលោតចុះខុសប្រក្រតី ១០០%)
    bus.on('price:updated', ({ price, bid }) => {
      const px = Number(bid ?? price);
      if (!Number.isFinite(px) || px <= 1000) return;

      const now = performance.now();
      const dtSinceLast = now - this._lastValidTickTs;

      // ១) ពិនិត្យ Outlier Spike: បើលោត > $3.80 ក្នុង < 1.8 វិនាទី -> ទាមទារ 3 Ticks ជាប់គ្នាបញ្ជាក់សិន!
      if (this.targetPx > 1000) {
        const jump = Math.abs(px - this.targetPx);
        const maxSingleJump = dtSinceLast < 1800 ? 3.80 : 8.50;
        if (jump > maxSingleJump) {
          if (Math.abs(px - this._glitchCand) <= 2.20) {
            this._glitchConfirmCnt += 1;
          } else {
            this._glitchCand = px;
            this._glitchConfirmCnt = 1;
          }
          if (this._glitchConfirmCnt < 3) return;
        }
      }
      this._glitchCand = 0;
      this._glitchConfirmCnt = 0;
      this._lastValidTickTs = now;

      // ២) Median-of-3 Micro-Filter (កាត់បន្ថយការញ័រទៅមក +/- $0.10 ដូច MT5)
      this._recentTicks.push(px);
      if (this._recentTicks.length > 3) this._recentTicks.shift();
      let cleanPx = px;
      if (this._recentTicks.length === 3) {
        const s = [...this._recentTicks].sort((a, b) => a - b);
        cleanPx = s[1];
      }

      if (this.targetPx > 0 && Math.abs(cleanPx - this.targetPx) >= 0.02) {
        this.tickDir = cleanPx > this.targetPx ? 1 : -1;
        this.lastTickFlashTs = now;
      }
      this.targetPx = cleanPx;
      if (!this.dispPx) this.dispPx = cleanPx;

      if (this.candlesData.length) {
        const last = this.candlesData[this.candlesData.length - 1];
        last.close = cleanPx;
        if (cleanPx > last.high) last.high = cleanPx;
        if (cleanPx < last.low) last.low = cleanPx;
      }
    });

    document.addEventListener('visibilitychange', () => {
      if (!document.hidden) {
        this._lastFrameTs = performance.now();
        this._startSmoothLoop();
      }
    });

    setTimeout(() => this._mountCompactLayerMenu(), 160);
    this._startSmoothLoop();
  }

  _syncNativeCandleStyle() {
    if (!this.series?.applyOptions) return;
    if (this.showSmoothCandles) {
      // លាក់ទៀនជ្រុងដើម + ស្លាកតម្លៃញ័រដើម ឱ្យថ្លា ១០០% (រក្សា Zoom/Pan/AutoScale ដើមទាំងអស់)
      this.series.applyOptions({
        upColor: 'rgba(0,0,0,0)',
        downColor: 'rgba(0,0,0,0)',
        borderUpColor: 'rgba(0,0,0,0)',
        borderDownColor: 'rgba(0,0,0,0)',
        wickUpColor: 'rgba(0,0,0,0)',
        wickDownColor: 'rgba(0,0,0,0)',
        priceLineVisible: false,
        lastValueVisible: false,
      });
    } else {
      this.series.applyOptions({
        upColor: '#10d49e',
        downColor: '#f43f5e',
        borderUpColor: '#10d49e',
        borderDownColor: '#f43f5e',
        wickUpColor: '#10d49e',
        wickDownColor: '#f43f5e',
        priceLineVisible: true,
        lastValueVisible: true,
      });
    }
  }

  _startSmoothLoop() {
    if (this.loopRafId) return;
    const step = (now) => {
      this.loopRafId = requestAnimationFrame(step);
      if (document.hidden || !this.showSmoothCandles || !this.candlesData.length) return;
      const dt = Math.min(0.05, Math.max(0.001, (now - this._lastFrameTs) / 1000));
      this._lastFrameTs = now;

      if (this.targetPx > 1000) {
        this.dispPx = smoothExp(this.dispPx, this.targetPx, 11, dt);
      }
      const last = this.candlesData[this.candlesData.length - 1];
      if (last) {
        const tgtH = Math.max(last.high, last.open, this.dispPx || last.close);
        const tgtL = Math.min(last.low, last.open, this.dispPx || last.close);
        this.dispHigh = smoothExp(this.dispHigh || tgtH, tgtH, 14, dt);
        this.dispLow = smoothExp(this.dispLow || tgtL, tgtL, 14, dt);
      }
      this.renderNow(now);
    };
    this.loopRafId = requestAnimationFrame(step);
  }

  _mountCompactLayerMenu() {
    if (document.getElementById('btnCompactLayers')) return;

    const anchorLabel =
      document.getElementById('chkAiPanel')?.closest('label')
      || document.getElementById('chkScanner')?.closest('label')
      || document.querySelector('input[type="checkbox"]')?.closest('label');
    const bar = anchorLabel?.parentElement;
    if (!bar) return;

    const existingLabels = Array.from(bar.children).filter(
      (el) => el.tagName === 'LABEL' && el.querySelector('input[type="checkbox"]'),
    );
    if (!existingLabels.length) return;

    const btn = document.createElement('button');
    btn.id = 'btnCompactLayers';
    btn.type = 'button';
    btn.className = 'inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-white/8 hover:bg-white/15 border border-violet-400/40 text-slate-100 text-[10.5px] font-black active:scale-95 transition cursor-pointer shrink-0 select-none';
    btn.innerHTML = `
      <svg class="w-3.5 h-3.5 text-sky-300 shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <polygon points="12 2 2 7 12 12 22 7 12 2"/><polyline points="2 17 12 22 22 17"/><polyline points="2 12 12 17 22 12"/>
      </svg>
      <span>ស្រទាប់ &amp; AI</span>
      <span id="compactLayerBadge" class="px-1.5 py-0.2 rounded-full bg-sky-500/25 border border-sky-400/40 text-[9px] text-sky-200 tabular-nums">--</span>
      <svg class="w-3 h-3 text-slate-400 shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <polyline points="6 9 12 15 18 9"/>
      </svg>
    `;

    const expertBtn = document.getElementById('btnExpertAnalyst');
    if (expertBtn && expertBtn.parentElement === bar) {
      bar.insertBefore(btn, expertBtn);
    } else {
      bar.insertBefore(btn, existingLabels[0]);
    }

    document.getElementById('compactLayersPopover')?.remove();
    const pop = document.createElement('div');
    pop.id = 'compactLayersPopover';
    pop.className = 'hidden fixed z-[10030] w-[250px] rounded-2xl bg-[#0c0820]/96 backdrop-blur-2xl border border-violet-400/45 shadow-[0_18px_48px_rgba(0,0,0,.88)] p-2.5 space-y-2 select-none';
    pop.innerHTML = `
      <div class="flex items-center justify-between pb-1.5 border-b border-white/10">
        <span class="text-[10.5px] font-black text-amber-300">កំណត់ការបង្ហាញលើក្រាហ្វ</span>
        <button id="btnCloseLayerPop" type="button" class="text-[10px] font-black text-slate-400 hover:text-white px-1.5 py-0.5 rounded bg-white/5 cursor-pointer">បិទ</button>
      </div>
      <div id="compactLayerList" class="grid grid-cols-1 gap-1.5"></div>
    `;
    document.body.appendChild(pop);

    const listEl = pop.querySelector('#compactLayerList');
    const itemCls = 'flex items-center gap-2 w-full px-2.5 py-1.5 rounded-xl bg-white/[.04] hover:bg-white/[.10] border border-white/10 text-[10.5px] font-bold text-slate-100 cursor-pointer transition';
    for (const lbl of existingLabels) {
      lbl.className = itemCls;
      listEl.appendChild(lbl);
    }

    const sep = document.createElement('div');
    sep.className = 'pt-1 mt-0.5 border-t border-white/10 text-[9px] font-black text-sky-300/90 uppercase px-1';
    sep.textContent = 'ស្រទាប់ Pro Sniper & MT5';
    listEl.appendChild(sep);

    const makeExtraToggle = (id, labelText, checked, onChange) => {
      const lbl = document.createElement('label');
      lbl.className = itemCls;
      lbl.innerHTML = `
        <input id="${id}" type="checkbox" ${checked ? 'checked' : ''} class="accent-emerald-400 w-3.5 h-3.5 rounded cursor-pointer shrink-0" />
        <span class="truncate">${labelText}</span>
      `;
      const inp = lbl.querySelector('input');
      inp.addEventListener('change', () => onChange(inp.checked));
      return lbl;
    };

    listEl.appendChild(
      makeExtraToggle('chkSmoothCandles', 'ទៀនមូលរលូន MT5 Pro', this.showSmoothCandles, (v) => {
        this.setOptions({ showSmoothCandles: v });
      }),
    );
    listEl.appendChild(
      makeExtraToggle('chkTrendlines', 'បន្ទាត់ទ្រេត (Trendline)', this.showTrendlines, (v) => {
        this.setOptions({ showTrendlines: v });
      }),
    );
    listEl.appendChild(
      makeExtraToggle('chkPositionBox', 'ប្រអប់ TP/SL (TradingView)', this.showPositionBox, (v) => {
        this.setOptions({ showPositionBox: v });
      }),
    );

    const updateBadge = () => {
      const inputs = Array.from(listEl.querySelectorAll('input[type="checkbox"]'));
      const onCnt = inputs.filter((i) => i.checked).length;
      const badge = document.getElementById('compactLayerBadge');
      if (badge) badge.textContent = `${onCnt}/${inputs.length}`;
    };
    listEl.addEventListener('change', updateBadge);
    bus.on('radar:toggled', () => setTimeout(updateBadge, 20));
    updateBadge();

    const positionPopover = () => {
      const r = btn.getBoundingClientRect();
      const vw = window.innerWidth || 390;
      const popW = 250;
      const left = Math.max(8, Math.min(vw - popW - 8, r.right - popW));
      pop.style.left = `${Math.round(left)}px`;
      pop.style.top = `${Math.round(r.bottom + 6)}px`;
    };

    const togglePop = (force) => {
      const open = typeof force === 'boolean' ? force : pop.classList.contains('hidden');
      if (open) {
        positionPopover();
        updateBadge();
        pop.classList.remove('hidden');
      } else {
        pop.classList.add('hidden');
      }
    };

    btn.addEventListener('click', (e) => {
      e.stopPropagation();
      togglePop();
    });
    pop.querySelector('#btnCloseLayerPop')?.addEventListener('click', () => togglePop(false));
    document.addEventListener('click', (e) => {
      if (!pop.classList.contains('hidden') && !pop.contains(e.target) && !btn.contains(e.target)) {
        togglePop(false);
      }
    });
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') togglePop(false);
    });
    window.addEventListener('resize', () => {
      if (!pop.classList.contains('hidden')) positionPopover();
    }, { passive: true });
  }

  setOptions({ showZones, showSignals, showTrendlines, showPositionBox, showSmoothCandles } = {}) {
    if (typeof showZones === 'boolean') this.showZones = showZones;
    if (typeof showSignals === 'boolean') this.showSignals = showSignals;
    let persist = false;
    if (typeof showTrendlines === 'boolean') { this.showTrendlines = showTrendlines; persist = true; }
    if (typeof showPositionBox === 'boolean') { this.showPositionBox = showPositionBox; persist = true; }
    if (typeof showSmoothCandles === 'boolean') {
      this.showSmoothCandles = showSmoothCandles;
      this._syncNativeCandleStyle();
      persist = true;
    }
    if (persist) {
      saveLayerPrefs({
        showTrendlines: this.showTrendlines,
        showPositionBox: this.showPositionBox,
        showSmoothCandles: this.showSmoothCandles,
      });
    }
    this.scheduleRender();
  }

  setData({ smc, signals, quant, ictSmc, plan, execMode, candles } = {}) {
    if (smc !== undefined) this.smcData = smc;
    if (Array.isArray(signals)) this.signalsData = signals;
    if (quant !== undefined) this.quantData = quant;
    if (ictSmc?.trendlines !== undefined) this.trendlinesData = ictSmc.trendlines;
    if (plan !== undefined) this.positionPlan = plan;
    if (execMode !== undefined) this.execMode = String(execMode).toUpperCase();
    if (Array.isArray(candles) && candles.length && !this.candlesData.length) {
      this.candlesData = candles.map((c) => ({
        time: c.time,
        open: Number(c.open),
        high: Number(c.high),
        low: Number(c.low),
        close: Number(c.close),
      }));
      this.lastCandleTime = this.candlesData[this.candlesData.length - 1]?.time ?? null;
    }
    if (!this.showSmoothCandles) this.scheduleRender();
  }

  registerLayer(drawFn) {
    if (typeof drawFn !== 'function') return () => {};
    this.customLayers.add(drawFn);
    return () => this.customLayers.delete(drawFn);
  }

  scheduleRender() {
    if (this.showSmoothCandles && this.loopRafId) return; // ការពារកុំឱ្យគូសជាន់គ្នា ២ ដងក្នុង ១ Frame
    if (!this.rafId) {
      this.rafId = requestAnimationFrame((now) => this.renderNow(now));
    }
  }

  _drawRoundRect(ctx, x, y, w, h, r) {
    const rad = Math.min(r, w / 2, h / 2);
    ctx.beginPath();
    ctx.moveTo(x + rad, y);
    ctx.lineTo(x + w - rad, y);
    ctx.quadraticCurveTo(x + w, y, x + w, y + rad);
    ctx.lineTo(x + w, y + h - rad);
    ctx.quadraticCurveTo(x + w, y + h, x + w - rad, y + h);
    ctx.lineTo(x + rad, y + h);
    ctx.quadraticCurveTo(x, y + h, x, y + h - rad);
    ctx.lineTo(x, y + rad);
    ctx.quadraticCurveTo(x, y, x + rad, y);
    ctx.closePath();
  }

  _drawMiniArrow(ctx, cx, cy, isUp, color) {
    ctx.save();
    ctx.fillStyle = color;
    ctx.beginPath();
    if (isUp) {
      ctx.moveTo(cx, cy - 3);
      ctx.lineTo(cx - 3.2, cy + 2.5);
      ctx.lineTo(cx + 3.2, cy + 2.5);
    } else {
      ctx.moveTo(cx, cy + 3);
      ctx.lineTo(cx - 3.2, cy - 2.5);
      ctx.lineTo(cx + 3.2, cy - 2.5);
    }
    ctx.closePath();
    ctx.fill();
    ctx.restore();
  }

  _drawSilkyMt5Candles(ctx, tsScale, plotW, plotH, fullW, now) {
    if (!this.showSmoothCandles || !this.candlesData.length) return;

    const candles = this.candlesData;
    const len = candles.length;

    let step = 8;
    for (let i = len - 1; i >= 1; i--) {
      const x2 = tsScale.timeToCoordinate(candles[i].time);
      const x1 = tsScale.timeToCoordinate(candles[i - 1].time);
      if (x1 !== null && x2 !== null && Math.abs(x2 - x1) > 0.5) {
        step = Math.abs(x2 - x1);
        break;
      }
    }
    const cw = Math.max(2.8, Math.min(15, step * 0.65));
    const rad = Math.max(1.2, Math.min(3.0, cw * 0.28));

    let lastX = null;
    let lastOpen = 0;

    ctx.save();
    for (let i = 0; i < len; i++) {
      const c = candles[i];
      const x = tsScale.timeToCoordinate(c.time);
      if (x === null || x < -20 || x > plotW + 20) continue;

      const isLast = i === len - 1;
      const o = c.open;
      const cl = isLast && this.dispPx > 1000 ? this.dispPx : c.close;
      const h = isLast && this.dispHigh > 1000 ? Math.max(this.dispHigh, o, cl) : Math.max(c.high, o, cl);
      const l = isLast && this.dispLow > 1000 ? Math.min(this.dispLow, o, cl) : Math.min(c.low, o, cl);

      const yH = this.series.priceToCoordinate(h);
      const yL = this.series.priceToCoordinate(l);
      const yO = this.series.priceToCoordinate(o);
      const yC = this.series.priceToCoordinate(cl);
      if (yH === null || yL === null || yO === null || yC === null) continue;

      const isUp = cl >= o;
      const col = isUp ? '#10d49e' : '#f43f5e';

      ctx.strokeStyle = col;
      ctx.lineWidth = Math.max(1.1, Math.min(1.5, cw * 0.16));
      ctx.beginPath();
      ctx.moveTo(x, yH);
      ctx.lineTo(x, yL);
      ctx.stroke();

      const topY = Math.min(yO, yC);
      const bh = Math.max(2.0, Math.abs(yC - yO));
      ctx.fillStyle = col;
      this._drawRoundRect(ctx, x - cw / 2, topY, cw, bh, Math.min(rad, bh / 2));
      ctx.fill();

      if (isLast) {
        lastX = x;
        lastOpen = o;
      }
    }

    // ខ្សែតម្លៃរលូន + ចំណុចភ្លឺលោតរលូន + ស្លាកតម្លៃ MT5 លើអ័ក្សស្តាំ (ស៊ីគ្នា 100% មិនលោតកន្ត្រាក់)
    if (lastX !== null && this.dispPx > 1000 && !isForexWeekendUTC()) {
      const yPx = this.series.priceToCoordinate(this.dispPx);
      if (yPx !== null && yPx >= 6 && yPx <= plotH - 6) {
        const liveUp = this.dispPx >= lastOpen;
        const pulse = 0.5 + 0.5 * Math.sin(now * 0.0075);
        const flash = (now - this.lastTickFlashTs) < 220;

        ctx.strokeStyle = liveUp ? 'rgba(16, 212, 158, 0.65)' : 'rgba(244, 63, 94, 0.65)';
        ctx.lineWidth = flash ? 1.45 : 1.05;
        ctx.setLineDash([3, 3]);
        ctx.beginPath();
        ctx.moveTo(0, yPx);
        ctx.lineTo(plotW, yPx);
        ctx.stroke();
        ctx.setLineDash([]);

        ctx.beginPath();
        ctx.arc(lastX, yPx, (flash ? 5.2 : 3.6) + pulse * 4.2, 0, Math.PI * 2);
        ctx.fillStyle = liveUp
          ? `rgba(16, 212, 158, ${(0.36 - pulse * 0.24).toFixed(3)})`
          : `rgba(244, 63, 94, ${(0.36 - pulse * 0.24).toFixed(3)})`;
        ctx.fill();

        ctx.beginPath();
        ctx.arc(lastX, yPx, 2.7, 0, Math.PI * 2);
        ctx.fillStyle = liveUp ? '#10d49e' : '#f43f5e';
        ctx.fill();
      }
    }
    ctx.restore();

    // គូសស្លាកតម្លៃ MT5 នៅលើអ័ក្សស្តាំ (ក្រៅតំបន់ Clip) ដើម្បីឱ្យរត់រលូនស៊ីគ្នាជាមួយទៀន ១០០%
    if (this.dispPx > 1000 && !isForexWeekendUTC()) {
      const yPx = this.series.priceToCoordinate(this.dispPx);
      if (yPx !== null && yPx >= 10 && yPx <= plotH - 10) {
        const liveUp = this.dispPx >= lastOpen;
        const flash = (now - this.lastTickFlashTs) < 220;
        const axisW = Math.max(58, fullW - plotW);
        const pillX = plotW + 3;
        const pillW = Math.max(52, axisW - 6);
        const pillH = 20;

        ctx.save();
        this._drawRoundRect(ctx, pillX, yPx - pillH / 2, pillW, pillH, 4.5);
        ctx.fillStyle = flash
          ? (this.tickDir >= 0 ? '#10b981' : '#f43f5e')
          : (liveUp ? '#059669' : '#e11d48');
        ctx.fill();

        ctx.fillStyle = '#ffffff';
        ctx.font = '800 10px ui-sans-serif, system-ui, sans-serif';
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        ctx.fillText(this.dispPx.toFixed(2), pillX + pillW / 2, yPx + 0.5);
        ctx.restore();
      }
    }
  }

  _extractZones(smc) {
    if (!smc) return { bullObs: [], bearObs: [], fvgBull: [], fvgBear: [] };

    const bullObs = Array.isArray(smc.bullish_obs) && smc.bullish_obs.length
      ? smc.bullish_obs
      : (smc.demand_blocks || []).filter((b) => String(b.label || 'OB').toUpperCase() === 'OB');

    const bearObs = Array.isArray(smc.bearish_obs) && smc.bearish_obs.length
      ? smc.bearish_obs
      : (smc.supply_blocks || []).filter((b) => String(b.label || 'OB').toUpperCase() === 'OB');

    const fvgBull = Array.isArray(smc.fvg_bull) && smc.fvg_bull.length
      ? smc.fvg_bull
      : (smc.demand_blocks || []).filter((b) => String(b.label || '').toUpperCase() === 'FVG');

    const fvgBear = Array.isArray(smc.fvg_bear) && smc.fvg_bear.length
      ? smc.fvg_bear
      : (smc.supply_blocks || []).filter((b) => String(b.label || '').toUpperCase() === 'FVG');

    return { bullObs, bearObs, fvgBull, fvgBear };
  }

  _filterCleanZones(zones, maxItems = 2, isOB = true) {
    if (!Array.isArray(zones) || !zones.length) return [];

    const normalized = zones
      .map((z) => {
        const rawT = Number(z.top);
        const rawB = Number(z.bottom);
        const top = Math.max(rawT, rawB);
        const bottom = Math.min(rawT, rawB);
        const ce = Number.isFinite(Number(z.ce)) ? Number(z.ce) : (top + bottom) / 2;
        return {
          ...z,
          top,
          bottom,
          ce,
          st: Number(z.start_time || 0),
          strength: Number(z.strength || 50),
          mitigated: Boolean(z.mitigated),
          hasFvg: Boolean(z.has_fvg),
          fillPct: Number(z.fill_pct || 0),
        };
      })
      .filter((z) => Number.isFinite(z.top) && Number.isFinite(z.bottom) && z.top > 0);

    if (isOB) {
      normalized.sort((a, b) => (Number(!a.mitigated) - Number(!b.mitigated)) * -1
        || (Number(b.hasFvg) - Number(a.hasFvg))
        || (b.strength - a.strength)
        || (b.st - a.st));
    } else {
      normalized.sort((a, b) => (a.fillPct - b.fillPct) || (b.st - a.st));
    }

    const kept = [];
    for (const z of normalized) {
      if (kept.length >= maxItems) break;
      const zH = Math.max(0.05, z.top - z.bottom);
      const overlaps = kept.some((k) => {
        const inter = Math.min(z.top, k.top) - Math.max(z.bottom, k.bottom);
        if (inter <= 0) return false;
        const minH = Math.min(zH, Math.max(0.05, k.top - k.bottom));
        return (inter / minH) >= 0.45;
      });
      if (!overlaps) kept.push(z);
    }
    return kept;
  }

  _drawVolumeProfile(ctx, plotW, plotH) {
    if (!this.showZones || !this.quantData?.profile?.length) return;
    const maxBarW = Math.min(38, plotW * 0.09);
    const prof = this.quantData.profile;
    const barH = Math.max(2.5, Math.min(10, (plotH / prof.length) * 0.48));

    for (const item of prof) {
      const y = this.series.priceToCoordinate(item.p);
      if (y === null || y < 8 || y > plotH - 8) continue;
      const bw = Math.max(2, item.pct * maxBarW);
      ctx.fillStyle = item.is_poc ? 'rgba(250, 204, 21, 0.42)' : 'rgba(56, 189, 248, 0.10)';
      ctx.fillRect(plotW - bw - 2, y - barH / 2, bw, barH);
    }
  }

  _drawOrderBlocks(ctx, tsScale, plotW, plotH, blocks, isBullish, usedLabelYs) {
    const clean = this._filterCleanZones(blocks, 2, true);
    const rightEdge = plotW - 4;

    for (const b of clean) {
      const yT = this.series.priceToCoordinate(b.top);
      const yB = this.series.priceToCoordinate(b.bottom);
      if (yT === null || yB === null) continue;

      const rX = tsScale.timeToCoordinate(b.start_time);
      const sx = rX === null ? 0 : Math.max(0, Math.min(rightEdge - 40, rX));
      const topY = Math.min(yT, yB);
      const boxH = Math.max(Math.abs(yB - yT), 11);
      if (topY + boxH < 0 || topY > plotH) continue;

      const midY = topY + boxH / 2;
      const boxW = Math.max(14, rightEdge - sx);
      const fresh = !b.mitigated;

      const grad = ctx.createLinearGradient(sx, topY, rightEdge, topY);
      if (isBullish) {
        grad.addColorStop(0, fresh ? 'rgba(16, 185, 129, 0.22)' : 'rgba(16, 185, 129, 0.11)');
        grad.addColorStop(1, fresh ? 'rgba(16, 185, 129, 0.06)' : 'rgba(16, 185, 129, 0.02)');
        ctx.strokeStyle = fresh ? 'rgba(52, 211, 153, 0.78)' : 'rgba(52, 211, 153, 0.38)';
      } else {
        grad.addColorStop(0, fresh ? 'rgba(244, 63, 94, 0.22)' : 'rgba(244, 63, 94, 0.11)');
        grad.addColorStop(1, fresh ? 'rgba(244, 63, 94, 0.06)' : 'rgba(244, 63, 94, 0.02)');
        ctx.strokeStyle = fresh ? 'rgba(251, 113, 133, 0.78)' : 'rgba(251, 113, 133, 0.38)';
      }

      ctx.fillStyle = grad;
      ctx.fillRect(sx, topY, boxW, boxH);

      ctx.lineWidth = fresh ? 1.2 : 0.8;
      ctx.beginPath();
      ctx.moveTo(sx, topY);
      ctx.lineTo(rightEdge, topY);
      ctx.moveTo(sx, topY + boxH);
      ctx.lineTo(rightEdge, topY + boxH);
      ctx.stroke();

      ctx.fillStyle = isBullish
        ? (fresh ? '#10b981' : 'rgba(16, 185, 129, 0.55)')
        : (fresh ? '#f43f5e' : 'rgba(244, 63, 94, 0.55)');
      ctx.fillRect(sx, topY, fresh ? 3 : 1.8, boxH);

      if (boxH >= 15) {
        const yCe = this.series.priceToCoordinate(b.ce) ?? midY;
        ctx.strokeStyle = isBullish ? 'rgba(110, 231, 183, 0.35)' : 'rgba(253, 164, 175, 0.35)';
        ctx.lineWidth = 0.85;
        ctx.setLineDash([3, 4]);
        ctx.beginPath();
        ctx.moveTo(sx + 4, yCe);
        ctx.lineTo(rightEdge, yCe);
        ctx.stroke();
        ctx.setLineDash([]);
      }

      const tooClose = usedLabelYs.some((uy) => Math.abs(uy - midY) < 15);
      if (boxH >= 11 && !tooClose) {
        usedLabelYs.push(midY);
        const refPrice = isBullish ? b.top : b.bottom;
        const baseLbl = isBullish
          ? (b.hasFvg ? 'Bull OB+FVG' : 'Bull OB')
          : (b.hasFvg ? 'Bear OB+FVG' : 'Bear OB');
        const labelTxt = `${baseLbl} ${refPrice.toFixed(1)}`;

        ctx.font = '700 9px system-ui, sans-serif';
        const tw = ctx.measureText(labelTxt).width;
        const px = sx + 8;
        const ph = 14;

        this._drawRoundRect(ctx, px - 4, midY - ph / 2, tw + 8, ph, 3.5);
        ctx.fillStyle = 'rgba(7, 11, 20, 0.80)';
        ctx.fill();
        if (b.hasFvg) {
          ctx.strokeStyle = isBullish ? 'rgba(52, 211, 153, 0.65)' : 'rgba(251, 113, 133, 0.65)';
          ctx.lineWidth = 0.8;
          ctx.stroke();
        }

        ctx.fillStyle = isBullish ? '#6ee7b7' : '#fda4af';
        ctx.textAlign = 'left';
        ctx.textBaseline = 'middle';
        ctx.fillText(labelTxt, px, midY + 0.5);
      }
    }
  }

  _drawFvgZones(ctx, tsScale, plotW, plotH, fvgs, isBullish, usedLabelYs) {
    const clean = this._filterCleanZones(fvgs, 2, false);
    const rightEdge = plotW - 4;

    for (const f of clean) {
      const yT = this.series.priceToCoordinate(f.top);
      const yB = this.series.priceToCoordinate(f.bottom);
      if (yT === null || yB === null) continue;

      const rX = tsScale.timeToCoordinate(f.start_time);
      const sx = rX === null ? 0 : Math.max(0, Math.min(rightEdge - 36, rX));
      const topY = Math.min(yT, yB);
      const boxH = Math.max(Math.abs(yB - yT), 9);
      if (topY + boxH < 0 || topY > plotH) continue;

      const midY = topY + boxH / 2;
      const boxW = Math.max(12, rightEdge - sx);

      const grad = ctx.createLinearGradient(sx, topY, rightEdge, topY);
      if (isBullish) {
        grad.addColorStop(0, 'rgba(56, 189, 248, 0.16)');
        grad.addColorStop(1, 'rgba(56, 189, 248, 0.04)');
        ctx.strokeStyle = 'rgba(56, 189, 248, 0.50)';
      } else {
        grad.addColorStop(0, 'rgba(251, 146, 60, 0.16)');
        grad.addColorStop(1, 'rgba(251, 146, 60, 0.04)');
        ctx.strokeStyle = 'rgba(251, 146, 60, 0.50)';
      }

      ctx.fillStyle = grad;
      ctx.fillRect(sx, topY, boxW, boxH);

      ctx.lineWidth = 0.9;
      ctx.setLineDash([4, 3]);
      ctx.beginPath();
      ctx.moveTo(sx, topY);
      ctx.lineTo(rightEdge, topY);
      ctx.moveTo(sx, topY + boxH);
      ctx.lineTo(rightEdge, topY + boxH);
      ctx.stroke();
      ctx.setLineDash([]);

      if (boxH >= 13) {
        const yCe = this.series.priceToCoordinate(f.ce) ?? midY;
        ctx.strokeStyle = isBullish ? 'rgba(125, 211, 252, 0.52)' : 'rgba(253, 186, 116, 0.52)';
        ctx.lineWidth = 0.85;
        ctx.setLineDash([2, 3]);
        ctx.beginPath();
        ctx.moveTo(sx + 2, yCe);
        ctx.lineTo(rightEdge, yCe);
        ctx.stroke();
        ctx.setLineDash([]);
      }

      const tooClose = usedLabelYs.some((uy) => Math.abs(uy - midY) < 14);
      if (boxH >= 10 && !tooClose) {
        usedLabelYs.push(midY);
        const labelTxt = `${isBullish ? 'Bull FVG' : 'Bear FVG'} ${f.ce.toFixed(1)}`;
        ctx.font = '700 8.5px system-ui, sans-serif';
        const tw = ctx.measureText(labelTxt).width;
        const px = sx + 7;
        const ph = 13;

        this._drawRoundRect(ctx, px - 3, midY - ph / 2, tw + 6, ph, 3);
        ctx.fillStyle = 'rgba(7, 11, 20, 0.74)';
        ctx.fill();

        ctx.fillStyle = isBullish ? '#7dd3fc' : '#fdba74';
        ctx.textAlign = 'left';
        ctx.textBaseline = 'middle';
        ctx.fillText(labelTxt, px, midY + 0.5);
      }
    }
  }

  _drawDynamicTrendlines(ctx, tsScale, plotW, plotH) {
    if (!this.showTrendlines || !this.trendlinesData) return;

    const lines = [this.trendlinesData.bull, this.trendlinesData.bear].filter(Boolean);
    for (const tl of lines) {
      const x1 = tsScale.timeToCoordinate(tl.t1);
      const y1 = this.series.priceToCoordinate(tl.p1);
      const x2 = tsScale.timeToCoordinate(tl.t2);
      const y2 = this.series.priceToCoordinate(tl.p2);
      if (x1 === null || y1 === null || x2 === null || y2 === null || Math.abs(x2 - x1) < 2) continue;

      const slope = (y2 - y1) / (x2 - x1);
      const xEndRaw = tsScale.timeToCoordinate(tl.t_end);
      const xEnd = Math.min(plotW - 8, (xEndRaw !== null ? xEndRaw : x2) + 115);
      const yEnd = y1 + slope * (xEnd - x1);

      const isBull = tl.side === 'BUY';
      const isTouched = Boolean(tl.touched);

      ctx.save();
      ctx.beginPath();
      ctx.moveTo(x1, y1);
      ctx.lineTo(xEnd, yEnd);
      ctx.lineWidth = isTouched ? 2.4 : 1.75;
      ctx.strokeStyle = isBull
        ? (isTouched ? '#ffffff' : 'rgba(255, 255, 255, 0.82)')
        : (isTouched ? '#fbbf24' : 'rgba(251, 191, 36, 0.72)');
      if (!isTouched) ctx.setLineDash([6, 4]);
      ctx.stroke();
      ctx.setLineDash([]);

      ctx.fillStyle = isBull ? '#ffffff' : '#fbbf24';
      for (const [px, py] of [[x1, y1], [x2, y2]]) {
        if (px >= 0 && px <= plotW && py >= 0 && py <= plotH) {
          ctx.beginPath();
          ctx.arc(px, py, 3, 0, Math.PI * 2);
          ctx.fill();
        }
      }

      if (Number.isFinite(Number(tl.now_px)) && yEnd >= 10 && yEnd <= plotH - 10) {
        const lbl = `${isBull ? 'TL ▲' : 'TL ▼'} $${Number(tl.now_px).toFixed(1)}${isTouched ? ' ✓' : ''}`;
        ctx.font = '800 9px system-ui, sans-serif';
        const tw = ctx.measureText(lbl).width + 10;
        const th = 16;
        const bx = Math.max(8, Math.min(plotW - tw - 8, xEnd - tw));
        const by = Math.max(6, Math.min(plotH - th - 6, yEnd + (isBull ? 6 : -th - 6)));

        this._drawRoundRect(ctx, bx, by, tw, th, 4);
        ctx.fillStyle = isTouched
          ? (isBull ? 'rgba(16, 185, 129, 0.92)' : 'rgba(244, 63, 94, 0.92)')
          : 'rgba(15, 23, 42, 0.86)';
        ctx.fill();
        ctx.strokeStyle = isBull ? 'rgba(255, 255, 255, 0.55)' : 'rgba(251, 191, 36, 0.65)';
        ctx.lineWidth = 0.9;
        ctx.stroke();

        ctx.fillStyle = '#ffffff';
        ctx.textAlign = 'left';
        ctx.textBaseline = 'middle';
        ctx.fillText(lbl, bx + 5, by + th / 2 + 0.5);
      }
      ctx.restore();
    }
  }

  _drawTradingViewPositionBox(ctx, tsScale, plotW, plotH) {
    if (!this.showPositionBox || !this.positionPlan || this.execMode === 'HARD_BLOCK') return;

    const p = this.positionPlan;
    const side = String(p.side || '').toUpperCase();
    if (side !== 'BUY' && side !== 'SELL') return;

    const isActionable = this.execMode === 'LIMIT_ONLY' || this.execMode === 'MARKET_OR_LIMIT';
    if (!isActionable && (!p.valid_poi || !p.path_clear)) return;

    const entryPx = Number(this.execMode === 'MARKET_OR_LIMIT' ? (p.market_entry ?? p.limit_entry) : (p.limit_entry ?? p.entry));
    const slPx = Number(p.sl);
    const tp1Px = Number(p.tp1 ?? p.tp);
    const bePx = Number(p.be ?? p.be_trigger);
    if (![entryPx, slPx, tp1Px].every((v) => Number.isFinite(v) && v > 1000)) return;

    const yE = this.series.priceToCoordinate(entryPx);
    const ySl = this.series.priceToCoordinate(slPx);
    const yTp = this.series.priceToCoordinate(tp1Px);
    if (yE === null || ySl === null || yTp === null) return;

    const lastX = this.lastCandleTime !== null ? tsScale.timeToCoordinate(this.lastCandleTime) : null;
    const boxW = Math.min(138, Math.max(92, plotW * 0.17));
    const bx = lastX !== null
      ? Math.max(20, Math.min(plotW - boxW - 6, lastX + 6))
      : Math.max(20, plotW - boxW - 10);

    const alphaFill = isActionable ? 0.22 : 0.11;
    const alphaStroke = isActionable ? 0.85 : 0.45;

    const tpTop = Math.min(yE, yTp);
    const tpH = Math.max(4, Math.abs(yTp - yE));
    const slTop = Math.min(yE, ySl);
    const slH = Math.max(4, Math.abs(ySl - yE));

    const rewardUsd = Math.abs(tp1Px - entryPx);
    const riskUsd = Math.max(0.5, Math.abs(entryPx - slPx));
    const rr = rewardUsd / riskUsd;

    ctx.save();

    ctx.fillStyle = `rgba(16, 185, 129, ${alphaFill})`;
    ctx.fillRect(bx, tpTop, boxW, tpH);
    ctx.strokeStyle = `rgba(52, 211, 153, ${alphaStroke})`;
    ctx.lineWidth = isActionable ? 1.25 : 0.9;
    ctx.strokeRect(bx, tpTop, boxW, tpH);

    ctx.fillStyle = `rgba(244, 63, 94, ${alphaFill})`;
    ctx.fillRect(bx, slTop, boxW, slH);
    ctx.strokeStyle = `rgba(251, 113, 133, ${alphaStroke})`;
    ctx.lineWidth = isActionable ? 1.25 : 0.9;
    ctx.strokeRect(bx, slTop, boxW, slH);

    ctx.strokeStyle = isActionable ? '#f8fafc' : 'rgba(226, 232, 240, 0.55)';
    ctx.lineWidth = isActionable ? 1.5 : 1.0;
    ctx.beginPath();
    ctx.moveTo(bx, yE);
    ctx.lineTo(bx + boxW, yE);
    ctx.stroke();

    if (Number.isFinite(bePx) && bePx > 1000) {
      const yBe = this.series.priceToCoordinate(bePx);
      if (yBe !== null && yBe > tpTop + 4 && yBe < tpTop + tpH - 4) {
        ctx.strokeStyle = 'rgba(56, 189, 248, 0.72)';
        ctx.lineWidth = 0.9;
        ctx.setLineDash([3, 3]);
        ctx.beginPath();
        ctx.moveTo(bx + 2, yBe);
        ctx.lineTo(bx + boxW - 2, yBe);
        ctx.stroke();
        ctx.setLineDash([]);
      }
    }

    const tpTxt = `TP1 +$${rewardUsd.toFixed(1)} (${rr.toFixed(1)}R)`;
    ctx.font = '800 8.5px system-ui, sans-serif';
    const tpW = Math.min(boxW, ctx.measureText(tpTxt).width + 10);
    const tpPillY = side === 'BUY' ? Math.max(4, tpTop - 16) : Math.min(plotH - 18, tpTop + tpH + 2);
    this._drawRoundRect(ctx, bx + (boxW - tpW) / 2, tpPillY, tpW, 14, 3.5);
    ctx.fillStyle = isActionable ? 'rgba(16, 185, 129, 0.92)' : 'rgba(16, 185, 129, 0.55)';
    ctx.fill();
    ctx.fillStyle = '#ffffff';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(tpTxt, bx + boxW / 2, tpPillY + 7.5);

    const slTxt = `SL -$${riskUsd.toFixed(1)} (${Math.round(riskUsd * 10)}p)`;
    const slW = Math.min(boxW, ctx.measureText(slTxt).width + 10);
    const slPillY = side === 'BUY' ? Math.min(plotH - 18, slTop + slH + 2) : Math.max(4, slTop - 16);
    this._drawRoundRect(ctx, bx + (boxW - slW) / 2, slPillY, slW, 14, 3.5);
    ctx.fillStyle = isActionable ? 'rgba(244, 63, 94, 0.92)' : 'rgba(244, 63, 94, 0.55)';
    ctx.fill();
    ctx.fillStyle = '#ffffff';
    ctx.fillText(slTxt, bx + boxW / 2, slPillY + 7.5);

    const modePrefix = isActionable ? (this.execMode === 'MARKET_OR_LIMIT' ? side : `${side} LIM`) : `PREV ${side}`;
    const midTxt = `${modePrefix} $${entryPx.toFixed(1)}`;
    const midW = Math.min(boxW - 4, ctx.measureText(midTxt).width + 10);
    this._drawRoundRect(ctx, bx + (boxW - midW) / 2, yE - 7.5, midW, 15, 4);
    ctx.fillStyle = 'rgba(12, 8, 32, 0.92)';
    ctx.fill();
    ctx.strokeStyle = isActionable ? '#fbbf24' : 'rgba(148, 163, 184, 0.5)';
    ctx.lineWidth = 0.9;
    ctx.stroke();
    ctx.fillStyle = isActionable ? '#fde68a' : '#cbd5e1';
    ctx.fillText(midTxt, bx + boxW / 2, yE + 0.5);

    ctx.restore();
  }

  _drawStructureBreaks(ctx, tsScale, plotW, plotH) {
    const breaks = (this.smcData?.breaks || []).slice(-6);
    for (const br of breaks) {
      const y = this.series.priceToCoordinate(br.price);
      const x1 = tsScale.timeToCoordinate(br.start_time);
      const x2 = tsScale.timeToCoordinate(br.end_time);
      if (y === null || y < 8 || y > plotH - 8 || x2 === null || x2 < 0 || (x1 !== null && x1 > plotW)) continue;

      const sx = x1 === null ? 0 : Math.max(0, x1);
      const ex = Math.min(plotW - 4, x2);
      if (ex - sx < 12) continue;

      const bType = String(br.type || '').toUpperCase();
      const isUp = bType.endsWith('_UP');
      const isChoch = Boolean(br.is_choch) || String(br.label || '').toUpperCase() === 'CHOCH' || bType.includes('CHOCH');
      const midX = (sx + ex) / 2;

      if (isChoch) {
        const lineCol = isUp ? '#10b981' : '#f43f5e';
        const textCol = isUp ? '#a7f3d0' : '#fecdd3';

        ctx.strokeStyle = lineCol;
        ctx.lineWidth = 1.5;
        ctx.setLineDash([6, 3]);
        ctx.beginPath();
        ctx.moveTo(sx, y);
        ctx.lineTo(ex, y);
        ctx.stroke();
        ctx.setLineDash([]);

        const txt = 'CHoCH';
        ctx.font = '800 8.5px system-ui, sans-serif';
        const tw = ctx.measureText(txt).width;
        const bw = tw + 18;
        const bh = 14;
        const bx = Math.max(4, Math.min(plotW - bw - 4, midX - bw / 2));
        const by = isUp ? Math.max(4, y - bh - 3) : Math.min(plotH - bh - 4, y + 3);

        this._drawRoundRect(ctx, bx, by, bw, bh, 3.5);
        ctx.fillStyle = 'rgba(7, 11, 20, 0.88)';
        ctx.fill();
        ctx.strokeStyle = lineCol;
        ctx.lineWidth = 1;
        ctx.stroke();

        this._drawMiniArrow(ctx, bx + 7, by + bh / 2, isUp, lineCol);
        ctx.fillStyle = textCol;
        ctx.textAlign = 'left';
        ctx.textBaseline = 'middle';
        ctx.fillText(txt, bx + 13, by + bh / 2 + 0.5);
      } else {
        ctx.strokeStyle = isUp ? 'rgba(52, 211, 153, 0.65)' : 'rgba(248, 113, 113, 0.65)';
        ctx.lineWidth = 1;
        ctx.setLineDash([3, 3]);
        ctx.beginPath();
        ctx.moveTo(sx, y);
        ctx.lineTo(ex, y);
        ctx.stroke();
        ctx.setLineDash([]);

        ctx.font = '800 8px system-ui, sans-serif';
        ctx.fillStyle = isUp ? '#6ee7b7' : '#fda4af';
        ctx.textAlign = 'center';
        ctx.textBaseline = isUp ? 'bottom' : 'top';
        ctx.fillText('BOS', midX, isUp ? y - 2 : y + 2);
      }
    }
  }

  _drawSmcZones(ctx, tsScale, plotW, plotH) {
    if (!this.showZones || !this.smcData) return;

    const { bullObs, bearObs, fvgBull, fvgBear } = this._extractZones(this.smcData);
    const usedLabelYs = [];

    this._drawFvgZones(ctx, tsScale, plotW, plotH, fvgBull, true, usedLabelYs);
    this._drawFvgZones(ctx, tsScale, plotW, plotH, fvgBear, false, usedLabelYs);
    this._drawOrderBlocks(ctx, tsScale, plotW, plotH, bullObs, true, usedLabelYs);
    this._drawOrderBlocks(ctx, tsScale, plotW, plotH, bearObs, false, usedLabelYs);

    const usedRightYs = [];
    for (const lv of this.smcData.levels || []) {
      const y = this.series.priceToCoordinate(lv.price);
      if (y === null || y < 12 || y > plotH - 12) continue;
      if (usedRightYs.some((ry) => Math.abs(ry - y) < 16)) continue;
      usedRightYs.push(y);

      const rX = tsScale.timeToCoordinate(lv.time);
      const sx = rX === null ? 0 : Math.max(0, Math.min(plotW - 70, rX));
      const isHi = lv.kind === 'high';

      ctx.strokeStyle = isHi ? 'rgba(248, 113, 113, 0.55)' : 'rgba(52, 211, 153, 0.55)';
      ctx.lineWidth = 1;
      ctx.setLineDash([5, 4]);
      ctx.beginPath();
      ctx.moveTo(sx, y);
      ctx.lineTo(plotW - 4, y);
      ctx.stroke();
      ctx.setLineDash([]);

      ctx.font = '700 9px system-ui, sans-serif';
      const txt = `${lv.label} ${Number(lv.price).toFixed(1)}`;
      const tw = ctx.measureText(txt).width;
      const ly = isHi ? y - 9 : y + 9;
      this._drawRoundRect(ctx, plotW - tw - 14, ly - 6.5, tw + 8, 13, 3);
      ctx.fillStyle = 'rgba(7, 11, 20, 0.80)';
      ctx.fill();

      ctx.fillStyle = isHi ? '#fca5a5' : '#6ee7b7';
      ctx.textAlign = 'right';
      ctx.textBaseline = 'middle';
      ctx.fillText(txt, plotW - 10, ly);
    }

    this._drawStructureBreaks(ctx, tsScale, plotW, plotH);
  }

  _drawSignals(ctx, tsScale, plotW, plotH) {
    if (!this.showSignals || !Array.isArray(this.signalsData)) return;

    for (const sig of this.signalsData) {
      const x = tsScale.timeToCoordinate(sig.time);
      const y = this.series.priceToCoordinate(sig.price);
      if (x === null || y === null || x < -30 || x > plotW + 30) continue;

      if (sig.type === 'BUY') {
        const bw = 42, bh = 20, bx = x - bw / 2, by = Math.min(plotH - bh - 4, y + 10);
        ctx.fillStyle = '#16c784';
        ctx.beginPath();
        ctx.moveTo(x, by - 5); ctx.lineTo(x - 5, by + 1); ctx.lineTo(x + 5, by + 1);
        ctx.closePath(); ctx.fill();
        this._drawRoundRect(ctx, bx, by, bw, bh, 5);
        ctx.fillStyle = '#16c784'; ctx.fill();
        ctx.strokeStyle = 'rgba(255, 255, 255, 0.28)'; ctx.lineWidth = 1; ctx.stroke();
        ctx.font = '800 10px system-ui, sans-serif'; ctx.fillStyle = '#ffffff';
        ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
        ctx.fillText('BUY', x, by + bh / 2 + 0.5);
        if (sig.sublabel) {
          ctx.font = '700 8.5px system-ui, sans-serif'; ctx.fillStyle = '#6ee7b7';
          ctx.fillText(sig.sublabel, x, by + bh + 8);
        }
      } else if (sig.type === 'SELL') {
        const bw = 44, bh = 20, bx = x - bw / 2, by = Math.max(4, y - bh - 10);
        ctx.fillStyle = '#ef4444';
        ctx.beginPath();
        ctx.moveTo(x, by + bh + 5); ctx.lineTo(x - 5, by + bh - 1); ctx.lineTo(x + 5, by + bh - 1);
        ctx.closePath(); ctx.fill();
        this._drawRoundRect(ctx, bx, by, bw, bh, 5);
        ctx.fillStyle = '#ef4444'; ctx.fill();
        ctx.strokeStyle = 'rgba(255, 255, 255, 0.28)'; ctx.lineWidth = 1; ctx.stroke();
        ctx.font = '800 10px system-ui, sans-serif'; ctx.fillStyle = '#ffffff';
        ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
        ctx.fillText('SELL', x, by + bh / 2 + 0.5);
        if (sig.sublabel) {
          ctx.font = '700 8.5px system-ui, sans-serif'; ctx.fillStyle = '#fda4af';
          ctx.fillText(sig.sublabel, x, by - 7);
        }
      } else if (sig.type === 'TP1') {
        const bw = 32, bh = 16, bx = x - bw / 2, by = Math.max(4, y - bh - 8);
        this._drawRoundRect(ctx, bx, by, bw, bh, 4);
        ctx.fillStyle = 'rgba(16, 185, 129, 0.92)'; ctx.fill();
        ctx.font = '800 9px system-ui, sans-serif'; ctx.fillStyle = '#ffffff';
        ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
        ctx.fillText('TP1', x, by + bh / 2 + 0.5);
      } else if (sig.type === 'SL') {
        ctx.strokeStyle = '#ff4d6d'; ctx.lineWidth = 2;
        const cy = y - 10;
        ctx.beginPath();
        ctx.moveTo(x - 4, cy - 4); ctx.lineTo(x + 4, cy + 4);
        ctx.moveTo(x + 4, cy - 4); ctx.lineTo(x - 4, cy + 4);
        ctx.stroke();
        ctx.font = '800 8.5px system-ui, sans-serif'; ctx.fillStyle = '#fda4af';
        ctx.textAlign = 'center';
        ctx.fillText('SL', x, cy - 9);
      }
    }
  }

  _drawWeekendClosedBadge(ctx, plotW) {
    if (!isForexWeekendUTC() || plotW < 180) return;
    const txt = 'MARKET CLOSED | បិទចុងសប្តាហ៍';
    ctx.font = '800 9.5px system-ui, sans-serif';
    const tw = ctx.measureText(txt).width;
    const bw = tw + 24;
    const bh = 20;
    const bx = plotW - bw - 10;
    const by = 8;

    this._drawRoundRect(ctx, bx, by, bw, bh, 6);
    ctx.fillStyle = 'rgba(159, 18, 57, 0.82)';
    ctx.fill();
    ctx.strokeStyle = 'rgba(251, 113, 133, 0.65)';
    ctx.lineWidth = 1;
    ctx.stroke();

    ctx.fillStyle = '#fda4af';
    ctx.beginPath();
    ctx.arc(bx + 9, by + bh / 2, 3, 0, Math.PI * 2);
    ctx.fill();

    ctx.fillStyle = '#ffe4e6';
    ctx.textAlign = 'left';
    ctx.textBaseline = 'middle';
    ctx.fillText(txt, bx + 17, by + bh / 2 + 0.5);
  }

  renderNow(now = performance.now()) {
    this.rafId = null;
    if (!this.ctx || !this.container) return;

    const w = this.container.clientWidth;
    const h = this.container.clientHeight;
    if (!w || !h) return;

    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const targetW = Math.round(w * dpr);
    const targetH = Math.round(h * dpr);
    if (this.canvas.width !== targetW || this.canvas.height !== targetH) {
      this.canvas.width = targetW;
      this.canvas.height = targetH;
      this.canvas.style.width = `${w}px`;
      this.canvas.style.height = `${h}px`;
    }

    const ctx = this.ctx;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);

    const priceScale = this.chart.priceScale('right');
    const axisW = (typeof priceScale.width === 'function' ? priceScale.width() : 72) || 72;
    const plotW = Math.max(0, w - axisW);
    const plotH = Math.max(0, h - 26);
    const tsScale = this.chart.timeScale();

    ctx.save();
    ctx.beginPath();
    ctx.rect(0, 0, plotW, plotH);
    ctx.clip();

    this._drawVolumeProfile(ctx, plotW, plotH);
    this._drawSmcZones(ctx, tsScale, plotW, plotH);
    this._drawDynamicTrendlines(ctx, tsScale, plotW, plotH);
    this._drawTradingViewPositionBox(ctx, tsScale, plotW, plotH);
    this._drawSignals(ctx, tsScale, plotW, plotH);
    this._drawWeekendClosedBadge(ctx, plotW);

    for (const layerFn of this.customLayers) {
      try {
        layerFn(ctx, plotW, plotH, {
          priceToCoordinate: (p) => this.series.priceToCoordinate(p),
          drawRoundRect: (c, x, y, rw, rh, r) => this._drawRoundRect(c, x, y, rw, rh, r),
        });
      } catch (err) {
        console.error('[SmcOverlay:layer]', err);
      }
    }

    ctx.restore();

    // គូសទៀន MT5 Pro + ស្លាកតម្លៃអ័ក្សស្តាំចុងក្រោយ ដើម្បីឱ្យរលូនច្បាស់ 100% លើស្រទាប់ទាំងអស់
    ctx.save();
    ctx.beginPath();
    ctx.rect(0, 0, plotW, plotH);
    ctx.clip();
    this._drawSilkyMt5Candles(ctx, tsScale, plotW, plotH, w, now);
    ctx.restore();

    // គូសស្លាកតម្លៃអ័ក្សស្តាំក្រៅ Clip ឱ្យរត់ស៊ីគ្នាជាមួយទៀន 60fps
    if (this.showSmoothCandles && this.dispPx > 1000 && this.candlesData.length && !isForexWeekendUTC()) {
      const yPx = this.series.priceToCoordinate(this.dispPx);
      const lastOpen = this.candlesData[this.candlesData.length - 1].open;
      if (yPx !== null && yPx >= 10 && yPx <= plotH - 10) {
        const liveUp = this.dispPx >= lastOpen;
        const flash = (now - this.lastTickFlashTs) < 220;
        const pillX = plotW + 3;
        const pillW = Math.max(52, axisW - 6);
        const pillH = 20;

        ctx.save();
        this._drawRoundRect(ctx, pillX, yPx - pillH / 2, pillW, pillH, 4.5);
        ctx.fillStyle = flash
          ? (this.tickDir >= 0 ? '#10b981' : '#f43f5e')
          : (liveUp ? '#059669' : '#e11d48');
        ctx.fill();

        ctx.fillStyle = '#ffffff';
        ctx.font = '800 10px ui-sans-serif, system-ui, sans-serif';
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        ctx.fillText(this.dispPx.toFixed(2), pillX + pillW / 2, yPx + 0.5);
        ctx.restore();
      }
    }
  }
}