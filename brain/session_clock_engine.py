"""
TRI PISAL — SESSION-ADAPTIVE AI CLOCK & CENT ACCOUNT RISK ENGINE (V1)
Pure Python (< 0.5ms, zero external API calls, 100% Render Free safe):
1. Cambodia Time (UTC+7) Institutional Session Strategy Profiles
   - Dead Zone (02:30-07:00): Hard Shield (blocks Market & Limit to prevent 03:00 AM losses)
   - Asian Range (07:00-13:00): Mean-Reversion Limit-First Mode (tighter SL & faster TP1)
   - Pre-London (13:00-14:00): Judas Swing Trap Guard (Limit-Only at sweep edges)
   - London Open (14:00-17:30): Institutional Expansion Killzone
   - London Lunch (17:30-19:20): Pullback Reload Limit Mode
   - NY Overlap (19:20-23:00): Peak Golden Killzone (Full Trend & Runner Mode)
   - NY Late (23:00-02:30): Profit-Taking Guard (Limit-First, tighter TP1)
2. Anti-Chase Separation: Converts ANTI-CHASE into LIMIT_ONLY instead of hiding the Limit plan.
3. Cent Account ($10 / $20 / $50 USC) Lot & Drawdown Calculator.
"""

from datetime import datetime, timedelta, timezone
from typing import Any

from .utils import TZ_KH, safe_float, is_forex_weekend_closed


