//+------------------------------------------------------------------+
//|                                              AI_TriVote_EA.mq5   |
//|  v3.00: Neuro-Symbolic Hybrid + Hard Portfolio Risk Firewall.    |
//|  * Default H1 cadence, parallel batch dispatch for all symbols.  |
//|  * Numbers-first (0 helper charts by default -> low RAM on ARM). |
//|  * Exports M1/M15/H1/H4/D1 bars atomically for answer-time M1    |
//|    grading + writes fill.json back so graded == traded.          |
//|  * Hard code risk firewall: daily/weekly/DD equity stops, net    |
//|    USD-cluster cap, XAG half-risk, spread vs ATR & hourly med,   |
//|    Tier-1 news (-30/+60 + pre-event de-risk), 4pm fix/rollover   |
//|    blackout, Friday flatten, price-drift guard, time exit, and   |
//|    bridge heartbeat watchdog.                                    |
//+------------------------------------------------------------------+
#property copyright "AI TriVote EA"
#property version   "3.00"
#property description "TriVote v3: Hard-risk-controlled MT5 EA + Neuro-Symbolic Multi-LLM Bridge."

#include <Trade\Trade.mqh>

//--- Bridge & Cadence
input group "=== AI Bridge & Cadence ==="
input string          InpBridgeFolder       = "AIBridge";   // Sub-folder inside MQL5\Files
input ENUM_TIMEFRAMES InpTriggerTF          = PERIOD_H1;    // Decision timeframe (H1 recommended; H4 also supported)
input bool            InpAnalyseOnStart     = false;        // Wait for clean bar close by default (avoids weekend/mid-bar fires)
input int             InpResponseTimeoutSec = 150;          // Max seconds to wait for bridge response (batch parallel)
input int             InpHeartbeatMaxAgeSec = 180;          // Halt new entries if bridge heartbeat older than this (0 = off)
input bool            InpSendScreenshots    = false;        // Numbers-first default (false saves ARM Wine RAM; true for Vision A/B)
input int             InpChartSyncMaxSec    = 8;            // Max seconds to wait for SERIES_SYNCHRONIZED when screenshots on
input int             InpShotWidth          = 1280;         // Screenshot width (px)
input int             InpShotHeight         = 720;          // Screenshot height (px)
input string          InpChartTemplate      = "";           // Optional template for screenshot charts

//--- Symbols
input group "=== Symbols (watchlist) ==="
input string          InpSymbols            = "EURUSD,GBPUSD,USDJPY,XAUUSD"; // Starting watchlist (broker suffixes auto-resolved)
input bool            InpUseBridgeWatchlist = true;         // Follow control\watchlist.txt if present
input int             InpMaxSymbols         = 4;            // Hard cap on symbols analysed per bar

//--- Hard Portfolio Risk Firewall
input group "=== Hard Risk Firewall (enforced in MQL5) ==="
input bool            InpDryRun             = true;         // true = paper/log only (set false only after demo validation!)
input bool            InpUseRiskPercent     = true;         // Equity-based fixed-fractional sizing
input double          InpRiskPercent        = 0.35;         // Base % of min(balance, equity) risked per episode (0.25-0.50 rec.)
input double          InpFixedLots          = 0.01;         // Used only when InpUseRiskPercent = false
input double          InpSilverRiskFactor   = 0.50;         // XAG/SILVER risk multiplier (ESMA 10:1 vol tier)
input bool            InpUseRiskMult        = true;         // Allow bridge downward risk scaling
input double          InpMaxRiskMult        = 1.00;         // Hard cap on bridge multiplier (1.0 = downward-only until proven)
input double          InpMaxUSDClusterMult  = 1.50;         // Max same-direction USD exposure as multiple of InpRiskPercent
input double          InpMaxTotalRiskPct    = 2.00;         // Max total open risk % across all positions
input double          InpMaxDailyLossPct    = 2.00;         // Stop new entries for UTC day after -X% equity
input double          InpMaxWeeklyLossPct   = 5.00;         // Stop new entries for UTC week after -X% equity
input double          InpDrawdownHalfPct    = 5.00;         // Halve base risk at -X% peak-to-trough equity DD
input double          InpDrawdownHaltPct    = 10.00;        // Halt live trading (force dry-run) at -X% peak-to-trough DD
input int             InpLossStreakHalf     = 6;            // Halve size after N consecutive losing EA deals
input bool            InpResetDDHalt        = false;        // Flip true once to clear a persisted DD halt after review

//--- Execution, Geometry & Exits
input group "=== Execution, Geometry & Exits ==="
input int             InpATRPeriod          = 14;           // Wilder ATR period on InpTriggerTF
input double          InpSL_ATR             = 1.5;          // Default SL = ATR(TriggerTF) x this
input double          InpTP_ATR             = 2.5;          // Default TP = ATR(TriggerTF) x this
input bool            InpUseAISLTP          = true;         // Use validated bridge SL/TP
input int             InpTimeExitHours      = 12;           // Auto-close EA positions after N hours (matches grading horizon; 0=off)
input int             InpMaxPositions       = 1;            // Max open positions per symbol (this EA)
input bool            InpCloseOnOpposite    = true;         // Close open opposite position ONLY after all guards pass
input double          InpMaxDriftATR        = 0.30;         // Reject fill if price drifted > X * ATR since request
input int             InpMaxDecisionAgeSec  = 120;          // Reject decision if older than N seconds
input ulong           InpMagic              = 20261130;     // EA Magic number
input int             InpSlippagePoints     = 20;           // Max slippage (points)
input double          InpCommissionPerLot   = 7.0;          // Round-trip commission in account currency/lot (for fill.json telemetry)

//--- Microstructure, News & Weekend Filters
input group "=== Microstructure, News & Weekend Guards ==="
input double          InpMaxSpreadATR       = 0.12;         // Skip entry if spread > this * ATR(TriggerTF)
input double          InpMaxSpreadHourMult  = 2.00;         // Skip entry if spread > this * symbol's hourly median spread
input bool            InpFixBlackout        = true;         // Block 14:55-15:05 & 15:55-16:05 UTC (WM/R 4pm fix + 3pm opt expiry)
input bool            InpRolloverBlackout   = true;         // Block 21:50-22:15 UTC rollover & 00:00-00:15 UTC Tokyo open
input bool            InpNewsFilter         = true;         // Block entries around high-impact calendar events
input int             InpNewsBlockMin       = 30;           // Standard high-impact block ±minutes
input int             InpTier1PostMin       = 60;           // Tier-1 (NFP/CPI/FOMC/ECB/BoE/BoJ) post-event block minutes
input int             InpTier1DeRiskMode    = 2;            // 15m before Tier-1: 0=off, 1=halve open trades, 2=flatten open trades
input int             InpTier1DeRiskLeadMin = 15;           // Minutes before Tier-1 to trigger de-risking
input bool            InpWeekendFlatten     = true;         // Block Friday >=18 UTC & flatten open trades >=20 UTC
input int             InpFriNoEntryHourUTC  = 18;           // No new entries on Friday at/after this UTC hour
input int             InpFriFlattenHourUTC  = 20;           // Flatten all EA trades on Friday at/after this UTC hour

//--- Data Export
input group "=== Data Export (for M1 grading & Quant Lab) ==="
input int             InpExportM1Bars       = 1500;         // M1 bars exported (25 hours for exact answer-time grading)
input int             InpExportH1Bars       = 350;          // H1 bars exported
input int             InpDealsExportDays    = 30;           // Closed deals exported for offline review

//--- Pending batch request state
struct PendingReq
  {
   string   id;
   string   dir;
   string   sym;
   double   reqBid;
   double   reqAsk;
   double   reqATR;
   datetime createdUTC;
   datetime sentLocal;
   bool     done;
  };

//--- Online hourly spread tracker (per symbol x 24 UTC hours)
struct SpreadStat
  {
   string sym;
   double avgSpread[24];
   int    count[24];
  };

//--- Globals
CTrade           trade;
ENUM_TIMEFRAMES  g_shotTFs[2]    = {PERIOD_H4, PERIOD_D1};
string           g_shotNames[2]  = {"H4", "D1"};
long             g_chart[2]      = {0, 0};

