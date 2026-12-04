import json, os, time
from datetime import datetime, time as dtime, timedelta, timezone
from zoneinfo import ZoneInfo
import data, notify, gemini, judge, validate, tracker, report
import structure as st
import messages as ms
from helpers import atr as atr_of, utc_ts
from config import *

LONDON = ZoneInfo("Europe/London")
STATE_FILE = "state.json"

class Runtime:
    def __init__(self, fetch=None, gen=None, send=None, live=None):
        self.fetch = fetch or data.candles
        self.live = live or data.live_bars
        self.gen = gen or gemini.generate
        self.send = send or notify.send
        self.calls = 0
        self.nodata = 0
        self.gem_errors = []

def load_state():
    try:
        return json.load(open(STATE_FILE))
    except Exception:
        return {}

def save_state(s):
    json.dump(s, open(STATE_FILE, "w"), indent=1)

def in_window(now):
    return now.weekday() < 5 and dtime(*WINDOW_START) <= now.time() <= dtime(*WINDOW_END)

def new_pair():
    return {"last_call": 0, "last_scan_day": "", "watch": None, "cooldown_until": 0, "setup": None, "headsup": None}

def touched_since(m15, live, w, atr15):
    """Price alert: has price reached the zone since the alert was set?
    Checks the closed M15 candles that opened after it was set, and the recent 1-minute bars (so the first minutes
    after the alert was set, and the candle still forming, are covered too)."""
    pad = 0.1 * atr15
    lo, hi = w["lo"] - pad, w["hi"] + pad
    for t, h, l in zip(m15["time"], m15["high"], m15["low"]):
        if utc_ts(t).timestamp() >= w["set_at"] and l <= hi and h >= lo:
            return True
    bars = [live] if isinstance(live, dict) else (live or [])
    for b in bars:
        if utc_ts(b["time"]).timestamp() >= w["set_at"] and b["low"] <= hi and b["high"] >= lo:
            return True
    return False

def valid_zone(lo, hi, res, price, atr15):
    """Sanity check of a Level to Watch. Uses Gemini's own H4 range when it gave one."""
    if lo is None and hi is None:
        return None
    lo, hi = (hi if lo is None else lo), (lo if hi is None else hi)
    if lo > hi:
        lo, hi = hi, lo
    g_hi, g_lo = res.get("h4_range_high"), res.get("h4_range_low")
    if g_hi and g_lo and g_hi > g_lo:
        rng = g_hi - g_lo
        if hi - lo > 0.5 * rng or hi < g_lo - rng or lo > g_hi + rng:
            return None
    elif hi - lo > 30 * atr15 or abs((lo + hi) / 2 - price) > 100 * atr15:
        return None
    return (lo, hi)

def count_stats(stats, kind, r):
    if kind == "tp" or (kind == "timeout" and r > 0):
        stats["wins"] += 1; stats["total_r"] += r
    elif kind == "sl" or (kind == "timeout" and r <= 0):
        stats["losses"] += 1; stats["total_r"] += r
    elif kind in ("cancelled", "expired"):
        stats["cancelled"] += 1

