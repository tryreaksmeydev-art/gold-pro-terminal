const PHONE_KEY = 'tripisal_user_phone';
const NAME_KEY = 'tripisal_user_name';
const VID_KEY = 'tripisal_visitor_id';
const PING_INTERVAL_MS = 10000;

function detectAppKey() {
  const p = (window.location.pathname || '/').toLowerCase();
  if (p.startsWith('/reaksmey') || p.startsWith('/desk')) return 'try_reaksmey';
  return 'tri_pisal';
}

function getVisitorId() {
  let id = localStorage.getItem(VID_KEY);
  if (!id) {
    id = `v_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 8)}`;
    localStorage.setItem(VID_KEY, id);
  }
  return id;
}

function cleanPhone(raw) {
  return String(raw || '').replace(/[\s\-()]/g, '').trim();
}

class UserGateTracker {
  constructor() {
    this.appKey = detectAppKey();
    this.lastTickAt = Date.now();
    this.timer = null;
    this.visitSent = false;
  }

  _buildPayload(event, deltaSec = 0) {
    return {
      phone: localStorage.getItem(PHONE_KEY) || '',
      name: localStorage.getItem(NAME_KEY) || '',
      visitor_id: getVisitorId(),
      app: this.appKey,
      path: window.location.pathname || '/',
      event,
      delta_sec: Math.max(0, Math.min(60, Math.round(deltaSec))),
    };
  }