string           g_syms[];
int              g_symCount      = 0;
PendingReq       g_pending[];
int              g_pendingCount  = 0;
SpreadStat       g_spreads[];

datetime         g_lastBar       = 0;
datetime         g_initTime      = 0;
bool             g_firstDone     = false;
datetime         g_lastStatusSec = 0;
datetime         g_lastBoardSec  = 0;
string           g_cachedBoard   = "";
string           g_lastMsg       = "";

//--- Persisted Equity Risk State
string           g_dayKey        = "";
double           g_dayStartEq    = 0.0;
string           g_weekKey       = "";
double           g_weekStartEq   = 0.0;
double           g_peakEq        = 0.0;
bool             g_ddHalted      = false;
bool             g_dailyStopped  = false;
bool             g_weeklyStopped = false;

//+------------------------------------------------------------------+
int OnInit()
  {
   if(MQLInfoInteger(MQL_TESTER))
     {
      Print("AI_TriVote_EA v3 requires a live/demo chart (live bridge + economic calendar).");
      return(INIT_FAILED);
     }
   trade.SetExpertMagicNumber(InpMagic);
   trade.SetDeviationInPoints(InpSlippagePoints);

   //--- Open helper charts ONLY if screenshots are enabled (saves RAM/CPU on Single ARM VPS)
   if(InpSendScreenshots)
     {
      for(int i = 0; i < 2; i++)
        {
         g_chart[i] = ChartOpen(_Symbol, g_shotTFs[i]);
         if(g_chart[i] != 0)
           {
            if(InpChartTemplate != "")
               ChartApplyTemplate(g_chart[i], InpChartTemplate);
            ChartSetInteger(g_chart[i], CHART_AUTOSCROLL, true);
            ChartSetInteger(g_chart[i], CHART_SHIFT, true);
            ChartSetInteger(g_chart[i], CHART_MODE, CHART_CANDLES);
            ChartSetInteger(g_chart[i], CHART_SHOW_GRID, false);
            ChartSetInteger(g_chart[i], CHART_SCALE, 3);
           }
        }
      ChartSetInteger(ChartID(), CHART_BRING_TO_TOP, true);
     }

   LoadRiskState();
   UpdateEquityRiskState();
   g_initTime  = TimeLocal();
   g_lastBar   = iTime(_Symbol, InpTriggerTF, 0);
   g_firstDone = !InpAnalyseOnStart;
   EventSetTimer(1);
   PrintFormat("AI_TriVote_EA v3.00 started | TF=%s | DryRun=%s | Screenshots=%s | Risk=%.2f%%",
               EnumToString(InpTriggerTF), InpDryRun ? "ON" : "OFF",
               InpSendScreenshots ? "ON" : "OFF", InpRiskPercent);
   return(INIT_SUCCEEDED);
  }

//+------------------------------------------------------------------+
void OnDeinit(const int reason)
  {
   EventKillTimer();
   SaveRiskState();
   for(int i = 0; i < 2; i++)
      if(g_chart[i] != 0)
         ChartClose(g_chart[i]);
   Comment("");
  }

//+------------------------------------------------------------------+
void OnTick() { }

//+------------------------------------------------------------------+
void OnTimer()
  {
   if(TimeLocal() - g_initTime < 5)
      return;

   UpdateEquityRiskState();
   ManageOpenPositions();

   //--- 1) Poll all active parallel batch requests
   if(g_pendingCount > 0)
     {
      int remaining = 0;
      for(int i = 0; i < g_pendingCount; i++)
        {
         if(g_pending[i].done)
            continue;
         string respPath = g_pending[i].dir + "\\response.txt";
         if(FileIsExist(respPath))
           {
            ProcessResponse(g_pending[i]);
            g_pending[i].done = true;
            continue;
           }
         int waited = (int)(TimeLocal() - g_pending[i].sentLocal);
         if(waited > InpResponseTimeoutSec)
           {
            WriteTextAtomic(g_pending[i].dir + "\\expired.flag", "expired");
            PrintFormat("%s: request %s timed out after %ds", g_pending[i].sym, g_pending[i].id, waited);
            g_pending[i].done = true;
            continue;
           }
         remaining++;
        }
      if(remaining == 0)
        {
         g_pendingCount = 0;
         ArrayResize(g_pending, 0);
        }
      else
        {
         ShowStatus(StringFormat("Waiting parallel votes (%d pending)...", remaining));
         return;
        }
     }

   //--- 2) Check for new trigger bar
   datetime bar = iTime(_Symbol, InpTriggerTF, 0);
   bool newBar  = (bar != 0 && bar != g_lastBar);
   if(newBar || !g_firstDone)
     {
      g_lastBar   = bar;
      g_firstDone = true;
      StartParallelBatch();
     }
   else
     {
      ShowStatus("Idle - waiting for next " + EnumToString(InpTriggerTF) + " bar");
     }
  }

//+------------------------------------------------------------------+
//| Parallel Batch Dispatch (all watchlist symbols in one pass)      |
//+------------------------------------------------------------------+
void StartParallelBatch()
  {
   LoadWatchlist();
   RecordHourlySpreads();
   ExportContext();
   if(g_symCount == 0)
      return;

   ArrayResize(g_pending, 0);
   g_pendingCount = 0;
   MqlDateTime utc;
   TimeToStruct(TimeGMT(), utc);

   for(int i = 0; i < g_symCount; i++)
     {
      string sym = g_syms[i];
      if(!IsMarketOpenAndFresh(sym))
        {
         PrintFormat("%s: market closed or stale tick - skipped this bar", sym);
         continue;
        }
      PendingReq pr;
      if(WriteBatchRequest(sym, utc, pr))
        {
         ArrayResize(g_pending, g_pendingCount + 1);
         g_pending[g_pendingCount++] = pr;
        }
     }
  }

bool IsMarketOpenAndFresh(string sym)
  {
   if(SymbolInfoInteger(sym, SYMBOL_TRADE_MODE) == SYMBOL_TRADE_MODE_DISABLED)
      return false;
   MqlDateTime utc;
   TimeToStruct(TimeGMT(), utc);
   if(utc.day_of_week == 6 || (utc.day_of_week == 0 && utc.hour < 21) || (utc.day_of_week == 5 && utc.hour >= 21))
      return false;
   datetime lastTick = (datetime)SymbolInfoInteger(sym, SYMBOL_TIME);
   if(lastTick <= 0 || MathAbs((long)(TimeCurrent() - lastTick)) > 300)
      return false;
   return (SymbolInfoDouble(sym, SYMBOL_BID) > 0 && SymbolInfoDouble(sym, SYMBOL_ASK) > 0);
  }

bool WriteBatchRequest(string sym, const MqlDateTime &utc, PendingReq &pr)
  {
   string key = FileKey(sym);
   pr.id         = StringFormat("%04d%02d%02d_%02d%02d%02d_%s", utc.year, utc.mon, utc.day, utc.hour, utc.min, utc.sec, key);
   pr.dir        = InpBridgeFolder + "\\" + pr.id;
   pr.sym        = sym;
   pr.reqBid     = SymbolInfoDouble(sym, SYMBOL_BID);
   pr.reqAsk     = SymbolInfoDouble(sym, SYMBOL_ASK);
   pr.reqATR     = CalcWilderATR(sym, InpTriggerTF, InpATRPeriod);
   pr.createdUTC = TimeGMT();
   pr.sentLocal  = TimeLocal();
   pr.done       = false;

   string images = "";
   if(InpSendScreenshots)
      images = CaptureAnnotatedCharts(sym, key, pr.dir, pr.reqBid, pr.reqATR);

   int dg = (int)SymbolInfoInteger(sym, SYMBOL_DIGITS);
   double hrMed = GetHourlyMedianSpread(sym, utc.hour);
   string meta = "id=" + pr.id + "\n" +
                 "symbol=" + sym + "\n" +
                 "market_key=" + key + "\n" +
                 "created_unix=" + IntegerToString((long)pr.createdUTC) + "\n" +
                 "server_time=" + IntegerToString((long)TimeCurrent()) + "\n" +
                 "bid=" + DoubleToString(pr.reqBid, dg) + "\n" +
                 "ask=" + DoubleToString(pr.reqAsk, dg) + "\n" +
                 "hourly_median_spread=" + DoubleToString(hrMed, dg + 1) + "\n" +
                 "point=" + DoubleToString(SymbolInfoDouble(sym, SYMBOL_POINT), 10) + "\n" +
                 "digits=" + IntegerToString(dg) + "\n" +
                 "atr=" + DoubleToString(pr.reqATR, dg + 1) + "\n" +
                 "sl_atr=" + DoubleToString(InpSL_ATR, 2) + "\n" +
                 "tp_atr=" + DoubleToString(InpTP_ATR, 2) + "\n" +
                 "bar_seconds=" + IntegerToString(PeriodSeconds(InpTriggerTF)) + "\n" +
                 "timeout_sec=" + IntegerToString(InpResponseTimeoutSec) + "\n" +
                 "images=" + images + "\n";

   if(!WriteTextAtomic(pr.dir + "\\request.txt", meta))
      return false;
   WriteTextAtomic(pr.dir + "\\ready.flag", "ready");
   PrintFormat("%s: batch request %s dispatched", sym, pr.id);
   return true;
  }

