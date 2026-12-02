# NIFTY Desk: live F&O analysis dashboard

A local dashboard that keeps analysing Indian index markets (NIFTY 50, Bank NIFTY, SENSEX, Fin Services, Midcap Select, NIFTY IT) and shows:

- live price, VIX and a candlestick chart with pivot levels
- a rule-based **signal** (Buy PE / Buy CE / Wait)
- a **forecast** (60-minute probability and next-session range)
- **position sizing** against your risk budget (estimated premiums)

It is an educational tool, not investment advice. Data is delayed and option premiums are model estimates (see [Limitations](#limitations)).

---

## 1. Requirements

- Windows, macOS or Linux
- **Python 3.10+** (tested on 3.14)
- Internet access (market data comes from Yahoo Finance; the font comes from Google Fonts)

## 2. Install (one time)

Open PowerShell in the project folder:

```powershell
cd C:\Users\BishwajitPrasadGond\Music\Stock
pip install fastapi uvicorn pandas numpy scikit-learn yfinance
```

## 3. Start the application

```powershell
python server.py
```

Then open **http://127.0.0.1:8000** in your browser.

The first load takes about 10–30 seconds: it downloads data and trains the forecast model. After that it refreshes by itself:

| Market state | Refresh interval |
|---|---|
| Open (09:15–15:30 IST, Mon–Fri) | every 30 seconds |
| Closed | every 5 minutes |

The page re-reads the engine every 10 seconds. Leave the terminal window open; closing it stops the engine.

## 4. Stop the application

Press `Ctrl + C` in the terminal running `python server.py`.

If the port is stuck (`address already in use`), find and stop the old process:

```powershell
Get-NetTCPConnection -LocalPort 8000 | Select-Object OwningProcess
Stop-Process -Id <the number shown>
```

## 5. Using the dashboard

**Markets bar (top).** Each market is a card with an on/off switch.

- Switch **on** to start analysing that market (its own background engine starts).
- Switch **off** to stop it and free resources.
- Click a card to view that market's dashboard.
- Only NIFTY 50 starts automatically. Change this with `AUTOSTART` in `config.py`.
- Markets marked *analysis* (NIFTY IT) have no options sizing.

**Signal card.** The rules:

| Condition | Signal |
|---|---|
| A 5-minute candle closes below S1 **and** the confirmation index is down on the day | Buy PE |
| A 5-minute candle closes above R1 **and** the confirmation index is up on the day | Buy CE |
| Anything else, market closed, or outside 09:30–15:15 | Wait |

S1 and R1 are classic pivot levels from the previous completed session. When the market is closed they are the plan for the **next** session.

**Position sizing card.** Shows estimated premiums for six contracts, the cost of one lot, and the estimated loss if the index hits your stop. A contract only passes if that loss is within your per-trade risk. With ₹10,000 capital and 1% risk (₹100), almost nothing passes. That is the real constraint, not a bug.

**Theme.** The sun button switches light/dark. It follows your OS by default.

## 6. Configuration (`config.py`)

| Setting | Meaning | Default |
|---|---|---|
| `CAPITAL` | Trading capital in ₹ | 10,000 |
| `RISK_PCT` | Max loss per trade, % of capital | 1.0 |
| `DAILY_LOSS_PCT` | Max loss per day, % of capital | 2.0 |
| `AUTOSTART` | Markets started with the server | `["nifty"]` |
| `POLL_SECONDS_OPEN` / `_CLOSED` | Refresh intervals | 30 / 300 |
| `INSTRUMENTS` | Markets, Yahoo symbols, lot sizes, strike step, expiry rule | see file |

Restart the server after editing.

**Check lot sizes.** Lot sizes in `INSTRUMENTS` are set from the values you quoted (NIFTY 65) plus my best knowledge for the others. NSE and BSE revise them, so confirm each against the current exchange circular before relying on the sizing numbers.

**Expiry dates** are computed from weekday rules (for example NIFTY weekly = Tuesday). They do **not** know about exchange holidays. If an expiry is shifted, edit the rule or check the NSE calendar.

**Add a market.** Copy a block in `INSTRUMENTS`, give it a new key and the Yahoo Finance symbol of the index. Use `"options": False` if it has no F&O contracts.

## 7. Project layout

```
Stock/
├── server.py        # web server + one background engine per market
├── analysis.py      # pivots, signals, Black-Scholes sizing, forecast model
├── feed.py          # Yahoo Finance data with caching and retry
├── config.py        # all settings
└── static/
    └── index.html   # the dashboard (single file, no build step)
```

## 8. API (optional)

| Method | URL | Purpose |
|---|---|---|
| GET | `/api/markets` | All markets with running state and last price |
| POST | `/api/markets/{key}/start` | Start analysing a market |
| POST | `/api/markets/{key}/stop` | Stop it |
| GET | `/api/state?key=nifty` | Full analysis snapshot for one market |

Keys: `nifty`, `banknifty`, `sensex`, `finnifty`, `midcpnifty`, `niftyit`.

## 9. Troubleshooting

| Problem | Fix |
|---|---|
| `ModuleNotFoundError` | Re-run the `pip install` line above |
| Page says "server unreachable" | `python server.py` is not running |
| "Data error (retrying)" banner | Yahoo is rate-limiting or you are offline. The engine retries with increasing waits and keeps the last good data |
| A market shows "Starting…" for a long time | First fetch plus model training; wait up to a minute |
| Levels or prices look stale | Yahoo data lags a few minutes. Compare with Groww before acting |
| Font looks different | Google Fonts could not load (offline); it falls back to a system font |

## Limitations

- **Data is delayed.** Yahoo Finance is not an exchange feed. Do not use it for scalping.
- **Premiums are estimates.** They come from Black-Scholes using India VIX as volatility. Real quotes, spreads and skew differ. Always read the actual premium on the Groww option chain.
- **The forecast is weak.** Short-horizon models are barely better than a coin flip (about 55% here), and that does not cover brokerage, taxes and slippage. The page shows the held-out accuracy against a baseline so you can judge it.
- **No orders are placed.** The tool only analyses. It never connects to your broker.
- **Not investment advice.** Options buying can lose the whole premium quickly. Paper-trade first.
