from config import MIN_RR, WARN_RR_ABOVE, MARKET_MAX_ATR
from helpers import f

def _zone(entry, rh, rl):
    return "Discount" if entry < (rh + rl) / 2 else "Premium"

def check(res, price, atr, a):
    """Re-checks a Gemini 'Execute Trade' with plain code. Hard-rule failures go in blocks (alert is NOT sent)."""
    blocks, warns = [], []
    action = (res.get("action") or "").lower()
    d = "long" if ("long" in action or "buy" in action) else "short" if ("short" in action or "sell" in action) else None
    order = "limit" if "limit" in action else "market"
    e, sl, tp = res.get("entry"), res.get("stop_loss"), res.get("take_profit")
    out = {"dir": d, "order": order, "entry": e, "sl": sl, "tp": tp, "rr": 0.0, "risk": 0.0, "reward": 0.0, "zone": "",
           "blocks": blocks, "warns": warns, "rh": 0.0, "rl": 0.0, "eq": 0.0}
    if d is None or e is None or sl is None or tp is None:
        blocks.append("missing direction, entry, stop loss or take profit")
        return out
    ok_sides = (sl < e < tp) if d == "long" else (tp < e < sl)
    if not ok_sides:
        blocks.append("stop loss and take profit are not on the correct sides of the entry")
        return out
    risk, reward = abs(e - sl), abs(tp - e)
    rr = reward / risk
    out.update(risk=risk, reward=reward, rr=rr)
    if rr < MIN_RR - 1e-9:
        blocks.append(f"RR is 1:{rr:.2f}, below the minimum 1:{MIN_RR:g}")
    elif rr > WARN_RR_ABOVE:
        warns.append(f"RR is 1:{rr:.1f}, above 1:{WARN_RR_ABOVE:g}. Check the target is real liquidity")
    claimed = res.get("rr_claimed")
    if claimed and abs(claimed - rr) > 0.3:
        warns.append(f"Gemini said RR 1:{claimed:.1f} but the numbers give 1:{rr:.1f}")
    if order == "limit":
        if (d == "long" and not e < price) or (d == "short" and not e > price):
            blocks.append("the limit price is on the wrong side of live price")
    elif abs(e - price) > MARKET_MAX_ATR * atr:
        blocks.append("the market entry is more than 1 ATR away from live price (stale or chasing)")
    if risk < 0.3 * atr:
        warns.append("very tight stop (under 0.3 ATR). Spread could stop it out")
    elif risk > 6 * atr:
        warns.append("very wide stop (over 6 ATR)")

    # Premium/Discount is decided by Gemini. The code only checks that the entry is on the right side of Gemini's OWN 50% line.
    need = "Discount" if d == "long" else "Premium"
    g_hi, g_lo = res.get("h4_range_high"), res.get("h4_range_low")
    if not (g_hi and g_lo and g_hi > g_lo):
        blocks.append("Gemini did not state a valid H4 range, so Premium/Discount cannot be confirmed")
    else:
        eq = (g_hi + g_lo) / 2
        zone = "Discount" if e < eq else "Premium"
        out.update(rh=g_hi, rl=g_lo, eq=eq, zone=zone)
        if zone != need:
            blocks.append(f"a {d} entry must be in {need}, but {f(e)} is in {zone} of Gemini's own H4 range")
    if not res.get("a_plus"):
        warns.append("Gemini did not mark this as A+")
    return out