string CaptureAnnotatedCharts(string sym, string key, string reqDir, double bid, double atr)
  {
   string images = "";
   int dg = (int)SymbolInfoInteger(sym, SYMBOL_DIGITS);
   for(int i = 0; i < 2; i++)
     {
      if(g_chart[i] == 0)
         continue;
      ChartSetSymbolPeriod(g_chart[i], sym, g_shotTFs[i]);
      // Wait for SERIES_SYNCHRONIZED instead of taking blank charts (fixes T6!)
      uint t0 = GetTickCount();
      while(!SeriesInfoInteger(sym, g_shotTFs[i], SERIES_SYNCHRONIZED) && (GetTickCount() - t0) < (uint)(InpChartSyncMaxSec * 1000))
        {
         MqlRates r[];
         CopyRates(sym, g_shotTFs[i], 0, 120, r);
         Sleep(200);
        }
      // Print exact numeric label on chart corner (FinChart-Bench "with Number" improvement)
      ObjectsDeleteAll(g_chart[i], "TRIVOTE_");
      string lbl = "TRIVOTE_INFO";
      if(ObjectCreate(g_chart[i], lbl, OBJ_LABEL, 0, 0, 0))
        {
         ObjectSetInteger(g_chart[i], lbl, OBJPROP_CORNER, CORNER_LEFT_UPPER);
         ObjectSetInteger(g_chart[i], lbl, OBJPROP_XDISTANCE, 12);
         ObjectSetInteger(g_chart[i], lbl, OBJPROP_YDISTANCE, 18);
         ObjectSetInteger(g_chart[i], lbl, OBJPROP_COLOR, clrGold);
         ObjectSetInteger(g_chart[i], lbl, OBJPROP_FONTSIZE, 10);
         ObjectSetString(g_chart[i], lbl, OBJPROP_TEXT,
                         StringFormat("%s %s | Bid=%s | ATR=%s", sym, g_shotNames[i],
                                      DoubleToString(bid, dg), DoubleToString(atr, dg)));
        }
      ChartNavigate(g_chart[i], CHART_END, 0);
      ChartRedraw(g_chart[i]);
      string name = IntegerToString(i + 1) + "_" + key + "_" + g_shotNames[i] + ".png";
      if(ChartScreenShot(g_chart[i], reqDir + "\\" + name, InpShotWidth, InpShotHeight, ALIGN_RIGHT))
         images += (images == "" ? "" : ",") + name;
     }
   return images;
  }

//+------------------------------------------------------------------+
//| Hard Risk State Persistence & Circuit Breakers                   |
//+------------------------------------------------------------------+
void LoadRiskState()
  {
   string txt = ReadText(InpBridgeFolder + "\\control\\risk_state.txt");
   if(txt == "")
      return;
   string lines[];
   int n = StringSplit(txt, '\n', lines);
   for(int i = 0; i < n; i++)
     {
      int eq = StringFind(lines[i], "=");
      if(eq <= 0) continue;
      string k = StringSubstr(lines[i], 0, eq);
      string v = StringSubstr(lines[i], eq + 1);
      StringTrimLeft(k); StringTrimRight(k); StringTrimLeft(v); StringTrimRight(v);
      if(k == "day_key")       g_dayKey      = v;
      if(k == "day_start_eq")  g_dayStartEq  = StringToDouble(v);
      if(k == "week_key")      g_weekKey     = v;
      if(k == "week_start_eq") g_weekStartEq = StringToDouble(v);
      if(k == "peak_eq")       g_peakEq      = StringToDouble(v);
      if(k == "dd_halted")     g_ddHalted    = (v == "1");
     }
   if(InpResetDDHalt && g_ddHalted)
     {
      g_ddHalted = false;
      g_peakEq   = AccountInfoDouble(ACCOUNT_EQUITY);
      Print("DD halt manually cleared via InpResetDDHalt; peak equity reset.");
     }
  }

void SaveRiskState()
  {
   string s = StringFormat("day_key=%s\nday_start_eq=%.2f\nweek_key=%s\nweek_start_eq=%.2f\npeak_eq=%.2f\ndd_halted=%d\n",
                           g_dayKey, g_dayStartEq, g_weekKey, g_weekStartEq, g_peakEq, g_ddHalted ? 1 : 0);
   WriteTextAtomic(InpBridgeFolder + "\\control\\risk_state.txt", s);
  }

void UpdateEquityRiskState()
  {
   double eq = AccountInfoDouble(ACCOUNT_EQUITY);
   if(eq <= 0) return;

   MqlDateTime utc;
   TimeToStruct(TimeGMT(), utc);
   string dk = StringFormat("%04d-%02d-%02d", utc.year, utc.mon, utc.day);
   // Week key anchored to Monday UTC
   datetime mon = TimeGMT() - ((utc.day_of_week == 0 ? 6 : utc.day_of_week - 1) * 86400);
   MqlDateTime mt;
   TimeToStruct(mon, mt);
   string wk = StringFormat("%04d-%02d-%02d", mt.year, mt.mon, mt.day);

   bool changed = false;
   if(g_dayKey != dk || g_dayStartEq <= 0)
     {
      g_dayKey       = dk;
      g_dayStartEq   = eq;
      g_dailyStopped = false;
      changed        = true;
     }
   if(g_weekKey != wk || g_weekStartEq <= 0)
     {
      g_weekKey       = wk;
      g_weekStartEq   = eq;
      g_weeklyStopped = false;
      changed         = true;
     }
   if(eq > g_peakEq)
     {
      g_peakEq = eq;
      changed  = true;
     }

   double dailyDD  = (g_dayStartEq  > 0) ? (g_dayStartEq  - eq) / g_dayStartEq  * 100.0 : 0.0;
   double weeklyDD = (g_weekStartEq > 0) ? (g_weekStartEq - eq) / g_weekStartEq * 100.0 : 0.0;
   double peakDD   = (g_peakEq      > 0) ? (g_peakEq      - eq) / g_peakEq      * 100.0 : 0.0;

   if(!g_dailyStopped && dailyDD >= InpMaxDailyLossPct)
     {
      g_dailyStopped = true;
      PrintFormat("CIRCUIT BREAKER: Daily equity loss %.2f%% >= %.2f%% - entries halted today.", dailyDD, InpMaxDailyLossPct);
     }
   if(!g_weeklyStopped && weeklyDD >= InpMaxWeeklyLossPct)
     {
      g_weeklyStopped = true;
      PrintFormat("CIRCUIT BREAKER: Weekly equity loss %.2f%% >= %.2f%% - entries halted this week.", weeklyDD, InpMaxWeeklyLossPct);
     }
   if(!g_ddHalted && peakDD >= InpDrawdownHaltPct)
     {
      g_ddHalted = true;
      changed    = true;
      PrintFormat("HARD DRAWDOWN HALT: Peak-to-trough DD %.2f%% >= %.2f%% - switched to paper/halt!", peakDD, InpDrawdownHaltPct);
     }
   if(changed)
      SaveRiskState();
  }

