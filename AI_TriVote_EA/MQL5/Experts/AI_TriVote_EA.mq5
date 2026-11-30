//+------------------------------------------------------------------+
//|                                              AI_TriVote_EA.mq5   |
//|  v3: multi-symbol watchlist + learning bridge + hard risk layer.  |
//|  For every symbol in the watchlist it sends M15/H1/H4/D1 charts,  |
//|  numeric context, positions and news to ChatGPT, Claude and       |
//|  Gemini (official CLIs through ai_bridge.py - no API keys).       |
//|  All risk limits live HERE, in code, not in prompts:              |
//|  risk per trade, max drawdown halt, daily/weekly loss stops,      |
//|  total + USD-cluster exposure caps, time exit, Friday flatten,    |
//|  tier-1 news / London-fix blackouts, spread & price-drift guards, |
//|  bridge heartbeat. An on-chart panel edits the key limits live.   |
//+------------------------------------------------------------------+
#property copyright "AI TriVote EA"
#property version   "3.00"
#property description "Self-learning majority-vote EA (ChatGPT + Claude + Gemini via CLIs) with hard risk limits."

#include <Trade\Trade.mqh>

//--- Risk controls (also editable live on the chart panel)
input group "=== RISK CONTROLS (editable live on the chart panel) ==="
input double          InpRiskPerTradePct    = 0.5;          // Max risk per trade (% of equity, SL distance)
input double          InpMaxDrawdownPct     = 10.0;         // Max drawdown from peak equity (%) -> HALT
input double          InpDailyLossPct       = 2.0;          // Daily loss limit (% of day-start equity, incl. open P/L)
input double          InpWeeklyLossPct      = 5.0;          // Weekly loss limit (%)
input double          InpDDReduceAtPct      = 5.0;          // Halve risk once drawdown reaches this (%)
input bool            InpCloseAllOnMaxDD    = true;         // On max drawdown: close all EA positions (not only stop entries)
input double          InpMaxTotalRiskPct    = 2.0;          // Max total open risk, all EA positions (% of equity)
input double          InpUsdClusterRiskMult = 1.5;          // Max open risk in ONE USD direction (x risk per trade)
input double          InpMetalRiskFactor    = 0.5;          // Risk factor for silver/platinum/palladium (XAG/XPT/XPD)
input bool            InpUseFixedLots       = false;        // Use fixed lots instead of risk % (not recommended)
input double          InpFixedLots          = 0.01;         // Fixed lot size (only if above is true)
input bool            InpShowPanel          = true;         // Show the on-chart risk control panel

//--- Bridge
input group "=== AI Bridge ==="
input string          InpBridgeFolder       = "AIBridge";   // Sub-folder inside MQL5\Files
input ENUM_TIMEFRAMES InpTriggerTF          = PERIOD_M15;   // Analyse the watchlist on every new bar of
input bool            InpAnalyseOnStart     = true;         // Analyse immediately when EA starts
input int             InpResponseTimeoutSec = 600;          // Max seconds to wait for votes (per symbol)
input int             InpBridgeStaleSec     = 900;          // No new entries if the bridge heartbeat is older than this
input int             InpChartLoadSec       = 4;            // Seconds to let charts redraw after switching symbol
input int             InpShotWidth          = 1600;         // Screenshot width (px)
input int             InpShotHeight         = 900;          // Screenshot height (px)
input string          InpChartTemplate      = "";           // Optional template for screenshot charts (e.g. "ai.tpl")
input int             InpCandlesInPrompt    = 6;            // Last N closed candles per TF written as numbers

//--- Symbols
input group "=== Symbols (watchlist) ==="
input string          InpSymbols            = "";           // Start watchlist, comma separated (empty = this chart's symbol)
input bool            InpUseBridgeWatchlist = true;         // Let the daily AI vote add/remove forex & metals symbols
input int             InpMaxSymbols         = 6;            // Hard cap on symbols analysed per bar

//--- Trading
input group "=== Trading ==="
input bool            InpDryRun             = true;         // true = only log decisions, never trade (set false to go live)
input int             InpATRPeriod          = 14;           // ATR period (M15) for default SL/TP
input double          InpSL_ATR             = 1.5;          // Default SL = ATR x this
input double          InpTP_ATR             = 3.0;          // Default TP = ATR x this
input bool            InpUseAISLTP          = true;         // Use the bridge's SL/TP (from agreeing AIs) when valid
input bool            InpUseRiskMult        = true;         // Apply the bridge's risk multiplier (it can only REDUCE size)
input double          InpMaxRiskMult        = 1.0;          // Never scale lots above this multiple
input int             InpMaxPositions       = 1;            // Max open positions per symbol (this EA)
input bool            InpCloseOnOpposite    = true;         // Opposite decision -> close open positions
input int             InpMaxHoldMinutes     = 240;          // Time exit: close after this many minutes (= grading horizon)
input double          InpMaxDriftATR        = 0.30;         // Skip entry if price moved > this x ATR since the request
input double          InpMaxSpreadATR       = 0.12;         // Skip entry if spread > this x ATR(M15)
input double          InpMaxSpreadVsMedian  = 2.0;          // Skip entry if spread > this x the usual spread for this hour
input double          InpCommissionPerLot   = 0.0;          // Round-trip commission per lot (account currency) - for grading
input int             InpFridayNoEntryUTC   = 18;           // Friday: no new entries from this UTC hour
input int             InpFridayCloseUTC     = 20;           // Friday: close all EA positions at this UTC hour (-1 = off)
input ulong           InpMagic              = 20261129;     // Magic number
input int             InpSlippagePoints     = 20;           // Max slippage (points)

//--- News & clock blackouts
input group "=== News & clock blackouts ==="
input bool            InpIncludeNews        = true;         // Send news to the AIs
input int             InpNewsBackHours      = 12;           // Include events from the last N hours
input int             InpNewsAheadHours     = 24;           // Include events in the next N hours
input bool            InpNewsFilter         = true;         // Block NEW entries around high-impact news
input int             InpNewsBlockMinutes   = 30;           // Minutes before (and after) high-impact news
input int             InpTier1AfterMinutes  = 60;           // Minutes after tier-1 news (NFP, CPI, central banks)
input int             InpFlattenBeforeTier1 = 15;           // Close EA positions this many minutes before tier-1 news (0 = off)
input bool            InpBlockLondonFix     = true;         // No new entries 15:55-16:05 London (WM/R fix)

//--- History / export
input group "=== History & data export (for scoring) ==="
input int             InpHistoryDays        = 7;            // Closed trades in the prompt: look back N days
input int             InpMaxHistoryTrades   = 10;           // Max closed trades in the prompt
input int             InpExportBars         = 400;          // M15 bars exported per symbol
input int             InpExportBarsM1       = 720;          // M1 bars exported per symbol (precise grading)
input int             InpDealsExportDays    = 30;           // Closed deals exported for the daily research

//--- Globals
CTrade           trade;
ENUM_TIMEFRAMES  g_tfs[4]    = {PERIOD_M15, PERIOD_H1, PERIOD_H4, PERIOD_D1};
string           g_tfName[4] = {"M15", "H1", "H4", "D1"};
long             g_chart[4];

string           g_syms[];
int              g_symCount  = 0;
int              g_symIdx    = 0;
string           g_curSym    = "";

int              g_stage     = 0;   // 0 idle, 1 charts switching, 2 request written (flag pending), 3 waiting votes
string           g_reqId     = "";
string           g_reqDir    = "";
double           g_reqBid    = 0, g_reqAsk = 0, g_reqATR = 0;
datetime         g_stageTime = 0;
datetime         g_reqStart  = 0;
datetime         g_lastBar   = 0;
datetime         g_initTime  = 0;
bool             g_firstDone = false;
string           g_lastMsg   = "";

//--- risk state (effective values; inputs or panel overrides)
double           g_riskPct   = 0.5;
double           g_maxDD     = 10.0;
double           g_dailyLoss = 2.0;
string           g_gate      = "";     // why entries are blocked ("" = allowed)
datetime         g_lastSlow  = 0;
long             g_heartbeat = 0;

#define PFX "AI3P_"

//+------------------------------------------------------------------+
//| Persistent state (terminal global variables)                     |
//+------------------------------------------------------------------+
string GV(string k)              { return "AI3_" + IntegerToString((long)InpMagic) + "_" + k; }
double GVGet(string k, double d) { return GlobalVariableCheck(GV(k)) ? GlobalVariableGet(GV(k)) : d; }
void   GVSet(string k, double v) { GlobalVariableSet(GV(k), v); }

//--- input value wins when the user changes it in the EA properties; otherwise the panel override persists
double LoadControl(string key, double inputVal)
  {
   if(!GlobalVariableCheck(GV("in_" + key)) || MathAbs(GlobalVariableGet(GV("in_" + key)) - inputVal) > 1e-9)
     {
      GVSet("in_" + key, inputVal);
      GlobalVariableDel(GV("ov_" + key));
     }
   return GVGet("ov_" + key, inputVal);
  }

void LoadControls()
  {
   g_riskPct   = LoadControl("risk", InpRiskPerTradePct);
   g_maxDD     = LoadControl("maxdd", InpMaxDrawdownPct);
   g_dailyLoss = LoadControl("daily", InpDailyLossPct);
  }

