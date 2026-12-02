function isForexWeekendUTC() {
  const now = new Date();
  const day = now.getUTCDay();
  const hr = now.getUTCHours();
  return day === 6 || (day === 5 && hr >= 22) || (day === 0 && hr < 22);
}

export class SmcOverlay {
  constructor(chartContainer, canvasEl, chart, candleSeries) {
    this.container = chartContainer;
    this.canvas = canvasEl;
    this.ctx = canvasEl ? canvasEl.getContext('2d') : null;
    this.chart = chart;
    this.series = candleSeries;

    this.rafId = null;
    this.showZones = true;
    this.showSignals = true;
    this.smcData = null;
    this.signalsData = [];
    this.quantData = null;
    this.customLayers = new Set();
  }

  setOptions({ showZones, showSignals } = {}) {
    if (typeof showZones === 'boolean') this.showZones = showZones;
    if (typeof showSignals === 'boolean') this.showSignals = showSignals;
    this.scheduleRender();
  }

  setData({ smc, signals, quant } = {}) {
    if (smc !== undefined) this.smcData = smc;
    if (Array.isArray(signals)) this.signalsData = signals;
    if (quant !== undefined) this.quantData = quant;
    this.scheduleRender();
  }

  registerLayer(drawFn) {
    if (typeof drawFn !== 'function') return () => {};
    this.customLayers.add(drawFn);
    return () => this.customLayers.delete(drawFn);
  }

