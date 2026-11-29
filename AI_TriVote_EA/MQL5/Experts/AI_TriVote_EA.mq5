//+------------------------------------------------------------------+
//|                                              AI_TriVote_EA.mq5   |
//|  v2: multi-symbol watchlist + self-learning bridge.               |
//|  For every symbol in the watchlist it sends M15/H1/H4/D1 charts,  |
//|  positions, trade history and news to ChatGPT, Claude and Gemini  |
//|  (official CLIs through ai_bridge.py - no API keys). The bridge   |
//|  scores every AI call against real prices, weights the votes by  |
//|  points, picks strategies and changes the watchlist by AI vote.   |
//+------------------------------------------------------------------+
#property copyright "AI TriVote EA"
#property version   "2.00"
#property description "Self-learning majority-vote EA: ChatGPT + Claude + Gemini via their CLIs (no API keys)."

#include <Trade\Trade.mqh>

//--- Bridge
input group "=== AI Bridge ==="
input string          InpBridgeFolder       = "AIBridge";   // Sub-folder inside MQL5\Files
input ENUM_TIMEFRAMES InpTriggerTF          = PERIOD_M15;   // Analyse the watchlist on every new bar of
input bool            InpAnalyseOnStart     = true;         // Analyse immediately when EA starts
input int             InpResponseTimeoutSec = 600;          // Max seconds to wait for votes (per symbol)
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
input double          InpLots               = 0.01;         // Fixed lot size
input bool            InpUseRiskPercent     = false;        // Size by % risk instead of fixed lots
input double          InpRiskPercent        = 1.0;          // % of balance risked per trade
input int             InpATRPeriod          = 14;           // ATR period (M15) for default SL/TP
input double          InpSL_ATR             = 1.5;          // Default SL = ATR x this
input double          InpTP_ATR             = 3.0;          // Default TP = ATR x this
input bool            InpUseAISLTP          = true;         // Use the bridge's SL/TP (from agreeing AIs) when valid
input bool            InpUseRiskMult        = true;         // Scale lots by the bridge's risk multiplier (AI/strategy points)
input double          InpMaxRiskMult        = 1.5;          // Never scale lots above this multiple
input int             InpMaxPositions       = 1;            // Max open positions per symbol (this EA)
input bool            InpCloseOnOpposite    = true;         // Opposite decision -> close open positions
input double          InpMaxSpreadATR       = 0.25;         // Skip entry if spread > this x ATR(M15) (0 = off)
input ulong           InpMagic              = 20261129;     // Magic number
input int             InpSlippagePoints     = 20;           // Max slippage (points)

//--- News
input group "=== News (MT5 economic calendar) ==="
input bool            InpIncludeNews        = true;         // Send news to the AIs
input int             InpNewsBackHours      = 12;           // Include events from the last N hours
input int             InpNewsAheadHours     = 24;           // Include events in the next N hours
input bool            InpNewsFilter         = true;         // Block NEW entries around high-impact news
input int             InpNewsBlockMinutes   = 30;           // Minutes before/after high-impact news

//--- History / export
input group "=== History & data export (for scoring) ==="
input int             InpHistoryDays        = 7;            // Closed trades in the prompt: look back N days
input int             InpMaxHistoryTrades   = 10;           // Max closed trades in the prompt
input int             InpExportBars         = 400;          // M15 bars exported per symbol (used to grade AI calls)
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
datetime         g_stageTime = 0;
datetime         g_reqStart  = 0;
datetime         g_lastBar   = 0;
datetime         g_initTime  = 0;
bool             g_firstDone = false;
string           g_lastMsg   = "";

//+------------------------------------------------------------------+
int OnInit()
  {
   if(MQLInfoInteger(MQL_TESTER))
     {
      Print("AI_TriVote_EA works on live/demo charts only (needs chart screenshots, calendar and the CLI bridge).");
      return(INIT_FAILED);
     }
   trade.SetExpertMagicNumber(InpMagic);
   trade.SetDeviationInPoints(InpSlippagePoints);

   //--- 4 helper charts, re-used for every symbol (keeps memory low)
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

   g_initTime  = TimeLocal();
   g_lastBar   = iTime(_Symbol, InpTriggerTF, 0);
   g_firstDone = !InpAnalyseOnStart;
   EventSetTimer(1);
   PrintFormat("AI_TriVote_EA v2 started. Bridge folder: MQL5\\Files\\%s", InpBridgeFolder);
   return(INIT_SUCCEEDED);
  }

