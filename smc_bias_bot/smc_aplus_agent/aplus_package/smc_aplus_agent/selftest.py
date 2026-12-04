"""
Offline tests for the A+ agent (no internet, no Gemini, no Telegram). Run:  python selftest.py
"""
import json, os
import numpy as np, pandas as pd
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import main, judge, gemini, validate, tracker, messages as ms, structure as st
from helpers import atr as atr_of

os.environ["SMC_PROMPT"] = "SMC RULES " * 80
os.environ["GEMINI_API_KEY"] = "TESTKEY123"
LON = ZoneInfo("Europe/London")
PASS, FAIL = [], []

def check(name, cond, extra=""):
    (PASS if cond else FAIL).append(name)
    print(("PASS  " if cond else "FAIL  ") + name + (f"   {extra}" if extra and not cond else ""))

# ---------- crafted market (H4 uptrend, demand OB 108.0-109.1, price pulled back into Discount) ----------
def build(pivots, n, noise=0.05, seed=0, freq="4h"):
    rng = np.random.default_rng(seed)
    xs, ys = zip(*pivots)
    c = np.interp(np.arange(n), xs, ys) + rng.normal(0, noise, n)
    o = np.r_[c[0], c[:-1]]
    h = np.maximum(o, c) + np.abs(rng.normal(0, 0.08, n)); l = np.minimum(o, c) - np.abs(rng.normal(0, 0.08, n))
    return pd.DataFrame({"time": pd.date_range("2026-09-01", periods=n, freq=freq, tz="UTC"), "open": o, "high": h, "low": l, "close": c})

def make_h4():
    df = build([(0, 100), (40, 110), (65, 104), (100, 118), (130, 108.6), (170, 126), (199, 112.5)], 200)
    df.loc[130, ["open", "high", "low", "close"]] = [109.0, 109.1, 108.0, 108.2]
    df.loc[131, ["open", "high", "low", "close"]] = [108.2, 112.3, 108.1, 112.2]
    return df

def make_h1():
    return build([(0, 100), (50, 110), (80, 105), (130, 118), (170, 112), (199, 116)], 200, freq="1h")

def make_m15(now_utc, last=(109.6, 109.8, 109.2, 109.4), n=150):
    end = pd.Timestamp(now_utc).floor("15min") - pd.Timedelta(minutes=15)      # open time of the last CLOSED candle
    df = build([(0, 114), (n - 1, 109.6)], n, noise=0.03, freq="15min")
    df["time"] = pd.date_range(end=end, periods=n, freq="15min", tz="UTC")
    df.loc[n - 1, ["open", "high", "low", "close"]] = last
    return df

class Fx:
    def __init__(self, now, last=(109.6, 109.8, 109.2, 109.4), fail=False):
        self.d = {"H4": make_h4(), "H1": make_h1(), "M15": make_m15(now.astimezone(timezone.utc), last)}
        self.fail = fail
    def __call__(self, pair, tf, n):
        return None if self.fail else self.d[tf].copy()

def gem(**over):
    base = {"trade_status": "No Trade", "action": "Stand Aside", "entry_model": "None", "a_plus": False,
            "entry": None, "stop_loss": None, "take_profit": None, "rr_claimed": None, "invalidation_level": None,
            "h4_range_high": 126.4, "h4_range_low": 108.0, "watch_low": 107.0, "watch_high": 108.0,
            "report": "Market: TEST\nReason: Waiting for a sweep into Discount demand.\nLevel to Watch: 107.0 - 108.0\nRe-screenshot Trigger: Resend once price sweeps 107.0 and closes back above."}
    base.update(over)
    return json.dumps(base)

BUY = dict(trade_status="Execute Trade", action="Place Buy Limit", entry_model="M15 Retest Limit", a_plus=True,
           entry=108.9, stop_loss=108.4, take_profit=110.9, rr_claimed=4.0, invalidation_level=108.3,
           watch_low=None, watch_high=None,
           report="Market: TEST\nImmediate Action: Place Buy Limit\nEntry: 108.9 (Limit)\nStop Loss: 108.4\nTake Profit: 110.9\nA+ Setup: Yes")

class RT:
    def __init__(self, answers, fetch):
        self.answers = list(answers); self.calls_log = []; self.sent = []; self.live_bar = None
        self.rt = main.Runtime(fetch=fetch, gen=self._gen, send=self.sent.append, live=lambda pair: self.live_bar)
    def _gen(self, system, user):
        self.calls_log.append(user)
        a = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(a, Exception):
            raise a
        return a