bool BridgeHeartbeatOK()
  {
   if(InpHeartbeatMaxAgeSec <= 0)
      return true;
   string txt = ReadText(InpBridgeFolder + "\\control\\heartbeat.txt");
   if(txt == "")
      return false;
   int idx = StringFind(txt, "unix=");
   if(idx < 0)
      return false;
   long hb = StringToInteger(StringSubstr(txt, idx + 5, 16));
   long age = (long)TimeGMT() - hb;
   return (age >= -60 && age <= InpHeartbeatMaxAgeSec);
  }

//+------------------------------------------------------------------+
//| Active Position Management: Time Exit, Friday Flatten, Tier-1    |
//+------------------------------------------------------------------+
void ManageOpenPositions()
  {
   MqlDateTime utc;
   TimeToStruct(TimeGMT(), utc);
   bool friFlatten = InpWeekendFlatten && (utc.day_of_week == 5 && utc.hour >= InpFriFlattenHourUTC);

   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong tk = PositionGetTicket(i);
      if(tk == 0 || (ulong)PositionGetInteger(POSITION_MAGIC) != InpMagic)
         continue;
      string sym = PositionGetString(POSITION_SYMBOL);

      // 1) Weekend flatten (no weekend gap exposure!)
      if(friFlatten)
        {
         CloseOrLog(tk, sym, "Friday weekend flatten");
         continue;
        }

      // 2) Time exit matching grading horizon (grade == trade!)
      if(InpTimeExitHours > 0)
        {
         datetime opened = (datetime)PositionGetInteger(POSITION_TIME);
         if(TimeCurrent() - opened >= InpTimeExitHours * 3600)
           {
            CloseOrLog(tk, sym, StringFormat("Time exit (%dh horizon)", InpTimeExitHours));
            continue;
           }
        }

      // 3) Pre-event Tier-1 de-risking (15 min before NFP/CPI/FOMC/ECB/BoE/BoJ)
      if(InpNewsFilter && InpTier1DeRiskMode > 0 && Tier1EventImminent(sym, InpTier1DeRiskLeadMin))
        {
         if(InpTier1DeRiskMode == 2)
           {
            CloseOrLog(tk, sym, "Pre-Tier1 flatten");
           }
         else if(InpTier1DeRiskMode == 1)
           {
            double vol  = PositionGetDouble(POSITION_VOLUME);
            double minL = SymbolInfoDouble(sym, SYMBOL_VOLUME_MIN);
            double step = SymbolInfoDouble(sym, SYMBOL_VOLUME_STEP);
            if(step <= 0) step = 0.01;
            double half = MathFloor((vol * 0.5) / step) * step;
            if(half >= minL && (vol - half) >= minL)
              {
               if(InpDryRun)
                  PrintFormat("[DRY RUN] would halve #%I64u (%s) pre-Tier1", tk, sym);
               else
                 {
                  trade.SetTypeFillingBySymbol(sym);
                  if(trade.PositionClosePartial(tk, NormalizeDouble(half, VolDigits(step))))
                     PrintFormat("Halved #%I64u (%s) %.2f lots pre-Tier1", tk, sym, half);
                 }
              }
           }
        }
     }
  }

void CloseOrLog(ulong tk, string sym, string reason)
  {
   if(InpDryRun)
     {
      PrintFormat("[DRY RUN] would close #%I64u (%s): %s", tk, sym, reason);
      return;
     }
   trade.SetTypeFillingBySymbol(sym);
   if(trade.PositionClose(tk))
      PrintFormat("Closed #%I64u (%s): %s", tk, sym, reason);
   else
      PrintFormat("Close #%I64u (%s) failed (%s): %d %s", tk, sym, reason, trade.ResultRetcode(), trade.ResultRetcodeDescription());
  }

//+------------------------------------------------------------------+
//| Process Bridge Response & Hard Risk Execution Firewall           |
//+------------------------------------------------------------------+
void ProcessResponse(const PendingReq &pr)
  {
   string txt = ReadText(pr.dir + "\\response.txt");
   string lines[];
   int n = StringSplit(txt, '\n', lines);

   int    dir    = 0;
   double sl     = 0.0, tp = 0.0, mult = 1.0;
   string reason = "", summary = "";

   for(int i = 0; i < n; i++)
     {
      string ln = lines[i];
      StringTrimLeft(ln); StringTrimRight(ln);
      int eq = StringFind(ln, "=");
      if(eq <= 0) continue;
      string name = StringSubstr(ln, 0, eq);
      string parts[];
      int np = StringSplit(StringSubstr(ln, eq + 1), '|', parts);
      if(np < 1) continue;
      string dec = parts[0];
      StringToUpper(dec);

      if(name == "decision")
        {
         dir = (dec == "BUY") ? 1 : (dec == "SELL" ? -1 : 0);
         if(np > 1) sl     = StringToDouble(parts[1]);
         if(np > 2) tp     = StringToDouble(parts[2]);
         if(np > 3) mult   = StringToDouble(parts[3]);
         if(np > 4) reason = parts[4];
         continue;
        }
      if(np >= 2)
         summary += StringFormat("%s=%s(%s) ", name, dec, parts[1]);
     }

   string verdict = (dir > 0) ? "BUY" : (dir < 0 ? "SELL" : "NO TRADE");
   string msg = StringFormat("%s | %s -> %s (mult %.2f) %s", pr.sym, summary, verdict, mult, reason);
   Print(msg);
   g_lastMsg = msg;
   WriteTextAtomic(pr.dir + "\\decision.txt", msg);

   if(dir != 0)
      ExecuteDecision(pr, dir, sl, tp, mult);
  }

