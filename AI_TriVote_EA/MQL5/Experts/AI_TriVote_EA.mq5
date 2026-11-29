//+------------------------------------------------------------------+
//|                                              AI_TriVote_EA.mq5   |
//|  Sends M15 / H1 / H4 / D1 chart screenshots + positions + trade   |
//|  history + economic news to ChatGPT, Claude and Gemini (through   |
//|  the ai_bridge.py browser bridge - no API keys) and trades on a   |
//|  2-of-3 majority vote.                                            |
//+------------------------------------------------------------------+
#property copyright "AI TriVote EA"
#property version   "1.00"
#property description "Majority-vote EA: ChatGPT + Claude + Gemini via browser bridge (no API)."

#include <Trade\Trade.mqh>

//--- Bridge
input group "=== AI Bridge ==="
input string          InpBridgeFolder       = "AIBridge";   // Sub-folder inside MQL5\Files
input ENUM_TIMEFRAMES InpTriggerTF          = PERIOD_M15;   // Ask the AIs on every new bar of
input bool            InpAnalyseOnStart     = true;         // Ask immediately when EA starts
input int             InpResponseTimeoutSec = 420;          // Max seconds to wait for votes
input int             InpMinVotes           = 2;            // Votes needed to trade (of 3)
input int             InpShotWidth          = 1600;         // Screenshot width (px)
input int             InpShotHeight         = 900;          // Screenshot height (px)
input string          InpChartTemplate      = "";           // Optional template for screenshot charts (e.g. "ai.tpl")
input int             InpCandlesInPrompt    = 6;            // Last N closed candles per TF written as numbers

//--- Trading
input group "=== Trading ==="
input bool            InpDryRun             = true;         // true = only log decisions, never trade (set false to go live)
input double          InpLots               = 0.01;         // Fixed lot size
input bool            InpUseRiskPercent     = false;        // Size by % risk instead of fixed lots
input double          InpRiskPercent        = 1.0;          // % of balance risked per trade
input int             InpATRPeriod          = 14;           // ATR period (M15) for default SL/TP
input double          InpSL_ATR             = 1.5;          // SL = ATR x this
input double          InpTP_ATR             = 3.0;          // TP = ATR x this
input bool            InpUseAISLTP          = true;         // Use average SL/TP of agreeing AIs when valid
input int             InpMaxPositions       = 1;            // Max open positions (this EA, this symbol)
input bool            InpCloseOnOpposite    = true;         // Majority opposite -> close open positions
input int             InpMaxSpreadPoints    = 50;           // Skip entry if spread is wider (0 = off)
input ulong           InpMagic              = 20261129;     // Magic number
input int             InpSlippagePoints     = 20;           // Max slippage (points)

//--- News
input group "=== News (MT5 economic calendar) ==="
input bool            InpIncludeNews        = true;         // Send news to the AIs
input int             InpNewsBackHours      = 12;           // Include events from the last N hours
input int             InpNewsAheadHours     = 24;           // Include events in the next N hours
input bool            InpNewsFilter         = true;         // Block NEW entries around high-impact news
input int             InpNewsBlockMinutes   = 30;           // Minutes before/after high-impact news

//--- History
input group "=== Trade history ==="
input int             InpHistoryDays        = 7;            // Look back N days
input int             InpMaxHistoryTrades   = 10;           // Max closed trades in the prompt

//--- Globals
CTrade           trade;
ENUM_TIMEFRAMES  g_tfs[4]   = {PERIOD_M15, PERIOD_H1, PERIOD_H4, PERIOD_D1};
string           g_tfName[4]= {"M15", "H1", "H4", "D1"};
long             g_chart[4];
int              g_atrM15   = INVALID_HANDLE;
int              g_atrH1    = INVALID_HANDLE;

int              g_stage    = 0;     // 0 idle, 1 shots written (flag pending), 2 waiting for votes
string           g_reqId    = "";
string           g_reqDir   = "";
datetime         g_reqStart = 0;
datetime         g_lastBar  = 0;
datetime         g_initTime = 0;
bool             g_firstDone= false;

