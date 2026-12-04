from helpers import utc_ts
from config import SETUP_EXPIRY_H, MAX_HOLD_H

def new_setup(pair, res, v, t_sent):
    market = v["order"] == "market"
    return {"id": f"{pair}-{int(t_sent)}", "pair": pair, "dir": v["dir"], "order": v["order"], "entry": v["entry"],
            "sl": v["sl"], "tp": v["tp"], "rr": v["rr"], "cancel": res.get("invalidation_level"),
            "t_sent": t_sent, "status": "filled" if market else "pending",
            "fill_t": t_sent if market else None, "last_open": 0}

def _r(setup, price):
    risk = abs(setup["entry"] - setup["sl"])
    move = (price - setup["entry"]) if setup["dir"] == "long" else (setup["entry"] - price)
    return move / risk

def update(setup, m15, now_ts):
    """Walks the closed M15 candles after the alert. Returns events: (kind, r). Conservative: stop counts before target."""
    ev = []
    d, e, sl, tp, cancel = setup["dir"], setup["entry"], setup["sl"], setup["tp"], setup.get("cancel")
    for t, hi, lo, cl in zip(m15["time"], m15["high"], m15["low"], m15["close"]):
        open_ts = utc_ts(t).timestamp()
        if open_ts < setup["t_sent"] or open_ts <= setup["last_open"] or setup["status"] not in ("pending", "filled"):
            continue
        setup["last_open"] = open_ts
        close_ts = open_ts + 900
        stop_hit = (lo <= sl) if d == "long" else (hi >= sl)
        if setup["status"] == "pending":
            touched = (lo <= e) if d == "long" else (hi >= e)
            if touched:
                setup["status"], setup["fill_t"] = "filled", open_ts
                ev.append(("filled", 0.0))
                if stop_hit:
                    setup["status"] = "closed"; ev.append(("sl", -1.0))
                continue
            if cancel is not None and ((d == "long" and cl < cancel) or (d == "short" and cl > cancel)):
                setup["status"] = "cancelled"; ev.append(("cancelled", 0.0)); break
            if close_ts - setup["t_sent"] >= SETUP_EXPIRY_H * 3600:
                setup["status"] = "expired"; ev.append(("expired", 0.0)); break
            continue
        if stop_hit:
            setup["status"] = "closed"; ev.append(("sl", -1.0)); break
        if (hi >= tp) if d == "long" else (lo <= tp):
            setup["status"] = "closed"; ev.append(("tp", setup["rr"])); break
        if close_ts - setup["fill_t"] >= MAX_HOLD_H * 3600:
            setup["status"] = "closed"; ev.append(("timeout", _r(setup, cl))); break
    # no candles left to judge it (for example the bot was off): close old setups by time
    if setup["status"] == "pending" and now_ts - setup["t_sent"] >= SETUP_EXPIRY_H * 3600:
        setup["status"] = "expired"; ev.append(("expired", 0.0))
    elif setup["status"] == "filled" and now_ts - setup["fill_t"] >= (MAX_HOLD_H + 1) * 3600:
        setup["status"] = "closed"; ev.append(("timeout", 0.0))
    return ev
