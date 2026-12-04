import pandas as pd

def utc_ts(x):
    t = pd.Timestamp(x)
    return t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")

def atr(df, n=14):
    pc = df["close"].shift(1)
    tr = pd.concat([df["high"] - df["low"], (df["high"] - pc).abs(), (df["low"] - pc).abs()], axis=1).max(axis=1)
    v = tr.rolling(n).mean().iloc[-1]
    return float(v) if v == v else float((df["high"] - df["low"]).mean())

def f(p):
    if p is None:
        return "N/A"
    if p >= 1000:
        return f"{p:,.1f}"
    if p >= 100:
        return f"{p:,.2f}"
    return f"{p:,.3f}"

def plain(p):
    return f"{p:.3f}" if p >= 100 else f"{p:.4f}"

def csv_block(df, n):
    d = df.tail(n)
    rows = ["time_utc,open,high,low,close"]
    for t, o, h, l, c in zip(d["time"], d["open"], d["high"], d["low"], d["close"]):
        rows.append(f"{utc_ts(t).strftime('%m-%d %H:%M')},{plain(o)},{plain(h)},{plain(l)},{plain(c)}")
    return "\n".join(rows)