bool   IsHalted()  { return GVGet("halt", 0) > 0; }
string HaltText()  { double h = GVGet("halt", 0); return h == 1 ? "MAX DRAWDOWN" : (h == 2 ? "MANUAL HALT" : ""); }

//+------------------------------------------------------------------+
int OnInit()
  {
   if(MQLInfoInteger(MQL_TESTER))
     {
      Print("AI_TriVote_EA works on live/demo charts only (needs chart screenshots, calendar and the CLI bridge).");
      return(INIT_FAILED);
     }
   if(InpRiskPerTradePct <= 0 || InpRiskPerTradePct > 5 || InpMaxDrawdownPct < 1 || InpMaxDrawdownPct > 50)
     {
      Print("Invalid risk inputs: risk per trade must be 0-5%, max drawdown 1-50%.");
      return(INIT_PARAMETERS_INCORRECT);
     }
   trade.SetExpertMagicNumber(InpMagic);
   trade.SetDeviationInPoints(InpSlippagePoints);
   LoadControls();
   UpdateAnchors();

   for(int i = 0; i < 4; i++)
     {
      g_chart[i] = ChartOpen(_Symbol, g_tfs[i]);
      if(g_chart[i] == 0)
        {
         PrintFormat("ChartOpen failed for %s (%d)", g_tfName[i], GetLastError());
         return(INIT_FAILED);
        }
      if(InpChartTemplate != "")
         ChartApplyTemplate(g_chart[i], InpChartTemplate);
      ChartSetInteger(g_chart[i], CHART_AUTOSCROLL, true);
      ChartSetInteger(g_chart[i], CHART_SHIFT, true);
      ChartSetInteger(g_chart[i], CHART_MODE, CHART_CANDLES);
      ChartSetInteger(g_chart[i], CHART_SHOW_GRID, false);
      ChartSetInteger(g_chart[i], CHART_SCALE, 3);
     }
   ChartSetInteger(ChartID(), CHART_BRING_TO_TOP, true);
   if(InpShowPanel)
      PanelCreate();

   g_initTime  = TimeLocal();
   g_lastBar   = iTime(_Symbol, InpTriggerTF, 0);
   g_firstDone = !InpAnalyseOnStart;
   EventSetTimer(1);
   PrintFormat("AI_TriVote_EA v3 started. Risk/trade %.2f%%, max DD %.1f%%, daily loss %.1f%%. Bridge: MQL5\\Files\\%s",
               g_riskPct, g_maxDD, g_dailyLoss, InpBridgeFolder);
   if(IsHalted())
      PrintFormat("EA is HALTED (%s). Press RESUME on the panel to trade again.", HaltText());
   return(INIT_SUCCEEDED);
  }

//+------------------------------------------------------------------+
void OnDeinit(const int reason)
  {
   EventKillTimer();
   for(int i = 0; i < 4; i++)
      if(g_chart[i] != 0)
         ChartClose(g_chart[i]);
   ObjectsDeleteAll(0, PFX);
   Comment("");
  }

//+------------------------------------------------------------------+
void OnTick() { }

//+------------------------------------------------------------------+
void OnTimer()
  {
   RiskMonitor();            // every second: drawdown, loss limits, exits
   if(TimeLocal() - g_initTime < 8)
      return;

   if(g_stage == 0)
     {
      datetime bar = iTime(_Symbol, InpTriggerTF, 0);
      bool newBar  = (bar != 0 && bar != g_lastBar);
      if(newBar || !g_firstDone)
        {
         g_lastBar   = bar;
         g_firstDone = true;
         StartCycle();
        }
      ShowStatus("Idle - waiting for next " + EnumToString(InpTriggerTF) + " bar");
      return;
     }
   if(g_stage == 1)
     {
      if(TimeLocal() - g_stageTime >= InpChartLoadSec)
        {
         if(WriteRequest(g_curSym))
           {
            g_stage     = 2;
            g_stageTime = TimeLocal();
           }
         else
            NextSymbol();
        }
      return;
     }
   if(g_stage == 2)
     {
      if(TimeLocal() - g_stageTime >= 2)
        {
         WriteText(g_reqDir + "\\ready.flag", "ready");
         g_stage = 3;
        }
      return;
     }
   if(g_stage == 3)
     {
      int waited = (int)(TimeLocal() - g_reqStart);
      ShowStatus(StringFormat("%s (%d/%d): waiting for AI votes... %ds / %ds",
                              g_curSym, g_symIdx + 1, g_symCount, waited, InpResponseTimeoutSec));
      if(FileIsExist(g_reqDir + "\\response.txt"))
        {
         ProcessResponse(g_curSym);
         NextSymbol();
         return;
        }
      if(waited > InpResponseTimeoutSec)
        {
         WriteText(g_reqDir + "\\expired.flag", "expired");
         PrintFormat("%s: request %s timed out - is ai_bridge.py running?", g_curSym, g_reqId);
         NextSymbol();
        }
     }
  }

//+------------------------------------------------------------------+
//| RISK LAYER                                                       |
//+------------------------------------------------------------------+
void UpdateAnchors()
  {
   double eq  = AccountInfoDouble(ACCOUNT_EQUITY);
   if(eq <= 0)
      return;
   long day = (long)(TimeCurrent() / 86400);
   long wk  = (long)((TimeCurrent() / 86400 + 3) / 7);          // weeks starting Monday
   if((long)GVGet("day_id", -1) != day) { GVSet("day_id", (double)day); GVSet("day_eq", eq); }
   if((long)GVGet("wk_id", -1) != wk)   { GVSet("wk_id", (double)wk);  GVSet("wk_eq", eq);  }
   if(eq > GVGet("peak", 0))
      GVSet("peak", eq);
  }

double DrawdownPct()
  {
   double peak = GVGet("peak", 0), eq = AccountInfoDouble(ACCOUNT_EQUITY);
   return peak > 0 ? MathMax(0, (peak - eq) / peak * 100.0) : 0;
  }
double DayLossPct()  { double a = GVGet("day_eq", 0); return a > 0 ? (a - AccountInfoDouble(ACCOUNT_EQUITY)) / a * 100.0 : 0; }
double WeekLossPct() { double a = GVGet("wk_eq", 0);  return a > 0 ? (a - AccountInfoDouble(ACCOUNT_EQUITY)) / a * 100.0 : 0; }

void Halt(int code, string why)
  {
   if(IsHalted())
      return;
   GVSet("halt", code);
   string msg = "AI TriVote HALTED: " + why;
   Print(msg);
   Alert(msg);
   if(code == 1 && InpCloseAllOnMaxDD)
      CloseAll(why);
  }

void Resume()
  {
   GVSet("halt", 0);
   GVSet("peak", AccountInfoDouble(ACCOUNT_EQUITY));   // fresh drawdown measurement from here
   Print("AI TriVote resumed by user - peak equity reset to current equity.");
  }

//--- every second
void RiskMonitor()
  {
   UpdateAnchors();
   if(!IsHalted() && DrawdownPct() >= g_maxDD)
      Halt(1, StringFormat("drawdown %.2f%% >= max %.2f%%", DrawdownPct(), g_maxDD));

   if(TimeLocal() - g_lastSlow >= 10)
     {
      g_lastSlow = TimeLocal();
      ReadHeartbeat();
      TimeExits();
      FridayFlatten();
      Tier1Flatten();
     }
   string why;
   g_gate = EntryAllowed(why) ? "" : why;
   if(InpShowPanel)
      PanelUpdate();
  }

//--- the single place that decides whether NEW positions may be opened
bool EntryAllowed(string &why)
  {
   if(IsHalted())                       { why = "HALTED (" + HaltText() + ") - press RESUME"; return false; }
   if(DayLossPct() >= g_dailyLoss)      { why = StringFormat("daily loss %.2f%% >= %.2f%%", DayLossPct(), g_dailyLoss); return false; }
   if(WeekLossPct() >= InpWeeklyLossPct){ why = StringFormat("weekly loss %.2f%% >= %.2f%%", WeekLossPct(), InpWeeklyLossPct); return false; }
   MqlDateTime u;
   TimeToStruct(TimeGMT(), u);
   if(u.day_of_week == 6 || u.day_of_week == 0 || (u.day_of_week == 5 && u.hour >= InpFridayNoEntryUTC))
     { why = "weekend / Friday close-out window"; return false; }
   if(g_heartbeat > 0 && (long)TimeGMT() - g_heartbeat > InpBridgeStaleSec)
     { why = StringFormat("bridge heartbeat stale (%ds)", (int)((long)TimeGMT() - g_heartbeat)); return false; }
   return true;
  }

double RiskFactorDD() { return (InpDDReduceAtPct > 0 && InpDDReduceAtPct < g_maxDD && DrawdownPct() >= InpDDReduceAtPct) ? 0.5 : 1.0; }

void ReadHeartbeat()
  {
   string t = ReadText(InpBridgeFolder + "\\control\\heartbeat.txt");
   StringTrimLeft(t);
   StringTrimRight(t);
   if(t != "")
      g_heartbeat = StringToInteger(t);
  }