void ExecuteDecision(const PendingReq &pr, int dir, double aiSL, double aiTP, double mult)
  {
   string sym = pr.sym;
   int    dg  = (int)SymbolInfoInteger(sym, SYMBOL_DIGITS);
   double pt  = SymbolInfoDouble(sym, SYMBOL_POINT);

   //--- 1) Hard Circuit Breakers & Staleness/Microstructure Guards BEFORE touching existing positions (fixes T3!)
   if(g_ddHalted || g_dailyStopped || g_weeklyStopped)
     {
      PrintFormat("%s: blocked by equity circuit breaker (daily=%d weekly=%d ddHalt=%d)",
                  sym, g_dailyStopped, g_weeklyStopped, g_ddHalted);
      return;
     }
   if(!BridgeHeartbeatOK())
     {
      PrintFormat("%s: blocked - bridge heartbeat stale (>%ds)", sym, InpHeartbeatMaxAgeSec);
      return;
     }
   long age = (long)(TimeGMT() - pr.createdUTC);
   if(InpMaxDecisionAgeSec > 0 && age > InpMaxDecisionAgeSec)
     {
      PrintFormat("%s: blocked - decision stale (%I64ds > %ds)", sym, age, InpMaxDecisionAgeSec);
      return;
     }
   if(InMicrostructureBlackout())
     {
      PrintFormat("%s: blocked - fix/rollover/Friday blackout window", sym);
      return;
     }
   if(InpNewsFilter && HighImpactNewsNear(sym))
     {
      PrintFormat("%s: blocked - high-impact/Tier-1 news window", sym);
      return;
     }

   double atr    = CalcWilderATR(sym, InpTriggerTF, InpATRPeriod);
   double bid    = SymbolInfoDouble(sym, SYMBOL_BID);
   double ask    = SymbolInfoDouble(sym, SYMBOL_ASK);
   double spread = ask - bid;
   if(atr <= 0)
     {
      PrintFormat("%s: blocked - no ATR data", sym);
      return;
     }
   if(InpMaxSpreadATR > 0 && spread > atr * InpMaxSpreadATR)
     {
      PrintFormat("%s: blocked - spread %s > %.2fx ATR", sym, DoubleToString(spread, dg), InpMaxSpreadATR);
      return;
     }
   MqlDateTime utc;
   TimeToStruct(TimeGMT(), utc);
   double hrMed = GetHourlyMedianSpread(sym, utc.hour);
   if(InpMaxSpreadHourMult > 0 && hrMed > 0 && spread > hrMed * InpMaxSpreadHourMult)
     {
      PrintFormat("%s: blocked - spread %s > %.1fx hourly median %s",
                  sym, DoubleToString(spread, dg), InpMaxSpreadHourMult, DoubleToString(hrMed, dg));
      return;
     }

   double price    = (dir > 0) ? ask : bid;
   double reqPrice = (dir > 0) ? pr.reqAsk : pr.reqBid;
   if(InpMaxDriftATR > 0 && reqPrice > 0 && MathAbs(price - reqPrice) > atr * InpMaxDriftATR)
     {
      PrintFormat("%s: blocked - price drifted %s (> %.2fx ATR) since request",
                  sym, DoubleToString(MathAbs(price - reqPrice), dg), InpMaxDriftATR);
      return;
     }

   //--- 2) Check existing positions on this symbol; close opposite ONLY now that all guards passed
   trade.SetTypeFillingBySymbol(sym);
   int same = 0;
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong tk = PositionGetTicket(i);
      if(tk == 0 || PositionGetString(POSITION_SYMBOL) != sym || (ulong)PositionGetInteger(POSITION_MAGIC) != InpMagic)
         continue;
      int pdir = (PositionGetInteger(POSITION_TYPE) == POSITION_TYPE_BUY) ? 1 : -1;
      if(pdir == dir)
        {
         same++;
         continue;
        }
      if(InpCloseOnOpposite)
        {
         if(InpDryRun)
            PrintFormat("[DRY RUN] would close opposite #%I64u (%s)", tk, sym);
         else if(!trade.PositionClose(tk))
           {
            PrintFormat("%s: opposite close #%I64u FAILED (%d) - aborting reverse entry!", sym, tk, trade.ResultRetcode());
            return; // NEVER open opposite leg if close failed (fixes T3!)
           }
        }
     }
   if(same >= InpMaxPositions)
     {
      PrintFormat("%s: already holding %d position(s) in same direction", sym, same);
      return;
     }

   //--- 3) Validate SL/TP strictly within [0.5*ATR, 3.0*ATR] SL and [0.5*ATR, 6.0*ATR] TP
   double minD = (SymbolInfoInteger(sym, SYMBOL_TRADE_STOPS_LEVEL) + SymbolInfoInteger(sym, SYMBOL_SPREAD) + 5) * pt;
   double sl   = (dir > 0) ? price - atr * InpSL_ATR : price + atr * InpSL_ATR;
   double tp   = (dir > 0) ? price + atr * InpTP_ATR : price - atr * InpTP_ATR;
   if(InpUseAISLTP)
     {
      double dSL = (dir > 0) ? (price - aiSL) : (aiSL - price);
      double dTP = (dir > 0) ? (aiTP - price) : (price - aiTP);
      if(aiSL > 0 && dSL >= MathMax(minD, 0.5 * atr) && dSL <= 3.0 * atr)
         sl = aiSL;
      if(aiTP > 0 && dTP >= MathMax(minD, 0.5 * atr) && dTP <= 6.0 * atr)
         tp = aiTP;
     }
   sl = NormalizeDouble(sl, dg);
   tp = NormalizeDouble(tp, dg);
   double slDist = MathAbs(price - sl);
   if(slDist < minD)
     {
      PrintFormat("%s: blocked - SL distance below broker stops level", sym);
      return;
     }

   //--- 4) Compute effective risk % (drawdown halving, loss streak, silver cap, downward-only mult)
   double effRiskPct = InpRiskPercent;
   double eq = AccountInfoDouble(ACCOUNT_EQUITY);
   if(g_peakEq > 0 && ((g_peakEq - eq) / g_peakEq * 100.0) >= InpDrawdownHalfPct)
      effRiskPct *= 0.5;
   if(RecentConsecutiveLosses() >= InpLossStreakHalf)
      effRiskPct *= 0.5;
   if(IsSilverSymbol(sym))
      effRiskPct *= InpSilverRiskFactor;
   double m = 1.0;
   if(InpUseRiskMult && mult > 0)
      m = MathMax(0.25, MathMin(mult, InpMaxRiskMult));
   effRiskPct *= m;

   //--- 5) Portfolio Total Risk Cap & Net USD-Cluster Exposure Cap
   double openTotalRisk = TotalOpenRiskPct();
   if(openTotalRisk + effRiskPct > InpMaxTotalRiskPct)
     {
      PrintFormat("%s: blocked - total open risk %.2f%% + %.2f%% > cap %.2f%%",
                  sym, openTotalRisk, effRiskPct, InpMaxTotalRiskPct);
      return;
     }
   int usdSign = GetUSDSign(sym, dir);
   if(usdSign != 0)
     {
      double sameUSDRisk = SameUSDDirectionRiskPct(usdSign);
      double usdCap      = InpRiskPercent * InpMaxUSDClusterMult;
      if(sameUSDRisk + effRiskPct > usdCap)
        {
         PrintFormat("%s: blocked - net USD(%+d) cluster risk %.2f%% + %.2f%% > cap %.2f%%",
                     sym, usdSign, sameUSDRisk, effRiskPct, usdCap);
         return;
        }
     }

   //--- 6) Safe Lot Sizing (NO silent min-lot blowup! Fixes T4!)
   double lots = CalcSafeLots(sym, slDist, effRiskPct, m);
   if(lots <= 0.0)
     {
      PrintFormat("%s: skipped - calculated lots below minimum safe risk threshold", sym);
      return;
     }

   string cmt = "AI3v3 " + (dir > 0 ? "BUY" : "SELL");
   if(InpDryRun)
     {
      PrintFormat("[DRY RUN] %s %s %.2f lots @ %s SL %s TP %s (effRisk %.2f%%)",
                  sym, cmt, lots, DoubleToString(price, dg), DoubleToString(sl, dg), DoubleToString(tp, dg), effRiskPct);
      WriteFillTelemetry(pr, dir, price, sl, tp, lots, spread, 0, true);
      return;
     }

   bool ok = (dir > 0) ? trade.Buy(lots, sym, 0, sl, tp, cmt) : trade.Sell(lots, sym, 0, sl, tp, cmt);
   if(ok && (trade.ResultRetcode() == TRADE_RETCODE_DONE || trade.ResultRetcode() == TRADE_RETCODE_PLACED))
     {
      double fillPx = trade.ResultPrice() > 0 ? trade.ResultPrice() : price;
      PrintFormat("%s: OPENED %s %.2f lots @ %s SL %s TP %s (ticket #%I64u)",
                  sym, cmt, lots, DoubleToString(fillPx, dg), DoubleToString(sl, dg), DoubleToString(tp, dg), trade.ResultOrder());
      WriteFillTelemetry(pr, dir, fillPx, sl, tp, lots, spread, trade.ResultOrder(), false);
     }
   else
     {
      PrintFormat("%s: ORDER FAILED: %d %s", sym, trade.ResultRetcode(), trade.ResultRetcodeDescription());
     }
  }

