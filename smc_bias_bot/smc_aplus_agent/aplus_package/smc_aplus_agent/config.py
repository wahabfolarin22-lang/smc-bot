import os

# ---- Your 7 pairs: TradingView tickers (these passed the data test) ----
TICKERS = {
    "NAS100": "OANDA:NAS100USD",
    "XAUUSD": "OANDA:XAUUSD",
    "GER40":  "OANDA:DE30EUR",
    "SP500":  "OANDA:SPX500USD",
    "US30":   "OANDA:US30USD",
    "XAGUSD": "OANDA:XAGUSD",
    "USDJPY": "OANDA:USDJPY",
}
ORDER = list(TICKERS)

# ---- When the agent works (London time, Monday to Friday) ----
WINDOW_START = (9, 0)
WINDOW_END = (17, 0)             # use (21, 0) to also cover the New York session
SCAN_TZ = "Europe/London"        # time zone for the first scan of the day. "Africa/Lagos" = 09:00 Nigeria time
SCAN_START = (9, 0)              # first pair is scanned at this time ...
SCAN_GAP_MIN = 10                # ... then one pair every 10 minutes

BARS = {"H4": 150, "H1": 150, "M15": 150}   # candles sent to Gemini per timeframe

# ---- Gemini ----
GEMINI_MODELS = [os.getenv("GEMINI_MODEL") or "gemini-2.5-flash", "gemini-flash-latest", "gemini-2.0-flash"]
GEMINI_TIMEOUT = 120
MAX_CALLS_PER_RUN = 3            # keeps each run short; other pairs wait for the next run (5 min later)
MAX_CALLS_PER_DAY = 120          # safety cap for the free tier
MIN_GAP_MIN = 15                 # minimum minutes between two Gemini calls for the same pair
REFRESH_MIN = 60                 # re-scan a pair with no watch level every 60 minutes
WATCH_MAX_AGE_H = 4              # re-scan if a watch level is older than this

# ---- Setups and tracking ----
COOLDOWN_H = 4                   # pause a pair after an A+ alert
SETUP_EXPIRY_H = 8               # an unfilled limit order is called off after this
MAX_HOLD_H = 24                  # a filled trade that has not hit TP or SL is closed in the record after this

# ---- Code checks (a failed hard rule blocks the alert) ----
MIN_RR = 3.0
WARN_RR_ABOVE = 12.0
MARKET_MAX_ATR = 1.0             # a market entry must be within 1 x M15 ATR of live price

# ---- Heads-up alerts (No Trade + level to watch) ----
HEADSUP_MIN_GAP_MIN = 60
HEADSUP_MOVE_ATR = 0.5
SEND_BLOCKED_NOTES = False       # True = also message you when the code blocks a Gemini setup
HEALTH_ALERT_HOURS = 6
STALE_MINUTES = 90               # skip a pair if its newest M15 candle is older than this (market closed)

# ---- Map settings used by structure.py (same as the bias bot) ----
RANGE_SWING_N = 5
BIAS_SWING_N = 3
EQ_BAND = 0.05
OB_DISPLACEMENT = 1.8
