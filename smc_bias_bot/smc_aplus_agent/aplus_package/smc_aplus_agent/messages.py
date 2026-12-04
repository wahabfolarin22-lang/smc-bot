from helpers import f
from judge import pick_line
from config import SETUP_EXPIRY_H, MAX_HOLD_H

def aplus(pair, res, v):
    head = f"🚨 A+ SETUP · {pair} · {res.get('action') or ('Buy' if v['dir'] == 'long' else 'Sell')}"
    chk = ["— Code check —",
           f"RR recomputed: 1:{v['rr']:.1f} (risk {f(v['risk'])}, reward {f(v['reward'])})",
           f"Entry {f(v['entry'])} is in {v['zone']} (Gemini's H4 range {f(v['rl'])} – {f(v['rh'])}, EQ {f(v['eq'])})"]
    chk += [f"⚠️ {w}" for w in v["warns"]]
    if not v["warns"]:
        chk.append("✅ All code checks passed")
    tail = "\n".join(chk)
    body = res.get("report") or (f"Entry: {f(v['entry'])} ({v['order']})\nStop Loss: {f(v['sl'])}\nTake Profit: {f(v['tp'])}")
    body = body[: max(200, 3900 - len(head) - len(tail) - 6)]
    return f"{head}\n\n{body}\n\n{tail}"

def headsup(pair, res, lo, hi):
    zone = f(lo) if abs(hi - lo) < 1e-9 else f"{f(lo)} – {f(hi)}"
    why = pick_line(res.get("report"), "Reason")[:220]
    trig = pick_line(res.get("report"), "Re-check Trigger") or pick_line(res.get("report"), "Re-screenshot Trigger")
    trig = trig.replace("Resend once", "Check again once").replace("resend once", "check again once").replace("re-screenshot", "check")
    L = [f"🔔 PRICE ALERT SET · {pair}", f"Level: {zone}"]
    if why:
        L.append(f"Why: {why}")
    if trig and not trig.upper().startswith("N/A"):
        L.append(f"Trigger: {trig[:240]}")
    L.append("Status: No Trade yet. When price reaches this level the agent re-analyzes by itself and messages you.")
    return "\n".join(L)

def _label(s):
    side = "buy" if s["dir"] == "long" else "sell"
    return f"{side} limit" if s["order"] == "limit" else side

def track(pair, kind, s, r, st):
    board = f"Record: {st['wins']}W {st['losses']}L · {st['cancelled']} called off · total {st['total_r']:+.1f}R"
    t = {
        "filled": f"✅ {pair}: {_label(s)} filled at {f(s['entry'])}. SL {f(s['sl'])}, TP {f(s['tp'])}.",
        "cancelled": f"❌ {pair}: cancel the {_label(s)}. An M15 candle closed beyond {f(s['cancel'])} before it filled.",
        "expired": f"⏰ {pair}: the {_label(s)} was not filled within {SETUP_EXPIRY_H}h. Cancel it.",
        "tp": f"🎯 {pair}: take profit hit ({r:+.1f}R).",
        "sl": f"🛑 {pair}: stop loss hit (-1R).",
        "timeout": f"⌛ {pair}: closed in the record after {MAX_HOLD_H}h at {r:+.1f}R.",
    }[kind]
    return t if kind == "filled" else f"{t}\n{board}"

def health(detail):
    return f"⚠️ A+ agent: {detail}"


def _zone(lo, hi):
    return f(lo) if abs(hi - lo) < 1e-9 else f"{f(lo)} – {f(hi)}"

def reached(pair, old, res, new):
    L = [f"🔔 LEVEL REACHED · {pair} · {_zone(*old)}", "Verdict: no A+ setup yet."]
    why = pick_line(res.get("report"), "Reason")[:260]
    if why:
        L.append(f"Why: {why}")
    if new:
        L.append(f"Next price alert: {_zone(*new)}")
    else:
        L.append("No new level to watch. The agent re-scans this pair every hour.")
    return "\n".join(L)
