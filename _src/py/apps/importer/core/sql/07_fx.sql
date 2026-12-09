/* PPC_Soleh - daily exchange rates (schema fx). Safe to re-run: table kept, views recreated.
   Filled by fx_load.py from tgju.org (price_cny = Chinese yuan, free market, banknote, rial per 1 CNY).
   sqlcmd -S .\DATABASE_POWERBI -E -C -d PPC_Soleh -i sql\07_fx.sql */
SET NOCOUNT ON;
GO
IF SCHEMA_ID('fx') IS NULL EXEC ('CREATE SCHEMA fx');
GO
IF OBJECT_ID('fx.Rate') IS NULL
CREATE TABLE fx.Rate (
    Currency   char(3)      NOT NULL,                 -- CNY
    Source     varchar(30)  NOT NULL,                 -- tgju:price_cny
    Market     varchar(20)  NOT NULL,                 -- Free (open market)
    RateDate   date         NOT NULL,                 -- Gregorian trading day
    OpenIRR    float NULL, LowIRR float NULL, HighIRR float NULL,
    CloseIRR   float NOT NULL,                        -- rial per 1 unit of Currency
    ChangeIRR  float NULL, ChangePct float NULL,      -- vs previous trading day (signed)
    LoadedAt   datetime2(0) NOT NULL DEFAULT SYSDATETIME(),
    CONSTRAINT PK_fx_Rate PRIMARY KEY (Currency, Source, RateDate));
GO
CREATE OR ALTER VIEW rpt.FxRateDaily AS             -- trading days only
SELECT r.Currency, r.Source, r.Market, r.RateDate AS [Date], d.DateKey, d.JDate, d.JYear, d.JMonth,
       r.OpenIRR, r.LowIRR, r.HighIRR, r.CloseIRR, r.CloseIRR / 10 AS CloseToman, r.ChangeIRR, r.ChangePct
FROM fx.Rate r LEFT JOIN dim.[Date] d ON d.[Date] = r.RateDate;
GO
CREATE OR ALTER VIEW rpt.FxRateCalendar AS          -- every project calendar day, last known close carried forward
SELECT d.[Date], d.DateKey, d.JDate, d.JYear, d.JMonth, c.Currency, x.RateDate AS QuoteDate, x.CloseIRR
FROM dim.[Date] d
CROSS JOIN (SELECT DISTINCT Currency FROM fx.Rate) c
OUTER APPLY (SELECT TOP 1 r.RateDate, r.CloseIRR FROM fx.Rate r
             WHERE r.Currency = c.Currency AND r.RateDate <= d.[Date] ORDER BY r.RateDate DESC) x
WHERE x.RateDate IS NOT NULL AND d.[Date] <= CAST(GETDATE() AS date);
GO
CREATE OR ALTER VIEW rpt.FxRateMonthly AS           -- per Jalali month: average, first, last, low, high
SELECT r.Currency, d.JYear, d.JMonth, MIN(r.RateDate) AS FirstQuote, MAX(r.RateDate) AS LastQuote, COUNT(*) AS TradingDays,
       AVG(r.CloseIRR) AS AvgCloseIRR, MIN(r.LowIRR) AS MonthLowIRR, MAX(r.HighIRR) AS MonthHighIRR,
       MAX(CASE WHEN r.RateDate = l.LastDay THEN r.CloseIRR END) AS MonthEndCloseIRR
FROM fx.Rate r JOIN dim.[Date] d ON d.[Date] = r.RateDate
JOIN (SELECT r2.Currency, d2.JYear, d2.JMonth, MAX(r2.RateDate) AS LastDay FROM fx.Rate r2
      JOIN dim.[Date] d2 ON d2.[Date] = r2.RateDate GROUP BY r2.Currency, d2.JYear, d2.JMonth) l
  ON l.Currency = r.Currency AND l.JYear = d.JYear AND l.JMonth = d.JMonth
GROUP BY r.Currency, d.JYear, d.JMonth;
GO
CREATE OR ALTER VIEW rpt.FxRateLatest AS
SELECT TOP 1 WITH TIES Currency, Source, Market, RateDate, CloseIRR, CloseIRR / 10 AS CloseToman, ChangeIRR, ChangePct, LoadedAt
FROM fx.Rate ORDER BY ROW_NUMBER() OVER (PARTITION BY Currency ORDER BY RateDate DESC);
GO