bool IsMine(ulong tk) { return PositionSelectByTicket(tk) && (ulong)PositionGetInteger(POSITION_MAGIC) == InpMagic; }

void CloseTicket(ulong tk, string why)
  {
   if(InpDryRun)
     {
      PrintFormat("[DRY RUN] would close #%I64u (%s)", tk, why);
      return;
     }
   if(trade.PositionClose(tk))
      PrintFormat("Closed #%I64u (%s)", tk, why);
   else
      PrintFormat("Close #%I64u failed (%s): %d %s", tk, why, trade.ResultRetcode(), trade.ResultRetcodeDescription());
  }

void CloseAll(string why)
  {
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong tk = PositionGetTicket(i);
      if(tk != 0 && IsMine(tk))
         CloseTicket(tk, why);
     }
  }

void TimeExits()
  {
   if(InpMaxHoldMinutes <= 0)
      return;
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong tk = PositionGetTicket(i);
      if(tk == 0 || !IsMine(tk))
         continue;
      if(TimeCurrent() - (datetime)PositionGetInteger(POSITION_TIME) >= InpMaxHoldMinutes * 60)
         CloseTicket(tk, StringFormat("time exit after %d min", InpMaxHoldMinutes));
     }
  }

void FridayFlatten()
  {
   if(InpFridayCloseUTC < 0)
      return;
   MqlDateTime u;
   TimeToStruct(TimeGMT(), u);
   if(u.day_of_week == 5 && u.hour >= InpFridayCloseUTC)
      CloseAll("Friday flatten before the weekend");
  }

//--- tier-1 events: NFP, CPI, central-bank decisions for USD/EUR/GBP/JPY
bool IsTier1(MqlCalendarEvent &ev, string cur)
  {
   if(ev.importance != CALENDAR_IMPORTANCE_HIGH)
      return false;
   if(cur != "USD" && cur != "EUR" && cur != "GBP" && cur != "JPY")
      return false;
   string n = ev.name;
   StringToUpper(n);
   string keys[] = {"NONFARM", "NON-FARM", "CPI", "CONSUMER PRICE", "INTEREST RATE DECISION", "FOMC",
                    "FEDERAL FUNDS", "MONETARY POLICY", "RATE STATEMENT"};
   for(int i = 0; i < ArraySize(keys); i++)
      if(StringFind(n, keys[i]) >= 0)
         return true;
   return false;
  }

//--- next tier-1 event for a symbol's currencies within [from, to]; returns event time or 0
datetime Tier1Between(string sym, datetime from, datetime to, string &name)
  {
   string base  = SymbolInfoString(sym, SYMBOL_CURRENCY_BASE);
   string quote = SymbolInfoString(sym, SYMBOL_CURRENCY_PROFIT);
   MqlCalendarValue vals[];
   int n = CalendarValueHistory(vals, from, to);
   for(int i = 0; i < n; i++)
     {
      MqlCalendarEvent ev;
      MqlCalendarCountry co;
      if(!CalendarEventById(vals[i].event_id, ev) || !CalendarCountryById(ev.country_id, co))
         continue;
      if((co.currency == base || co.currency == quote) && IsTier1(ev, co.currency))
        {
         name = co.currency + " " + ev.name;
         return vals[i].time;
        }
     }
   return 0;
  }

void Tier1Flatten()
  {
   if(InpFlattenBeforeTier1 <= 0)
      return;
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong tk = PositionGetTicket(i);
      if(tk == 0 || !IsMine(tk))
         continue;
      string sym = PositionGetString(POSITION_SYMBOL), name = "";
      if(Tier1Between(sym, TimeCurrent(), TimeCurrent() + InpFlattenBeforeTier1 * 60, name) > 0)
         CloseTicket(tk, "flatten before tier-1 news: " + name);
     }
  }

bool NewsBlocked(string sym, string &why)
  {
   if(!InpNewsFilter)
      return false;
   string base  = SymbolInfoString(sym, SYMBOL_CURRENCY_BASE);
   string quote = SymbolInfoString(sym, SYMBOL_CURRENCY_PROFIT);
   datetime now = TimeCurrent();
   int after = MathMax(InpNewsBlockMinutes, InpTier1AfterMinutes);
   MqlCalendarValue vals[];
   int n = CalendarValueHistory(vals, now - after * 60, now + InpNewsBlockMinutes * 60);
   for(int i = 0; i < n; i++)
     {
      MqlCalendarEvent ev;
      MqlCalendarCountry co;
      if(!CalendarEventById(vals[i].event_id, ev) || !CalendarCountryById(ev.country_id, co))
         continue;
      if((co.currency != base && co.currency != quote) || ev.importance != CALENDAR_IMPORTANCE_HIGH)
         continue;
      int aft = IsTier1(ev, co.currency) ? InpTier1AfterMinutes : InpNewsBlockMinutes;
      if(now >= vals[i].time - InpNewsBlockMinutes * 60 && now <= vals[i].time + aft * 60)
        {
         why = StringFormat("news window: %s %s at %s", co.currency, ev.name, TimeToString(vals[i].time));
         return true;
        }
     }
   return false;
  }

//--- UK daylight saving: last Sunday of March 01:00 UTC .. last Sunday of October 01:00 UTC
datetime LastSunday(int year, int month)
  {
   MqlDateTime t;
   t.year = year; t.mon = month + 1; t.day = 1; t.hour = 1; t.min = 0; t.sec = 0;
   if(t.mon == 13) { t.mon = 1; t.year++; }
   datetime d = StructToTime(t) - 86400;                     // last day of the month, 01:00
   MqlDateTime x;
   TimeToStruct(d, x);
   return d - x.day_of_week * 86400;
  }

bool InLondonFix()
  {
   if(!InpBlockLondonFix)
      return false;
   datetime utc = TimeGMT();
   MqlDateTime u;
   TimeToStruct(utc, u);
   bool dst = utc >= LastSunday(u.year, 3) && utc < LastSunday(u.year, 10);
   MqlDateTime l;
   TimeToStruct(utc + (dst ? 3600 : 0), l);
   int m = l.hour * 60 + l.min;
   return m >= 15 * 60 + 55 && m <= 16 * 60 + 5;
  }

//--- typical spread (points) for the current server hour, from M15 bar history
double MedianSpreadThisHour(string sym)
  {
   MqlRates r[];
   int got = CopyRates(sym, PERIOD_M15, 1, 2000, r);
   if(got <= 0)
      return 0;
   MqlDateTime now;
   TimeToStruct(TimeCurrent(), now);
   double s[];
   int k = 0;
   for(int i = 0; i < got; i++)
     {
      MqlDateTime t;
      TimeToStruct(r[i].time, t);
      if(t.hour == now.hour && r[i].spread > 0)
        {
         ArrayResize(s, k + 1);
         s[k++] = r[i].spread;
        }
     }
   if(k < 5)
      return 0;
   ArraySort(s);
   return s[k / 2];
  }

//--- risk money of an open position (to its SL); 0 if the stop is already beyond entry
double PositionRiskMoney()
  {
   string sym  = PositionGetString(POSITION_SYMBOL);
   double open = PositionGetDouble(POSITION_PRICE_OPEN), sl = PositionGetDouble(POSITION_SL);
   double vol  = PositionGetDouble(POSITION_VOLUME);
   double tv   = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_VALUE), ts = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_SIZE);
   if(sl <= 0)
      return AccountInfoDouble(ACCOUNT_EQUITY) * g_riskPct / 100.0;   // no stop: count a full risk unit
   double dist = (PositionGetInteger(POSITION_TYPE) == POSITION_TYPE_BUY) ? open - sl : sl - open;
   if(dist <= 0 || ts <= 0)
      return 0;
   return dist / ts * tv * vol;
  }

//--- +1 = long USD, -1 = short USD, 0 = no USD leg
int UsdSign(string sym, int dir)
  {
   if(SymbolInfoString(sym, SYMBOL_CURRENCY_BASE) == "USD")   return dir;
   if(SymbolInfoString(sym, SYMBOL_CURRENCY_PROFIT) == "USD") return -dir;
   return 0;
  }

void OpenRisk(double &total, double &usdLong, double &usdShort)
  {
   total = usdLong = usdShort = 0;
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong tk = PositionGetTicket(i);
      if(tk == 0 || !IsMine(tk))
         continue;
      double m = PositionRiskMoney();
      total += m;
      int dir = (PositionGetInteger(POSITION_TYPE) == POSITION_TYPE_BUY) ? 1 : -1;
      int us  = UsdSign(PositionGetString(POSITION_SYMBOL), dir);
      if(us > 0) usdLong += m;
      if(us < 0) usdShort += m;
     }
  }

bool IsMinorMetal(string sym)
  {
   string b = SymbolInfoString(sym, SYMBOL_CURRENCY_BASE);
   return b == "XAG" || b == "XPT" || b == "XPD";
  }