NOW = datetime(2026, 11, 23, 9, 5, tzinfo=LON)       # Monday 09:05 London
main.STATE_FILE = "/tmp/aplus_test_state.json"
main.time.sleep = lambda s: None

# ===== 1. parsing =====
p = judge.parse("```json\n" + gem(**BUY) + "\n```")
check("Parse: JSON wrapped in code fences", p["trade_status"] == "Execute Trade" and p["entry"] == 108.9, str(p["entry"]))
p = judge.parse(gem(entry="25,840.5", trade_status="execute trade"))
check("Parse: commas in numbers", p["entry"] == 25840.5 and p["trade_status"] == "Execute Trade", str(p["entry"]))
check("Parse: report line breaks", "\n" in judge.parse(gem())["report"])
try:
    judge.parse("I think this is a buy"); ok = False
except judge.JudgeError:
    ok = True
check("Parse: plain text is rejected", ok)

# ===== 2. Gemini REST client =====
class Resp:
    def __init__(self, code, body=None, text=""):
        self.status_code, self._b, self.text = code, body, text
    def json(self): return self._b
OKB = {"candidates": [{"content": {"parts": [{"text": '{"ok": true}'}]}}]}
seen = {}
def post_ok(url, headers=None, json=None, timeout=None):
    seen["url"], seen["headers"] = url, headers
    return Resp(200, OKB)
check("Gemini: reply text returned", gemini.generate("s", "u", post=post_ok, sleep=lambda s: None) == '{"ok": true}')
check("Gemini: key is in a header, not in the URL", "TESTKEY123" in seen["headers"]["x-goog-api-key"] and "TESTKEY123" not in seen["url"])
seq = [Resp(429, text="busy"), Resp(200, OKB)]
check("Gemini: retries after HTTP 429", gemini.generate("s", "u", post=lambda *a, **k: seq.pop(0), sleep=lambda s: None) == '{"ok": true}')
urls = []
def post_404(url, **k):
    urls.append(url); return Resp(404, text="nf") if len(urls) == 1 else Resp(200, OKB)
gemini.generate("s", "u", post=post_404, sleep=lambda s: None)
check("Gemini: unknown model falls back to the next name", len(urls) == 2 and urls[0] != urls[1])
try:
    gemini.generate("s", "u", post=lambda *a, **k: Resp(400, text="API key not valid"), sleep=lambda s: None); msg = ""
except gemini.GeminiError as e:
    msg = str(e)
check("Gemini: bad key gives a clear error without the key", "400" in msg and "TESTKEY123" not in msg, msg)

# ===== 3. validator =====
h4, h1 = make_h4(), make_h1()
m15 = make_m15(NOW.astimezone(timezone.utc))
price, atr15 = 109.4, atr_of(m15)
a = st.analyze(h4, h1, price)
def val(**over):
    return validate.check(judge.parse(gem(**{**BUY, **over})), price, atr15, a)
v = val()
check("Validator: a good buy limit passes", not v["blocks"], str(v["blocks"]))
check("Validator: RR recomputed from the numbers", abs(v["rr"] - 4.0) < 0.01, str(v["rr"]))
check("Validator: RR 1:2.5 is blocked", any("below the minimum" in b for b in val(take_profit=110.15)["blocks"]))
check("Validator: stop above entry for a long is blocked", any("correct sides" in b for b in val(stop_loss=109.5)["blocks"]))
check("Validator: buy limit above live price is blocked", any("wrong side" in b for b in val(entry=109.8, stop_loss=109.3, take_profit=111.8)["blocks"]))
check("Validator: market entry far from price is blocked",
      any("1 ATR" in b for b in val(action="Execute Long", entry=108.2, stop_loss=107.7, take_profit=110.2)["blocks"]))
check("Validator: long in Premium is blocked", any("must be in Discount" in b for b in val(entry=120.0, stop_loss=119.5, take_profit=122.0, action="Execute Long")["blocks"] + val(entry=120.0, stop_loss=119.5, take_profit=122.0)["blocks"]))
vv = val(entry=118.0, stop_loss=117.5, take_profit=120.0, h4_range_high=140.0, h4_range_low=100.0)
vv2 = validate.check(judge.parse(gem(**{**BUY, "entry": 117.8, "stop_loss": 117.3, "take_profit": 119.3, "h4_range_high": 140.0, "h4_range_low": 100.0})), 118.0, atr15, a)
check("Validator: Premium/Discount follows Gemini's own range, even when the code's range would say Premium", not vv2["blocks"] and vv2["zone"] == "Discount" and abs(vv2["eq"] - 120.0) < 1e-9, str(vv2["blocks"] + vv2["warns"]))
check("Validator: a missing Gemini range blocks the alert", any("did not state a valid H4 range" in b for b in val(h4_range_high=None, h4_range_low=None)["blocks"]))
check("Validator: an entry above Gemini's 50% line is blocked for a long", any("Gemini's own H4 range" in b for b in val(entry=121.0, stop_loss=120.5, take_profit=123.0, h4_range_high=140.0, h4_range_low=100.0)["blocks"]))
check("Validator: the code's own range plays no part", not any("bot" in w for w in vv2["warns"] + vv2["blocks"]))
check("Validator: RR above 1:12 is a warning", any("above 1:12" in w for w in val(take_profit=118.0)["warns"]))
check("Validator: missing numbers are blocked", bool(val(stop_loss=None)["blocks"]))