//+------------------------------------------------------------------+
int OnInit()
  {
   if(MQLInfoInteger(MQL_TESTER))
     {
      Print("AI_TriVote_EA works on live/demo charts only (needs chart screenshots, calendar and the browser bridge).");
      return(INIT_FAILED);
     }

   trade.SetExpertMagicNumber(InpMagic);
   trade.SetDeviationInPoints(InpSlippagePoints);
   trade.SetTypeFillingBySymbol(_Symbol);

   g_atrM15 = iATR(_Symbol, PERIOD_M15, InpATRPeriod);
   g_atrH1  = iATR(_Symbol, PERIOD_H1,  InpATRPeriod);
   if(g_atrM15 == INVALID_HANDLE || g_atrH1 == INVALID_HANDLE)
     {
      Print("Failed to create ATR handles");
      return(INIT_FAILED);
     }

   //--- open one hidden-ish helper chart per timeframe for screenshots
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
   //--- bring the EA chart back to front
   ChartSetInteger(ChartID(), CHART_BRING_TO_TOP, true);

   g_initTime = TimeLocal();
   g_lastBar  = iTime(_Symbol, InpTriggerTF, 0);
   g_firstDone= !InpAnalyseOnStart;
   EventSetTimer(1);
   PrintFormat("AI_TriVote_EA started on %s. Bridge folder: MQL5\\Files\\%s", _Symbol, InpBridgeFolder);
   return(INIT_SUCCEEDED);
  }

//+------------------------------------------------------------------+
void OnDeinit(const int reason)
  {
   EventKillTimer();
   for(int i = 0; i < 4; i++)
      if(g_chart[i] != 0)
         ChartClose(g_chart[i]);
   IndicatorRelease(g_atrM15);
   IndicatorRelease(g_atrH1);
   Comment("");
  }

//+------------------------------------------------------------------+
void OnTick() { }

//+------------------------------------------------------------------+
void OnTimer()
  {
   //--- give helper charts a few seconds to load history at start-up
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
         StartRequest();
        }
      ShowStatus("Idle - waiting for next " + EnumToString(InpTriggerTF) + " bar");
      return;
     }

   if(g_stage == 1)
     {
      //--- screenshots are on disk: tell the bridge the request is complete
      if(TimeLocal() - g_reqStart >= 2)
        {
         WriteText(g_reqDir + "\\ready.flag", "ready");
         g_stage = 2;
        }
      return;
     }

   if(g_stage == 2)
     {
      int waited = (int)(TimeLocal() - g_reqStart);
      ShowStatus(StringFormat("Waiting for AI votes... %ds / %ds  (request %s)", waited, InpResponseTimeoutSec, g_reqId));

      if(FileIsExist(g_reqDir + "\\response.txt"))
        {
         ProcessResponse();
         g_stage = 0;
         return;
        }
      if(waited > InpResponseTimeoutSec)
        {
         WriteText(g_reqDir + "\\expired.flag", "expired");
         PrintFormat("Request %s timed out - no votes received. Is ai_bridge.py running?", g_reqId);
         g_stage = 0;
        }
     }
  }

//+------------------------------------------------------------------+
//| Build a new request: screenshots + prompt                        |
//+------------------------------------------------------------------+
void StartRequest()
  {
   MqlDateTime t;
   TimeToStruct(TimeLocal(), t);
   g_reqId  = StringFormat("%04d%02d%02d_%02d%02d%02d_%s", t.year, t.mon, t.day, t.hour, t.min, t.sec, _Symbol);
   g_reqDir = InpBridgeFolder + "\\" + g_reqId;

   //--- prompt first (also creates the folder)
   string prompt = BuildPrompt();
   if(!WriteText(g_reqDir + "\\prompt.txt", prompt))
     {
      Print("Could not write prompt file");
      return;
     }

   string images = "";
   for(int i = 0; i < 4; i++)
     {
      ChartNavigate(g_chart[i], CHART_END, 0);
      ChartRedraw(g_chart[i]);
      string file = g_reqDir + "\\" + IntegerToString(i + 1) + "_" + _Symbol + "_" + g_tfName[i] + ".png";
      if(!ChartScreenShot(g_chart[i], file, InpShotWidth, InpShotHeight, ALIGN_RIGHT))
         PrintFormat("Screenshot failed for %s (%d)", g_tfName[i], GetLastError());
      else
         images += (images == "" ? "" : ",") + IntegerToString(i + 1) + "_" + _Symbol + "_" + g_tfName[i] + ".png";
     }

   string meta = "id=" + g_reqId + "\n" +
                 "symbol=" + _Symbol + "\n" +
                 "created_unix=" + IntegerToString((long)TimeGMT()) + "\n" +
                 "timeout_sec=" + IntegerToString(InpResponseTimeoutSec) + "\n" +
                 "images=" + images + "\n";
   WriteText(g_reqDir + "\\request.txt", meta);

   g_reqStart = TimeLocal();
   g_stage    = 1;
   PrintFormat("Request %s created - sending charts to ChatGPT, Claude and Gemini", g_reqId);
  }