  scheduleRender() {
    if (!this.rafId) {
      this.rafId = requestAnimationFrame(() => this.renderNow());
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

      // Gradient fill: Fresh OB ច្បាស់ជាង Mitigated OB
      const grad = ctx.createLinearGradient(sx, topY, rightEdge, topY);
      if (isBullish) {
        grad.addColorStop(0, fresh ? 'rgba(16, 185, 129, 0.25)' : 'rgba(16, 185, 129, 0.13)');
        grad.addColorStop(1, fresh ? 'rgba(16, 185, 129, 0.07)' : 'rgba(16, 185, 129, 0.03)');
        ctx.strokeStyle = fresh ? 'rgba(52, 211, 153, 0.82)' : 'rgba(52, 211, 153, 0.42)';
      } else {
        grad.addColorStop(0, fresh ? 'rgba(244, 63, 94, 0.25)' : 'rgba(244, 63, 94, 0.13)');
        grad.addColorStop(1, fresh ? 'rgba(244, 63, 94, 0.07)' : 'rgba(244, 63, 94, 0.03)');
        ctx.strokeStyle = fresh ? 'rgba(251, 113, 133, 0.82)' : 'rgba(251, 113, 133, 0.42)';
      }

      ctx.fillStyle = grad;
      ctx.fillRect(sx, topY, boxW, boxH);

      // ស៊ុមលើ-ក្រោម
      ctx.lineWidth = fresh ? 1.25 : 0.85;
      ctx.beginPath();
      ctx.moveTo(sx, topY);
      ctx.lineTo(rightEdge, topY);
      ctx.moveTo(sx, topY + boxH);
      ctx.lineTo(rightEdge, topY + boxH);
      ctx.stroke();

      // បង្គោលឆ្វេងបញ្ជាក់ដើម OB
      ctx.fillStyle = isBullish
        ? (fresh ? '#10b981' : 'rgba(16, 185, 129, 0.55)')
        : (fresh ? '#f43f5e' : 'rgba(244, 63, 94, 0.55)');
      ctx.fillRect(sx, topY, fresh ? 3 : 1.8, boxH);

      // ខ្សែកណ្តាល 50% CE (Mean Threshold)
      if (boxH >= 15) {
        const yCe = this.series.priceToCoordinate(b.ce) ?? midY;
        ctx.strokeStyle = isBullish ? 'rgba(110, 231, 183, 0.38)' : 'rgba(253, 164, 175, 0.38)';
        ctx.lineWidth = 0.85;
        ctx.setLineDash([3, 4]);
        ctx.beginPath();
        ctx.moveTo(sx + 4, yCe);
        ctx.lineTo(rightEdge, yCe);
        ctx.stroke();
        ctx.setLineDash([]);
      }

      // ផ្លាកអក្សរ Pill ការពារការជាន់គ្នា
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

      // ពណ៌ FVG ដាច់ពី OB (Bull FVG = Cyan/Sky, Bear FVG = Amber/Orange)
      const grad = ctx.createLinearGradient(sx, topY, rightEdge, topY);
      if (isBullish) {
        grad.addColorStop(0, 'rgba(56, 189, 248, 0.18)');
        grad.addColorStop(1, 'rgba(56, 189, 248, 0.04)');
        ctx.strokeStyle = 'rgba(56, 189, 248, 0.55)';
      } else {
        grad.addColorStop(0, 'rgba(251, 146, 60, 0.18)');
        grad.addColorStop(1, 'rgba(251, 146, 60, 0.04)');
        ctx.strokeStyle = 'rgba(251, 146, 60, 0.55)';
      }

      ctx.fillStyle = grad;
      ctx.fillRect(sx, topY, boxW, boxH);

      // ស៊ុមដាច់ៗសម្រាប់ FVG
      ctx.lineWidth = 0.9;
      ctx.setLineDash([4, 3]);
      ctx.beginPath();
      ctx.moveTo(sx, topY);
      ctx.lineTo(rightEdge, topY);
      ctx.moveTo(sx, topY + boxH);
      ctx.lineTo(rightEdge, topY + boxH);
      ctx.stroke();
      ctx.setLineDash([]);

      // ខ្សែ 50% CE (Consequent Encroachment) របស់ FVG
      if (boxH >= 13) {
        const yCe = this.series.priceToCoordinate(f.ce) ?? midY;
        ctx.strokeStyle = isBullish ? 'rgba(125, 211, 252, 0.55)' : 'rgba(253, 186, 116, 0.55)';
        ctx.lineWidth = 0.85;
        ctx.setLineDash([2, 3]);
        ctx.beginPath();
        ctx.moveTo(sx + 2, yCe);
        ctx.lineTo(rightEdge, yCe);
        ctx.stroke();
        ctx.setLineDash([]);
      }

      // ផ្លាកអក្សរ Bull FVG / Bear FVG + CE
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
        // CHoCH: ខ្សែក្រាស់ច្បាស់ + Pill Badge + ព្រួញ Vector ដើម្បីងាយឃើញការប្តូរទិសពិត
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
        // BOS: ខ្សែដាច់ៗស្រាលស្អាត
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

    // គូរ FVG មុន OB ដើម្បីឱ្យ OB នៅលើស្រទាប់ច្បាស់ជាង
    this._drawFvgZones(ctx, tsScale, plotW, plotH, fvgBull, true, usedLabelYs);
    this._drawFvgZones(ctx, tsScale, plotW, plotH, fvgBear, false, usedLabelYs);
    this._drawOrderBlocks(ctx, tsScale, plotW, plotH, bullObs, true, usedLabelYs);
    this._drawOrderBlocks(ctx, tsScale, plotW, plotH, bearObs, false, usedLabelYs);

    // ខ្សែ Strong High / Weak Low (ការពារផ្លាកជាន់គ្នានៅខាងស្តាំ)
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

    // Standard status dot vector
    ctx.fillStyle = '#fda4af';
    ctx.beginPath();
    ctx.arc(bx + 9, by + bh / 2, 3, 0, Math.PI * 2);
    ctx.fill();

    ctx.fillStyle = '#ffe4e6';
    ctx.textAlign = 'left';
    ctx.textBaseline = 'middle';
    ctx.fillText(txt, bx + 17, by + bh / 2 + 0.5);
  }

  renderNow() {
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
  }
}