# ===== 4. setup tracker =====
T0 = datetime(2026, 11, 23, 10, 0, tzinfo=timezone.utc).timestamp()
def candles(rows, start=T0):
    return pd.DataFrame({"time": pd.date_range(pd.Timestamp(start, unit="s", tz="UTC"), periods=len(rows), freq="15min"),
                         "high": [r[0] for r in rows], "low": [r[1] for r in rows], "close": [r[2] for r in rows]})
def setup(order="limit", d="long", entry=100.0, sl=99.0, tp=103.0, cancel=98.5):
    return {"dir": d, "order": order, "entry": entry, "sl": sl, "tp": tp, "rr": abs(tp - entry) / abs(entry - sl), "cancel": cancel,
            "t_sent": T0 - 100, "status": "pending" if order == "limit" else "filled", "fill_t": None if order == "limit" else T0 - 100, "last_open": 0}
kinds = lambda ev: [k for k, _ in ev]
s = setup(); ev = tracker.update(s, candles([(101, 99.8, 100.5), (100.5, 99.9, 100.2), (103.2, 100.1, 103)]), T0 + 3600)
check("Tracker: limit fills, then take profit", kinds(ev) == ["filled", "tp"] and abs(ev[1][1] - 3.0) < 1e-9, str(ev))
s = setup(); ev = tracker.update(s, candles([(100.5, 99.8, 100.1), (100.3, 98.9, 99.0)]), T0 + 3600)
check("Tracker: limit fills, then stop loss", kinds(ev) == ["filled", "sl"], str(ev))
s = setup(); ev = tracker.update(s, candles([(100.5, 98.8, 99.0)]), T0 + 1800)
check("Tracker: fill and stop in the same candle counts as a loss", kinds(ev) == ["filled", "sl"], str(ev))
s = setup(); ev = tracker.update(s, candles([(101, 100.2, 100.8), (100.9, 100.3, 98.2)]), T0 + 1800)
check("Tracker: close beyond the cancel level before a fill cancels the limit", kinds(ev) == ["cancelled"] and s["status"] == "cancelled", str(ev))
s = setup(); ev = tracker.update(s, candles([(101, 100.2, 100.6)] * 40), T0 + 40 * 900)
check("Tracker: unfilled limit expires", kinds(ev) == ["expired"], str(ev))
s = setup("market", "short", 100.0, 101.0, 97.0, None); ev = tracker.update(s, candles([(100.4, 99.2, 99.5), (99.6, 96.8, 97.0)]), T0 + 1800)
check("Tracker: market short reaches target", kinds(ev) == ["tp"], str(ev))
s = setup("market", "long", 100.0, 99.0, 103.0, None); ev = tracker.update(s, candles([(103.5, 98.5, 100)]), T0 + 900)
check("Tracker: stop and target in one candle: stop first", kinds(ev) == ["sl"], str(ev))
s = setup("market", "long", 100.0, 99.0, 103.0, None); ev = tracker.update(s, candles([(100.6, 99.6, 100.2)]), T0 + 30 * 3600)
check("Tracker: a stale filled trade is closed by time", kinds(ev) == ["timeout"], str(ev))
s = setup("market", "long", 100.0, 99.0, 103.0, None); tracker.update(s, candles([(100.6, 99.6, 100.2)]), T0 + 900)
check("Tracker: the same candle is not processed twice", tracker.update(s, candles([(100.6, 99.6, 100.2)]), T0 + 900) == [])

# ===== 5. main flow =====
def fresh_state():
    if os.path.exists(main.STATE_FILE): os.remove(main.STATE_FILE)
def run_pair(R, pair, i, now, state, force=False):
    return main.process(pair, i, now, state, force, R.rt)