//+------------------------------------------------------------------+
//| ON-CHART RISK CONTROL PANEL                                      |
//+------------------------------------------------------------------+
void PLabel(string name, int x, int y, string text, color c = clrWhite, int size = 9)
  {
   if(ObjectFind(0, PFX + name) < 0)
     {
      ObjectCreate(0, PFX + name, OBJ_LABEL, 0, 0, 0);
      ObjectSetInteger(0, PFX + name, OBJPROP_CORNER, CORNER_RIGHT_UPPER);
      ObjectSetInteger(0, PFX + name, OBJPROP_ANCHOR, ANCHOR_RIGHT_UPPER);
      ObjectSetInteger(0, PFX + name, OBJPROP_SELECTABLE, false);
      ObjectSetString(0, PFX + name, OBJPROP_FONT, "Consolas");
     }
   ObjectSetInteger(0, PFX + name, OBJPROP_XDISTANCE, x);
   ObjectSetInteger(0, PFX + name, OBJPROP_YDISTANCE, y);
   ObjectSetInteger(0, PFX + name, OBJPROP_FONTSIZE, size);
   ObjectSetInteger(0, PFX + name, OBJPROP_COLOR, c);
   ObjectSetString(0, PFX + name, OBJPROP_TEXT, text);
  }

void PEdit(string name, int x, int y, string text)
  {
   ObjectCreate(0, PFX + name, OBJ_EDIT, 0, 0, 0);
   ObjectSetInteger(0, PFX + name, OBJPROP_CORNER, CORNER_RIGHT_UPPER);
   ObjectSetInteger(0, PFX + name, OBJPROP_XDISTANCE, x);
   ObjectSetInteger(0, PFX + name, OBJPROP_YDISTANCE, y);
   ObjectSetInteger(0, PFX + name, OBJPROP_XSIZE, 60);
   ObjectSetInteger(0, PFX + name, OBJPROP_YSIZE, 20);
   ObjectSetInteger(0, PFX + name, OBJPROP_ALIGN, ALIGN_CENTER);
   ObjectSetInteger(0, PFX + name, OBJPROP_BGCOLOR, clrBlack);
   ObjectSetInteger(0, PFX + name, OBJPROP_COLOR, clrYellow);
   ObjectSetInteger(0, PFX + name, OBJPROP_BORDER_COLOR, clrGray);
   ObjectSetString(0, PFX + name, OBJPROP_TEXT, text);
  }

void PButton(string name, int x, int y, string text, color bg)
  {
   ObjectCreate(0, PFX + name, OBJ_BUTTON, 0, 0, 0);
   ObjectSetInteger(0, PFX + name, OBJPROP_CORNER, CORNER_RIGHT_UPPER);
   ObjectSetInteger(0, PFX + name, OBJPROP_XDISTANCE, x);
   ObjectSetInteger(0, PFX + name, OBJPROP_YDISTANCE, y);
   ObjectSetInteger(0, PFX + name, OBJPROP_XSIZE, 95);
   ObjectSetInteger(0, PFX + name, OBJPROP_YSIZE, 24);
   ObjectSetInteger(0, PFX + name, OBJPROP_BGCOLOR, bg);
   ObjectSetInteger(0, PFX + name, OBJPROP_COLOR, clrWhite);
   ObjectSetString(0, PFX + name, OBJPROP_TEXT, text);
  }

void PanelCreate()
  {
   ObjectCreate(0, PFX + "bg", OBJ_RECTANGLE_LABEL, 0, 0, 0);
   ObjectSetInteger(0, PFX + "bg", OBJPROP_CORNER, CORNER_RIGHT_UPPER);
   ObjectSetInteger(0, PFX + "bg", OBJPROP_XDISTANCE, 250);
   ObjectSetInteger(0, PFX + "bg", OBJPROP_YDISTANCE, 15);
   ObjectSetInteger(0, PFX + "bg", OBJPROP_XSIZE, 240);
   ObjectSetInteger(0, PFX + "bg", OBJPROP_YSIZE, 300);
   ObjectSetInteger(0, PFX + "bg", OBJPROP_BGCOLOR, C'25,25,35');
   ObjectSetInteger(0, PFX + "bg", OBJPROP_BORDER_TYPE, BORDER_FLAT);
   ObjectSetInteger(0, PFX + "bg", OBJPROP_SELECTABLE, false);

   PLabel("title", 20, 22, "AI TriVote - RISK CONTROLS", clrGold, 10);
   PLabel("l_risk", 85, 52, "Risk per trade %");
   PEdit("e_risk", 80, 50, DoubleToString(g_riskPct, 2));
   PLabel("l_dd", 85, 78, "Max drawdown %");
   PEdit("e_dd", 80, 76, DoubleToString(g_maxDD, 1));
   PLabel("l_day", 85, 104, "Daily loss limit %");
   PEdit("e_day", 80, 102, DoubleToString(g_dailyLoss, 1));
   PLabel("hint", 20, 128, "type a value + Enter to apply", clrGray, 8);
   PButton("b_halt", 230, 265, "HALT", clrFireBrick);
   PButton("b_resume", 120, 265, "RESUME", clrSeaGreen);
   PanelUpdate();
  }

void PanelUpdate()
  {
   if(ObjectFind(0, PFX + "bg") < 0)
      return;
   double total, uL, uS;
   OpenRisk(total, uL, uS);
   double eq = AccountInfoDouble(ACCOUNT_EQUITY);
   double pct = eq > 0 ? 100.0 / eq : 0;
   PLabel("s1", 20, 148, StringFormat("Equity %.2f  peak %.2f", eq, GVGet("peak", eq)), clrSilver, 8);
   PLabel("s2", 20, 164, StringFormat("Drawdown %.2f%% / max %.1f%%%s", DrawdownPct(), g_maxDD,
                                      RiskFactorDD() < 1 ? " (risk halved)" : ""),
          DrawdownPct() >= g_maxDD * 0.7 ? clrOrangeRed : clrSilver, 8);
   PLabel("s3", 20, 180, StringFormat("Day %+.2f%%  Week %+.2f%%", -DayLossPct(), -WeekLossPct()), clrSilver, 8);
   PLabel("s4", 20, 196, StringFormat("Open risk %.2f%% / %.1f%%", total * pct, InpMaxTotalRiskPct), clrSilver, 8);
   PLabel("s5", 20, 212, StringFormat("USD risk long %.2f%% short %.2f%%", uL * pct, uS * pct), clrSilver, 8);
   string st = IsHalted() ? "HALTED: " + HaltText() : (g_gate == "" ? "TRADING ALLOWED" : "NO ENTRIES: " + g_gate);
   PLabel("s6", 20, 236, StringSubstr(st, 0, 38), IsHalted() ? clrRed : (g_gate == "" ? clrLime : clrOrange), 8);
   ChartRedraw(0);
  }

void OnChartEvent(const int id, const long &lparam, const double &dparam, const string &sparam)
  {
   if(id == CHARTEVENT_OBJECT_ENDEDIT)
     {
      double v = StringToDouble(ObjectGetString(0, sparam, OBJPROP_TEXT));
      if(sparam == PFX + "e_risk")
        {
         if(v > 0 && v <= 5.0) { g_riskPct = v; GVSet("ov_risk", v); PrintFormat("Risk per trade set to %.2f%%", v); }
         else Alert("Risk per trade must be between 0.01 and 5 %");
         ObjectSetString(0, sparam, OBJPROP_TEXT, DoubleToString(g_riskPct, 2));
        }
      if(sparam == PFX + "e_dd")
        {
         if(v >= 1 && v <= 50) { g_maxDD = v; GVSet("ov_maxdd", v); PrintFormat("Max drawdown set to %.1f%%", v); }
         else Alert("Max drawdown must be between 1 and 50 %");
         ObjectSetString(0, sparam, OBJPROP_TEXT, DoubleToString(g_maxDD, 1));
        }
      if(sparam == PFX + "e_day")
        {
         if(v >= 0.5 && v <= 20) { g_dailyLoss = v; GVSet("ov_daily", v); PrintFormat("Daily loss limit set to %.1f%%", v); }
         else Alert("Daily loss limit must be between 0.5 and 20 %");
         ObjectSetString(0, sparam, OBJPROP_TEXT, DoubleToString(g_dailyLoss, 1));
        }
      PanelUpdate();
     }
   if(id == CHARTEVENT_OBJECT_CLICK)
     {
      if(sparam == PFX + "b_halt")
        {
         ObjectSetInteger(0, sparam, OBJPROP_STATE, false);
         if(MessageBox("Halt all new trading now?\n(Open positions keep their SL/TP.)", "AI TriVote", MB_YESNO | MB_ICONWARNING) == IDYES)
            Halt(2, "manual halt from panel");
        }
      if(sparam == PFX + "b_resume")
        {
         ObjectSetInteger(0, sparam, OBJPROP_STATE, false);
         if(!IsHalted())
            Alert("AI TriVote is not halted.");
         else if(MessageBox("Resume trading?\nThe drawdown peak resets to current equity.", "AI TriVote", MB_YESNO | MB_ICONQUESTION) == IDYES)
            Resume();
        }
      PanelUpdate();
     }
  }

//+------------------------------------------------------------------+
//| Cycle over the watchlist                                         |
//+------------------------------------------------------------------+
void StartCycle()
  {
   LoadWatchlist();
   ExportContext();
   if(g_symCount == 0)
     {
      Print("Watchlist is empty - nothing to analyse.");
      return;
     }
   g_symIdx = 0;
   BeginSymbol();
  }