//+------------------------------------------------------------------+
string BuildPrompt()
  {
   int    dg   = _Digits;
   double bid  = SymbolInfoDouble(_Symbol, SYMBOL_BID);
   double ask  = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
   long   spr  = SymbolInfoInteger(_Symbol, SYMBOL_SPREAD);
   double atr15= GetATR(g_atrM15);
   double atr1h= GetATR(g_atrH1);

   string s = "";
   s += "You are one of THREE independent professional forex analysts. Your vote is combined with two other AIs; ";
   s += "a trade is only opened when at least 2 of 3 agree. Be objective and say HOLD when there is no clear edge.\n\n";
   s += "INSTRUMENT: " + _Symbol + "\n";
   s += "SERVER TIME: " + TimeToString(TimeCurrent(), TIME_DATE | TIME_MINUTES) + "\n";
   s += StringFormat("BID: %s   ASK: %s   SPREAD: %I64d points\n", DoubleToString(bid, dg), DoubleToString(ask, dg), spr);
   s += StringFormat("ATR(%d) M15: %s   ATR(%d) H1: %s\n\n", InpATRPeriod, DoubleToString(atr15, dg), InpATRPeriod, DoubleToString(atr1h, dg));

   s += "ATTACHED: 4 chart screenshots of " + _Symbol + " - 15-minute, 1-hour, 4-hour and Daily (the timeframe is in each file name: M15, H1, H4, D1).\n";
   s += "Do a top-down analysis: D1/H4 for trend and key levels, H1 for structure, M15 for entry timing.\n\n";

   s += "LAST CLOSED CANDLES (time, open, high, low, close):\n";
   for(int i = 0; i < 4; i++)
      s += CandlesText(g_tfs[i], g_tfName[i], InpCandlesInPrompt);
   s += "\n";

   s += "OPEN POSITIONS ON " + _Symbol + ":\n" + PositionsText() + "\n";
   s += "PENDING ORDERS ON " + _Symbol + ":\n" + OrdersText() + "\n";
   s += "RECENT CLOSED TRADES ON " + _Symbol + " (last " + IntegerToString(InpHistoryDays) + " days):\n" + HistoryText() + "\n";

   if(InpIncludeNews)
      s += "ECONOMIC CALENDAR (" + SymbolInfoString(_Symbol, SYMBOL_CURRENCY_BASE) + "/" +
           SymbolInfoString(_Symbol, SYMBOL_CURRENCY_PROFIT) + ", server time, medium+high impact):\n" + NewsText() + "\n";

   s += "If a position is already open, BUY/SELL in the same direction means keep it; the opposite direction means close it and reverse.\n\n";
   s += "Give a short analysis (max 8 lines), then END your answer with EXACTLY these 4 lines and nothing after them:\n";
   s += "DECISION: BUY or SELL or HOLD\n";
   s += "CONFIDENCE: number 0-100\n";
   s += "STOP_LOSS: price (or 0)\n";
   s += "TAKE_PROFIT: price (or 0)\n";
   return s;
  }

//+------------------------------------------------------------------+
string CandlesText(ENUM_TIMEFRAMES tf, string name, int n)
  {
   MqlRates r[];
   ArraySetAsSeries(r, true);
   int got = CopyRates(_Symbol, tf, 1, n, r);
   if(got <= 0)
      return name + ": (no data)\n";
   string s = name + ":\n";
   for(int i = got - 1; i >= 0; i--)
      s += StringFormat("  %s  O %s  H %s  L %s  C %s\n",
                        TimeToString(r[i].time, TIME_DATE | TIME_MINUTES),
                        DoubleToString(r[i].open, _Digits), DoubleToString(r[i].high, _Digits),
                        DoubleToString(r[i].low, _Digits), DoubleToString(r[i].close, _Digits));
   return s;
  }

