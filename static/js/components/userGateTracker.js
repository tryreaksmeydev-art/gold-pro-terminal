const PHONE_KEY = 'tp_registered_phone_v1';
const PING_INTERVAL_MS = 15000;

async function detectDeviceModel() {
  try {
    if (navigator.userAgentData?.getHighEntropyValues) {
      const info = await navigator.userAgentData.getHighEntropyValues(['model', 'platform', 'platformVersion']);
      if (info?.model && info.model.trim()) {
        return `${info.model.trim()} (${info.platform || 'Android'})`;
      }
    }
  } catch {}

  const ua = navigator.userAgent || '';
  if (/iPhone/i.test(ua)) {
    const m = ua.match(/OS (\d+_\d+)/);
    return `iPhone (iOS ${m ? m[1].replace('_', '.') : ''})`.trim();
  }
  if (/iPad/i.test(ua)) return 'iPad';

  const androidMatch = ua.match(/Android\s[\d.]+;\s([^;)]+)/i);
  if (androidMatch && androidMatch[1]) {
    const model = androidMatch[1].replace(/Build\/.*$/i, '').trim();
    if (model && model.toUpperCase() !== 'K') return `${model} (Android)`;
    return 'Android Smartphone';
  }

  if (/Windows NT/i.test(ua)) return 'Windows PC';
  if (/Macintosh|Mac OS X/i.test(ua)) return 'Mac / MacBook';
  return 'Mobile / Web Browser';
}

function detectActiveFeature() {
  const isShown = (id) => {
    const el = document.getElementById(id);
    return Boolean(el && !el.classList.contains('hidden') && el.offsetParent !== null);
  };

  // ពិនិត្យមុខងារដែលកំពុងបើកមើលជាក់ស្តែង
  if (document.querySelector('[id*="expertModal"]:not(.hidden), [id*="ExpertModal"]:not(.hidden)')) {
    return 'អ្នកជំនាញវិភាគ (Expert)';
  }
  if (isShown('neuralScannerBox')) return 'AI Radar';
  if (isShown('tpSlModal')) return 'កំណត់ TP/SL';
  if (isShown('aiSection')) return 'សួរ AI Chat';
  if (isShown('aiAuditSection')) return 'ស្ថិតិ AI Audit';
  return 'ក្រាហ្វិកផ្ទាល់ (Chart)';
}

class UserGateTracker {
  constructor() {
    this.phone = '';
    this.deviceModel = 'Detecting...';
    this.sessionId = '';
    this.pingTimer = null;
    this.lastPingTs = Date.now();
  }

  async init() {
    this.deviceModel = await detectDeviceModel();
    const saved = (localStorage.getItem(PHONE_KEY) || '').trim();

    if (saved) {
      this.phone = saved;
      this._startTracking();
    } else {
      this._showPhoneGateModal();
    }
  }

