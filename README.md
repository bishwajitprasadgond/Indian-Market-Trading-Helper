# NIFTY Desk: live F&O analysis dashboard

A local dashboard that analyses Indian index markets (NIFTY 50, Bank NIFTY, SENSEX, NIFTY Fin Services, NIFTY Midcap Select, NIFTY IT). Set your capital, risk and lot size in the page, and every number recalculates instantly.

> Educational tool, not investment advice. Data is delayed and option premiums are model estimates. See [Limitations](#limitations).

---

## Screenshots

**Desktop, light theme**
![NIFTY Desk, light theme](assets/dashboard-light.png)

**Desktop, dark theme**
![NIFTY Desk, dark theme](assets/dashboard-dark.png)

**Another market (SENSEX, dark theme)**
![SENSEX in dark theme](assets/sensex-dark.png)

**Phone layout**
<img src="assets/mobile-light.png" alt="NIFTY Desk on a phone-width screen" width="330">

---

## Features

| Area | What you get |
|---|---|
| **Markets bar** | Six markets, each with its own on/off switch and live price. Click a card to view it. |
| **Trade inputs** | Edit capital, risk %, daily loss %, lot size, lots and stop distance. The page recalculates as you type, and invalid values are flagged before anything is saved. |
| **Live chart** | 5-minute candles, pivot levels (R2, R1, Pivot, S1, S2) and a 60-minute forecast cone. Hover for values. |
| **Signal** | Buy PE, Buy CE or Wait, from simple rules. Shows the reasons, the entry trigger and the stop distance. |
| **Forecast** | Probability the index is higher in 60 minutes, daily trend, and next-session ranges (±1σ and ±2σ). |
| **Position sizing** | Estimated premiums for six contracts. Shows the cost of your lots, the loss at your stop, and the most lots that fit your capital and risk. |
| **Signal history** | A log of every signal change since the engine started. |
| **Themes** | Light and dark, following your Windows setting by default. |
| **Launcher** | `start.bat` and `stop.bat` for double-click start and stop. |

---

## 1. Requirements

- Windows, macOS or Linux
- Python 3.10 or newer (tested on 3.14)
- Internet access: market data comes from Yahoo Finance, and the font from Google Fonts

## 2. Start the dashboard (Windows: double-click)

1. Open the project folder.
2. Double-click **`start.bat`**.

The first run installs the required packages, which takes about a minute. The browser opens at http://127.0.0.1:8000 once the engine is ready (about 10–30 seconds). Leave the black window open while you use the dashboard.

To stop it, close that window or double-click **`stop.bat`**.

If Python is not installed, `start.bat` tells you where to get it.

## 3. Start the dashboard (command line)

```powershell
cd C:\Users\BishwajitPrasadGond\Music\Stock
pip install -r requirements.txt
python server.py
```

Then open http://127.0.0.1:8000. Stop with `Ctrl + C`.

If the port is stuck (`address already in use`), run `stop.bat`, or:

```powershell
Get-NetTCPConnection -LocalPort 8000 -State Listen | Select-Object OwningProcess
Stop-Process -Id <the number shown>
```

## 4. Using the dashboard

**Markets bar.** Switch a market on to start its engine, or off to stop it. Only NIFTY 50 starts automatically; change this with `AUTOSTART` in `config.py`. NIFTY IT is marked *analysis* because it has no F&O contracts, so it has no sizing.

**Trade inputs.** Changes save automatically after you stop typing for about half a second.

| Field | Meaning |
|---|---|
| Capital to invest | Money you are allowed to put in, in ₹ |
| Risk per trade | Maximum loss you accept on one trade, as % of capital |
| Daily max loss | Stop trading for the day once you lose this much, as % of capital |
| Lot size | Contracts per lot for the selected market (for example 65 for NIFTY) |
| Lots to trade | How many lots you plan to take |
| Stop distance | Index points before you exit. Leave empty for automatic |

The line under the fields shows the quantity, the risk budget, the stop, and the cheapest position that fits. **Reset to defaults** restores ₹10,000 capital, 1% risk and 2% daily loss.

**Signal rules.**

| Condition | Signal |
|---|---|
| A 5-minute candle closes below S1, and the confirmation index is down on the day | Buy PE |
| A 5-minute candle closes above R1, and the confirmation index is up on the day | Buy CE |
| Anything else, market closed, or outside 09:30–15:15 | Wait |

When the market is closed, S1 and R1 are the plan for the next session.

**Position sizing.** Premiums are estimates from Black-Scholes, using India VIX as implied volatility. "Max lots" is the most you can hold within both your capital and your risk budget. If no contract fits, the card says so.

## 5. Configuration

Two places hold settings.

**In the page (saved to `settings.json`):** capital, risk %, daily loss %, and each market's lot size, lots and stop.

**In `config.py`:**

| Setting | Meaning | Default |
|---|---|---|
| `INSTRUMENTS` | Markets, Yahoo symbols, default lot sizes, strike step, expiry rule | see file |
| `AUTOSTART` | Markets started with the server | `["nifty"]` |
| `POLL_SECONDS_OPEN` / `_CLOSED` | Refresh intervals | 30 / 300 |
| `MODEL_RETRAIN_SECONDS` | How often the forecast model retrains | 1800 |

Restart the server after editing `config.py`. Changes in the page apply immediately.

**Lot sizes and expiry dates.** Lot sizes are my best knowledge except NIFTY's 65, which you supplied. NSE and BSE revise them, so check each one against the current exchange circular. Expiry dates use weekday rules and do not account for exchange holidays.

**Add a market.** Copy a block in `INSTRUMENTS` with a new key and the Yahoo Finance symbol. Use `"options": False` for an index with no F&O contracts.

## 6. Project layout

```
Stock/
├── start.bat          # double-click to start (Windows)
├── stop.bat           # double-click to stop (Windows)
├── server.py          # web server and one background engine per market
├── analysis.py        # pivots, signals, Black-Scholes sizing, forecast model
├── feed.py            # Yahoo Finance data with caching and retry
├── settings.py        # user settings, saved to settings.json
├── config.py          # markets and defaults
├── requirements.txt   # Python packages
├── static/
│   └── index.html     # the dashboard (single file, no build step)
└── assets/            # screenshots used in this README
```

## 7. API (optional)

| Method | URL | Purpose |
|---|---|---|
| GET | `/api/markets` | All markets with running state and last price |
| POST | `/api/markets/{key}/start` | Start analysing a market |
| POST | `/api/markets/{key}/stop` | Stop it |
| GET | `/api/settings` | Current capital, risk and per-market settings |
| POST | `/api/settings` | Change settings, for example `{"capital": 200000}`. Recalculates at once |
| GET | `/api/state?key=nifty` | Full analysis snapshot for one market |

Market keys: `nifty`, `banknifty`, `sensex`, `finnifty`, `midcpnifty`, `niftyit`.

## 8. Troubleshooting

| Problem | Fix |
|---|---|
| `start.bat` says Python was not found | Install Python from python.org and tick **Add python.exe to PATH** |
| Package install fails | Check your internet connection, then run `start.bat` again |
| Page says "server unreachable" | The server is not running. Run `start.bat` |
| "Data error (retrying)" banner | Yahoo is rate-limiting or you are offline. The engine retries and keeps the last good data |
| A market stays on "Starting…" | First fetch plus model training. Wait up to a minute |
| Prices look stale | Yahoo lags a few minutes. Compare with Groww before acting |
| Font looks different | Google Fonts could not load (offline). A system font is used |

## Limitations

- **Data is delayed.** Yahoo Finance is not an exchange feed. Do not use it for scalping.
- **Premiums are estimates.** They come from Black-Scholes using India VIX. Real prices, spreads and skew differ. Read the premium on the Groww option chain before trading.
- **The forecast is weak.** Short-horizon models do about as well as a coin toss (roughly 55% here), which does not cover brokerage, taxes or slippage. The page shows the held-out accuracy against a baseline.
- **No orders are placed.** The tool only analyses. It never connects to your broker.
- **Not investment advice.** Options buying can lose the whole premium quickly. Paper-trade first.