def get_session_profile(now_utc: datetime | None = None) -> dict[str, Any]:
    """
    កំណត់យុទ្ធសាស្ត្រ SL/TP, Limit Cap និងរបៀបចូលផ្សារតាមម៉ោងជាក់ស្តែងនៅកម្ពុជា (UTC+7)
    """
    now = now_utc or datetime.now(timezone.utc)
    kh = now.astimezone(TZ_KH)
    hm = kh.hour + (kh.minute / 60.0)
    time_kh = kh.strftime("%H:%M")

    # គណនានាទីនៅសល់ដល់ម៉ោងមាសបន្ទាប់ (14:00 London ឬ 19:20 NY Overlap)
    def _mins_until(target_h: int, target_m: int) -> int:
        target = kh.replace(hour=target_h, minute=target_m, second=0, microsecond=0)
        if target <= kh:
            target = target + timedelta(days=1)
        return max(0, int((target - kh).total_seconds() // 60))

    if is_forex_weekend_closed(now):
        return {
            "code": "WEEKEND_CLOSED",
            "name_km": "ទីផ្សារបិទចុងសប្តាហ៍",
            "strategy_mode": "CLOSED",
            "strategy_km": "ផ្អាកជួញដូរ — ផ្សារបើកវិញថ្ងៃច័ន្ទម៉ោង 05:00 ព្រឹក",
            "time_kh": time_kh,
            "quality_pct": 0,
            "is_golden": False,
            "is_dead": True,
            "allow_market": False,
            "allow_limit": False,
            "prefer_limit": True,
            "sl_mult": 1.0,
            "tp1_mult": 1.8,
            "limit_cap_mult": 1.0,
            "score_adj": -30,
            "next_golden_km": "បើកវិញថ្ងៃច័ន្ទ 05:00 (ម៉ោងមាស 14:00)",
            "mins_to_golden": 0,
        }

    # 1) DEAD ZONE: 02:30 - 07:00 KH (ការពារការខាតម៉ោង 03:00 ដូចប្រវត្តិជួញដូរ)
    if 2.5 <= hm < 7.0:
        mins_lon = _mins_until(14, 0)
        return {
            "code": "DEAD_ZONE",
            "name_km": "ម៉ោងងាប់ (02:30-07:00)",
            "strategy_mode": "HARD_BLOCK",
            "strategy_km": "Spread រីក គ្មានលុយស្ថាប័ន — ហាមចូលទាំង Market និង Limit",
            "time_kh": time_kh,
            "quality_pct": 15,
            "is_golden": False,
            "is_dead": True,
            "allow_market": False,
            "allow_limit": False,
            "prefer_limit": True,
            "sl_mult": 0.85,
            "tp1_mult": 1.50,
            "limit_cap_mult": 0.75,
            "score_adj": -18,
            "next_golden_km": f"London Open ម៉ោង 14:00 (នៅសល់ {mins_lon // 60}ម៉ោង {mins_lon % 60}នាទី)",
            "mins_to_golden": mins_lon,
        }

    # 2) ASIAN RANGE: 07:00 - 13:00 KH (មាសរត់ក្នុងប្រអប់ — បង្ខំឱ្យប្រើ Limit ជិតៗ SL ខ្លី TP លឿន)
    if 7.0 <= hm < 13.0:
        mins_lon = _mins_until(14, 0)
        return {
            "code": "ASIAN_RANGE",
            "name_km": "វគ្គអាស៊ី (07:00-13:00)",
            "strategy_mode": "LIMIT_MEAN_REVERSION",
            "strategy_km": "ផ្សាររត់ក្នុងប្រអប់ — ហាមដេញកំពូល/បាត ប្រើតែ Limit ចាំថយ SL ខ្លី យក TP1 លឿន",
            "time_kh": time_kh,
            "quality_pct": 58,
            "is_golden": False,
            "is_dead": False,
            "allow_market": False,  # បង្ខំឱ្យប្រើ Limit ក្នុងវគ្គអាស៊ី ដើម្បីកុំឱ្យចូលភ្លាមជាប់ខាតភ្លាម
            "allow_limit": True,
            "prefer_limit": True,
            "sl_mult": 0.75,
            "tp1_mult": 1.65,
            "limit_cap_mult": 0.78,
            "score_adj": -2,
            "next_golden_km": f"London Open ម៉ោង 14:00 (នៅសល់ {mins_lon // 60}ម៉ោង {mins_lon % 60}នាទី)",
            "mins_to_golden": mins_lon,
        }

    # 3) PRE-LONDON TRAP: 13:00 - 14:00 KH (Judas Swing បោស SL — ដាក់តែ Limit ក្រៅប្រអប់)
    if 13.0 <= hm < 14.0:
        mins_lon = _mins_until(14, 0)
        return {
            "code": "PRE_LONDON_TRAP",
            "name_km": "មុន London បើក (13:00-14:00)",
            "strategy_mode": "LIMIT_SWEEP_ONLY",
            "strategy_km": "ម៉ោងងាយបោស SL (Judas Swing) — ហាមចូល Market ដាក់តែ Limit ចាំចំណុច Sweep",
            "time_kh": time_kh,
            "quality_pct": 45,
            "is_golden": False,
            "is_dead": False,
            "allow_market": False,
            "allow_limit": True,
            "prefer_limit": True,
            "sl_mult": 0.85,
            "tp1_mult": 1.75,
            "limit_cap_mult": 0.90,
            "score_adj": -5,
            "next_golden_km": f"London Open ម៉ោង 14:00 (នៅសល់ {mins_lon} នាទី)",
            "mins_to_golden": mins_lon,
        }

    # 4) LONDON OPEN KILLZONE: 14:00 - 17:30 KH (ម៉ោងមាសទី ១)
    if 14.0 <= hm < 17.5:
        mins_ny = _mins_until(19, 20)
        return {
            "code": "LONDON_OPEN",
            "name_km": "ម៉ោងមាស London Open (14:00-17:30)",
            "strategy_mode": "EXPANSION_KILLZONE",
            "strategy_km": "លុយអឺរ៉ុបបំបែកទិសច្បាស់ — អាចចូលបានទាំង Limit Pullback និង Market ពេលបញ្ជាក់",
            "time_kh": time_kh,
            "quality_pct": 84,
            "is_golden": True,
            "is_dead": False,
            "allow_market": True,
            "allow_limit": True,
            "prefer_limit": False,
            "sl_mult": 1.00,
            "tp1_mult": 2.00,
            "limit_cap_mult": 1.00,
            "score_adj": 6,
            "next_golden_km": f"កំពុងក្នុងម៉ោងមាស | NY Overlap 19:20 (នៅសល់ {mins_ny // 60}ម៉ោង {mins_ny % 60}នាទី)",
            "mins_to_golden": 0,
        }

    # 5) LONDON LUNCH / NY RELOAD: 17:30 - 19:20 KH
    if 17.5 <= hm < 19.33:
        mins_ny = _mins_until(19, 20)
        return {
            "code": "LONDON_LUNCH",
            "name_km": "សម្រាកមុន NY (17:30-19:20)",
            "strategy_mode": "LIMIT_RELOAD",
            "strategy_km": "ទីផ្សារច្រើនថយ Pullback មុន NY បើក — ល្អបំផុតសម្រាប់ដាក់ Limit ចាំ",
            "time_kh": time_kh,
            "quality_pct": 62,
            "is_golden": False,
            "is_dead": False,
            "allow_market": False,
            "allow_limit": True,
            "prefer_limit": True,
            "sl_mult": 0.90,
            "tp1_mult": 1.85,
            "limit_cap_mult": 0.95,
            "score_adj": 0,
            "next_golden_km": f"NY Overlap ម៉ោង 19:20 (នៅសល់ {mins_ny // 60}ម៉ោង {mins_ny % 60}នាទី)",
            "mins_to_golden": mins_ny,
        }

    # 6) NY OVERLAP GOLDEN KILLZONE: 19:20 - 23:00 KH (ម៉ោងមាសកំពូល)
    if 19.33 <= hm < 23.0:
        return {
            "code": "NY_OVERLAP",
            "name_km": "ម៉ោងមាសកំពូល NY Overlap (19:20-23:00)",
            "strategy_mode": "PEAK_KILLZONE",
            "strategy_km": "លុយស្ថាប័នចូលខ្លាំងបំផុត — មាសរត់លឿនដល់ TP1/TP2 ឆាប់រហ័ស",
            "time_kh": time_kh,
            "quality_pct": 94,
            "is_golden": True,
            "is_dead": False,
            "allow_market": True,
            "allow_limit": True,
            "prefer_limit": False,
            "sl_mult": 1.05,
            "tp1_mult": 2.10,
            "limit_cap_mult": 1.05,
            "score_adj": 8,
            "next_golden_km": "កំពុងស្ថិតក្នុងម៉ោងមាសកំពូល (ដល់ 23:00 យប់)",
            "mins_to_golden": 0,
        }

    # 7) NY LATE: 23:00 - 02:30 KH
    mins_lon = _mins_until(14, 0)
    return {
        "code": "NY_LATE",
        "name_km": "វគ្គ NY ចុងថ្ងៃ (23:00-02:30)",
        "strategy_mode": "LIMIT_CONSERVATIVE",
        "strategy_km": "លំហូរលុយថយចុះ — ប្រើ Limit ចាំចំណុចស្អាត និងកាត់ TP1 លឿន",
        "time_kh": time_kh,
        "quality_pct": 55,
        "is_golden": False,
        "is_dead": False,
        "allow_market": False,
        "allow_limit": True,
        "prefer_limit": True,
        "sl_mult": 0.85,
        "tp1_mult": 1.65,
        "limit_cap_mult": 0.85,
        "score_adj": -2,
        "next_golden_km": f"London Open ម៉ោង 14:00 (នៅសល់ {mins_lon // 60}ម៉ោង {mins_lon % 60}នាទី)",
        "mins_to_golden": mins_lon,
    }


def compute_cent_account_tiers(
    sl_dist_usd: float,
    tp1_dist_usd: float,
    spread: float = 0.30,
    kelly_risk_pct: float = 1.5,
) -> dict[str, Any]:
    """
    គណនាខ្នាត Lot សុវត្ថិភាពសម្រាប់គណនី Cent ($10, $20, $50 = 1,000 / 2,000 / 5,000 USC)
    រូបមន្តស្តង់ដា XAUUSDc (Exness/XM/FBS Cent):
    - 0.01 Cent Lot = $0.01 (1 USC) ក្នុង 1$ នៃការឡើងចុះមាស
    - 1.00 Cent Lot = $1.00 (100 USC) ក្នុង 1$ (= 0.01 Standard Lot)
    """
    eff_sl = max(1.50, safe_float(sl_dist_usd, 5.0) + max(0.15, safe_float(spread, 0.30)))
    eff_tp1 = max(1.50, safe_float(tp1_dist_usd, 10.0) - max(0.15, safe_float(spread, 0.30)))

    # ប្រើហានិភ័យសុវត្ថិភាព 2.0% ក្នុង ១ ជើងសម្រាប់គណនីតូច (ទប់ខាតបាន 25-40 ជើងមិនបែកគណនី)
    risk_pct = round(max(1.0, min(2.5, safe_float(kelly_risk_pct, 1.5) * 1.4)), 2)

    tiers: dict[str, dict[str, Any]] = {}
    for bal_usd in (10, 20, 50):
        bal_usc = bal_usd * 100
        risk_usd = bal_usd * (risk_pct / 100.0)
        # 0.01 cent lot risks (eff_sl * $0.01) -> cent_lot = risk_usd / eff_sl
        raw_cent_lot = risk_usd / eff_sl
        cent_lot = round(max(0.01, min(1.00, raw_cent_lot)), 2)
        actual_risk_usd = round(cent_lot * eff_sl, 2)
        actual_tp1_usd = round(cent_lot * eff_tp1, 2)

        tiers[f"usd_{bal_usd}"] = {
            "balance_usd": bal_usd,
            "balance_usc": bal_usc,
            "cent_lot": cent_lot,
            "standard_lot": round(max(0.01, cent_lot / 100.0), 2),
            "risk_pct": round((actual_risk_usd / bal_usd) * 100.0, 1),
            "risk_usd": actual_risk_usd,
            "risk_usc": int(round(actual_risk_usd * 100)),
            "tp1_usd": actual_tp1_usd,
            "tp1_usc": int(round(actual_tp1_usd * 100)),
        }

    return {
        "risk_pct_target": risk_pct,
        "sl_dist_usd": round(sl_dist_usd, 2),
        "tp1_dist_usd": round(tp1_dist_usd, 2),
        "tiers": tiers,
    }


def classify_vetoes(vetoes: list[dict] | None) -> tuple[list[dict], list[dict]]:
    """
    ញែកដាច់រវាង HARD_VETO (ហាមទាំង Market & Limit) និង MARKET_ONLY_VETO (ហាមតែ Market តែអនុញ្ញាតឱ្យដាក់ Limit!)
    - ជួសជុលបញ្ហា ANTI-CHASE ដែលធ្លាប់លាក់តារាង Limit ចោលទាំងស្រុង
    """
    hard_vetoes: list[dict] = []
    market_only_vetoes: list[dict] = []

    market_only_ids = {
        "ANTI-CHASE",
        "ANTI_CHASE",
        "EXTENDED_VWAP",
        "PREMIUM_CHASE",
        "DISCOUNT_CHASE",
        "OVEREXTENDED",
    }

    for v in (vetoes or []):
        vid = str(v.get("id") or "").upper().strip()
        msg = str(v.get("msg") or "")
        if vid in market_only_ids or "ANTI-CHASE" in vid or "កំពូល" in msg or "បាត" in msg:
            market_only_vetoes.append(v)
        else:
            hard_vetoes.append(v)

    return hard_vetoes, market_only_vetoes


def build_session_master_deck(
    out: dict[str, Any],
    session_prof: dict[str, Any],
    precision: dict[str, Any] | None,
    hard_vetoes: list[dict],
    market_only_vetoes: list[dict],
) -> dict[str, Any]:
    """
    បង្កើតទិន្នន័យស្នូលសម្រាប់ផ្ទាំង Dedicated Session & Cent-Account Sniper Deck
    សំយោគខួរក្បាលទាំងអស់ (Session + 100 Brains + V8 + Quant Math + SMC + Council)
    """
    brain = out.get("brain") or {}
    b100 = brain.get("brains100") or {}
    qmath = brain.get("quant_math") or {}
    council = out.get("ai_council") or {}
    news = out.get("news") or {}

    price = safe_float(out.get("bid") or out.get("price"), 0.0)
    spread = max(0.15, safe_float(out.get("spread"), 0.25))
    side = str((precision or {}).get("side") or brain.get("side") or "NONE").upper()
    if side not in ("BUY", "SELL"):
        side = "NONE"

    pass_100 = int(safe_float(b100.get("pass_count"), 0))
    v8_conf = int(safe_float(brain.get("confidence_score"), 45))
    council_score = int(safe_float(council.get("master_score"), v8_conf))
    sess_qual = int(session_prof.get("quality_pct", 50))

    # ពិន្ទុសំយោគខួរក្បាលទាំង ៤ + ម៉ោងជួញដូរ
    master_score = int(
        round(
            max(
                10,
                min(
                    98,
                    (pass_100 * 0.35)
                    + (v8_conf * 0.30)
                    + (council_score * 0.20)
                    + (sess_qual * 0.15),
                ),
            )
        )
    )

    sl_dist = abs(safe_float((precision or {}).get("limit_entry"), price) - safe_float((precision or {}).get("sl"), price)) if precision else 5.0
    tp1_dist = abs(safe_float((precision or {}).get("tp1"), price) - safe_float((precision or {}).get("limit_entry"), price)) if precision else 10.0
    kelly_r = safe_float((precision or {}).get("kelly_risk_pct"), 1.0)
    cent_plan = compute_cent_account_tiers(sl_dist, tp1_dist, spread=spread, kelly_risk_pct=kelly_r)

    red_news = bool(news.get("danger"))
    spread_bad = spread > 1.35
    rr_lim = safe_float((precision or {}).get("rr_limit"), 0.0)
    rr_mkt = safe_float((precision or {}).get("rr_market"), 0.0)
    lim_dist = safe_float((precision or {}).get("limit_distance_usd"), 99.0)
    fill_prob = safe_float((precision or {}).get("fill_prob_pct"), 50.0)
    ev_r = safe_float((precision or {}).get("ev_r"), 0.0)

    # សម្រេចចិត្តរបៀបចូលផ្សារច្បាស់លាស់ (HARD_BLOCK | LIMIT_ONLY | MARKET_OR_LIMIT | WAIT)
    block_reason = ""
    if session_prof["is_dead"]:
        exec_mode = "HARD_BLOCK"
        block_reason = session_prof["strategy_km"]
    elif red_news:
        exec_mode = "HARD_BLOCK"
        ev_title = (news.get("danger_event") or {}).get("title", "USD High Impact")
        block_reason = f"ព័ត៌មានក្រហម USD ({ev_title}) — ផ្អាកជួញដូរសិន"
    elif spread_bad:
        exec_mode = "HARD_BLOCK"
        block_reason = f"Spread រីកធំ (${spread:.2f}) — ថ្លៃដើមខ្ពស់សម្រាប់គណនីតូច"
    elif hard_vetoes:
        exec_mode = "HARD_BLOCK"
        block_reason = f"{hard_vetoes[0].get('id', 'VETO')}: {hard_vetoes[0].get('msg', '')}"
    elif side not in ("BUY", "SELL") or not precision or rr_lim < 1.45:
        exec_mode = "WAIT"
        block_reason = "ខួរក្បាលកំពុងរង់ចាំចំណុចបញ្ជាក់ និង R:R >= 1.5:1"
    else:
        # ពិនិត្យថាអាចចូល Market ឥឡូវបាន ឬត្រូវដាក់តែ LIMIT
        can_market_now = (
            bool(session_prof.get("allow_market"))
            and len(market_only_vetoes) == 0
            and lim_dist <= (2.5 if str(out.get("interval")) == "1h" else 1.4)
            and rr_mkt >= 1.35
            and master_score >= 65
        )
        if can_market_now:
            exec_mode = "MARKET_OR_LIMIT"
        elif master_score >= 54 and rr_lim >= 1.50:
            exec_mode = "LIMIT_ONLY"
            if market_only_vetoes:
                block_reason = f"ហាមដេញ Market ({market_only_vetoes[0].get('msg', 'តម្លៃខ្ពស់')}) — ដាក់ {side} LIMIT ចាំថយល្អបំផុត"
            elif session_prof.get("prefer_limit"):
                block_reason = f"{session_prof['name_km']} — ដាក់ {side} LIMIT ចាំតំបន់ស្អាត មិនឱ្យជាប់ខាតដើមទី"
        else:
            exec_mode = "WAIT"
            block_reason = "ពិន្ទុរួមមិនទាន់គ្រប់កម្រិត — រង់ចាំទៀនបញ្ជាក់បន្ថែម"

    if exec_mode == "HARD_BLOCK":
        headline_km = f"ផ្អាកជួញដូរ — {session_prof['name_km']}"
    elif exec_mode == "MARKET_OR_LIMIT":
        headline_km = f"ចូល {side} ឥឡូវ ឬដាក់ LIMIT ${safe_float(precision.get('limit_entry')):.2f} ({master_score}%)"
    elif exec_mode == "LIMIT_ONLY":
        headline_km = f"ដាក់ {side} LIMIT @ ${safe_float(precision.get('limit_entry')):.2f} (ហាមដេញ Market)"
    else:
        headline_km = f"រង់ចាំចំណុចស្អាត ({session_prof['name_km']})"

    return {
        "exec_mode": exec_mode,
        "side": side,
        "master_score": master_score,
        "headline_km": headline_km,
        "reason_km": block_reason or session_prof["strategy_km"],
        "session": session_prof,
        "cent_account": cent_plan,
        "metrics": {
            "pass_100": pass_100,
            "v8_conf": v8_conf,
            "council_score": council_score,
            "hurst": safe_float(qmath.get("hurst"), 0.50),
            "regime": str(qmath.get("regime") or "NEUTRAL"),
            "fill_prob_pct": round(fill_prob, 1),
            "ev_r": round(ev_r, 2),
            "rr_limit": rr_lim,
            "rr_market": rr_mkt,
        },
        "anti_chase_active": len(market_only_vetoes) > 0,
        "hard_veto_count": len(hard_vetoes),
    }