void WriteFillTelemetry(const PendingReq &pr, int dir, double fillPx, double sl, double tp,
                        double lots, double spread, ulong ticket, bool dryRun)
  {
   string sym = pr.sym;
   int dg = (int)SymbolInfoInteger(sym, SYMBOL_DIGITS);
   double reqPx = (dir > 0) ? pr.reqAsk : pr.reqBid;
   double slip  = (dir > 0) ? (fillPx - reqPx) : (reqPx - fillPx);
   double tickVal  = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_VALUE_LOSS);
   if(tickVal <= 0) tickVal = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_VALUE);
   double tickSize = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_SIZE);
   double commPrice = (tickVal > 0 && tickSize > 0 && lots > 0) ? ((InpCommissionPerLot * lots) / (tickVal * lots)) * tickSize : 0.0;

   string js = StringFormat(
      "{\"req\":\"%s\",\"symbol\":\"%s\",\"direction\":\"%s\",\"ticket\":%I64u,"
      "\"req_price\":%s,\"fill_price\":%s,\"sl\":%s,\"tp\":%s,\"lots\":%.3f,"
      "\"spread\":%s,\"slippage_price\":%s,\"commission_price\":%s,"
      "\"fill_time_unix\":%I64d,\"fill_server_time\":%I64d,\"dry_run\":%s}\n",
      pr.id, sym, (dir > 0 ? "BUY" : "SELL"), ticket,
      DoubleToString(reqPx, dg), DoubleToString(fillPx, dg),
      DoubleToString(sl, dg), DoubleToString(tp, dg), lots,
      DoubleToString(spread, dg + 1), DoubleToString(slip, dg + 1),
      DoubleToString(commPrice, dg + 1),
      (long)TimeGMT(), (long)TimeCurrent(), dryRun ? "true" : "false"
   );
   WriteTextAtomic(pr.dir + "\\fill.json", js);
  }

//+------------------------------------------------------------------+
//| Risk Math & Exposure Helpers                                     |
//+------------------------------------------------------------------+
int VolDigits(double step)
  {
   int d = 0;
   double s = step;
   while(d < 6 && s > 0 && MathAbs(s - MathRound(s)) > 1e-7)
     {
      s *= 10.0;
      d++;
     }
   return d;
  }

double CalcSafeLots(string sym, double slDist, double effRiskPct, double mult)
  {
   double minL = SymbolInfoDouble(sym, SYMBOL_VOLUME_MIN);
   double maxL = SymbolInfoDouble(sym, SYMBOL_VOLUME_MAX);
   double step = SymbolInfoDouble(sym, SYMBOL_VOLUME_STEP);
   if(step <= 0) step = 0.01;
   int vdg = VolDigits(step);

   if(!InpUseRiskPercent || slDist <= 0)
     {
      double fl = MathFloor((InpFixedLots * mult) / step) * step;
      return NormalizeDouble(MathMax(minL, MathMin(maxL, fl)), vdg);
     }

   double tickVal = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_VALUE_LOSS);
   if(tickVal <= 0) tickVal = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_VALUE);
   double tickSize = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_SIZE);
   if(tickVal <= 0 || tickSize <= 0)
      return 0.0;

   double capital    = MathMin(AccountInfoDouble(ACCOUNT_BALANCE), AccountInfoDouble(ACCOUNT_EQUITY));
   double targetRisk = capital * effRiskPct / 100.0;
   double lossPerLot = (slDist / tickSize) * tickVal;
   if(lossPerLot <= 0)
      return 0.0;

   double rawLots = targetRisk / lossPerLot;
   if(rawLots < minL)
     {
      // NEVER silently blow up risk to 3x-10x by flooring up to minL (fixes T4!)
      double minLotRisk = minL * lossPerLot;
      if(minLotRisk > targetRisk * 1.50)
         return 0.0;
      return NormalizeDouble(minL, vdg);
     }
   double lots = MathFloor(rawLots / step) * step;
   lots = MathMax(minL, MathMin(maxL, lots));
   return NormalizeDouble(lots, vdg);
  }

double PositionRiskPct(ulong tk)
  {
   if(!PositionSelectByTicket(tk)) return 0.0;
   string sym = PositionGetString(POSITION_SYMBOL);
   double openPx = PositionGetDouble(POSITION_PRICE_OPEN);
   double sl     = PositionGetDouble(POSITION_SL);
   double vol    = PositionGetDouble(POSITION_VOLUME);
   double slDist = (sl > 0) ? MathAbs(openPx - sl) : CalcWilderATR(sym, InpTriggerTF, InpATRPeriod) * InpSL_ATR;
   double tv     = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_VALUE_LOSS);
   if(tv <= 0) tv = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_VALUE);
   double ts     = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_SIZE);
   double eq     = MathMax(AccountInfoDouble(ACCOUNT_EQUITY), 1.0);
   if(tv <= 0 || ts <= 0) return InpRiskPercent;
   return ((slDist / ts) * tv * vol) / eq * 100.0;
  }

double TotalOpenRiskPct()
  {
   double tot = 0.0;
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong tk = PositionGetTicket(i);
      if(tk == 0 || (ulong)PositionGetInteger(POSITION_MAGIC) != InpMagic) continue;
      tot += PositionRiskPct(tk);
     }
   return tot;
  }

int GetUSDSign(string sym, int dir)
  {
   string n = Norm(sym);
   if(StringFind(n, "USD") == 0)
      return dir;
   if(StringLen(n) >= 6 && StringSubstr(n, 3, 3) == "USD")
      return -dir;
   if(StringFind(n, "XAU") == 0 || StringFind(n, "XAG") == 0 || StringFind(n, "GOLD") >= 0 || StringFind(n, "SILVER") >= 0)
      return -dir;
   return 0;
  }

bool IsSilverSymbol(string sym)
  {
   string n = Norm(sym);
   return (StringFind(n, "XAG") == 0 || StringFind(n, "SILVER") >= 0);
  }

double SameUSDDirectionRiskPct(int targetSign)
  {
   double tot = 0.0;
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong tk = PositionGetTicket(i);
      if(tk == 0 || (ulong)PositionGetInteger(POSITION_MAGIC) != InpMagic) continue;
      int pdir = (PositionGetInteger(POSITION_TYPE) == POSITION_TYPE_BUY) ? 1 : -1;
      if(GetUSDSign(PositionGetString(POSITION_SYMBOL), pdir) == targetSign)
         tot += PositionRiskPct(tk);
     }
   return tot;
  }

int RecentConsecutiveLosses()
  {
   if(!HistorySelect(TimeCurrent() - 14 * 86400, TimeCurrent() + 60))
      return 0;
   int losses = 0;
   for(int i = HistoryDealsTotal() - 1; i >= 0; i--)
     {
      ulong tk = HistoryDealGetTicket(i);
      if(tk == 0 || (ulong)HistoryDealGetInteger(tk, DEAL_MAGIC) != InpMagic) continue;
      long ent = HistoryDealGetInteger(tk, DEAL_ENTRY);
      if(ent != DEAL_ENTRY_OUT && ent != DEAL_ENTRY_OUT_BY) continue;
      double pnl = HistoryDealGetDouble(tk, DEAL_PROFIT) + HistoryDealGetDouble(tk, DEAL_SWAP) + HistoryDealGetDouble(tk, DEAL_COMMISSION);
      if(pnl < 0) losses++;
      else break;
     }
   return losses;
  }

//+------------------------------------------------------------------+
//| Microstructure, Fix, Rollover & Tier-1 News Filters              |
//+------------------------------------------------------------------+
bool InMicrostructureBlackout()
  {
   datetime now = TimeGMT();
   MqlDateTime utc;
   TimeToStruct(now, utc);
   int mins = utc.hour * 60 + utc.min;

   if(InpWeekendFlatten && utc.day_of_week == 5 && utc.hour >= InpFriNoEntryHourUTC)
      return true;
   if(utc.day_of_week == 6 || (utc.day_of_week == 0 && utc.hour < 21))
      return true;
   if(InpRolloverBlackout)
     {
      if((mins >= 21 * 60 + 50 && mins <= 22 * 60 + 15) || (mins >= 0 && mins <= 15))
         return true;
     }
   if(InpFixBlackout)
     {
      MqlDateTime nxt;
      TimeToStruct(now + 86400, nxt);
      int pad = (nxt.mon != utc.mon) ? 5 : 0; // wider on month-end
      if((mins >= 15 * 60 - 5 - pad && mins <= 15 * 60 + 5 + pad) ||
         (mins >= 16 * 60 - 5 - pad && mins <= 16 * 60 + 5 + pad))
         return true;
     }
   return false;
  }

bool CurrencyMatchesSymbol(string sym, string ccy)
  {
   string base  = SymbolInfoString(sym, SYMBOL_CURRENCY_BASE);
   string quote = SymbolInfoString(sym, SYMBOL_CURRENCY_PROFIT);
   if(ccy == base || ccy == quote)
      return true;
   string n = Norm(sym);
   if(ccy == "USD" && (StringFind(n, "XAU") == 0 || StringFind(n, "XAG") == 0 || StringFind(n, "GOLD") >= 0 || StringFind(n, "SILVER") >= 0))
      return true;
   return false;
  }