//+------------------------------------------------------------------+
string PositionsText()
  {
   string s = "";
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong tk = PositionGetTicket(i);
      if(tk == 0 || PositionGetString(POSITION_SYMBOL) != _Symbol)
         continue;
      string dir = (PositionGetInteger(POSITION_TYPE) == POSITION_TYPE_BUY) ? "BUY" : "SELL";
      s += StringFormat("  #%I64u %s %.2f lots @ %s  SL %s  TP %s  profit %.2f %s  opened %s%s\n",
                        tk, dir, PositionGetDouble(POSITION_VOLUME),
                        DoubleToString(PositionGetDouble(POSITION_PRICE_OPEN), _Digits),
                        DoubleToString(PositionGetDouble(POSITION_SL), _Digits),
                        DoubleToString(PositionGetDouble(POSITION_TP), _Digits),
                        PositionGetDouble(POSITION_PROFIT), AccountInfoString(ACCOUNT_CURRENCY),
                        TimeToString((datetime)PositionGetInteger(POSITION_TIME), TIME_DATE | TIME_MINUTES),
                        ((ulong)PositionGetInteger(POSITION_MAGIC) == InpMagic) ? "  [this EA]" : "  [manual/other]");
     }
   return s == "" ? "  none\n" : s;
  }

//+------------------------------------------------------------------+
string OrdersText()
  {
   string s = "";
   for(int i = OrdersTotal() - 1; i >= 0; i--)
     {
      ulong tk = OrderGetTicket(i);
      if(tk == 0 || OrderGetString(ORDER_SYMBOL) != _Symbol)
         continue;
      string type = StringSubstr(EnumToString((ENUM_ORDER_TYPE)OrderGetInteger(ORDER_TYPE)), 11);
      s += StringFormat("  #%I64u %s %.2f lots @ %s  SL %s  TP %s\n", tk, type,
                        OrderGetDouble(ORDER_VOLUME_CURRENT),
                        DoubleToString(OrderGetDouble(ORDER_PRICE_OPEN), _Digits),
                        DoubleToString(OrderGetDouble(ORDER_SL), _Digits),
                        DoubleToString(OrderGetDouble(ORDER_TP), _Digits));
     }
   return s == "" ? "  none\n" : s;
  }

//+------------------------------------------------------------------+
string HistoryText()
  {
   if(!HistorySelect(TimeCurrent() - InpHistoryDays * 86400, TimeCurrent() + 60))
      return "  (history unavailable)\n";
   string s = "";
   int    count = 0;
   double total = 0;
   int    wins  = 0;
   for(int i = HistoryDealsTotal() - 1; i >= 0 && count < InpMaxHistoryTrades; i--)
     {
      ulong tk = HistoryDealGetTicket(i);
      if(tk == 0 || HistoryDealGetString(tk, DEAL_SYMBOL) != _Symbol)
         continue;
      long entry = HistoryDealGetInteger(tk, DEAL_ENTRY);
      if(entry != DEAL_ENTRY_OUT && entry != DEAL_ENTRY_OUT_BY)
         continue;
      //--- a closing SELL deal closes a BUY position and vice versa
      string dir = (HistoryDealGetInteger(tk, DEAL_TYPE) == DEAL_TYPE_SELL) ? "BUY" : "SELL";
      double pnl = HistoryDealGetDouble(tk, DEAL_PROFIT) + HistoryDealGetDouble(tk, DEAL_SWAP) + HistoryDealGetDouble(tk, DEAL_COMMISSION);
      total += pnl;
      if(pnl > 0) wins++;
      count++;
      s += StringFormat("  %s  %s %.2f lots closed @ %s  result %.2f%s\n",
                        TimeToString((datetime)HistoryDealGetInteger(tk, DEAL_TIME), TIME_DATE | TIME_MINUTES),
                        dir, HistoryDealGetDouble(tk, DEAL_VOLUME),
                        DoubleToString(HistoryDealGetDouble(tk, DEAL_PRICE), _Digits), pnl,
                        ((ulong)HistoryDealGetInteger(tk, DEAL_MAGIC) == InpMagic) ? " [this EA]" : "");
     }
   if(count == 0)
      return "  none\n";
   s += StringFormat("  Summary: %d trades, %d wins, net %.2f %s\n", count, wins, total, AccountInfoString(ACCOUNT_CURRENCY));
   return s;
  }