def process(pair, i, now, state, force, rt):
    ps = state.setdefault(pair, new_pair())
    for k, v in new_pair().items():
        ps.setdefault(k, v)
    meta = state.setdefault("_meta", {})
    stats = meta.setdefault("stats", {"wins": 0, "losses": 0, "cancelled": 0, "total_r": 0.0})
    now_utc = now.astimezone(timezone.utc)
    ts = now_utc.timestamp()

    m15 = rt.fetch(pair, "M15", BARS["M15"])
    if m15 is None:
        rt.nodata += 1
        return "nodata"
    if not force and now_utc - utc_ts(m15["time"].iloc[-1]).to_pydatetime() > timedelta(minutes=STALE_MINUTES):
        return "stale"

    # 1) follow the open setup (fill, cancel, TP, SL)
    if ps["setup"]:
        for kind, r in tracker.update(ps["setup"], m15, ts):
            count_stats(stats, kind, r)
            report.record(meta, pair, ps["setup"], kind, r, now)
            rt.send(ms.track(pair, kind, ps["setup"], r, stats))
        if ps["setup"]["status"] in ("closed", "cancelled", "expired"):
            ps["setup"] = None

    # 2) decide whether Gemini is needed now
    if not force and ts < ps["cooldown_until"]:
        return "cooldown"
    price = float(m15["close"].iloc[-1])
    atr15 = atr_of(m15)
    local = now.astimezone(ZoneInfo(SCAN_TZ))
    day = local.strftime("%Y-%m-%d")
    slot = local.replace(hour=SCAN_START[0], minute=SCAN_START[1], second=0, microsecond=0) + timedelta(minutes=SCAN_GAP_MIN * i)
    gap_ok = ts - ps["last_call"] >= MIN_GAP_MIN * 60
    need, w = None, ps["watch"]
    live = rt.live(pair) if w else None
    if w and not w.get("armed", True) and (price > w["hi"] + 0.1 * atr15 or price < w["lo"] - 0.1 * atr15):
        w["armed"] = True            # price has left the zone, so the next touch is a new alert
    if force:
        need = "Forced scan"
    elif gap_ok:
        if ps["last_scan_day"] != day:
            need = "Daily scan" if local >= slot else None
        elif w:
            if w.get("armed", True) and touched_since(m15, live, w, atr15):
                need = "Price reached your Level to Watch"
            elif ts - w["set_at"] >= WATCH_MAX_AGE_H * 3600:
                need = "The watch level is old, re-scan"
        elif ts - ps["last_call"] >= REFRESH_MIN * 60:
            need = "Hourly refresh"
    if not need:
        return "idle"
    if not force and rt.calls >= MAX_CALLS_PER_RUN:
        return "deferred"
    calls = meta.setdefault("calls", {"day": day, "n": 0})
    if calls["day"] != day:
        calls.update(day=day, n=0)
    if calls["n"] >= MAX_CALLS_PER_DAY:
        return "capped"

    # 3) ask Gemini
    h4, h1 = rt.fetch(pair, "H4", BARS["H4"]), rt.fetch(pair, "H1", BARS["H1"])
    if h4 is None or h1 is None:
        rt.nodata += 1
        return "nodata"
    a = st.analyze(h4, h1, price)
    rt.calls += 1
    calls["n"] += 1
    ps["last_call"] = ts
    try:
        res = judge.analyze(pair, need, price, atr15, a, {"H4": h4, "H1": h1, "M15": m15}, gen=rt.gen, now_utc=now_utc, prev=w)
    except (gemini.GeminiError, judge.JudgeError) as e:
        rt.gem_errors.append(f"{pair}: {e}")
        return "error"
    if need in ("Daily scan", "Forced scan"):
        ps["last_scan_day"] = day

    v = validate.check(res, price, atr15, a) if res["trade_status"] == "Execute Trade" else None
    log = meta.setdefault("log", [])
    log.append({"t": now_utc.strftime("%d %b %H:%M"), "pair": pair, "why": need, "status": res["trade_status"],
                "blocked": v["blocks"] if v else []})
    del log[:-40]

    # 4) act on the answer
    if v and not v["blocks"]:
        rt.send(ms.aplus(pair, res, v))
        ps["setup"] = tracker.new_setup(pair, res, v, ts)
        ps["setup"]["model"] = (res.get("entry_model") or "Unknown")[:40]
        ps["watch"], ps["headsup"] = None, None
        ps["cooldown_until"] = ts + COOLDOWN_H * 3600
        return "setup"
    if v and SEND_BLOCKED_NOTES:
        rt.send(ms.health(f"{pair}: Gemini suggested a setup but the code blocked it: " + "; ".join(v["blocks"])))
    zone = valid_zone(res.get("watch_low"), res.get("watch_high"), res, price, atr15)
    new_w = {"lo": zone[0], "hi": zone[1], "set_at": ts, "armed": True,
             "reason": judge.pick_line(res.get("report"), "Reason")[:300]} if zone else None
    from_alert = need.startswith("Price reached") and w
    if new_w and from_alert and abs((zone[0] + zone[1]) / 2 - (w["lo"] + w["hi"]) / 2) < 0.5 * atr15:
        new_w["armed"] = False       # same level again: wait until price leaves it before alerting a second time
    ps["watch"] = new_w
    if from_alert:
        rt.send(ms.reached(pair, (w["lo"], w["hi"]), res, zone))
        ps["headsup"] = {"mid": (zone[0] + zone[1]) / 2, "t": ts} if zone else None
    elif zone:
        mid = (zone[0] + zone[1]) / 2
        hs = ps["headsup"]
        if hs is None or (abs(mid - hs["mid"]) > HEADSUP_MOVE_ATR * atr15 and ts - hs["t"] >= HEADSUP_MIN_GAP_MIN * 60):
            rt.send(ms.headsup(pair, res, zone[0], zone[1]))
            ps["headsup"] = {"mid": mid, "t": ts}
    return "watch" if zone else "nolevel"

def ping(rt):
    try:
        rt.send("✅ A+ agent ping: Telegram works.")
    except Exception as e:
        print("Telegram error:", e)
    try:
        text = rt.gen("Reply with JSON only.", 'Return exactly {"ok": true}')
        msg = f"Gemini works (answer: {text.strip()[:60]})"
        try:
            names = [n for n in gemini.list_models() if "gemini" in n]
            print("Models you can use:", ", ".join(names[:25]))
        except Exception as e:
            print("Could not list models:", e)
    except Exception as e:
        msg = f"Gemini FAILED: {e}"
    print(msg)
    rt.send(("✅ " if "FAILED" not in msg else "❌ ") + "A+ agent ping: " + msg)

def run(rt=None, now=None):
    mode = os.getenv("MODE", "run").lower()
    rt = rt or Runtime()
    if mode == "ping":
        return ping(rt)
    now = now or datetime.now(LONDON)
    if mode == "report":
        results = load_state().get("_meta", {}).get("results", [])
        return rt.send(report.build(now.strftime("%Y-%m"), results, partial=True))
    force = mode == "force"
    if not force and not in_window(now):
        print("Outside the working window, nothing to do.")
        return
    state = load_state()
    for i, pair in enumerate(ORDER):
        try:
            r = process(pair, i, now, state, force, rt)
        except Exception as e:
            r = f"error: {e}"
        print(f"[{pair}] {r}")
        time.sleep(1)
    meta, ts = state.setdefault("_meta", {}), now.timestamp()
    for key, bad, text in (("h_data", rt.nodata == len(ORDER), "no pair could be fetched from TradingView. Check the Actions log."),
                           ("h_gem", bool(rt.gem_errors), f"Gemini problem. {rt.gem_errors[0] if rt.gem_errors else ''}")):
        if bad and ts - meta.get(key, 0) >= HEALTH_ALERT_HOURS * 3600:
            rt.send(ms.health(text))
            meta[key] = ts
    report.maybe_send(rt.send, state, now)
    save_state(state)

if __name__ == "__main__":
    run()
