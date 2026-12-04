import calendar
from datetime import datetime, time as dtime, timedelta

FINAL = ("tp", "sl", "timeout", "cancelled", "expired")
SEND_AFTER = dtime(16, 45)      # London time on the last weekday of the month

def record(meta, pair, setup, kind, r, now):
    """Keeps one line per finished setup. Called every time the tracker closes or calls off a setup."""
    if kind not in FINAL:
        return
    meta.setdefault("results", []).append({
        "m": now.strftime("%Y-%m"), "pair": pair, "model": (setup.get("model") or "Unknown"), "dir": setup.get("dir"),
        "kind": kind, "r": round(float(r), 2), "t": now.strftime("%d %b %H:%M")})
    del meta["results"][:-300]

def stats(results, month):
    rows = [x for x in results if x["m"] == month]
    done = [x for x in rows if x["kind"] in ("tp", "sl", "timeout")]
    wins = [x for x in done if x["r"] > 0]
    losses = [x for x in done if x["r"] <= 0]
    return {"rows": rows, "done": done, "wins": wins, "losses": losses, "off": [x for x in rows if x["kind"] in ("cancelled", "expired")],
            "total": sum(x["r"] for x in done)}

def _group(done, key):
    g = {}
    for x in done:
        t = g.setdefault(x[key], [0.0, 0]); t[0] += x["r"]; t[1] += 1
    return sorted(g.items(), key=lambda kv: -kv[1][0])

def build(month, results, partial=False):
    s = stats(results, month)
    name = datetime.strptime(month, "%Y-%m").strftime("%B %Y")
    L = [f"📊 MONTHLY REPORT · {name}" + (" (month to date)" if partial else "")]
    n = len(s["done"])
    if n == 0:
        L.append("No finished A+ trades this month.")
    else:
        L.append(f"Total result: {s['total']:+.1f}R from {n} trade{'s' if n != 1 else ''}")
        L.append(f"Wins {len(s['wins'])} · Losses {len(s['losses'])} · Win rate {100 * len(s['wins']) / n:.0f}%")
        parts = []
        if s["wins"]:
            parts.append(f"Average win {sum(x['r'] for x in s['wins']) / len(s['wins']):+.1f}R")
        if s["losses"]:
            parts.append(f"average loss {sum(x['r'] for x in s['losses']) / len(s['losses']):+.1f}R")
        L.append(" · ".join(parts))
        best, worst = max(s["done"], key=lambda x: x["r"]), min(s["done"], key=lambda x: x["r"])
        L.append(f"Best {best['r']:+.1f}R ({best['pair']}) · Worst {worst['r']:+.1f}R ({worst['pair']})")
    L.append(f"Called off: {len(s['off'])} (never filled, or invalidated first)")
    if n:
        L.append("By pair: " + " | ".join(f"{k} {v[0]:+.1f}R ({v[1]})" for k, v in _group(s["done"], "pair")))
        L.append("By entry model: " + " | ".join(f"{k} {v[0]:+.1f}R ({v[1]})" for k, v in _group(s["done"], "model")))
    L.append("1R = the stop distance of each setup. Measured by the agent on M15 candles (the stop counts first if both levels are touched), "
             "with no spread or slippage. These are the agent's alerts, not your own trades.")
    return "\n".join(L)

def _last_weekday(y, m):
    d = datetime(y, m, calendar.monthrange(y, m)[1])
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d.day

def due(now, meta):
    sent = meta.setdefault("reports", {})
    cur = now.strftime("%Y-%m")
    if now.day == _last_weekday(now.year, now.month) and now.time() >= SEND_AFTER and cur not in sent:
        return cur
    prev = (now.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
    return prev if prev not in sent else None

def maybe_send(send, state, now):
    """End of month: sent on the last weekday after 16:45 London. If that run was missed, sent on the next run in the new month."""
    meta = state.setdefault("_meta", {})
    month = due(now, meta)
    if not month:
        return None
    results = meta.get("results", [])
    if any(x["m"] == month for x in results):
        send(build(month, results))
        meta["reports"][month] = now.isoformat()
        return month
    meta["reports"][month] = "empty"
    return None