//+------------------------------------------------------------------+
void OnDeinit(const int reason)
  {
   EventKillTimer();
   for(int i = 0; i < 4; i++)
      if(g_chart[i] != 0)
         ChartClose(g_chart[i]);
   Comment("");
  }

//+------------------------------------------------------------------+
void OnTick() { }

//+------------------------------------------------------------------+
void OnTimer()
  {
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
      CopyRates(g_curSym, g_tfs[i], 0, 200, r);   // make sure history is loaded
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

//--- "XAUUSD" -> broker name ("XAUUSD", "XAUUSD.m", "XAUUSDm" ...)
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

//--- file-safe key; ai_bridge.py uses the same rule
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

   WriteText(InpBridgeFolder + "\\context\\account.txt",
             StringFormat("balance=%.2f\nequity=%.2f\ncurrency=%s\nleverage=%I64d\nserver_time=%I64d\n",
                          AccountInfoDouble(ACCOUNT_BALANCE), AccountInfoDouble(ACCOUNT_EQUITY),
                          AccountInfoString(ACCOUNT_CURRENCY), AccountInfoInteger(ACCOUNT_LEVERAGE),
                          (long)TimeCurrent()));
   ExportSymbolsAvailable();
   ExportDeals();
   ExportCalendar();

   for(int i = 0; i < g_symCount; i++)
      ExportMarket(g_syms[i]);

   //--- symbols the bridge still needs prices for (to grade older AI calls)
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
   WriteBars(sym, PERIOD_M15, InpExportBars, InpBridgeFolder + "\\market\\" + key + "_M15.csv");
   WriteBars(sym, PERIOD_D1, 60, InpBridgeFolder + "\\market\\" + key + "_D1.csv");
  }