# 5a. daily scan -> No Trade + watch zone -> heads-up, no second call
fresh_state(); state = {}
R = RT([gem()], Fx(NOW))
r1 = run_pair(R, "GER40", 0, NOW, state)
check("Daily scan at the slot time calls Gemini once and sets a watch zone", r1 == "watch" and len(R.calls_log) == 1 and state["GER40"]["watch"] is not None, r1)
check("Heads-up message sent with the level", len(R.sent) == 1 and "PRICE ALERT SET" in R.sent[0] and "107" in R.sent[0] and "Check again once" in R.sent[0], str(R.sent))
r2 = run_pair(R, "GER40", 0, NOW + timedelta(minutes=20), state)
check("Next run with price away from the zone: no Gemini call", r2 == "idle" and len(R.calls_log) == 1, r2)
check("Pair #1 waits for its own slot (09:10)", run_pair(R, "XAUUSD", 1, NOW, {}) == "idle")
check("Pair #1 is scanned once its slot has passed", run_pair(R, "XAUUSD", 1, NOW + timedelta(minutes=7), {}) in ("watch", "nolevel"))

# 5b. price taps the watch zone -> Gemini -> valid Execute -> alert, setup, cooldown
later = NOW + timedelta(minutes=40)
R.rt.fetch = Fx(later, last=(107.9, 109.5, 107.6, 109.4))     # candle dips into 107-108 then closes at 109.4
R.answers = [gem(**BUY)]
n_before = len(R.calls_log)
r3 = run_pair(R, "GER40", 0, later, state)
check("Tap on the watch zone triggers Gemini", len(R.calls_log) == n_before + 1 and "reached your level to watch" in R.calls_log[-1].lower(), r3)
alert = [m for m in R.sent if "A+ SETUP" in m]
check("Valid setup: A+ alert sent with code check lines", r3 == "setup" and len(alert) == 1 and "Code check" in alert[0] and "RR recomputed: 1:4.0" in alert[0], str(R.sent[-1])[:200])
check("Pair goes into cooldown and the watch zone is cleared", state["GER40"]["cooldown_until"] > later.timestamp() and state["GER40"]["watch"] is None)
R.rt.fetch = Fx(later + timedelta(minutes=20))
n_cd = len(R.calls_log)
check("During cooldown Gemini is not called", run_pair(R, "GER40", 0, later + timedelta(minutes=20), state) == "cooldown" and len(R.calls_log) == n_cd)

# 5c. tracking: limit fills, then TP; record updates
st_ = state["GER40"]["setup"]
t_sent = st_["t_sent"]
rows = pd.DataFrame({"time": pd.date_range(pd.Timestamp(t_sent, unit="s", tz="UTC").ceil("15min"), periods=3, freq="15min"),
                     "open": [109.2, 108.8, 109.5], "high": [109.3, 109.6, 111.2], "low": [108.8, 108.7, 109.4], "close": [108.9, 109.5, 111.0]})
class Fx2(Fx):
    def __call__(self, pair, tf, n):
        if tf == "M15":
            d = self.d["M15"].copy().iloc[:-3].reset_index(drop=True)
            return pd.concat([d, rows], ignore_index=True)
        return self.d[tf].copy()
R.rt.fetch = Fx2(later + timedelta(hours=1)); R.sent.clear()
run_pair(R, "GER40", 0, later + timedelta(hours=1), state)
check("Tracking: fill and take profit messages with the running record",
      any("filled" in m for m in R.sent) and any("take profit hit" in m and "1W" in m for m in R.sent) and state["_meta"]["stats"]["wins"] == 1, str(R.sent))
check("Tracking: the closed setup is removed", state["GER40"]["setup"] is None)
rec = state["_meta"].get("results", [])
check("Result is recorded with pair, entry model and R", len(rec) == 1 and rec[0]["pair"] == "GER40" and rec[0]["model"] == "M15 Retest Limit" and rec[0]["kind"] == "tp" and rec[0]["r"] > 3, str(rec))

# 5d. blocked setup: no alert, nothing tracked
fresh_state(); state = {}
R = RT([gem(**{**BUY, "take_profit": 109.9})], Fx(NOW))      # RR below 1:3
r = run_pair(R, "GER40", 0, NOW, state)
check("RR below 1:3 is blocked: no alert, no setup", not any("A+ SETUP" in m for m in R.sent) and state["GER40"]["setup"] is None, str(R.sent))
check("The blocked reason is logged", state["_meta"]["log"][-1]["blocked"] != [])