void BeginSymbol()
  {
   g_curSym = g_syms[g_symIdx];
   for(int i = 0; i < 4; i++)
     {
      ChartSetSymbolPeriod(g_chart[i], g_curSym, g_tfs[i]);
      MqlRates r[];
      CopyRates(g_curSym, g_tfs[i], 0, 200, r);
     }
   g_stageTime = TimeLocal();
   g_stage     = 1;
  }

void NextSymbol()
  {
   g_symIdx++;
   if(g_symIdx < g_symCount)
      BeginSymbol();
   else
      g_stage = 0;
  }

//+------------------------------------------------------------------+
//| Watchlist                                                        |
//+------------------------------------------------------------------+
void LoadWatchlist()
  {
   string src  = "";
   string path = InpBridgeFolder + "\\control\\watchlist.txt";
   if(InpUseBridgeWatchlist && FileIsExist(path))
      src = ReadText(path);
   StringTrimLeft(src);
   StringTrimRight(src);
   if(src == "")
      src = InpSymbols;
   if(src == "")
      src = _Symbol;
   StringReplace(src, "\r", "");
   StringReplace(src, "\n", ",");
   string parts[];
   int k = StringSplit(src, ',', parts);
   ArrayResize(g_syms, 0);
   g_symCount = 0;
   for(int i = 0; i < k && g_symCount < InpMaxSymbols; i++)
     {
      string s = parts[i];
      StringTrimLeft(s);
      StringTrimRight(s);
      if(s == "")
         continue;
      string res = ResolveSymbol(s);
      if(res == "")
        {
         PrintFormat("Symbol %s not found at this broker - skipped", s);
         continue;
        }
      bool dup = false;
      for(int j = 0; j < g_symCount; j++)
         if(g_syms[j] == res)
            dup = true;
      if(dup)
         continue;
      ArrayResize(g_syms, g_symCount + 1);
      g_syms[g_symCount++] = res;
     }
  }

string ResolveSymbol(string s)
  {
   bool custom = false;
   if(SymbolExist(s, custom))
     {
      SymbolSelect(s, true);
      return s;
     }
   string want = Norm(s);
   if(want == "")
      return "";
   int total = SymbolsTotal(false);
   for(int i = 0; i < total; i++)
     {
      string name = SymbolName(i, false);
      if(StringFind(Norm(name), want) == 0)
        {
         SymbolSelect(name, true);
         return name;
        }
     }
   return "";
  }