  _showPhoneGateModal() {
    if (document.getElementById('tpPhoneGate')) return;

    const modal = document.createElement('div');
    modal.id = 'tpPhoneGate';
    modal.className = 'fixed inset-0 z-[10000] bg-[#040812]/95 backdrop-blur-xl flex items-center justify-center p-4';
    modal.innerHTML = `
      <div class="w-full max-w-sm rounded-2xl bg-[#0b1324] border border-yellow-400/40 shadow-[0_24px_64px_rgba(0,0,0,.9)] p-5 space-y-4">
        <div class="text-center space-y-1">
          <div class="inline-flex items-center justify-center w-12 h-12 rounded-2xl bg-yellow-400/15 border border-yellow-400/40 text-yellow-300 font-black text-lg">TP</div>
          <h2 class="text-base font-black text-white">TRI PISAL • Gold Terminal</h2>
          <p class="text-xs text-gray-400">សូមបញ្ចូលលេខទូរស័ព្ទម្តងគត់ដើម្បីចូលប្រើប្រាស់</p>
        </div>

        <form id="tpPhoneGateForm" class="space-y-3">
          <div>
            <label class="block text-[11px] font-bold text-gray-300 mb-1.5">លេខទូរស័ព្ទ (ឧ. 012 345 678)</label>
            <input id="tpPhoneInput" type="tel" inputmode="tel" required autocomplete="tel"
              placeholder="0XX XXX XXX"
              class="w-full rounded-xl bg-black/50 border border-white/15 focus:border-yellow-400 px-3.5 py-2.5 text-sm font-bold text-white tracking-wider outline-none" />
            <div id="tpPhoneErr" class="hidden mt-1 text-[11px] font-bold text-rose-400"></div>
          </div>

          <div class="text-[10px] text-gray-400 bg-white/[.04] border border-white/10 rounded-lg px-2.5 py-1.5 flex items-center justify-between">
            <span>ឧបករណ៍៖</span>
            <b class="text-sky-300 truncate max-w-[200px]">${this.deviceModel}</b>
          </div>

          <button type="submit" id="tpPhoneSubmit"
            class="w-full py-2.5 rounded-xl bg-yellow-400 hover:bg-yellow-300 text-[#070b13] text-sm font-black active:scale-95 transition">
            ចូលប្រើប្រាស់កម្មវិធី
          </button>
        </form>
      </div>
    `;

    document.body.appendChild(modal);

    const form = document.getElementById('tpPhoneGateForm');
    const input = document.getElementById('tpPhoneInput');
    const errEl = document.getElementById('tpPhoneErr');

    setTimeout(() => input?.focus(), 100);

    form?.addEventListener('submit', async (e) => {
      e.preventDefault();
      const raw = (input?.value || '').trim();
      const digits = raw.replace(/\D/g, '');
      if (digits.length < 8 || digits.length > 15) {
        if (errEl) {
          errEl.textContent = 'សូមបញ្ចូលលេខទូរស័ព្ទឱ្យបានត្រឹមត្រូវ (៨–១៥ ខ្ទង់)';
          errEl.classList.remove('hidden');
        }
        return;
      }

      const cleaned = raw.replace(/[^\d+]/g, '');
      localStorage.setItem(PHONE_KEY, cleaned);
      this.phone = cleaned;
      modal.remove();
      this._startTracking();
    });
  }

  async _startTracking() {
    try {
      const res = await fetch('/api/analytics/start', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          phone: this.phone,
          device_model: this.deviceModel,
        }),
      });
      const data = await res.json();
      if (data?.ok && data.session_id) {
        this.sessionId = data.session_id;
        this.lastPingTs = Date.now();
        this._bindHeartbeat();
      }
    } catch {}
  }

  _sendPing(useBeacon = false) {
    if (!this.sessionId) return;
    const now = Date.now();
    const deltaSec = Math.round((now - this.lastPingTs) / 1000);
    this.lastPingTs = now;
    if (deltaSec <= 0) return;

    const payload = JSON.stringify({
      session_id: this.sessionId,
      delta_sec: Math.min(deltaSec, 60),
      feature: detectActiveFeature(),
    });

    if (useBeacon && navigator.sendBeacon) {
      navigator.sendBeacon('/api/analytics/ping', new Blob([payload], { type: 'application/json' }));
    } else {
      fetch('/api/analytics/ping', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: payload,
        keepalive: true,
      }).catch(() => {});
    }
  }

  _bindHeartbeat() {
    if (this.pingTimer) clearInterval(this.pingTimer);
    this.pingTimer = setInterval(() => {
      if (!document.hidden) this._sendPing(false);
      else this.lastPingTs = Date.now();
    }, PING_INTERVAL_MS);

    document.addEventListener('visibilitychange', () => {
      if (document.hidden) this._sendPing(true);
      else this.lastPingTs = Date.now();
    });

    window.addEventListener('pagehide', () => this._sendPing(true));
  }
}

export const userGateTracker = new UserGateTracker();