bool IsTier1EventName(string evName)
  {
   string u = evName;
   StringToUpper(u);
   return (StringFind(u, "NONFARM") >= 0 || StringFind(u, "PAYROLL") >= 0 || StringFind(u, "NFP") >= 0 ||
           StringFind(u, "CPI") >= 0 || StringFind(u, "CONSUMER PRICE") >= 0 ||
           StringFind(u, "FOMC") >= 0 || StringFind(u, "FEDERAL FUNDS") >= 0 ||
           StringFind(u, "INTEREST RATE") >= 0 || StringFind(u, "RATE DECISION") >= 0 ||
           StringFind(u, "MONETARY POLICY") >= 0 || StringFind(u, "PRESS CONFERENCE") >= 0);
  }

bool HighImpactNewsNear(string sym)
  {
   datetime now = TimeCurrent();
   MqlCalendarValue vals[];
   int n = CalendarValueHistory(vals, now - InpTier1PostMin * 60, now + InpNewsBlockMin * 60);
   for(int i = 0; i < n; i++)
     {
      MqlCalendarEvent ev;
      MqlCalendarCountry co;
      if(!CalendarEventById(vals[i].event_id, ev) || !CalendarCountryById(ev.country_id, co))
         continue;
      if(ev.importance != CALENDAR_IMPORTANCE_HIGH || !CurrencyMatchesSymbol(sym, co.currency))
         continue;
      bool tier1 = IsTier1EventName(ev.name);
      long diff  = (long)(now - vals[i].time); // >0 after event, <0 before event
      int postW  = tier1 ? InpTier1PostMin * 60 : InpNewsBlockMin * 60;
      int preW   = InpNewsBlockMin * 60;
      if(diff >= -preW && diff <= postW)
        {
         PrintFormat("News block %s (%s): %s %s at %s", sym, tier1 ? "TIER-1" : "HIGH", co.currency, ev.name, TimeToString(vals[i].time));
         return true;
        }
     }
   return false;
  }

bool Tier1EventImminent(string sym, int leadMinutes)
  {
   datetime now = TimeCurrent();
   MqlCalendarValue vals[];
   int n = CalendarValueHistory(vals, now, now + leadMinutes * 60);
   for(int i = 0; i < n; i++)
     {
      MqlCalendarEvent ev;
      MqlCalendarCountry co;
      if(!CalendarEventById(vals[i].event_id, ev) || !CalendarCountryById(ev.country_id, co))
         continue;
      if(ev.importance == CALENDAR_IMPORTANCE_HIGH && CurrencyMatchesSymbol(sym, co.currency) && IsTier1EventName(ev.name))
         return true;
     }
   return false;
  }

//+------------------------------------------------------------------+
//| Online Hourly Spread Baseline Tracker                            |
//+------------------------------------------------------------------+
void RecordHourlySpreads()
  {
   MqlDateTime utc;
   TimeToStruct(TimeGMT(), utc);
   int h = utc.hour;
   for(int i = 0; i < g_symCount; i++)
     {
      string sym = g_syms[i];
      double spr = SymbolInfoDouble(sym, SYMBOL_ASK) - SymbolInfoDouble(sym, SYMBOL_BID);
      if(spr <= 0) continue;
      int idx = FindSpreadStat(sym);
      if(idx < 0)
        {
         idx = ArraySize(g_spreads);
         ArrayResize(g_spreads, idx + 1);
         g_spreads[idx].sym = sym;
         ArrayInitialize(g_spreads[idx].avgSpread, 0.0);
         ArrayInitialize(g_spreads[idx].count, 0);
        }
      int cnt = g_spreads[idx].count[h];
      if(cnt == 0)
         g_spreads[idx].avgSpread[h] = spr;
      else
         g_spreads[idx].avgSpread[h] = 0.85 * g_spreads[idx].avgSpread[h] + 0.15 * spr;
      g_spreads[idx].count[h] = cnt + 1;
     }
  }

int FindSpreadStat(string sym)
  {
   for(int i = 0; i < ArraySize(g_spreads); i++)
      if(g_spreads[i].sym == sym) return i;
   return -1;
  }

double GetHourlyMedianSpread(string sym, int hourUTC)
  {
   int idx = FindSpreadStat(sym);
   if(idx < 0 || g_spreads[idx].count[hourUTC] < 3)
      return 0.0;
   return g_spreads[idx].avgSpread[hourUTC];
  }