string Norm(string s)
  {
   StringToUpper(s);
   string out = "";
   for(int i = 0; i < StringLen(s); i++)
     {
      ushort c = StringGetCharacter(s, i);
      if((c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9'))
         out += ShortToString(c);
     }
   return out;
  }

string FileKey(string sym)
  {
   string out = "";
   for(int i = 0; i < StringLen(sym); i++)
     {
      ushort c = StringGetCharacter(sym, i);
      if((c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9'))
         out += ShortToString(c);
      else
         out += "_";
     }
   return out;
  }

//+------------------------------------------------------------------+
//| Data export for the learning bridge                              |
//+------------------------------------------------------------------+
void ExportContext()
  {
   string wl = "";
   for(int i = 0; i < g_symCount; i++)
      wl += g_syms[i] + "\n";
   WriteText(InpBridgeFolder + "\\context\\watchlist_current.txt", wl);
   ExportSymbolsAvailable();
   ExportDeals();
   ExportCalendar();
   for(int i = 0; i < g_symCount; i++)
      ExportMarket(g_syms[i]);
   string path = InpBridgeFolder + "\\control\\track.txt";
   if(FileIsExist(path))
     {
      string txt = ReadText(path);
      string lines[];
      int n = StringSplit(txt, '\n', lines);
      for(int i = 0; i < n; i++)
        {
         string s = lines[i];
         StringTrimLeft(s);
         StringTrimRight(s);
         if(s == "" || InWatchlist(s))
            continue;
         bool custom = false;
         if(SymbolExist(s, custom))
           {
            SymbolSelect(s, true);
            ExportMarket(s);
           }
        }
     }
  }

bool InWatchlist(string s)
  {
   for(int i = 0; i < g_symCount; i++)
      if(g_syms[i] == s)
         return true;
   return false;
  }

void ExportMarket(string sym)
  {
   string key = FileKey(sym);
   WriteBars(sym, PERIOD_M1, InpExportBarsM1, InpBridgeFolder + "\\market\\" + key + "_M1.csv");
   WriteBars(sym, PERIOD_M15, InpExportBars, InpBridgeFolder + "\\market\\" + key + "_M15.csv");
   WriteBars(sym, PERIOD_D1, 60, InpBridgeFolder + "\\market\\" + key + "_D1.csv");
  }

void WriteBars(string sym, ENUM_TIMEFRAMES tf, int n, string path)
  {
   MqlRates r[];
   ArraySetAsSeries(r, false);
   int got = CopyRates(sym, tf, 0, n, r);
   if(got <= 0)
      return;
   int dg = (int)SymbolInfoInteger(sym, SYMBOL_DIGITS);
   string s = "time,open,high,low,close\n";
   for(int i = 0; i < got; i++)
      s += StringFormat("%I64d,%s,%s,%s,%s\n", (long)r[i].time,
                        DoubleToString(r[i].open, dg), DoubleToString(r[i].high, dg),
                        DoubleToString(r[i].low, dg), DoubleToString(r[i].close, dg));
   WriteText(path, s);
  }

void ExportSymbolsAvailable()
  {
   string allowed = ",USD,EUR,GBP,JPY,CHF,AUD,NZD,CAD,SEK,NOK,DKK,SGD,HKD,MXN,ZAR,TRY,PLN,CNH,XAU,XAG,XPT,XPD,";
   string s = "";
   int    n = 0;
   int total = SymbolsTotal(false);
   for(int i = 0; i < total && n < 150; i++)
     {
      string name = SymbolName(i, false);
      string base = SymbolInfoString(name, SYMBOL_CURRENCY_BASE);
      string prof = SymbolInfoString(name, SYMBOL_CURRENCY_PROFIT);
      if(base == "" || base == prof)
         continue;
      if(StringFind(allowed, "," + base + ",") < 0 || StringFind(allowed, "," + prof + ",") < 0)
         continue;
      if(SymbolInfoInteger(name, SYMBOL_TRADE_MODE) == SYMBOL_TRADE_MODE_DISABLED)
         continue;
      s += name + "\n";
      n++;
     }
   WriteText(InpBridgeFolder + "\\context\\symbols_available.txt", s);
  }

//--- outcomes only (WIN/LOSS), no money amounts: this file goes into web-enabled prompts
void ExportDeals()
  {
   string s = "time,symbol,direction,result,magic\n";
   if(HistorySelect(TimeCurrent() - InpDealsExportDays * 86400, TimeCurrent() + 60))
     {
      int total = HistoryDealsTotal();
      for(int i = 0; i < total; i++)
        {
         ulong tk = HistoryDealGetTicket(i);
         if(tk == 0)
            continue;
         long entry = HistoryDealGetInteger(tk, DEAL_ENTRY);
         if(entry != DEAL_ENTRY_OUT && entry != DEAL_ENTRY_OUT_BY)
            continue;
         string dir = (HistoryDealGetInteger(tk, DEAL_TYPE) == DEAL_TYPE_SELL) ? "BUY" : "SELL";
         double pnl = HistoryDealGetDouble(tk, DEAL_PROFIT) + HistoryDealGetDouble(tk, DEAL_SWAP) + HistoryDealGetDouble(tk, DEAL_COMMISSION);
         s += StringFormat("%s,%s,%s,%s,%I64d\n",
                           TimeToString((datetime)HistoryDealGetInteger(tk, DEAL_TIME), TIME_DATE | TIME_MINUTES),
                           HistoryDealGetString(tk, DEAL_SYMBOL), dir, pnl >= 0 ? "WIN" : "LOSS",
                           HistoryDealGetInteger(tk, DEAL_MAGIC));
        }
     }
   WriteText(InpBridgeFolder + "\\context\\deals.csv", s);
  }

void ExportCalendar()
  {
   datetime now = TimeCurrent();
   MqlCalendarValue vals[];
   int n = CalendarValueHistory(vals, now - 12 * 3600, now + 36 * 3600);
   string s = "time,currency,importance,event,actual,forecast,previous\n";
   for(int i = 0; i < n; i++)
     {
      MqlCalendarEvent ev;
      MqlCalendarCountry co;
      if(!CalendarEventById(vals[i].event_id, ev) || !CalendarCountryById(ev.country_id, co))
         continue;
      if(ev.importance < CALENDAR_IMPORTANCE_MODERATE)
         continue;
      string name = ev.name;
      StringReplace(name, ",", " ");
      s += StringFormat("%s,%s,%s,%s,%s,%s,%s\n", TimeToString(vals[i].time, TIME_DATE | TIME_MINUTES), co.currency,
                        IsTier1(ev, co.currency) ? "TIER1" : ((ev.importance == CALENDAR_IMPORTANCE_HIGH) ? "HIGH" : "MED"), name,
                        vals[i].HasActualValue()   ? DoubleToString(vals[i].GetActualValue(), 2)   : "",
                        vals[i].HasForecastValue() ? DoubleToString(vals[i].GetForecastValue(), 2) : "",
                        vals[i].HasPreviousValue() ? DoubleToString(vals[i].GetPreviousValue(), 2) : "");
     }
   WriteText(InpBridgeFolder + "\\context\\calendar.csv", s);
  }

//+------------------------------------------------------------------+
//| Request: screenshots + prompt + metadata                         |
//+------------------------------------------------------------------+
bool WriteRequest(string sym)
  {
   MqlDateTime t;
   TimeToStruct(TimeLocal(), t);
   g_reqId  = StringFormat("%04d%02d%02d_%02d%02d%02d_%s", t.year, t.mon, t.day, t.hour, t.min, t.sec, FileKey(sym));
   g_reqDir = InpBridgeFolder + "\\" + g_reqId;
   if(!WriteText(g_reqDir + "\\prompt.txt", BuildPrompt(sym)))
      return false;

   string key    = FileKey(sym);
   string images = "";
   for(int i = 0; i < 4; i++)
     {
      ChartNavigate(g_chart[i], CHART_END, 0);
      ChartRedraw(g_chart[i]);
      string name = IntegerToString(i + 1) + "_" + key + "_" + g_tfName[i] + ".png";
      if(!ChartScreenShot(g_chart[i], g_reqDir + "\\" + name, InpShotWidth, InpShotHeight, ALIGN_RIGHT))
         PrintFormat("%s: screenshot failed for %s (%d)", sym, g_tfName[i], GetLastError());
      else
         images += (images == "" ? "" : ",") + name;
     }
   ExportMarket(sym);

   int    dg = (int)SymbolInfoInteger(sym, SYMBOL_DIGITS);
   double tv = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_VALUE), ts = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_SIZE);
   double commPrice = (tv > 0 && ts > 0) ? InpCommissionPerLot / (tv / ts) : 0;   // commission as a price distance
   g_reqBid = SymbolInfoDouble(sym, SYMBOL_BID);
   g_reqAsk = SymbolInfoDouble(sym, SYMBOL_ASK);
   g_reqATR = CalcATR(sym, PERIOD_M15, InpATRPeriod);
   string meta = "id=" + g_reqId + "\n" +
                 "symbol=" + sym + "\n" +
                 "market_key=" + key + "\n" +
                 "created_unix=" + IntegerToString((long)TimeGMT()) + "\n" +
                 "server_time=" + IntegerToString((long)TimeCurrent()) + "\n" +
                 "bid=" + DoubleToString(g_reqBid, dg) + "\n" +
                 "ask=" + DoubleToString(g_reqAsk, dg) + "\n" +
                 "point=" + DoubleToString(SymbolInfoDouble(sym, SYMBOL_POINT), 10) + "\n" +
                 "digits=" + IntegerToString(dg) + "\n" +
                 "atr=" + DoubleToString(g_reqATR, dg + 1) + "\n" +
                 "sl_atr=" + DoubleToString(InpSL_ATR, 2) + "\n" +
                 "tp_atr=" + DoubleToString(InpTP_ATR, 2) + "\n" +
                 "max_hold_minutes=" + IntegerToString(InpMaxHoldMinutes) + "\n" +
                 "comm_price=" + DoubleToString(commPrice, dg + 2) + "\n" +
                 "bar_seconds=" + IntegerToString(PeriodSeconds(PERIOD_M15)) + "\n" +
                 "timeout_sec=" + IntegerToString(InpResponseTimeoutSec) + "\n" +
                 "images=" + images + "\n";
   WriteText(g_reqDir + "\\request.txt", meta);
   g_reqStart = TimeLocal();
   PrintFormat("%s: request %s created - asking ChatGPT, Claude and Gemini", sym, g_reqId);
   return true;
  }

double SMA(string sym, ENUM_TIMEFRAMES tf, int n)
  {
   MqlRates r[];
   int got = CopyRates(sym, tf, 1, n, r);
   if(got < n)
      return 0;
   double s = 0;
   for(int i = 0; i < got; i++)
      s += r[i].close;
   return s / got;
  }

string TrendText(string sym, ENUM_TIMEFRAMES tf, string name)
  {
   double c = iClose(sym, tf, 1), s20 = SMA(sym, tf, 20), s50 = SMA(sym, tf, 50);
   if(c <= 0 || s20 <= 0 || s50 <= 0)
      return name + ": n/a";
   string st = (c > s20 && s20 > s50) ? "UP" : ((c < s20 && s20 < s50) ? "DOWN" : "MIXED");
   int dg = (int)SymbolInfoInteger(sym, SYMBOL_DIGITS);
   return StringFormat("%s: %s (close %s, SMA20 %s, SMA50 %s)", name, st, DoubleToString(c, dg),
                       DoubleToString(s20, dg), DoubleToString(s50, dg));
  }

string SessionNow()
  {
   MqlDateTime u;
   TimeToStruct(TimeGMT(), u);
   if(u.hour < 7)  return "Asian";
   if(u.hour < 12) return "London";
   if(u.hour < 16) return "London/New York overlap";
   if(u.hour < 21) return "New York";
   return "late New York / rollover";
  }

string BuildPrompt(string sym)
  {
   int    dg   = (int)SymbolInfoInteger(sym, SYMBOL_DIGITS);
   double pt   = SymbolInfoDouble(sym, SYMBOL_POINT);
   double bid  = SymbolInfoDouble(sym, SYMBOL_BID);
   double ask  = SymbolInfoDouble(sym, SYMBOL_ASK);
   long   spr  = SymbolInfoInteger(sym, SYMBOL_SPREAD);

   string s = "";
   s += "You are one of THREE independent professional forex/metals analysts. Each of you decides alone; ";
   s += "a trade is only opened when at least 2 of 3 agree. Say HOLD when there is no clear edge - holding is never penalised.\n\n";
   s += "INSTRUMENT: " + sym + "\n";
   s += "SERVER TIME: " + TimeToString(TimeCurrent(), TIME_DATE | TIME_MINUTES) + "   SESSION: " + SessionNow() + "\n";
   s += StringFormat("BID: %s   ASK: %s   SPREAD: %I64d points\n", DoubleToString(bid, dg), DoubleToString(ask, dg), spr);
   s += StringFormat("ATR(%d): M15 %s | H1 %s | H4 %s | D1 %s\n", InpATRPeriod,
                     DoubleToString(CalcATR(sym, PERIOD_M15, InpATRPeriod), dg), DoubleToString(CalcATR(sym, PERIOD_H1, InpATRPeriod), dg),
                     DoubleToString(CalcATR(sym, PERIOD_H4, InpATRPeriod), dg), DoubleToString(CalcATR(sym, PERIOD_D1, InpATRPeriod), dg));
   s += "TREND STATE: " + TrendText(sym, PERIOD_D1, "D1") + " | " + TrendText(sym, PERIOD_H4, "H4") + "\n";
   s += StringFormat("LEVELS: H1 24-bar high %s / low %s | previous day high %s / low %s\n",
                     DoubleToString(iHigh(sym, PERIOD_H1, iHighest(sym, PERIOD_H1, MODE_HIGH, 24, 1)), dg),
                     DoubleToString(iLow(sym, PERIOD_H1, iLowest(sym, PERIOD_H1, MODE_LOW, 24, 1)), dg),
                     DoubleToString(iHigh(sym, PERIOD_D1, 1), dg), DoubleToString(iLow(sym, PERIOD_D1, 1), dg));
   double step = 500 * pt;
   if(step > 0)
      s += StringFormat("ROUND NUMBERS: below %s / above %s\n", DoubleToString(MathFloor(bid / step) * step, dg),
                        DoubleToString(MathCeil(bid / step) * step, dg));
   s += "\nATTACHED: 4 chart screenshots of " + sym + " (M15, H1, H4, D1 - see file names). Use them for structure/context; ";
   s += "rely on the NUMBERS above for exact levels.\n\n";

   s += "LAST CLOSED CANDLES (time, open, high, low, close):\n";
   for(int i = 0; i < 4; i++)
      s += CandlesText(sym, g_tfs[i], g_tfName[i], InpCandlesInPrompt);
   s += "\n";
   s += "OPEN POSITIONS ON " + sym + ":\n" + PositionsText(sym) + "\n";
   s += "RECENT CLOSED TRADES ON " + sym + " (last " + IntegerToString(InpHistoryDays) + " days):\n" + HistoryText(sym) + "\n";
   if(InpIncludeNews)
      s += "ECONOMIC CALENDAR (" + SymbolInfoString(sym, SYMBOL_CURRENCY_BASE) + "/" +
           SymbolInfoString(sym, SYMBOL_CURRENCY_PROFIT) + ", server time, medium+high impact):\n" + NewsText(sym) + "\n";
   s += StringFormat("Positions are closed automatically after %d minutes. BUY/SELL in the direction of an open position means keep it; "
                     "the opposite direction means close it.\n\n", InpMaxHoldMinutes);
   s += "Give a short analysis (max 8 lines), then END your answer with EXACTLY these lines:\n";
   s += "DECISION: BUY or SELL or HOLD\n";
   s += "CONFIDENCE: number 0-100\n";
   s += "STOP_LOSS: price (or 0)\n";
   s += "TAKE_PROFIT: price (or 0)\n";
   return s;
  }

string CandlesText(string sym, ENUM_TIMEFRAMES tf, string name, int n)
  {
   MqlRates r[];
   ArraySetAsSeries(r, true);
   int got = CopyRates(sym, tf, 1, n, r);
   if(got <= 0)
      return name + ": (no data)\n";
   int dg = (int)SymbolInfoInteger(sym, SYMBOL_DIGITS);
   string s = name + ":\n";
   for(int i = got - 1; i >= 0; i--)
      s += StringFormat("  %s  O %s  H %s  L %s  C %s\n", TimeToString(r[i].time, TIME_DATE | TIME_MINUTES),
                        DoubleToString(r[i].open, dg), DoubleToString(r[i].high, dg),
                        DoubleToString(r[i].low, dg), DoubleToString(r[i].close, dg));
   return s;
  }

//--- no money amounts or lot sizes: this text goes into web-enabled prompts
string PositionsText(string sym)
  {
   int dg = (int)SymbolInfoInteger(sym, SYMBOL_DIGITS);
   string s = "";
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong tk = PositionGetTicket(i);
      if(tk == 0 || PositionGetString(POSITION_SYMBOL) != sym)
         continue;
      bool   buy  = PositionGetInteger(POSITION_TYPE) == POSITION_TYPE_BUY;
      double open = PositionGetDouble(POSITION_PRICE_OPEN), sl = PositionGetDouble(POSITION_SL);
      double cur  = PositionGetDouble(POSITION_PRICE_CURRENT);
      double risk = MathAbs(open - sl);
      string pr   = risk > 0 ? StringFormat("%+.2fR", (buy ? cur - open : open - cur) / risk) : "n/a";
      s += StringFormat("  %s @ %s  SL %s  TP %s  open P/L %s  age %d min%s\n", buy ? "BUY" : "SELL",
                        DoubleToString(open, dg), DoubleToString(sl, dg), DoubleToString(PositionGetDouble(POSITION_TP), dg), pr,
                        (int)((TimeCurrent() - (datetime)PositionGetInteger(POSITION_TIME)) / 60),
                        ((ulong)PositionGetInteger(POSITION_MAGIC) == InpMagic) ? "  [this EA]" : "  [manual/other]");
     }
   return s == "" ? "  none\n" : s;
  }

string HistoryText(string sym)
  {
   if(!HistorySelect(TimeCurrent() - InpHistoryDays * 86400, TimeCurrent() + 60))
      return "  (history unavailable)\n";
   int dg = (int)SymbolInfoInteger(sym, SYMBOL_DIGITS);
   string s = "";
   int count = 0, wins = 0;
   for(int i = HistoryDealsTotal() - 1; i >= 0 && count < InpMaxHistoryTrades; i--)
     {
      ulong tk = HistoryDealGetTicket(i);
      if(tk == 0 || HistoryDealGetString(tk, DEAL_SYMBOL) != sym)
         continue;
      long entry = HistoryDealGetInteger(tk, DEAL_ENTRY);
      if(entry != DEAL_ENTRY_OUT && entry != DEAL_ENTRY_OUT_BY)
         continue;
      string dir = (HistoryDealGetInteger(tk, DEAL_TYPE) == DEAL_TYPE_SELL) ? "BUY" : "SELL";
      double pnl = HistoryDealGetDouble(tk, DEAL_PROFIT) + HistoryDealGetDouble(tk, DEAL_SWAP) + HistoryDealGetDouble(tk, DEAL_COMMISSION);
      if(pnl > 0) wins++;
      count++;
      s += StringFormat("  %s  %s closed @ %s  %s\n", TimeToString((datetime)HistoryDealGetInteger(tk, DEAL_TIME), TIME_DATE | TIME_MINUTES),
                        dir, DoubleToString(HistoryDealGetDouble(tk, DEAL_PRICE), dg), pnl >= 0 ? "WIN" : "LOSS");
     }
   if(count == 0)
      return "  none\n";
   return s + StringFormat("  Summary: %d trades, %d wins\n", count, wins);
  }

string NewsText(string sym)
  {
   string base  = SymbolInfoString(sym, SYMBOL_CURRENCY_BASE);
   string quote = SymbolInfoString(sym, SYMBOL_CURRENCY_PROFIT);
   datetime now = TimeCurrent();
   MqlCalendarValue vals[];
   int n = CalendarValueHistory(vals, now - InpNewsBackHours * 3600, now + InpNewsAheadHours * 3600);
   if(n <= 0)
      return "  (no calendar data)\n";
   string s = "";
   int lines = 0;
   for(int i = 0; i < n && lines < 40; i++)
     {
      MqlCalendarEvent ev;
      MqlCalendarCountry co;
      if(!CalendarEventById(vals[i].event_id, ev) || !CalendarCountryById(ev.country_id, co))
         continue;
      if((co.currency != base && co.currency != quote) || ev.importance < CALENDAR_IMPORTANCE_MODERATE)
         continue;
      string imp = IsTier1(ev, co.currency) ? "TIER1" : ((ev.importance == CALENDAR_IMPORTANCE_HIGH) ? "HIGH" : "MED");
      s += StringFormat("  %s  %s  [%s]  %s   actual %s | forecast %s | previous %s%s\n",
                        TimeToString(vals[i].time, TIME_DATE | TIME_MINUTES), co.currency, imp, ev.name,
                        vals[i].HasActualValue() ? DoubleToString(vals[i].GetActualValue(), 2) : "-",
                        vals[i].HasForecastValue() ? DoubleToString(vals[i].GetForecastValue(), 2) : "-",
                        vals[i].HasPreviousValue() ? DoubleToString(vals[i].GetPreviousValue(), 2) : "-",
                        (vals[i].time > now) ? "  (UPCOMING)" : "");
      lines++;
     }
   return s == "" ? "  no medium/high impact events\n" : s;
  }

//+------------------------------------------------------------------+
//| Votes -> action                                                  |
//+------------------------------------------------------------------+
void ProcessResponse(string sym)
  {
   string txt = ReadText(g_reqDir + "\\response.txt");
   string lines[];
   int n = StringSplit(txt, '\n', lines);
   bool   haveDecision = false;
   int    dir = 0, buys = 0, sells = 0;
   double sl = 0, tp = 0, mult = 1.0;
   string reason = "", summary = "";
   for(int i = 0; i < n; i++)
     {
      string ln = lines[i];
      StringTrimLeft(ln);
      StringTrimRight(ln);
      int eq = StringFind(ln, "=");
      if(eq <= 0)
         continue;
      string name = StringSubstr(ln, 0, eq);
      string parts[];
      int np = StringSplit(StringSubstr(ln, eq + 1), '|', parts);
      if(np < 1)
         continue;
      string dec = parts[0];
      StringToUpper(dec);
      if(name == "decision")
        {
         haveDecision = true;
         dir = (dec == "BUY") ? 1 : (dec == "SELL" ? -1 : 0);
         if(np > 1) sl = StringToDouble(parts[1]);
         if(np > 2) tp = StringToDouble(parts[2]);
         if(np > 3) mult = StringToDouble(parts[3]);
         if(np > 4) reason = parts[4];
         continue;
        }
      if(np < 4)
         continue;
      summary += StringFormat("%s=%s ", name, dec);
      if(dec == "BUY")  buys++;
      if(dec == "SELL") sells++;
     }
   if(!haveDecision)
     {
      if(buys >= 2 && buys > sells)        dir = 1;
      else if(sells >= 2 && sells > buys)  dir = -1;
      reason = "plain majority";
     }
   string verdict = (dir > 0) ? "BUY" : (dir < 0 ? "SELL" : "NO TRADE");
   string msg = StringFormat("%s | %s -> %s (x%.2f) %s", sym, summary, verdict, mult, reason);
   Print(msg);
   g_lastMsg = msg;
   WriteText(g_reqDir + "\\decision.txt", msg);
   if(dir != 0)
      ExecuteDecision(sym, dir, sl, tp, mult);
  }

void Skip(string sym, string why)
  {
   PrintFormat("%s: entry skipped - %s", sym, why);
   WriteText(g_reqDir + "\\fill.txt", "status=skipped\nreason=" + why + "\n");
  }

void ExecuteDecision(string sym, int dir, double aiSL, double aiTP, double mult)
  {
   trade.SetTypeFillingBySymbol(sym);
   int    dg    = (int)SymbolInfoInteger(sym, SYMBOL_DIGITS);
   double point = SymbolInfoDouble(sym, SYMBOL_POINT);

   int same = 0;
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong tk = PositionGetTicket(i);
      if(tk == 0 || PositionGetString(POSITION_SYMBOL) != sym || !IsMine(tk))
         continue;
      int pdir = (PositionGetInteger(POSITION_TYPE) == POSITION_TYPE_BUY) ? 1 : -1;
      if(pdir == dir)
         same++;
      else if(InpCloseOnOpposite)
         CloseTicket(tk, "opposite decision");
     }
   if(same >= InpMaxPositions) { Skip(sym, "already holding max positions in this direction"); return; }

   //--- hard gates (code, not prompts)
   string why = "";
   if(!EntryAllowed(why))         { Skip(sym, why); return; }
   if(NewsBlocked(sym, why))      { Skip(sym, why); return; }
   if(InLondonFix())              { Skip(sym, "London 4pm fix window"); return; }

   double atr    = CalcATR(sym, PERIOD_M15, InpATRPeriod);
   double bid    = SymbolInfoDouble(sym, SYMBOL_BID), ask = SymbolInfoDouble(sym, SYMBOL_ASK);
   double spread = ask - bid;
   if(atr <= 0)                                                   { Skip(sym, "no ATR data yet"); return; }
   if(InpMaxSpreadATR > 0 && spread > atr * InpMaxSpreadATR)      { Skip(sym, StringFormat("spread %.2f x ATR > %.2f", spread / atr, InpMaxSpreadATR)); return; }
   double med = MedianSpreadThisHour(sym);
   if(InpMaxSpreadVsMedian > 0 && med > 0 && SymbolInfoInteger(sym, SYMBOL_SPREAD) > med * InpMaxSpreadVsMedian)
                                                                  { Skip(sym, StringFormat("spread %I64d pts > %.1f x usual %.0f", SymbolInfoInteger(sym, SYMBOL_SPREAD), InpMaxSpreadVsMedian, med)); return; }
   double price = (dir > 0) ? ask : bid;
   double ref   = (dir > 0) ? g_reqAsk : g_reqBid;
   if(InpMaxDriftATR > 0 && ref > 0 && MathAbs(price - ref) > InpMaxDriftATR * atr)
                                                                  { Skip(sym, StringFormat("price drifted %.2f x ATR since the request", MathAbs(price - ref) / atr)); return; }

   //--- levels
   double minD = (SymbolInfoInteger(sym, SYMBOL_TRADE_STOPS_LEVEL) + SymbolInfoInteger(sym, SYMBOL_SPREAD) + 5) * point;
   double sl = (dir > 0) ? price - atr * InpSL_ATR : price + atr * InpSL_ATR;
   double tp = (dir > 0) ? price + atr * InpTP_ATR : price - atr * InpTP_ATR;
   if(InpUseAISLTP)
     {
      if(aiSL > 0 && ((dir > 0 && aiSL < price - minD) || (dir < 0 && aiSL > price + minD))) sl = aiSL;
      if(aiTP > 0 && ((dir > 0 && aiTP > price + minD) || (dir < 0 && aiTP < price - minD))) tp = aiTP;
     }
   if(MathAbs(price - sl) < minD) sl = (dir > 0) ? price - minD : price + minD;
   if(MathAbs(tp - price) < minD) tp = (dir > 0) ? price + minD : price - minD;
   sl = NormalizeDouble(sl, dg);
   tp = NormalizeDouble(tp, dg);

   //--- size: risk % of equity x metal factor x drawdown factor x (downward-only) bridge multiplier
   double m = 1.0;
   if(InpUseRiskMult && mult > 0)
      m = MathMax(0.1, MathMin(mult, MathMin(InpMaxRiskMult, 1.0)));
   double eq       = AccountInfoDouble(ACCOUNT_EQUITY);
   double unit     = eq * g_riskPct / 100.0;
   double riskWant = unit * (IsMinorMetal(sym) ? InpMetalRiskFactor : 1.0) * RiskFactorDD() * m;

   //--- exposure caps: total open risk and one-direction USD cluster
   double total, uL, uS;
   OpenRisk(total, uL, uS);
   double capTotal = eq * InpMaxTotalRiskPct / 100.0 - total;
   double capUsd   = 1e18;
   int    us       = UsdSign(sym, dir);
   if(us != 0)
      capUsd = unit * InpUsdClusterRiskMult - (us > 0 ? uL : uS);
   double riskMoney = MathMin(riskWant, MathMin(capTotal, capUsd));
   if(riskMoney <= 0) { Skip(sym, us != 0 && capUsd <= capTotal ? "USD cluster exposure cap reached" : "total open risk cap reached"); return; }

   double lots = CalcLots(sym, MathAbs(price - sl), riskMoney);
   if(lots <= 0) { Skip(sym, "risk budget is below the broker's minimum lot - no trade (would exceed max risk)"); return; }
   string cmt = "AI3 " + (dir > 0 ? "BUY" : "SELL");

   if(InpDryRun)
     {
      PrintFormat("[DRY RUN] %s %s %.2f lots @ %s SL %s TP %s risk %.2f (%.2f%%)", sym, cmt, lots, DoubleToString(price, dg),
                  DoubleToString(sl, dg), DoubleToString(tp, dg), riskMoney, riskMoney / eq * 100);
      WriteText(g_reqDir + "\\fill.txt", StringFormat("status=dry_run\nprice=%s\nlots=%.2f\nrisk_pct=%.3f\n", DoubleToString(price, dg), lots, riskMoney / eq * 100));
      return;
     }
   bool ok = (dir > 0) ? trade.Buy(lots, sym, 0, sl, tp, cmt) : trade.Sell(lots, sym, 0, sl, tp, cmt);
   if(ok && (trade.ResultRetcode() == TRADE_RETCODE_DONE || trade.ResultRetcode() == TRADE_RETCODE_PLACED))
     {
      double fill = trade.ResultPrice() > 0 ? trade.ResultPrice() : price;
      PrintFormat("%s: opened %s %.2f lots @ %s SL %s TP %s (risk %.2f%%)", sym, cmt, lots, DoubleToString(fill, dg),
                  DoubleToString(sl, dg), DoubleToString(tp, dg), riskMoney / eq * 100);
      WriteText(g_reqDir + "\\fill.txt", StringFormat("status=filled\nticket=%I64u\nprice=%s\nserver_time=%I64d\nlots=%.2f\nsl=%s\ntp=%s\nrisk_pct=%.3f\n",
                trade.ResultDeal(), DoubleToString(fill, dg), (long)TimeCurrent(), lots, DoubleToString(sl, dg), DoubleToString(tp, dg), riskMoney / eq * 100));
     }
   else
      Skip(sym, StringFormat("order failed: %d %s", trade.ResultRetcode(), trade.ResultRetcodeDescription()));
  }