//+------------------------------------------------------------------+
string NewsText()
  {
   string base  = SymbolInfoString(_Symbol, SYMBOL_CURRENCY_BASE);
   string quote = SymbolInfoString(_Symbol, SYMBOL_CURRENCY_PROFIT);
   datetime now = TimeCurrent();
   MqlCalendarValue vals[];
   int n = CalendarValueHistory(vals, now - InpNewsBackHours * 3600, now + InpNewsAheadHours * 3600);
   if(n <= 0)
      return "  (no calendar data - enable the Calendar in MT5 or check connection)\n";

   string s = "";
   int    lines = 0;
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

//+------------------------------------------------------------------+
bool HighImpactNewsNear()
  {
   string base  = SymbolInfoString(_Symbol, SYMBOL_CURRENCY_BASE);
   string quote = SymbolInfoString(_Symbol, SYMBOL_CURRENCY_PROFIT);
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
         PrintFormat("News filter: %s %s at %s", co.currency, ev.name, TimeToString(vals[i].time));
         return true;
        }
     }
   return false;
  }

//+------------------------------------------------------------------+
//| Read votes and act                                               |
//+------------------------------------------------------------------+
void ProcessResponse()
  {
   string txt = ReadText(g_reqDir + "\\response.txt");
   string lines[];
   int n = StringSplit(txt, '\n', lines);

   int    buys = 0, sells = 0, holds = 0, errors = 0;
   double buySL = 0, buyTP = 0, sellSL = 0, sellTP = 0;
   int    buySLn = 0, buyTPn = 0, sellSLn = 0, sellTPn = 0;
   string summary = "";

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
      if(StringSplit(StringSubstr(ln, eq + 1), '|', parts) < 4)
         continue;
      string dec = parts[0];
      StringToUpper(dec);
      double sl = StringToDouble(parts[2]);
      double tp = StringToDouble(parts[3]);
      summary += StringFormat("%s=%s(%s) ", name, dec, parts[1]);

      if(dec == "BUY")
        {
         buys++;
         if(sl > 0) { buySL += sl; buySLn++; }
         if(tp > 0) { buyTP += tp; buyTPn++; }
        }
      else if(dec == "SELL")
        {
         sells++;
         if(sl > 0) { sellSL += sl; sellSLn++; }
         if(tp > 0) { sellTP += tp; sellTPn++; }
        }
      else if(dec == "HOLD")
         holds++;
      else
         errors++;
     }

   string verdict = "NO MAJORITY";
   int    dir     = 0;
   if(buys >= InpMinVotes && buys > sells)        { verdict = "BUY";  dir = 1;  }
   else if(sells >= InpMinVotes && sells > buys)  { verdict = "SELL"; dir = -1; }

   string msg = StringFormat("Votes %s | BUY %d SELL %d HOLD %d ERR %d -> %s", summary, buys, sells, holds, errors, verdict);
   Print(msg);
   WriteText(g_reqDir + "\\decision.txt", msg);
   ShowStatus(msg);

   if(dir == 0)
      return;

   double aiSL = 0, aiTP = 0;
   if(dir > 0) { aiSL = buySLn ? buySL / buySLn : 0;   aiTP = buyTPn ? buyTP / buyTPn : 0; }
   else        { aiSL = sellSLn ? sellSL / sellSLn : 0; aiTP = sellTPn ? sellTP / sellTPn : 0; }

   ExecuteDecision(dir, aiSL, aiTP);
  }

