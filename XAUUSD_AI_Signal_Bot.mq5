//+------------------------------------------------------------------+
//| XAUUSD AI Signal Bot - MT5                                       |
//| Multi-timeframe, filtered signal-only Expert Advisor.            |
//| It NEVER places or manages trades.                               |
//+------------------------------------------------------------------+
#property strict
#property version   "2.00"
#property description "M15 signals filtered by H1 trend, ADX/DI, candle strength, spread and cooldown."

input ENUM_TIMEFRAMES InpSignalTimeframe = PERIOD_M15;
input ENUM_TIMEFRAMES InpTrendTimeframe  = PERIOD_H1;
input int InpFastEMA = 20;
input int InpSlowEMA = 50;
input int InpTrendEMA = 50;
input int InpTrendEMA2 = 200;
input int InpRSIPeriod = 14;
input int InpATRPeriod = 14;
input int InpADXPeriod = 14;
input double InpMinADX = 18.0;
input double InpBuyRSIMin = 52.0;
input double InpBuyRSIMax = 68.0;
input double InpSellRSIMin = 32.0;
input double InpSellRSIMax = 48.0;
input double InpMinBodyATR = 0.30;
input double InpMinCloseLocation = 0.65;
input double InpMaxSpreadPoints = 100.0;
input int InpCooldownBars = 3;
input double InpATRMultiplier = 1.5;
input double InpTP1_R = 1.0;
input double InpTP2_R = 2.0;
input double InpTP3_R = 3.0;
input bool InpPushNotification = true;
input bool InpPopupAlert = true;

int hFastEMA = INVALID_HANDLE;
int hSlowEMA = INVALID_HANDLE;
int hTrendEMA = INVALID_HANDLE;
int hTrendEMA2 = INVALID_HANDLE;
int hRSI = INVALID_HANDLE;
int hMACD = INVALID_HANDLE;
int hATR = INVALID_HANDLE;
int hADX = INVALID_HANDLE;
datetime lastBarTime = 0;
datetime lastSignalBarTime = 0;

int OnInit()
{
   if(InpSignalTimeframe != PERIOD_M15)
      Print("Notice: this strategy is designed around M15 signal candles.");
   if(InpTrendTimeframe != PERIOD_H1)
      Print("Notice: H1 is the intended higher-timeframe trend filter.");

   hFastEMA  = iMA(_Symbol, InpSignalTimeframe, InpFastEMA, 0, MODE_EMA, PRICE_CLOSE);
   hSlowEMA  = iMA(_Symbol, InpSignalTimeframe, InpSlowEMA, 0, MODE_EMA, PRICE_CLOSE);
   hTrendEMA = iMA(_Symbol, InpTrendTimeframe, InpTrendEMA, 0, MODE_EMA, PRICE_CLOSE);
   hTrendEMA2= iMA(_Symbol, InpTrendTimeframe, InpTrendEMA2, 0, MODE_EMA, PRICE_CLOSE);
   hRSI      = iRSI(_Symbol, InpSignalTimeframe, InpRSIPeriod, PRICE_CLOSE);
   hMACD     = iMACD(_Symbol, InpSignalTimeframe, 12, 26, 9, PRICE_CLOSE);
   hATR      = iATR(_Symbol, InpSignalTimeframe, InpATRPeriod);
   hADX      = iADX(_Symbol, InpSignalTimeframe, InpADXPeriod);

   if(hFastEMA == INVALID_HANDLE || hSlowEMA == INVALID_HANDLE ||
      hTrendEMA == INVALID_HANDLE || hTrendEMA2 == INVALID_HANDLE ||
      hRSI == INVALID_HANDLE || hMACD == INVALID_HANDLE ||
      hATR == INVALID_HANDLE || hADX == INVALID_HANDLE)
   {
      Print("Indicator initialization failed. Error: ", GetLastError());
      return INIT_FAILED;
   }

   Print("XAUUSD AI Signal Bot v2.00 initialized. Broker: ",
         AccountInfoString(ACCOUNT_COMPANY), " | Symbol: ", _Symbol,
         " | Signal TF: ", EnumToString(InpSignalTimeframe),
         " | Trend TF: ", EnumToString(InpTrendTimeframe),
         ". Attach to the IC Markets XAUUSD M15 chart when using that broker.");
   return INIT_SUCCEEDED;
}

void OnDeinit(const int reason)
{
   if(hFastEMA != INVALID_HANDLE) IndicatorRelease(hFastEMA);
   if(hSlowEMA != INVALID_HANDLE) IndicatorRelease(hSlowEMA);
   if(hTrendEMA != INVALID_HANDLE) IndicatorRelease(hTrendEMA);
   if(hTrendEMA2 != INVALID_HANDLE) IndicatorRelease(hTrendEMA2);
   if(hRSI != INVALID_HANDLE) IndicatorRelease(hRSI);
   if(hMACD != INVALID_HANDLE) IndicatorRelease(hMACD);
   if(hATR != INVALID_HANDLE) IndicatorRelease(hATR);
   if(hADX != INVALID_HANDLE) IndicatorRelease(hADX);
}

bool ReadValue(const int handle, const int buffer, const int shift, double &value)
{
   double data[];
   ArraySetAsSeries(data, true);
   if(CopyBuffer(handle, buffer, shift, 1, data) != 1)
      return false;
   value = data[0];
   return MathIsValidNumber(value);
}

void SetWaitComment(const string reason)
{
   Comment("XAUUSD AI Signal Bot v2.00\nWAIT - no trade\n", reason,
           "\nSignal only: no orders are placed.");
}

