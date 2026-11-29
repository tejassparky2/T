# AI TriVote EA — ChatGPT + Claude + Gemini majority-vote trading (no API)

On every new 15-minute bar the EA:
1. Takes screenshots of the **M15, H1, H4 and D1** charts
2. Collects **open positions, pending orders, recent closed trades** and **economic-calendar news** (MT5 calendar)
3. Hands everything to a small Python bridge, which pastes it into **ChatGPT, Claude and Gemini** in a Chrome window on your VPS where you're logged in (a new chat each time)
4. Reads each AI's answer (`DECISION: BUY / SELL / HOLD`, confidence, SL, TP)
5. **2 × BUY → buy, 2 × SELL → sell**, otherwise does nothing

```
MT5 EA ──writes──▶ MQL5\Files\AIBridge\<request>\  (4 PNG + prompt.txt + ready.flag)
                                │
                       ai_bridge.py (Chrome: chatgpt.com, claude.ai, gemini.google.com)
                                │
MT5 EA ◀──reads─── response.txt   chatgpt=BUY|72|1.0845|1.0920 ...
```

## Why a browser and not the desktop apps?
Controlling the desktop apps means clicking at screen coordinates, which breaks whenever a window moves or the VPS resolution changes. The bridge controls the **same websites in Chrome**, which uses the same accounts and subscriptions and is far more reliable. You log in once and the Chrome profile keeps you logged in.

## Setup on the Windows VPS

### 1. MT5 EA
1. In MT5: **File → Open Data Folder**, then copy `MQL5/Experts/AI_TriVote_EA.mq5` into `MQL5\Experts\`
2. Open it in MetaEditor and press **Compile** (F7)
3. **Tools → Options → Expert Advisors**: tick *Allow algorithmic trading*
4. Drag the EA onto a chart of the pair you want (e.g. EURUSD). It opens 4 helper charts (M15/H1/H4/D1) for the screenshots. Don't close them.
5. Note the data-folder path: you need `…\MQL5\Files\AIBridge` for step 2

### 2. Python bridge
1. Install **Python 3.10+** (tick "Add to PATH") and **Google Chrome**
2. Copy the `bridge` folder to the VPS (e.g. `C:\AI_Bridge`)
3. Run `install.bat`
4. Edit `config.json` and set `bridge_dir` to your `…\MQL5\Files\AIBridge` path (use `\\` in the path)
5. Run `login.bat`. Chrome opens three tabs; log in to ChatGPT, Claude and Gemini, then press Enter
6. Optional check: `python ai_bridge.py --test` should print a HOLD vote from all three
7. Run `start_bridge.bat` and leave it running (it restarts itself if it crashes)

> Don't use the bridge's Chrome window for anything else while it's running, and don't minimise it.

## EA inputs (main ones)
| Input | Default | Meaning |
|---|---|---|
| `InpDryRun` | **true** | Only logs votes and decisions. **Set to false to trade for real.** |
| `InpTriggerTF` | M15 | Ask the AIs on each new bar of this timeframe |
| `InpMinVotes` | 2 | Votes needed (2 of 3) |
| `InpResponseTimeoutSec` | 420 | Gives up on a request after this many seconds |
| `InpLots` / `InpUseRiskPercent` / `InpRiskPercent` | 0.01 / false / 1% | Position size |
| `InpSL_ATR` / `InpTP_ATR` | 1.5 / 3.0 | Default SL/TP as a multiple of ATR (M15) |
| `InpUseAISLTP` | true | Uses the average SL/TP of the agreeing AIs when it is valid |
| `InpMaxPositions` | 1 | Max open positions in the same direction |
| `InpCloseOnOpposite` | true | Closes open positions when the majority flips |
| `InpNewsFilter` / `InpNewsBlockMinutes` | true / 30 | No new entries ±30 min around high-impact news |
| `InpChartTemplate` | "" | Template applied to the screenshot charts (e.g. one with EMAs/RSI) |

Each request folder in `MQL5\Files\AIBridge\` keeps the screenshots, the prompt, each AI's full answer (`answer_*.txt`) and the final `decision.txt`, so you can see why every trade was taken.

## If one AI stops working
These sites change their page layout from time to time. If one AI always returns `ERROR`, check `ai_bridge.log` and update its CSS selectors in `config.json`, for example:
```json
"providers": { "gemini": { "send": ["button[aria-label='Send message']"] } }
```
To turn one off, set `"enabled": false`. With only 2 AIs enabled, both must agree.

## Important warnings
- **Terms of service:** OpenAI, Anthropic and Google don't allow automated use of their consumer chat apps. Accounts used like this can be rate-limited, shown captchas, or suspended. The official APIs are the supported route.
- **Usage limits:** 96 requests a day per AI (every 15 minutes) with 4 images each can hit the message caps on some plans. Use H1 as the trigger to reduce this.
- **Trading risk:** AI chat models are not reliable trading signals. Run it on a **demo account in dry-run mode** first. Nothing here is financial advice.
- The EA needs a live or demo chart; it doesn't run in the Strategy Tester.