//--- lots for a given risk money; 0 if below the broker minimum (never round UP past max risk)
double CalcLots(string sym, double slDist, double riskMoney)
  {
   double minL = SymbolInfoDouble(sym, SYMBOL_VOLUME_MIN);
   double maxL = SymbolInfoDouble(sym, SYMBOL_VOLUME_MAX);
   double step = SymbolInfoDouble(sym, SYMBOL_VOLUME_STEP);
   double lots = InpFixedLots;
   if(!InpUseFixedLots)
     {
      double tv = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_VALUE), ts = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_SIZE);
      if(tv <= 0 || ts <= 0 || slDist <= 0)
         return 0;
      lots = riskMoney / ((slDist / ts) * tv);
     }
   if(step > 0)
      lots = MathFloor(lots / step + 1e-9) * step;
   if(lots < minL)
      return 0;
   return NormalizeDouble(MathMin(maxL, lots), 2);
  }

double CalcATR(string sym, ENUM_TIMEFRAMES tf, int period)
  {
   MqlRates r[];
   ArraySetAsSeries(r, true);
   int got = CopyRates(sym, tf, 1, period + 1, r);
   if(got < period + 1)
      return 0;
   double sum = 0;
   for(int i = 0; i < period; i++)
      sum += MathMax(r[i].high, r[i + 1].close) - MathMin(r[i].low, r[i + 1].close);
   return sum / period;
  }