//+------------------------------------------------------------------+
//| Watchlist, Wilder ATR & Atomic Market/Context Exports            |
//+------------------------------------------------------------------+
void LoadWatchlist()
  {
   string src  = "";
   string path = InpBridgeFolder + "\\control\\watchlist.txt";
   if(InpUseBridgeWatchlist && FileIsExist(path))
      src = ReadText(path);
   StringTrimLeft(src); StringTrimRight(src);
   if(src == "") src = InpSymbols;
   if(src == "") src = _Symbol;
   StringReplace(src, "\r", "");
   StringReplace(src, "\n", ",");

   string parts[];
   int k = StringSplit(src, ',', parts);
   ArrayResize(g_syms, 0);
   g_symCount = 0;
   for(int i = 0; i < k && g_symCount < InpMaxSymbols; i++)
     {
      string s = parts[i];
      StringTrimLeft(s); StringTrimRight(s);
      if(s == "") continue;
      string res = ResolveSymbol(s);
      if(res == "") continue;
      bool dup = false;
      for(int j = 0; j < g_symCount; j++)
         if(g_syms[j] == res) dup = true;
      if(dup) continue;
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
   if(want == "") return "";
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

void ExportContext()
  {
   string wl = "";
   for(int i = 0; i < g_symCount; i++) wl += g_syms[i] + "\n";
   WriteTextAtomic(InpBridgeFolder + "\\context\\watchlist_current.txt", wl);
   ExportSymbolsAvailable();
   ExportCalendar();
   ExportDeals();
   for(int i = 0; i < g_symCount; i++)
      ExportMarket(g_syms[i]);

   string trackPath = InpBridgeFolder + "\\control\\track.txt";
   if(FileIsExist(trackPath))
     {
      string lines[];
      int n = StringSplit(ReadText(trackPath), '\n', lines);
      for(int i = 0; i < n; i++)
        {
         string s = lines[i];
         StringTrimLeft(s); StringTrimRight(s);
         if(s == "" || InWatchlist(s)) continue;
         bool custom = false;
         if(SymbolExist(s, custom))
           {
            SymbolSelect(s, true);
            ExportMarket(s);
           }
        }
     }
  }

void ExportDeals()
  {
   // Written locally for offline audit/reconciliation only; bridge NEVER sends deals.csv to LLMs.
   if(InpDealsExportDays <= 0) return;
   if(!HistorySelect(TimeCurrent() - InpDealsExportDays * 86400, TimeCurrent() + 60))
      return;
   string s = "time,symbol,type,volume,price,profit,swap,commission,comment\n";
   int total = HistoryDealsTotal();
   for(int i = 0; i < total; i++)
     {
      ulong tk = HistoryDealGetTicket(i);
      if(tk == 0 || (ulong)HistoryDealGetInteger(tk, DEAL_MAGIC) != InpMagic) continue;
      long ent = HistoryDealGetInteger(tk, DEAL_ENTRY);
      if(ent != DEAL_ENTRY_OUT && ent != DEAL_ENTRY_OUT_BY) continue;
      string cmt = HistoryDealGetString(tk, DEAL_COMMENT);
      StringReplace(cmt, ",", " ");
      s += StringFormat("%s,%s,%s,%.3f,%.5f,%.2f,%.2f,%.2f,%s\n",
                        TimeToString((datetime)HistoryDealGetInteger(tk, DEAL_TIME), TIME_DATE | TIME_MINUTES),
                        HistoryDealGetString(tk, DEAL_SYMBOL),
                        HistoryDealGetInteger(tk, DEAL_TYPE) == DEAL_TYPE_BUY ? "BUY" : "SELL",
                        HistoryDealGetDouble(tk, DEAL_VOLUME),
                        HistoryDealGetDouble(tk, DEAL_PRICE),
                        HistoryDealGetDouble(tk, DEAL_PROFIT),
                        HistoryDealGetDouble(tk, DEAL_SWAP),
                        HistoryDealGetDouble(tk, DEAL_COMMISSION),
                        cmt);
     }
   WriteTextAtomic(InpBridgeFolder + "\\context\\deals.csv", s);
  }

bool InWatchlist(string s)
  {
   for(int i = 0; i < g_symCount; i++)
      if(g_syms[i] == s) return true;
   return false;
  }

void ExportMarket(string sym)
  {
   string key = FileKey(sym);
   WriteBars(sym, PERIOD_M1,  InpExportM1Bars, InpBridgeFolder + "\\market\\" + key + "_M1.csv");
   WriteBars(sym, PERIOD_M15, 160,             InpBridgeFolder + "\\market\\" + key + "_M15.csv");
   WriteBars(sym, PERIOD_H1,  InpExportH1Bars, InpBridgeFolder + "\\market\\" + key + "_H1.csv");
   WriteBars(sym, PERIOD_H4,  180,             InpBridgeFolder + "\\market\\" + key + "_H4.csv");
   WriteBars(sym, PERIOD_D1,  120,             InpBridgeFolder + "\\market\\" + key + "_D1.csv");
  }

void WriteBars(string sym, ENUM_TIMEFRAMES tf, int n, string path)
  {
   MqlRates r[];
   ArraySetAsSeries(r, false);
   int got = CopyRates(sym, tf, 0, n, r);
   if(got <= 0) return;
   int dg = (int)SymbolInfoInteger(sym, SYMBOL_DIGITS);
   string s = "time,open,high,low,close\n";
   for(int i = 0; i < got; i++)
      s += StringFormat("%I64d,%s,%s,%s,%s\n", (long)r[i].time,
                        DoubleToString(r[i].open, dg), DoubleToString(r[i].high, dg),
                        DoubleToString(r[i].low, dg), DoubleToString(r[i].close, dg));
   WriteTextAtomic(path, s);
  }

void ExportSymbolsAvailable()
  {
   string allowed = ",USD,EUR,GBP,JPY,CHF,AUD,NZD,CAD,SEK,NOK,DKK,SGD,HKD,MXN,ZAR,TRY,PLN,CNH,XAU,XAG,XPT,XPD,";
   string s = "";
   int n = 0, total = SymbolsTotal(false);
   for(int i = 0; i < total && n < 150; i++)
     {
      string name = SymbolName(i, false);
      string base = SymbolInfoString(name, SYMBOL_CURRENCY_BASE);
      string prof = SymbolInfoString(name, SYMBOL_CURRENCY_PROFIT);
      string un   = Norm(name);
      bool isMetal = (StringFind(un, "XAU") == 0 || StringFind(un, "XAG") == 0 || StringFind(un, "GOLD") >= 0 || StringFind(un, "SILVER") >= 0);
      if(!isMetal && (base == "" || base == prof || StringFind(allowed, "," + base + ",") < 0 || StringFind(allowed, "," + prof + ",") < 0))
         continue;
      if(SymbolInfoInteger(name, SYMBOL_TRADE_MODE) == SYMBOL_TRADE_MODE_DISABLED)
         continue;
      s += name + "\n";
      n++;
     }
   WriteTextAtomic(InpBridgeFolder + "\\context\\symbols_available.txt", s);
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
      if(!CalendarEventById(vals[i].event_id, ev) || !CalendarCountryById(ev.country_id, co)) continue;
      if(ev.importance < CALENDAR_IMPORTANCE_MODERATE) continue;
      string name = ev.name;
      StringReplace(name, ",", " ");
      s += StringFormat("%s,%s,%s,%s,%s,%s,%s\n", TimeToString(vals[i].time, TIME_DATE | TIME_MINUTES), co.currency,
                        (ev.importance == CALENDAR_IMPORTANCE_HIGH) ? "HIGH" : "MED", name,
                        vals[i].HasActualValue()   ? DoubleToString(vals[i].GetActualValue(), 2)   : "",
                        vals[i].HasForecastValue() ? DoubleToString(vals[i].GetForecastValue(), 2) : "",
                        vals[i].HasPreviousValue() ? DoubleToString(vals[i].GetPreviousValue(), 2) : "");
     }
   WriteTextAtomic(InpBridgeFolder + "\\context\\calendar.csv", s);
  }

//--- True Wilder RMA ATR (matches Python features.wilder_atr)
double CalcWilderATR(string sym, ENUM_TIMEFRAMES tf, int period)
  {
   MqlRates r[];
   ArraySetAsSeries(r, false);
   int need = period * 3 + 2;
   int got  = CopyRates(sym, tf, 1, need, r); // closed bars only, oldest first
   if(got < period + 1)
      return 0.0;
   double atr = 0.0;
   for(int i = 1; i <= period; i++)
      atr += MathMax(r[i].high, r[i - 1].close) - MathMin(r[i].low, r[i - 1].close);
   atr /= period;
   for(int i = period + 1; i < got; i++)
     {
      double tr = MathMax(r[i].high, r[i - 1].close) - MathMin(r[i].low, r[i - 1].close);
      atr = (atr * (period - 1) + tr) / period;
     }
   return atr;
  }

//+------------------------------------------------------------------+
//| Atomic File I/O & Throttled Chart Comment                        |
//+------------------------------------------------------------------+
bool WriteTextAtomic(string path, string text)
  {
   string tmp = path + ".tmp";
   int h = FileOpen(tmp, FILE_WRITE | FILE_TXT | FILE_ANSI, 0, CP_UTF8);
   if(h == INVALID_HANDLE)
     {
      PrintFormat("FileOpen(write) %s failed: %d", tmp, GetLastError());
      return false;
     }
   FileWriteString(h, text);
   FileClose(h);
   if(!FileMove(tmp, 0, path, FILE_REWRITE))
     {
      // Fallback direct write if move fails under Wine edge cases
      int h2 = FileOpen(path, FILE_WRITE | FILE_TXT | FILE_ANSI, 0, CP_UTF8);
      if(h2 == INVALID_HANDLE) return false;
      FileWriteString(h2, text);
      FileClose(h2);
     }
   return true;
  }

string ReadText(string path)
  {
   int h = FileOpen(path, FILE_READ | FILE_TXT | FILE_ANSI, 0, CP_UTF8);
   if(h == INVALID_HANDLE) return "";
   string s = "";
   while(!FileIsEnding(h))
      s += FileReadString(h) + "\n";
   FileClose(h);
   return s;
  }

void ShowStatus(string msg)
  {
   datetime now = TimeLocal();
   if(now - g_lastStatusSec < 2)
      return;
   g_lastStatusSec = now;
   if(now - g_lastBoardSec >= 15) // Throttled from 1s -> 15s (fixes O3 file-lock storm!)
     {
      g_lastBoardSec = now;
      g_cachedBoard  = ReadText(InpBridgeFolder + "\\control\\scoreboard.txt");
     }
   string wl = "";
   for(int i = 0; i < g_symCount; i++) wl += (i > 0 ? ", " : "") + g_syms[i];
   string riskFlags = StringFormat("HB:%s | DailyStop:%s | WkStop:%s | DDHalt:%s",
                                   BridgeHeartbeatOK() ? "OK" : "STALE",
                                   g_dailyStopped ? "YES" : "no",
                                   g_weeklyStopped ? "YES" : "no",
                                   g_ddHalted ? "HALTED" : "no");
   Comment("AI TriVote EA v3.00  |  ", (InpDryRun || g_ddHalted ? "DRY RUN / HALTED" : "LIVE"),
           "\nWatchlist: ", wl, " | ", riskFlags,
           "\n", msg, "\nLast: ", g_lastMsg, "\n\n", g_cachedBoard);
  }
//+------------------------------------------------------------------+