# 5e. Gemini error: no state damage, health alert only once
fresh_state(); state = {}
R = RT([gemini.GeminiError("HTTP 400: API key not valid")], Fx(NOW))
r = run_pair(R, "GER40", 0, NOW, state)
check("Gemini error: no watch zone, daily scan stays open for a retry", r == "error" and state["GER40"]["last_scan_day"] == "" and state["GER40"]["watch"] is None)
check("Gemini error: retry is held back by the minimum gap", run_pair(R, "GER40", 0, NOW + timedelta(minutes=5), state) == "idle")

# 5f. limits per run, stale data, no data, force
fresh_state(); state = {}
R = RT([gem()], Fx(NOW + timedelta(hours=2)))
late = NOW + timedelta(hours=2)
res = [run_pair(R, p, i, late, state) for i, p in enumerate(main.ORDER)]
check("At most 3 Gemini calls per run, the rest are deferred", len(R.calls_log) == 3 and res.count("deferred") == 4, str(res))
old = Fx(NOW - timedelta(hours=5)); old.d["M15"] = make_m15((NOW - timedelta(hours=5)).astimezone(timezone.utc))
R2 = RT([gem()], old)
check("Stale data (market closed) is skipped without a Gemini call", run_pair(R2, "GER40", 0, NOW, {}) == "stale" and not R2.calls_log)
R3 = RT([gem()], Fx(NOW, fail=True))
check("No data returns nodata", run_pair(R3, "GER40", 0, NOW, {}) == "nodata" and R3.rt.nodata == 1)
R4 = RT([gem()], Fx(NOW))
for i, p in enumerate(main.ORDER): run_pair(R4, p, i, NOW, {}, force=True)
check("Force mode scans all 7 pairs", len(R4.calls_log) == 7)

# 5i. the Level to Watch works like a price alert
def alert_case(zone_answer=None):
    fresh_state(); st_ = {}
    Rx = RT([zone_answer or gem()], Fx(NOW))
    run_pair(Rx, "GER40", 0, NOW, st_)                      # sets the alert 107 - 108 at 09:05
    return Rx, st_
Rx, sx = alert_case()
t1 = NOW + timedelta(minutes=30)
Rx.rt.fetch = Fx(t1, last=(107.9, 108.3, 107.5, 108.2)); n0 = len(Rx.calls_log); Rx.sent.clear()
run_pair(Rx, "GER40", 0, t1, sx)
check("Price alert hit: Gemini is called again, told the previous level", len(Rx.calls_log) == n0 + 1 and "previous Level to Watch was 107" in Rx.calls_log[-1], Rx.calls_log[-1][:300])
check("LEVEL REACHED message with the verdict and next alert", any("LEVEL REACHED" in m and "no A+ setup yet" in m and "Next price alert" in m for m in Rx.sent), str(Rx.sent))
check("Same level again: the alert re-arms only after price leaves it", sx["GER40"]["watch"]["armed"] is False)
t2 = NOW + timedelta(minutes=60)
Rx.rt.fetch = Fx(t2, last=(107.6, 107.9, 107.4, 107.7)); n1 = len(Rx.calls_log)
check("Price sitting inside the zone does not alert again", run_pair(Rx, "GER40", 0, t2, sx) == "idle" and len(Rx.calls_log) == n1)
t3 = NOW + timedelta(minutes=80)
Rx.rt.fetch = Fx(t3, last=(109.0, 109.6, 108.9, 109.4)); run_pair(Rx, "GER40", 0, t3, sx)
check("Price leaves the zone: the alert is armed again", sx["GER40"]["watch"]["armed"] is True and len(Rx.calls_log) == n1)
t4 = NOW + timedelta(minutes=100)
Rx.rt.fetch = Fx(t4, last=(108.9, 108.9, 107.6, 108.4)); n2 = len(Rx.calls_log)
run_pair(Rx, "GER40", 0, t4, sx)
check("Price comes back to the level: it alerts again", len(Rx.calls_log) == n2 + 1)

Rx, sx = alert_case()
t = NOW + timedelta(minutes=15)
Rx.rt.fetch = Fx(t); Rx.live_bar = {"time": pd.Timestamp("2026-11-23 09:15", tz="UTC"), "high": 108.3, "low": 107.6, "close": 108.0}
n0 = len(Rx.calls_log)
run_pair(Rx, "GER40", 0, t, sx)
check("Intrabar touch (candle still forming) triggers the alert", len(Rx.calls_log) == n0 + 1)
Rx, sx = alert_case()
Rx.rt.fetch = Fx(t); Rx.live_bar = {"time": pd.Timestamp("2026-11-23 09:00", tz="UTC"), "high": 108.3, "low": 107.6, "close": 108.0}
n0 = len(Rx.calls_log)
run_pair(Rx, "GER40", 0, t, sx)
check("A candle that opened before the alert was set does not trigger it", len(Rx.calls_log) == n0)
Rx, sx = alert_case()
tt = NOW + timedelta(minutes=60)
fx = Fx(tt); fx.d["M15"].loc[len(fx.d["M15"]) - 3, ["low", "high"]] = [107.5, 108.5]
Rx.rt.fetch = fx; n0 = len(Rx.calls_log)
run_pair(Rx, "GER40", 0, tt, sx)
check("A touch between two runs is not missed", len(Rx.calls_log) == n0 + 1)