void WriteBars(string sym, ENUM_TIMEFRAMES tf, int n, string path)
  {
   MqlRates r[];
   ArraySetAsSeries(r, false);
   int got = CopyRates(sym, tf, 0, n, r);   // oldest first, last row = forming bar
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

void ExportDeals()
  {
   string s = "time,symbol,direction,volume,price,profit,magic\n";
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
         s += StringFormat("%s,%s,%s,%.2f,%s,%.2f,%I64d\n",
                           TimeToString((datetime)HistoryDealGetInteger(tk, DEAL_TIME), TIME_DATE | TIME_MINUTES),
                           HistoryDealGetString(tk, DEAL_SYMBOL), dir, HistoryDealGetDouble(tk, DEAL_VOLUME),
                           DoubleToString(HistoryDealGetDouble(tk, DEAL_PRICE), 5), pnl,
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
                        (ev.importance == CALENDAR_IMPORTANCE_HIGH) ? "HIGH" : "MED", name,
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

   int dg = (int)SymbolInfoInteger(sym, SYMBOL_DIGITS);
   string meta = "id=" + g_reqId + "\n" +
                 "symbol=" + sym + "\n" +
                 "market_key=" + key + "\n" +
                 "created_unix=" + IntegerToString((long)TimeGMT()) + "\n" +
                 "server_time=" + IntegerToString((long)TimeCurrent()) + "\n" +
                 "bid=" + DoubleToString(SymbolInfoDouble(sym, SYMBOL_BID), dg) + "\n" +
                 "ask=" + DoubleToString(SymbolInfoDouble(sym, SYMBOL_ASK), dg) + "\n" +
                 "point=" + DoubleToString(SymbolInfoDouble(sym, SYMBOL_POINT), 10) + "\n" +
                 "digits=" + IntegerToString(dg) + "\n" +
                 "atr=" + DoubleToString(CalcATR(sym, PERIOD_M15, InpATRPeriod), dg + 1) + "\n" +
                 "sl_atr=" + DoubleToString(InpSL_ATR, 2) + "\n" +
                 "tp_atr=" + DoubleToString(InpTP_ATR, 2) + "\n" +
                 "bar_seconds=" + IntegerToString(PeriodSeconds(PERIOD_M15)) + "\n" +
                 "timeout_sec=" + IntegerToString(InpResponseTimeoutSec) + "\n" +
                 "images=" + images + "\n";
   WriteText(g_reqDir + "\\request.txt", meta);

   g_reqStart = TimeLocal();
   PrintFormat("%s: request %s created - asking ChatGPT, Claude and Gemini", sym, g_reqId);
   return true;
  }

//+------------------------------------------------------------------+
string BuildPrompt(string sym)
  {
   int    dg   = (int)SymbolInfoInteger(sym, SYMBOL_DIGITS);
   double bid  = SymbolInfoDouble(sym, SYMBOL_BID);
   double ask  = SymbolInfoDouble(sym, SYMBOL_ASK);
   long   spr  = SymbolInfoInteger(sym, SYMBOL_SPREAD);
   double atr15= CalcATR(sym, PERIOD_M15, InpATRPeriod);
   double atr1h= CalcATR(sym, PERIOD_H1, InpATRPeriod);

   string s = "";
   s += "You are one of THREE independent professional forex/metals analysts. Your vote is combined with two other AIs; ";
   s += "a trade is only opened when at least 2 of 3 agree. Be objective and say HOLD when there is no clear edge.\n\n";
   s += "INSTRUMENT: " + sym + "\n";
   s += "SERVER TIME: " + TimeToString(TimeCurrent(), TIME_DATE | TIME_MINUTES) + "\n";
   s += StringFormat("BID: %s   ASK: %s   SPREAD: %I64d points\n", DoubleToString(bid, dg), DoubleToString(ask, dg), spr);
   s += StringFormat("ATR(%d) M15: %s   ATR(%d) H1: %s\n\n", InpATRPeriod, DoubleToString(atr15, dg), InpATRPeriod, DoubleToString(atr1h, dg));

   s += "ATTACHED: 4 chart screenshots of " + sym + " - 15-minute, 1-hour, 4-hour and Daily (the timeframe is in each file name: M15, H1, H4, D1).\n";
   s += "Do a top-down analysis: D1/H4 for trend and key levels, H1 for structure, M15 for entry timing.\n\n";

   s += "LAST CLOSED CANDLES (time, open, high, low, close):\n";
   for(int i = 0; i < 4; i++)
      s += CandlesText(sym, g_tfs[i], g_tfName[i], InpCandlesInPrompt);
   s += "\n";

   s += "OPEN POSITIONS ON " + sym + ":\n" + PositionsText(sym) + "\n";
   s += "PENDING ORDERS ON " + sym + ":\n" + OrdersText(sym) + "\n";
   s += "RECENT CLOSED TRADES ON " + sym + " (last " + IntegerToString(InpHistoryDays) + " days):\n" + HistoryText(sym) + "\n";

   if(InpIncludeNews)
      s += "ECONOMIC CALENDAR (" + SymbolInfoString(sym, SYMBOL_CURRENCY_BASE) + "/" +
           SymbolInfoString(sym, SYMBOL_CURRENCY_PROFIT) + ", server time, medium+high impact):\n" + NewsText(sym) + "\n";

   s += "If a position is already open, BUY/SELL in the same direction means keep it; the opposite direction means close it and reverse.\n\n";
   s += "Give a short analysis (max 8 lines), then END your answer with EXACTLY these lines and nothing after them:\n";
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
      s += StringFormat("  %s  O %s  H %s  L %s  C %s\n",
                        TimeToString(r[i].time, TIME_DATE | TIME_MINUTES),
                        DoubleToString(r[i].open, dg), DoubleToString(r[i].high, dg),
                        DoubleToString(r[i].low, dg), DoubleToString(r[i].close, dg));
   return s;
  }

string PositionsText(string sym)
  {
   int dg = (int)SymbolInfoInteger(sym, SYMBOL_DIGITS);
   string s = "";
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong tk = PositionGetTicket(i);
      if(tk == 0 || PositionGetString(POSITION_SYMBOL) != sym)
         continue;
      string dir = (PositionGetInteger(POSITION_TYPE) == POSITION_TYPE_BUY) ? "BUY" : "SELL";
      s += StringFormat("  #%I64u %s %.2f lots @ %s  SL %s  TP %s  profit %.2f %s  opened %s%s\n",
                        tk, dir, PositionGetDouble(POSITION_VOLUME),
                        DoubleToString(PositionGetDouble(POSITION_PRICE_OPEN), dg),
                        DoubleToString(PositionGetDouble(POSITION_SL), dg),
                        DoubleToString(PositionGetDouble(POSITION_TP), dg),
                        PositionGetDouble(POSITION_PROFIT), AccountInfoString(ACCOUNT_CURRENCY),
                        TimeToString((datetime)PositionGetInteger(POSITION_TIME), TIME_DATE | TIME_MINUTES),
                        ((ulong)PositionGetInteger(POSITION_MAGIC) == InpMagic) ? "  [this EA]" : "  [manual/other]");
     }
   return s == "" ? "  none\n" : s;
  }

string OrdersText(string sym)
  {
   int dg = (int)SymbolInfoInteger(sym, SYMBOL_DIGITS);
   string s = "";
   for(int i = OrdersTotal() - 1; i >= 0; i--)
     {
      ulong tk = OrderGetTicket(i);
      if(tk == 0 || OrderGetString(ORDER_SYMBOL) != sym)
         continue;
      string type = StringSubstr(EnumToString((ENUM_ORDER_TYPE)OrderGetInteger(ORDER_TYPE)), 11);
      s += StringFormat("  #%I64u %s %.2f lots @ %s  SL %s  TP %s\n", tk, type,
                        OrderGetDouble(ORDER_VOLUME_CURRENT),
                        DoubleToString(OrderGetDouble(ORDER_PRICE_OPEN), dg),
                        DoubleToString(OrderGetDouble(ORDER_SL), dg),
                        DoubleToString(OrderGetDouble(ORDER_TP), dg));
     }
   return s == "" ? "  none\n" : s;
  }

string HistoryText(string sym)
  {
   if(!HistorySelect(TimeCurrent() - InpHistoryDays * 86400, TimeCurrent() + 60))
      return "  (history unavailable)\n";
   int dg = (int)SymbolInfoInteger(sym, SYMBOL_DIGITS);
   string s = "";
   int    count = 0, wins = 0;
   double total = 0;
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
      total += pnl;
      if(pnl > 0) wins++;
      count++;
      s += StringFormat("  %s  %s %.2f lots closed @ %s  result %.2f%s\n",
                        TimeToString((datetime)HistoryDealGetInteger(tk, DEAL_TIME), TIME_DATE | TIME_MINUTES),
                        dir, HistoryDealGetDouble(tk, DEAL_VOLUME),
                        DoubleToString(HistoryDealGetDouble(tk, DEAL_PRICE), dg), pnl,
                        ((ulong)HistoryDealGetInteger(tk, DEAL_MAGIC) == InpMagic) ? " [this EA]" : "");
     }
   if(count == 0)
      return "  none\n";
   s += StringFormat("  Summary: %d trades, %d wins, net %.2f %s\n", count, wins, total, AccountInfoString(ACCOUNT_CURRENCY));
   return s;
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
      if(co.currency != base && co.currency != quote)
         continue;
      if(ev.importance < CALENDAR_IMPORTANCE_MODERATE)
         continue;
      string imp = (ev.importance == CALENDAR_IMPORTANCE_HIGH) ? "HIGH" : "MED";
      string act = vals[i].HasActualValue()   ? DoubleToString(vals[i].GetActualValue(), 2)   : "-";
      string fc  = vals[i].HasForecastValue() ? DoubleToString(vals[i].GetForecastValue(), 2) : "-";
      string pr  = vals[i].HasPreviousValue() ? DoubleToString(vals[i].GetPreviousValue(), 2) : "-";
      s += StringFormat("  %s  %s  [%s]  %s   actual %s | forecast %s | previous %s%s\n",
                        TimeToString(vals[i].time, TIME_DATE | TIME_MINUTES), co.currency, imp, ev.name,
                        act, fc, pr, (vals[i].time > now) ? "  (UPCOMING)" : "");
      lines++;
     }
   return s == "" ? "  no medium/high impact events\n" : s;
  }