void OnTick()
{
   datetime barTime = iTime(_Symbol, InpSignalTimeframe, 0);
   if(barTime == 0 || barTime == lastBarTime)
      return;

   // Evaluate once per newly opened M15 candle using only closed candles.
   lastBarTime = barTime;

   if(StringFind(_Symbol, "XAUUSD") < 0)
   {
      SetWaitComment("Attach to the broker's XAUUSD symbol. Current: " + _Symbol);
      return;
   }

   long spreadPoints = SymbolInfoInteger(_Symbol, SYMBOL_SPREAD);
   if(spreadPoints < 0 || (double)spreadPoints > InpMaxSpreadPoints)
   {
      SetWaitComment(StringFormat("Spread too wide: %d points (limit %.0f).",
                                  (int)spreadPoints, InpMaxSpreadPoints));
      return;
   }

   if(lastSignalBarTime > 0 &&
      (barTime - lastSignalBarTime) < (long)PeriodSeconds(InpSignalTimeframe) * InpCooldownBars)
   {
      SetWaitComment("Cooldown active after the previous signal.");
      return;
   }

   double fast, slow, trendFast, trendSlow, rsi, macdMain, macdSignal;
   double macdMainPrev, macdSignalPrev, atr, adx, plusDI, minusDI;
   if(!ReadValue(hFastEMA, 0, 1, fast) ||
      !ReadValue(hSlowEMA, 0, 1, slow) ||
      !ReadValue(hTrendEMA, 0, 1, trendFast) ||
      !ReadValue(hTrendEMA2, 0, 1, trendSlow) ||
      !ReadValue(hRSI, 0, 1, rsi) ||
      !ReadValue(hMACD, 0, 1, macdMain) ||
      !ReadValue(hMACD, 1, 1, macdSignal) ||
      !ReadValue(hMACD, 0, 2, macdMainPrev) ||
      !ReadValue(hMACD, 1, 2, macdSignalPrev) ||
      !ReadValue(hATR, 0, 1, atr) ||
      !ReadValue(hADX, 0, 1, adx) ||
      !ReadValue(hADX, 1, 1, plusDI) ||
      !ReadValue(hADX, 2, 1, minusDI))
   {
      SetWaitComment("Indicator history is not ready; waiting for valid data.");
      Print("Could not read indicator data. Error: ", GetLastError());
      return;
   }

   MqlRates rates[];
   ArraySetAsSeries(rates, true);
   if(CopyRates(_Symbol, InpSignalTimeframe, 1, 2, rates) != 2)
   {
      SetWaitComment("Closed candle data is not ready.");
      return;
   }

   double close1 = rates[0].close;
   double open1  = rates[0].open;
   double high1  = rates[0].high;
   double low1   = rates[0].low;
   double range1 = high1 - low1;
   if(close1 <= 0 || atr <= 0 || range1 <= 0)
   {
      SetWaitComment("Invalid price or volatility data.");
      return;
   }

   double body = MathAbs(close1 - open1);
   double closeLocation = (close1 - low1) / range1;
   bool strongBullCandle = (close1 > open1 &&
                            body >= atr * InpMinBodyATR &&
                            closeLocation >= InpMinCloseLocation);
   bool strongBearCandle = (close1 < open1 &&
                            body >= atr * InpMinBodyATR &&
                            closeLocation <= (1.0 - InpMinCloseLocation));

   bool h1Bull = trendFast > trendSlow;
   bool h1Bear = trendFast < trendSlow;
   bool m15Bull = fast > slow && close1 > fast;
   bool m15Bear = fast < slow && close1 < fast;
   bool macdBull = macdMain > macdSignal &&
                   (macdMain - macdSignal) > (macdMainPrev - macdSignalPrev);
   bool macdBear = macdMain < macdSignal &&
                   (macdSignal - macdMain) > (macdSignalPrev - macdMainPrev);
   bool adxBull = adx >= InpMinADX && plusDI > minusDI;
   bool adxBear = adx >= InpMinADX && minusDI > plusDI;
   bool rsiBull = rsi >= InpBuyRSIMin && rsi <= InpBuyRSIMax;
   bool rsiBear = rsi >= InpSellRSIMin && rsi <= InpSellRSIMax;

   bool buySignal = h1Bull && m15Bull && rsiBull && macdBull &&
                    adxBull && strongBullCandle;
   bool sellSignal = h1Bear && m15Bear && rsiBear && macdBear &&
                     adxBear && strongBearCandle;

   if(!buySignal && !sellSignal)
   {
      string state = StringFormat(
         "H1 trend: %s | ADX: %.1f | RSI: %.1f | Spread: %d points\n"
         "Filters require H1/M15 agreement, momentum, ADX/DI and a strong candle.",
         h1Bull ? "Bullish" : (h1Bear ? "Bearish" : "Neutral"),
         adx, rsi, (int)spreadPoints);
      SetWaitComment(state);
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
      "%s %s M15 | H1 trend confirmed | ADX: %.1f | RSI: %.1f | Spread: %d points | Entry: %.*f | SL: %.*f | TP1: %.*f | TP2: %.*f | TP3: %.*f",
      _Symbol, side, adx, rsi, (int)spreadPoints,
      digits, entry, digits, sl, digits, tp1, digits, tp2, digits, tp3);

   lastSignalBarTime = barTime;
   Comment("XAUUSD AI Signal Bot v2.00\n", message,
           "\nHigh-selectivity setup; not a 90% accuracy guarantee.",
           "\nLevels use closed-candle ATR. Verify live bid/ask and execution.");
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