# the first minutes after an alert is set are covered by 1-minute bars
Rx, sx = alert_case()
t25 = NOW + timedelta(minutes=20)                                   # 09:25, alert was set at 09:05
Rx.rt.fetch = Fx(t25); n0 = len(Rx.calls_log)
Rx.live_bar = [{"time": pd.Timestamp("2026-11-23 09:08", tz="UTC"), "high": 108.2, "low": 107.6, "close": 108.0},
               {"time": pd.Timestamp("2026-11-23 09:20", tz="UTC"), "high": 109.5, "low": 109.3, "close": 109.4}]
run_pair(Rx, "GER40", 0, t25, sx)
check("Touch at 09:08, minutes after the alert was set, is caught by the 1-minute bars", len(Rx.calls_log) == n0 + 1)
Rx, sx = alert_case(); Rx.rt.fetch = Fx(t25); n0 = len(Rx.calls_log)
Rx.live_bar = [{"time": pd.Timestamp("2026-11-23 09:04", tz="UTC"), "high": 108.2, "low": 107.6, "close": 108.0}]
run_pair(Rx, "GER40", 0, t25, sx)
check("A 1-minute bar from before the alert was set does not trigger it", len(Rx.calls_log) == n0)

# prompt handling: the automated prompt is used as it is, an older prompt gets the JSON instructions added
os.environ["SMC_PROMPT"] = "SMC RULES " * 80 + "\nMACHINE-READABLE OUTPUT\n..."
check("Automated prompt is used as it is", "INPUT MODE OVERRIDE" not in judge.load_prompt())
os.environ["SMC_PROMPT"] = "SMC RULES " * 80
check("Older prompt gets the JSON instructions added", "INPUT MODE OVERRIDE" in judge.load_prompt())

# 5g. daily cap and time zone stagger
fresh_state(); state = {"_meta": {"calls": {"day": "2026-11-23", "n": main.MAX_CALLS_PER_DAY}}}
R = RT([gem()], Fx(NOW))
check("Daily call cap stops further calls", run_pair(R, "GER40", 0, NOW, state) == "capped" and not R.calls_log)
main.SCAN_TZ = "Africa/Lagos"
early = datetime(2026, 11, 23, 8, 30, tzinfo=LON)            # 08:30 London = 09:30 Nigeria
Re = RT([gem()], Fx(early))
check("Nigeria-time scan: pair #0 (09:00 WAT) is scanned at 08:30 London", run_pair(Re, "NAS100", 0, early, {}) in ("watch", "nolevel"))
check("Nigeria-time scan: pair #6 (10:00 WAT) is not yet due", run_pair(Re, "USDJPY", 6, early, {}) == "idle")
main.SCAN_TZ = "Europe/London"

# 5h. window gate, full run, health alert once
fresh_state()
R = RT([gem()], Fx(NOW))
main.run(R.rt, datetime(2026, 11, 21, 10, 0, tzinfo=LON))
check("Saturday: the agent does nothing", not R.calls_log and not R.sent)
R = RT([gem()], Fx(NOW, fail=True))
main.run(R.rt, NOW); main.run(R.rt, NOW + timedelta(minutes=5))
check("All data failing: one health alert, not two", sum("TradingView" in m for m in R.sent) == 1, str(R.sent))
fresh_state()
R = RT([gemini.GeminiError("HTTP 400: API key not valid")], Fx(NOW + timedelta(hours=3)))
main.run(R.rt, NOW + timedelta(hours=3))
check("Gemini failing: one health alert", sum("Gemini problem" in m for m in R.sent) == 1, str(R.sent))
check("State file is written and valid JSON", isinstance(json.load(open(main.STATE_FILE)), dict))