//+------------------------------------------------------------------+
bool WriteText(string path, string text)
  {
   int h = FileOpen(path, FILE_WRITE | FILE_TXT | FILE_ANSI, 0, CP_UTF8);
   if(h == INVALID_HANDLE)
     {
      PrintFormat("FileOpen(write) %s failed: %d", path, GetLastError());
      return false;
     }
   FileWriteString(h, text);
   FileClose(h);
   return true;
  }

string ReadText(string path)
  {
   if(!FileIsExist(path))
      return "";
   int h = FileOpen(path, FILE_READ | FILE_TXT | FILE_ANSI, 0, CP_UTF8);
   if(h == INVALID_HANDLE)
      return "";
   string s = "";
   while(!FileIsEnding(h))
      s += FileReadString(h) + "\n";
   FileClose(h);
   return s;
  }

void ShowStatus(string msg)
  {
   string wl = "";
   for(int i = 0; i < g_symCount; i++)
      wl += (i > 0 ? ", " : "") + g_syms[i];
   Comment("AI TriVote EA v3  |  ", (InpDryRun ? "DRY RUN" : "LIVE"), "\nWatchlist: ", wl, "\n", msg,
           "\nLast: ", g_lastMsg, "\nEntries: ", (g_gate == "" ? "allowed" : g_gate));
  }
//+------------------------------------------------------------------+
