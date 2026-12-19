//+------------------------------------------------------------------+
//| XAUUSD AI Signal Bot - MT5                                       |
//| Signal-only Expert Advisor. Does NOT place or manage trades.     |
//+------------------------------------------------------------------+
#property strict
#property version   "1.00"
#property description "M15 EMA/RSI/MACD signal analyzer with ATR-based levels and MT5 push alerts."

input ENUM_TIMEFRAMES InpTimeframe = PERIOD_M15;
input int InpFastEMA = 20;
input int InpSlowEMA = 50;
input int InpRSIPeriod = 14;
input int InpATRPeriod = 14;
input double InpATRMultiplier = 1.5;
input double InpTP1_R = 1.0;
input double InpTP2_R = 2.0;
input double InpTP3_R = 3.0;
input bool InpPushNotification = true;
input bool InpPopupAlert = true;

int hFastEMA = INVALID_HANDLE;
int hSlowEMA = INVALID_HANDLE;
int hRSI = INVALID_HANDLE;
int hMACD = INVALID_HANDLE;
int hATR = INVALID_HANDLE;
datetime lastBarTime = 0;

int OnInit()
{
   hFastEMA = iMA(_Symbol, InpTimeframe, InpFastEMA, 0, MODE_EMA, PRICE_CLOSE);
   hSlowEMA = iMA(_Symbol, InpTimeframe, InpSlowEMA, 0, MODE_EMA, PRICE_CLOSE);
   hRSI     = iRSI(_Symbol, InpTimeframe, InpRSIPeriod, PRICE_CLOSE);
   hMACD    = iMACD(_Symbol, InpTimeframe, 12, 26, 9, PRICE_CLOSE);
   hATR     = iATR(_Symbol, InpTimeframe, InpATRPeriod);

   if(hFastEMA == INVALID_HANDLE || hSlowEMA == INVALID_HANDLE ||
      hRSI == INVALID_HANDLE || hMACD == INVALID_HANDLE || hATR == INVALID_HANDLE)
   {
      Print("Indicator initialization failed. Error: ", GetLastError());
      return INIT_FAILED;
   }

   Print("XAUUSD AI Signal Bot initialized on ", _Symbol,
         ". Attach to an M15 chart for intended use.");
   return INIT_SUCCEEDED;
}

void OnDeinit(const int reason)
{
   if(hFastEMA != INVALID_HANDLE) IndicatorRelease(hFastEMA);
   if(hSlowEMA != INVALID_HANDLE) IndicatorRelease(hSlowEMA);
   if(hRSI != INVALID_HANDLE) IndicatorRelease(hRSI);
   if(hMACD != INVALID_HANDLE) IndicatorRelease(hMACD);
   if(hATR != INVALID_HANDLE) IndicatorRelease(hATR);
}

bool ReadValue(const int handle, const int buffer, const int shift, double &value)
{
   double data[];
   ArraySetAsSeries(data, true);
   if(CopyBuffer(handle, buffer, shift, 1, data) != 1)
      return false;
   value = data[0];
   return true;
}

void OnTick()
{
   datetime barTime = iTime(_Symbol, InpTimeframe, 0);
   if(barTime == 0 || barTime == lastBarTime)
      return;

   // Evaluate the last fully closed candle (shift 1), not the live candle.
   lastBarTime = barTime;

   double fast, slow, rsi, macdMain, macdSignal, atr;
   if(!ReadValue(hFastEMA, 0, 1, fast) ||
      !ReadValue(hSlowEMA, 0, 1, slow) ||
      !ReadValue(hRSI, 0, 1, rsi) ||
      !ReadValue(hMACD, 0, 1, macdMain) ||
      !ReadValue(hMACD, 1, 1, macdSignal) ||
      !ReadValue(hATR, 0, 1, atr))
   {
      Print("Could not read indicator data. Error: ", GetLastError());
      return;
   }

   double close1 = iClose(_Symbol, InpTimeframe, 1);
   if(close1 <= 0 || atr <= 0)
      return;

   bool buySignal = (fast > slow && close1 > fast && rsi >= 52.0 &&
                     rsi <= 70.0 && macdMain > macdSignal);
   bool sellSignal = (fast < slow && close1 < fast && rsi <= 48.0 &&
                      rsi >= 30.0 && macdMain < macdSignal);

   if(!buySignal && !sellSignal)
   {
      Comment("XAUUSD AI Signal Bot\nNo confirmed setup on last closed M15 candle.");
      return;
   }

   int digits = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);
   double entry = close1;
   double risk = atr * InpATRMultiplier;
   double sl, tp1, tp2, tp3;
   string side;

   if(buySignal)
   {
      side = "BUY";
      sl  = entry - risk;
      tp1 = entry + risk * InpTP1_R;
      tp2 = entry + risk * InpTP2_R;
      tp3 = entry + risk * InpTP3_R;
   }
   else
   {
      side = "SELL";
      sl  = entry + risk;
      tp1 = entry - risk * InpTP1_R;
      tp2 = entry - risk * InpTP2_R;
      tp3 = entry - risk * InpTP3_R;
   }

   string message = StringFormat(
      "%s %s M15 | Entry: %.*f | SL: %.*f | TP1: %.*f | TP2: %.*f | TP3: %.*f | RSI: %.1f",
      _Symbol, side, digits, entry, digits, sl, digits, tp1,
      digits, tp2, digits, tp3, rsi);

   Comment("XAUUSD AI Signal Bot\n", message,
           "\nLevels are estimates from ATR; verify spread and execution.");

   Print(message);
   if(InpPopupAlert)
      Alert(message);
   if(InpPushNotification)
   {
      ResetLastError();
      if(!SendNotification(message))
         Print("Push notification failed. Error: ", GetLastError(),
               ". Check MT5 Notifications settings and MetaQuotes ID.");
   }
}