  async _sendPing(event, deltaSec = 0, useBeacon = false) {
    const payload = JSON.stringify(this._buildPayload(event, deltaSec));
    if (useBeacon && navigator.sendBeacon) {
      try {
        navigator.sendBeacon('/api/analytics/ping', new Blob([payload], { type: 'application/json' }));
        return;
      } catch {}
    }
    try {
      await fetch('/api/analytics/ping', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: payload,
        keepalive: useBeacon,
      });
    } catch {}
  }

  _flushElapsed(event = 'ping', useBeacon = false) {
    const now = Date.now();
    const diffSec = Math.floor((now - this.lastTickAt) / 1000);
    this.lastTickAt = now;
    if (event === 'visit' || event === 'login') {
      this._sendPing(event, 0, useBeacon);
    } else if (diffSec >= 1) {
      this._sendPing(event, Math.min(60, diffSec), useBeacon);
    }
  }

  _startHeartbeat() {
    this.lastTickAt = Date.now();
    if (!this.visitSent) {
      this.visitSent = true;
      this._sendPing('visit', 0);
    }

    clearInterval(this.timer);
    this.timer = setInterval(() => {
      if (!document.hidden) {
        this._flushElapsed('ping', false);
      } else {
        this.lastTickAt = Date.now();
      }
    }, PING_INTERVAL_MS);

    document.addEventListener('visibilitychange', () => {
      if (document.hidden) {
        this._flushElapsed('ping', true);
      } else {
        this.lastTickAt = Date.now();
      }
    });

    window.addEventListener('pagehide', () => this._flushElapsed('leave', true));
  }

  _showPhoneGate() {
    if (document.getElementById('tpPhoneGateOverlay')) return;

    const appTitle = this.appKey === 'try_reaksmey' ? 'TRY REAKSMEY • Trading Desk' : 'TRI PISAL • Gold XAU/USD';
    const overlay = document.createElement('div');
    overlay.id = 'tpPhoneGateOverlay';
    overlay.style.cssText = [
      'position:fixed', 'inset:0', 'z-index:99999',
      'background:rgba(5,3,15,0.86)', 'backdrop-filter:blur(10px)',
      'display:flex', 'align-items:center', 'justify-content:center', 'padding:16px',
      'font-family:system-ui,-apple-system,"Khmer OS Battambang",sans-serif',
    ].join(';');

    overlay.innerHTML = `
      <div style="width:100%;max-width:360px;background:linear-gradient(180deg,#151033,#0a071d);border:1px solid rgba(167,139,250,0.45);border-radius:20px;padding:22px;box-shadow:0 24px 60px rgba(0,0,0,0.85);color:#f8fafc;">
        <div style="text-align:center;margin-bottom:14px;">
          <div style="display:inline-block;padding:4px 10px;border-radius:99px;background:rgba(139,92,246,0.22);border:1px solid rgba(167,139,250,0.4);color:#c4b5fd;font-size:11px;font-weight:800;letter-spacing:.4px;">${appTitle}</div>
          <h2 style="margin:10px 0 4px;font-size:18px;font-weight:900;">ចុះឈ្មោះចូលប្រើប្រាស់</h2>
          <p style="margin:0;font-size:12px;color:#94a3b8;">បញ្ចូលលេខទូរស័ព្ទម្តង អាចប្រើបានទាំង TRI PISAL &amp; TRY REAKSMEY</p>
        </div>
        <form id="tpGateForm" style="display:flex;flex-direction:column;gap:10px;">
          <div>
            <label style="display:block;font-size:11px;color:#cbd5e1;font-weight:700;margin-bottom:4px;">លេខទូរស័ព្ទ *</label>
            <input id="tpGatePhone" type="tel" required placeholder="ឧ. 012345678" autocomplete="tel"
              style="width:100%;box-sizing:border-box;padding:11px 12px;border-radius:12px;background:rgba(0,0,0,0.45);border:1px solid rgba(148,163,184,0.3);color:#fff;font-size:14px;font-weight:700;outline:none;" />
          </div>
          <div>
            <label style="display:block;font-size:11px;color:#cbd5e1;font-weight:700;margin-bottom:4px;">ឈ្មោះ (ស្រេចចិត្ត)</label>
            <input id="tpGateName" type="text" placeholder="ឈ្មោះរបស់អ្នក"
              style="width:100%;box-sizing:border-box;padding:10px 12px;border-radius:12px;background:rgba(0,0,0,0.45);border:1px solid rgba(148,163,184,0.25);color:#fff;font-size:13px;outline:none;" />
          </div>
          <div id="tpGateErr" style="display:none;color:#fda4af;font-size:11.5px;font-weight:700;"></div>
          <button type="submit" style="margin-top:4px;padding:12px;border:none;border-radius:12px;background:linear-gradient(90deg,#facc15,#f59e0b);color:#09061a;font-size:13.5px;font-weight:900;cursor:pointer;">
            ចូលប្រើប្រាស់ឥឡូវ
          </button>
        </form>
      </div>
    `;

    document.body.appendChild(overlay);
    const phoneIn = document.getElementById('tpGatePhone');
    const nameIn = document.getElementById('tpGateName');
    const errEl = document.getElementById('tpGateErr');
    phoneIn?.focus();

    document.getElementById('tpGateForm')?.addEventListener('submit', (e) => {
      e.preventDefault();
      const ph = cleanPhone(phoneIn?.value);
      const nm = String(nameIn?.value || '').trim();
      if (!/^\+?\d{8,15}$/.test(ph)) {
        if (errEl) {
          errEl.textContent = 'សូមបញ្ចូលលេខទូរស័ព្ទឱ្យបានត្រឹមត្រូវ (៨–១៥ ខ្ទង់)';
          errEl.style.display = 'block';
        }
        return;
      }
      localStorage.setItem(PHONE_KEY, ph);
      if (nm) localStorage.setItem(NAME_KEY, nm);
      overlay.remove();
      this.visitSent = true;
      this._sendPing('login', 0);
      this._startHeartbeat();
    });
  }

  init() {
    if (window.__tpGateBooted) return;
    window.__tpGateBooted = true;
    this.appKey = detectAppKey();

    const savedPhone = localStorage.getItem(PHONE_KEY);
    if (!savedPhone) {
      this._showPhoneGate();
    } else {
      this._startHeartbeat();
    }
  }
}

export const userGateTracker = new UserGateTracker();