# ===== 6. messages and ping =====
long_report = "Market: X\n" + "line of the report\n" * 400
vv = val()
check("A+ message stays under Telegram's limit", len(ms.aplus("GER40", {"report": long_report, "action": "Place Buy Limit"}, vv)) <= 4000)
R = RT([gem()], Fx(NOW)); R.rt.gen = lambda s, u: '{"ok": true}'
os.environ["MODE"] = "ping"; main.gemini.list_models = lambda: ["gemini-2.5-flash"]
main.run(R.rt, NOW)
check("Ping reports Telegram and Gemini", any("Telegram works" in m for m in R.sent) and any("Gemini works" in m for m in R.sent), str(R.sent))
os.environ["MODE"] = "run"
os.environ["SMC_PROMPT"] = ""
try:
    judge.load_prompt(); ok = False
except judge.JudgeError as e:
    ok = "SMC_PROMPT" in str(e)
check("Missing prompt gives a clear message", ok)

# ===== 7. FVG and extra order block helpers =====
import levels
def cdl(rows):
    return pd.DataFrame({"time": pd.date_range("2026-11-23 08:00", periods=len(rows), freq="15min", tz="UTC"),
                         "open": [r[0] for r in rows], "high": [r[1] for r in rows], "low": [r[2] for r in rows], "close": [r[3] for r in rows]})
base = [(10, 11, 9, 10)] * 6                      # quiet candles, ATR about 2
bull = base + [(10, 10.0, 9.0, 9.5), (9.6, 12.5, 9.8, 12.4), (12.4, 13.0, 11.0, 12.8)] + [(12.8, 13.5, 11.6, 13.0)] * 4
g = levels.fvgs(cdl(bull))
check("FVG: a bullish gap (candle 1 high to candle 3 low) is found and untouched", any(x["type"] == "bullish" and abs(x["lo"] - 10.0) < 1e-9 and abs(x["hi"] - 11.0) < 1e-9 for x in g), str(g))
touched = base + [(10, 10.0, 9.0, 9.5), (9.6, 12.5, 9.8, 12.4), (12.4, 13.0, 11.0, 12.8), (12.8, 12.9, 10.6, 11.2)]
check("FVG: a gap that price traded back into is no longer unmitigated", not any(abs(x["lo"] - 10.0) < 1e-9 for x in levels.fvgs(cdl(touched))))
tiny = base + [(10, 10.0, 9.0, 9.5), (9.6, 10.4, 9.8, 10.3), (10.3, 10.6, 10.05, 10.5)] + [(10.5, 10.9, 10.1, 10.6)] * 3
check("FVG: a gap smaller than 0.15 x ATR is ignored", not any(abs(x["lo"] - 10.0) < 1e-9 for x in levels.fvgs(cdl(tiny))))
bear = base + [(10, 11.0, 10.0, 10.5), (10.4, 10.2, 7.5, 7.6), (7.6, 8.0, 7.0, 7.4)] + [(7.4, 7.9, 6.9, 7.3)] * 4
gb = levels.fvgs(cdl(bear))
check("FVG: a bearish gap is found", any(x["type"] == "bearish" and abs(x["lo"] - 8.0) < 1e-9 and abs(x["hi"] - 10.0) < 1e-9 for x in gb), str(gb))
dfs_t = {"H4": make_h4(), "H1": make_h1(), "M15": make_m15(NOW.astimezone(timezone.utc))}
tl = levels.tf_levels(dfs_t, 109.4)
check("Helper levels: H4, H1 and M15 are all present with FVG lists", set(tl) == {"H4", "H1", "M15"} and "bullish_FVG_below_price" in tl["M15"] and "nearest_unmitigated_demand_OB" in tl["H1"], str(list(tl)))
a_t = st.analyze(dfs_t["H4"], dfs_t["H1"], 109.4)
txt = judge.build_user_text("GER40", "Daily scan", 109.4, 0.2, a_t, dfs_t)
check("Gemini is NOT given the code's H4 range, equilibrium or zone", all(k not in txt for k in ("h4_range_high", "h4_equilibrium", "price_zone_vs_h4", "h4_half")), "range leaked")
check("H4 order blocks are included without Premium/Discount labels", "nearest_unmitigated_demand_OB" in str(tl["H4"]) and "h4_half" not in str(tl))
check("Gemini input contains the FVG and order block helper levels", "unmitigated_levels_by_timeframe" in txt and "FVG" in txt)
check("Gemini input still contains the order blocks, external levels and candles", "nearest_unmitigated_demand_OB" in txt and "nearest_external_high_above" in txt and "H4 candles:" in txt)
check("Level to Watch sanity uses Gemini's range", main.valid_zone(107.0, 108.0, {"h4_range_high": 126.4, "h4_range_low": 108.0}, 109.4, 0.2) == (107.0, 108.0)
      and main.valid_zone(300.0, 301.0, {"h4_range_high": 126.4, "h4_range_low": 108.0}, 109.4, 0.2) is None)
