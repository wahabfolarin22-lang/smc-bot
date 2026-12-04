import json, os, re
import gemini
import levels
from config import BARS
from helpers import csv_block, utc_ts

class JudgeError(Exception):
    pass

SCHEMA_FALLBACK = """

INPUT MODE OVERRIDE (applies on top of everything above, and wins wherever it conflicts):
You are NOT receiving screenshots. You receive closed-candle data as CSV (oldest first, times in UTC) for H4, H1 and M15,
plus helper levels computed by code (H4 range, equilibrium, Premium/Discount zone, bias, unmitigated order blocks, external
highs/lows) and the M15 ATR. The IMAGE QUALITY GATE is replaced by a data sanity check: if the data looks incomplete or
inconsistent, answer No Trade. The helper levels are a reference. You may disagree with them, but then say why in the Reason.
Apply every other rule strictly: the Premium/Discount mandate, internal vs external liquidity, the post-tap retest rule, the
minimum 1:3 RR, and the spread/volatility buffer on the stop (use at least 0.1 x the M15 ATR). All prices must be plain numbers
with no commas or currency symbols.
Respond with ONLY one JSON object (no markdown fences, no text before or after) with exactly these keys:
{
 "trade_status": "Execute Trade" or "No Trade",
 "action": "Execute Long" | "Execute Short" | "Place Buy Limit" | "Place Sell Limit" | "Stand Aside",
 "entry_model": string,
 "a_plus": true or false,
 "entry": number or null,
 "stop_loss": number or null,
 "take_profit": number or null,
 "rr_claimed": number or null,
 "invalidation_level": number or null,
 "h4_range_high": number, "h4_range_low": number,
 "watch_low": number or null, "watch_high": number or null,
 "report": "the complete OUTPUT FORMAT template filled in, as plain text with \\n line breaks"
}
Use null for entry, stop_loss, take_profit and rr_claimed when the answer is No Trade. For a No Trade, put the Level to Watch
zone in watch_low and watch_high (the same number twice for a single level, or null if there is no relevant level)."""

def load_prompt():
    text = os.getenv("SMC_PROMPT") or ""
    if not text.strip() and os.path.exists("prompt.txt"):
        text = open("prompt.txt", encoding="utf-8").read()
    if len(text.strip()) < 500 or "PASTE" in text[:200].upper():
        raise JudgeError("The SMC prompt is missing. Add it as the GitHub secret SMC_PROMPT.")
    # the automated prompt already contains the JSON instructions; an older prompt gets them added here
    return text if "MACHINE-READABLE OUTPUT" in text else text + SCHEMA_FALLBACK

def build_user_text(pair, reason, price, atr15, a, dfs, now_utc=None, prev=None):
    helper = {
        "live_price_last_M15_close": round(price, 5), "M15_ATR14": round(atr15, 5), "bias": a["bias_text"],
        "nearest_external_high_above": a["ext_high"], "nearest_external_low_below": a["ext_low"],
        "note": "The H4 range, the 50% equilibrium and Premium/Discount are NOT provided. You determine them yourself from the H4 candles.",
    }
    parts = [f"Market: {pair}"]
    if now_utc is not None:
        parts.append(f"Current time (UTC): {now_utc.strftime('%Y-%m-%d %H:%M')}")
    parts.append("Newest closed M15 candle opened at (UTC): " + utc_ts(dfs["M15"]["time"].iloc[-1]).strftime("%Y-%m-%d %H:%M"))
    parts.append(f"Why you are being asked now: {reason}")
    if prev:
        when = utc_ts(prev["set_at"] * 1e9).strftime("%Y-%m-%d %H:%M") + " UTC"
        parts.append(f"Your previous Level to Watch was {prev['lo']:g} - {prev['hi']:g} (set {when}). "
                     f"Your previous Reason: {prev.get('reason') or 'n/a'}")
    try:
        helper["unmitigated_levels_by_timeframe"] = levels.tf_levels(dfs, price)
    except Exception as e:       # never let an extra helper break the analysis
        print("levels helper skipped:", e)
    parts.append("Helper levels (code-computed): " + json.dumps(helper))
    for tf in ("H4", "H1", "M15"):
        parts.append(f"\n{tf} candles:\n" + csv_block(dfs[tf], BARS[tf]))
    return "\n".join(parts)

def _num(v):
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    m = re.search(r"-?\d[\d,]*\.?\d*", str(v))
    if not m:
        return None
    try:
        return float(m.group(0).replace(",", ""))
    except ValueError:
        return None

def parse(text):
    t = (text or "").strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    try:
        obj = json.loads(t[t.index("{"): t.rindex("}") + 1])
    except Exception:
        raise JudgeError("Gemini did not return valid JSON")
    status = "Execute Trade" if "execute" in str(obj.get("trade_status", "")).lower() else "No Trade"
    return {
        "trade_status": status, "action": str(obj.get("action") or ""), "entry_model": str(obj.get("entry_model") or ""),
        "a_plus": obj.get("a_plus") is True or str(obj.get("a_plus")).lower() == "true",
        "entry": _num(obj.get("entry")), "stop_loss": _num(obj.get("stop_loss")), "take_profit": _num(obj.get("take_profit")),
        "rr_claimed": _num(obj.get("rr_claimed")), "invalidation_level": _num(obj.get("invalidation_level")),
        "h4_range_high": _num(obj.get("h4_range_high")), "h4_range_low": _num(obj.get("h4_range_low")),
        "watch_low": _num(obj.get("watch_low")), "watch_high": _num(obj.get("watch_high")),
        "report": str(obj.get("report") or "").replace("\\n", "\n").strip(),
    }

def analyze(pair, reason, price, atr15, a, dfs, gen=gemini.generate, now_utc=None, prev=None):
    system = load_prompt()
    user = build_user_text(pair, reason, price, atr15, a, dfs, now_utc, prev)
    try:
        return parse(gen(system, user))
    except JudgeError:
        return parse(gen(system, user + "\n\nReturn ONLY the JSON object described above, nothing else."))

def pick_line(report, label):
    m = re.search(rf"^\s*{re.escape(label)}\s*:\s*(.+)$", report or "", re.M | re.I)
    return m.group(1).strip() if m else ""