bool HighImpactNewsNear(string sym)
  {
   string base  = SymbolInfoString(sym, SYMBOL_CURRENCY_BASE);
   string quote = SymbolInfoString(sym, SYMBOL_CURRENCY_PROFIT);
   datetime now = TimeCurrent();
   MqlCalendarValue vals[];
   int n = CalendarValueHistory(vals, now - InpNewsBlockMinutes * 60, now + InpNewsBlockMinutes * 60);
   for(int i = 0; i < n; i++)
     {
      MqlCalendarEvent ev;
      MqlCalendarCountry co;
      if(!CalendarEventById(vals[i].event_id, ev) || !CalendarCountryById(ev.country_id, co))
         continue;
      if((co.currency == base || co.currency == quote) && ev.importance == CALENDAR_IMPORTANCE_HIGH)
        {
         PrintFormat("News filter %s: %s %s at %s", sym, co.currency, ev.name, TimeToString(vals[i].time));
         return true;
        }
     }
   return false;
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
   int    dir = 0;
   double sl = 0, tp = 0, mult = 1.0;
   string reason = "", summary = "";
   int    buys = 0, sells = 0;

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
         dir  = (dec == "BUY") ? 1 : (dec == "SELL" ? -1 : 0);
         if(np > 1) sl   = StringToDouble(parts[1]);
         if(np > 2) tp   = StringToDouble(parts[2]);
         if(np > 3) mult = StringToDouble(parts[3]);
         if(np > 4) reason = parts[4];
         continue;
        }
      if(np < 4)
         continue;
      summary += StringFormat("%s=%s(%s) ", name, dec, parts[1]);
      if(dec == "BUY")  buys++;
      if(dec == "SELL") sells++;
     }

   //--- fallback (old bridge): plain 2-of-3 majority
   if(!haveDecision)
     {
      if(buys >= 2 && buys > sells)        dir = 1;
      else if(sells >= 2 && sells > buys)  dir = -1;
      reason = "plain majority";
     }

   string verdict = (dir > 0) ? "BUY" : (dir < 0 ? "SELL" : "NO TRADE");
   string msg = StringFormat("%s | %s -> %s  (risk x%.2f) %s", sym, summary, verdict, mult, reason);
   Print(msg);
   g_lastMsg = msg;
   WriteText(g_reqDir + "\\decision.txt", msg);

   if(dir != 0)
      ExecuteDecision(sym, dir, sl, tp, mult);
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
            PrintFormat("[DRY RUN] would close #%I64u (opposite decision)", tk);
         else if(!trade.PositionClose(tk))
            PrintFormat("Close #%I64u failed: %d %s", tk, trade.ResultRetcode(), trade.ResultRetcodeDescription());
         else
            PrintFormat("Closed #%I64u on opposite decision", tk);
        }
     }

   if(same >= InpMaxPositions)
     {
      PrintFormat("%s: already holding max positions in this direction - keeping them.", sym);
      return;
     }
   if(InpNewsFilter && HighImpactNewsNear(sym))
     {
      PrintFormat("%s: entry skipped - high-impact news window.", sym);
      return;
     }

   double atr    = CalcATR(sym, PERIOD_M15, InpATRPeriod);
   double spread = SymbolInfoDouble(sym, SYMBOL_ASK) - SymbolInfoDouble(sym, SYMBOL_BID);
   if(InpMaxSpreadATR > 0 && atr > 0 && spread > atr * InpMaxSpreadATR)
     {
      PrintFormat("%s: entry skipped - spread %s > %.2f x ATR", sym, DoubleToString(spread, dg), InpMaxSpreadATR);
      return;
     }
   if(atr <= 0)
     {
      PrintFormat("%s: entry skipped - no ATR data yet", sym);
      return;
     }

   double price = (dir > 0) ? SymbolInfoDouble(sym, SYMBOL_ASK) : SymbolInfoDouble(sym, SYMBOL_BID);
   double minD  = (SymbolInfoInteger(sym, SYMBOL_TRADE_STOPS_LEVEL) + SymbolInfoInteger(sym, SYMBOL_SPREAD) + 5) * point;

   double sl = (dir > 0) ? price - atr * InpSL_ATR : price + atr * InpSL_ATR;
   double tp = (dir > 0) ? price + atr * InpTP_ATR : price - atr * InpTP_ATR;
   if(InpUseAISLTP)
     {
      bool slOk = aiSL > 0 && ((dir > 0 && aiSL < price - minD) || (dir < 0 && aiSL > price + minD));
      bool tpOk = aiTP > 0 && ((dir > 0 && aiTP > price + minD) || (dir < 0 && aiTP < price - minD));
      if(slOk) sl = aiSL;
      if(tpOk) tp = aiTP;
     }
   if(MathAbs(price - sl) < minD) sl = (dir > 0) ? price - minD : price + minD;
   if(MathAbs(tp - price) < minD) tp = (dir > 0) ? price + minD : price - minD;
   sl = NormalizeDouble(sl, dg);
   tp = NormalizeDouble(tp, dg);

   double m = 1.0;
   if(InpUseRiskMult && mult > 0)
      m = MathMax(0.1, MathMin(mult, InpMaxRiskMult));
   double lots = CalcLots(sym, MathAbs(price - sl), m);
   string cmt  = "AI3 " + (dir > 0 ? "BUY" : "SELL");

   if(InpDryRun)
     {
      PrintFormat("[DRY RUN] %s %s %.2f lots @ %s SL %s TP %s (risk x%.2f)", sym, cmt, lots,
                  DoubleToString(price, dg), DoubleToString(sl, dg), DoubleToString(tp, dg), m);
      return;
     }
   bool ok = (dir > 0) ? trade.Buy(lots, sym, 0, sl, tp, cmt) : trade.Sell(lots, sym, 0, sl, tp, cmt);
   if(ok && (trade.ResultRetcode() == TRADE_RETCODE_DONE || trade.ResultRetcode() == TRADE_RETCODE_PLACED))
      PrintFormat("%s: opened %s %.2f lots SL %s TP %s", sym, cmt, lots, DoubleToString(sl, dg), DoubleToString(tp, dg));
   else
      PrintFormat("%s: order failed: %d %s", sym, trade.ResultRetcode(), trade.ResultRetcodeDescription());
  }

