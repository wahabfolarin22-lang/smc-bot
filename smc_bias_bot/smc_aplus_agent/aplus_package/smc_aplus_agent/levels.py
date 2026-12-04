"""Helper levels sent to Gemini: unmitigated order blocks and fair value gaps on H4, H1 and M15."""
import structure as st
from helpers import atr as atr_of, utc_ts

MIN_FVG_ATR = 0.15      # ignore gaps smaller than 0.15 x ATR of that timeframe

def fvgs(df, min_atr=MIN_FVG_ATR):
    """Three-candle imbalances that price has NOT traded back into yet (unmitigated)."""
    h, l = df["high"].values, df["low"].values
    size_min = min_atr * atr_of(df)
    out = []
    for i in range(2, len(df)):
        if l[i] > h[i - 2]:
            typ, lo, hi = "bullish", float(h[i - 2]), float(l[i])
        elif h[i] < l[i - 2]:
            typ, lo, hi = "bearish", float(h[i]), float(l[i - 2])
        else:
            continue
        if hi - lo < size_min:
            continue
        later_l, later_h = l[i + 1:], h[i + 1:]
        touched = bool((later_l <= hi).any()) if typ == "bullish" else bool((later_h >= lo).any())
        if not touched:
            out.append({"type": typ, "lo": lo, "hi": hi, "idx": i})
    return out

def _fmt(x, price):
    return round(x, 3) if price >= 100 else round(x, 5)

def _nearest_fvgs(df, price, n=2):
    g = fvgs(df)
    bull = sorted([x for x in g if x["type"] == "bullish" and x["hi"] <= price], key=lambda x: price - x["hi"])[:n]
    bear = sorted([x for x in g if x["type"] == "bearish" and x["lo"] >= price], key=lambda x: x["lo"] - price)[:n]
    def pack(x):
        return {"low": _fmt(x["lo"], price), "high": _fmt(x["hi"], price),
                "formed_utc": utc_ts(df["time"].iloc[x["idx"]]).strftime("%m-%d %H:%M")}
    return {"bullish_FVG_below_price": [pack(x) for x in bull], "bearish_FVG_above_price": [pack(x) for x in bear]}

def _nearest_obs(df, price):
    obs = [o for o in st.order_blocks(df) if not o["mitigated"]]
    dem = max([o for o in obs if o["type"] == "demand" and o["lo"] <= price], key=lambda o: o["hi"], default=None)
    sup = min([o for o in obs if o["type"] == "supply" and o["hi"] >= price], key=lambda o: o["lo"], default=None)
    def pack(o):
        return {"low": _fmt(o["lo"], price), "high": _fmt(o["hi"], price), "formed": o.get("formed", "")}
    return {"nearest_unmitigated_demand_OB": dem and pack(dem), "nearest_unmitigated_supply_OB": sup and pack(sup)}

def tf_levels(dfs, price):
    """Unmitigated order blocks and fair value gaps on H4, H1 and M15. No Premium/Discount labels: Gemini decides that."""
    return {tf: {**_nearest_obs(dfs[tf], price), **_nearest_fvgs(dfs[tf], price)} for tf in ("H4", "H1", "M15")}