//+------------------------------------------------------------------+
void ExecuteDecision(int dir, double aiSL, double aiTP)
  {
   //--- close opposite positions
   int same = 0;
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong tk = PositionGetTicket(i);
      if(tk == 0 || PositionGetString(POSITION_SYMBOL) != _Symbol || (ulong)PositionGetInteger(POSITION_MAGIC) != InpMagic)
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
            PrintFormat("[DRY RUN] would close #%I64u (opposite majority)", tk);
         else if(!trade.PositionClose(tk))
            PrintFormat("Close #%I64u failed: %d %s", tk, trade.ResultRetcode(), trade.ResultRetcodeDescription());
         else
            PrintFormat("Closed #%I64u on opposite majority", tk);
        }
     }

   if(same >= InpMaxPositions)
     {
      Print("Already holding max positions in this direction - keeping them.");
      return;
     }
   if(InpNewsFilter && HighImpactNewsNear())
     {
      Print("Entry skipped: high-impact news window.");
      return;
     }
   long spread = SymbolInfoInteger(_Symbol, SYMBOL_SPREAD);
   if(InpMaxSpreadPoints > 0 && spread > InpMaxSpreadPoints)
     {
      PrintFormat("Entry skipped: spread %I64d > %d", spread, InpMaxSpreadPoints);
      return;
     }

   double price = (dir > 0) ? SymbolInfoDouble(_Symbol, SYMBOL_ASK) : SymbolInfoDouble(_Symbol, SYMBOL_BID);
   double atr   = GetATR(g_atrM15);
   double minD  = (SymbolInfoInteger(_Symbol, SYMBOL_TRADE_STOPS_LEVEL) + spread + 5) * _Point;

   double sl = (dir > 0) ? price - atr * InpSL_ATR : price + atr * InpSL_ATR;
   double tp = (dir > 0) ? price + atr * InpTP_ATR : price - atr * InpTP_ATR;

   if(InpUseAISLTP)
     {
      bool slOk = aiSL > 0 && ((dir > 0 && aiSL < price - minD) || (dir < 0 && aiSL > price + minD));
      bool tpOk = aiTP > 0 && ((dir > 0 && aiTP > price + minD) || (dir < 0 && aiTP < price - minD));
      if(slOk) sl = aiSL;
      if(tpOk) tp = aiTP;
     }
   //--- enforce min stop distance
   if(MathAbs(price - sl) < minD) sl = (dir > 0) ? price - minD : price + minD;
   if(MathAbs(tp - price) < minD) tp = (dir > 0) ? price + minD : price - minD;
   sl = NormalizeDouble(sl, _Digits);
   tp = NormalizeDouble(tp, _Digits);

   double lots = CalcLots(MathAbs(price - sl));
   string cmt  = "AI3 " + (dir > 0 ? "BUY" : "SELL");

   if(InpDryRun)
     {
      PrintFormat("[DRY RUN] %s %.2f lots @ %s SL %s TP %s", cmt, lots, DoubleToString(price, _Digits),
                  DoubleToString(sl, _Digits), DoubleToString(tp, _Digits));
      return;
     }

   bool ok = (dir > 0) ? trade.Buy(lots, _Symbol, 0, sl, tp, cmt) : trade.Sell(lots, _Symbol, 0, sl, tp, cmt);
   if(ok && (trade.ResultRetcode() == TRADE_RETCODE_DONE || trade.ResultRetcode() == TRADE_RETCODE_PLACED))
      PrintFormat("Opened %s %.2f lots SL %s TP %s", cmt, lots, DoubleToString(sl, _Digits), DoubleToString(tp, _Digits));
   else
      PrintFormat("Order failed: %d %s", trade.ResultRetcode(), trade.ResultRetcodeDescription());
  }

//+------------------------------------------------------------------+
double CalcLots(double slDist)
  {
   double minL = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MIN);
   double maxL = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MAX);
   double step = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_STEP);
   double lots = InpLots;

   if(InpUseRiskPercent && slDist > 0)
     {
      double tickVal  = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_VALUE);
      double tickSize = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
      double risk     = AccountInfoDouble(ACCOUNT_BALANCE) * InpRiskPercent / 100.0;
      if(tickVal > 0 && tickSize > 0)
         lots = risk / ((slDist / tickSize) * tickVal);
     }
   if(step > 0)
      lots = MathFloor(lots / step) * step;
   lots = MathMax(minL, MathMin(maxL, lots));
   return NormalizeDouble(lots, 2);
  }

//+------------------------------------------------------------------+
double GetATR(int handle)
  {
   double b[];
   if(CopyBuffer(handle, 0, 1, 1, b) != 1)
      return 0;
   return b[0];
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

//+------------------------------------------------------------------+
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

//+------------------------------------------------------------------+
void ShowStatus(string msg)
  {
   Comment("AI TriVote EA  |  ", _Symbol, "  |  ", (InpDryRun ? "DRY RUN" : "LIVE"), "\n", msg);
  }
//+------------------------------------------------------------------+