double CalcLots(string sym, double slDist, double mult)
  {
   double minL = SymbolInfoDouble(sym, SYMBOL_VOLUME_MIN);
   double maxL = SymbolInfoDouble(sym, SYMBOL_VOLUME_MAX);
   double step = SymbolInfoDouble(sym, SYMBOL_VOLUME_STEP);
   double lots = InpLots;
   if(InpUseRiskPercent && slDist > 0)
     {
      double tickVal  = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_VALUE);
      double tickSize = SymbolInfoDouble(sym, SYMBOL_TRADE_TICK_SIZE);
      double risk     = AccountInfoDouble(ACCOUNT_BALANCE) * InpRiskPercent / 100.0;
      if(tickVal > 0 && tickSize > 0)
         lots = risk / ((slDist / tickSize) * tickVal);
     }
   lots *= mult;
   if(step > 0)
      lots = MathFloor(lots / step) * step;
   lots = MathMax(minL, MathMin(maxL, lots));
   return NormalizeDouble(lots, 2);
  }

//--- ATR = simple average of true range (same as MT5's ATR), no indicator handles needed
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
   string board = ReadText(InpBridgeFolder + "\\control\\scoreboard.txt");
   Comment("AI TriVote EA v2  |  ", (InpDryRun ? "DRY RUN" : "LIVE"), "\nWatchlist: ", wl, "\n", msg,
           "\nLast: ", g_lastMsg, "\n\n", board);
  }
//+------------------------------------------------------------------+