check("Level to Watch sanity without a range: near price ok, far away rejected", main.valid_zone(108.0, 108.5, {}, 109.4, 0.2) == (108.0, 108.5) and main.valid_zone(200.0, 201.0, {}, 109.4, 0.2) is None)

# ===== 7. monthly report =====
import report
LON2 = LON
def row(m, pair, model, kind, r): return {"m": m, "pair": pair, "model": model, "dir": "long", "kind": kind, "r": r, "t": "x"}
rs = [row("2026-12", "GER40", "M15 Retest Limit", "tp", 5.0), row("2026-12", "XAUUSD", "SBI", "sl", -1.0), row("2026-12", "GER40", "SBI", "tp", 3.2),
      row("2026-12", "US30", "SBI", "expired", 0.0), row("2026-12", "NAS100", "Reclamation", "timeout", -0.4), row("2026-11", "SP500", "SBI", "tp", 9.0)]
txt = report.build("2026-12", rs)
check("Monthly report: total R, trades, win rate", "+6.8R from 4 trades" in txt and "Win rate 50%" in txt, txt)
check("Monthly report: only that month is counted", "9.0" not in txt)
check("Monthly report: best, worst, called off", "Best +5.0R (GER40)" in txt and "Worst -1.0R (XAUUSD)" in txt and "Called off: 1" in txt, txt)
check("Monthly report: by pair and by entry model", "GER40 +8.2R (2)" in txt and "SBI +2.2R (2)" in txt, txt)
check("Monthly report: an empty month says so", "No finished A+ trades" in report.build("2027-02", rs))
check("Monthly report: month to date label", "(month to date)" in report.build("2026-12", rs, partial=True))
D = lambda y, m, d, h, mi: datetime(y, m, d, h, mi, tzinfo=LON)
check("Due: last weekday of December after 16:45", report.due(D(2026, 12, 31, 16, 50), {"reports": {"2026-11": "x"}}) == "2026-12")
check("Not due: last weekday but too early", report.due(D(2026, 12, 31, 15, 0), {"reports": {"2026-11": "x"}}) is None)
check("Due: January ends on a Sunday, so Friday 29 Jan is the last weekday", report.due(D(2027, 1, 29, 16, 50), {"reports": {"2026-12": "x"}}) == "2027-01")
check("Not due: Thursday 28 Jan is not the last weekday", report.due(D(2027, 1, 28, 16, 50), {"reports": {"2026-12": "x"}}) is None)
check("Due late: the first run of the new month sends last month's report", report.due(D(2027, 1, 4, 9, 5), {"reports": {}}) == "2026-12")
sent_r = []; stt = {"_meta": {"results": rs, "reports": {"2026-11": "x"}}}
check("Report is sent at month end", report.maybe_send(sent_r.append, stt, D(2026, 12, 31, 16, 50)) == "2026-12" and len(sent_r) == 1)
check("Report is sent only once", report.maybe_send(sent_r.append, stt, D(2026, 12, 31, 16, 55)) is None and len(sent_r) == 1)
sent_e = []; ste = {"_meta": {"results": []}}
check("A month with no results sends nothing", report.maybe_send(sent_e.append, ste, D(2027, 1, 4, 9, 5)) is None and not sent_e and ste["_meta"]["reports"]["2026-12"] == "empty")
big = {}
for i in range(350): report.record(big, "GER40", {"model": "SBI", "dir": "long"}, "tp", 1.0, D(2026, 12, 1, 9, 0))
check("Result list is capped at 300 lines", len(big["results"]) == 300)
report.record(big, "GER40", {}, "filled", 0.0, D(2026, 12, 1, 9, 0))
check("Fills are not recorded as results", len(big["results"]) == 300)
os.environ["MODE"] = "report"; main.STATE_FILE = "/tmp/aplus_report_state.json"
json.dump({"_meta": {"results": [row(NOW.strftime("%Y-%m"), "GER40", "SBI", "tp", 4.0)]}}, open(main.STATE_FILE, "w"))
Rr = RT([gem()], Fx(NOW)); main.run(Rr.rt, NOW)
check("Report mode sends the month so far on request", len(Rr.sent) == 1 and "month to date" in Rr.sent[0] and "+4.0R" in Rr.sent[0], str(Rr.sent))
os.environ["MODE"] = "run"

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
if FAIL:
    raise SystemExit(1)
