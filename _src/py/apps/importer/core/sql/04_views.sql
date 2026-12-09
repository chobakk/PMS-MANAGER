/* =====================================================================
   Views. Safe to re-run.
   sqlcmd -S .\DATABASE_POWERBI -E -C -d PPC_Soleh -i sql\04_views.sql
   rpt.Dim* / rpt.Fact*   star schema for Power BI (import these)
   rpt.<name>             ready analysis tables (latest data) for SQL / Excel
   exp.*                  shaped for export (Primavera P6, Excel)
   SPI = Actual% / Plan% (physical progress), as in the PMS files.
   ===================================================================== */
SET NOCOUNT ON;
GO
DECLARE @s nvarchar(max) = N'';
SELECT @s += N'DROP VIEW ' + QUOTENAME(SCHEMA_NAME(schema_id)) + N'.' + QUOTENAME(name) + N';'
FROM sys.views WHERE SCHEMA_NAME(schema_id) IN (N'rpt', N'exp')
  -- views owned by other files are kept: 07_fx.sql (Fx*), 07_risk.sql (Risk*, DimRisk, FactRisk*), 09_dashboard.sql (Dash*)
  AND name NOT LIKE N'Fx%' AND name NOT LIKE N'Risk%' AND name NOT LIKE N'Dash%'
  AND name NOT IN (N'DimRisk') AND name NOT LIKE N'FactRisk%';
EXEC (@s);
GO

/* ------------------------------------------------ helpers */
CREATE VIEW rpt.SnapshotLatest AS
SELECT s.*
FROM dim.Snapshot s
WHERE s.DataDate = (SELECT MAX(x.DataDate) FROM dim.Snapshot x WHERE x.SourceType = s.SourceType);
GO

/* ================================================ star schema for Power BI */
CREATE VIEW rpt.DimDate AS SELECT * FROM dim.[Date];
GO
CREATE VIEW rpt.DimContractor AS
SELECT ContractorID, Code, Name AS Contractor, Role, Status, SortOrder FROM dim.Contractor;
GO
CREATE VIEW rpt.DimUnit AS
SELECT u.UnitCode, u.UnitNo, COALESCE(u.UnitName, u.UnitCode) AS UnitName, u.PhaseCode, p.PhaseName, u.SortOrder
FROM dim.Unit u LEFT JOIN dim.Phase p ON p.PhaseCode = u.PhaseCode;
GO
CREATE VIEW rpt.DimActivity AS
SELECT a.ActivityKey, a.ActivityID, a.ParentActivityID, a.LVL, a.RowNo, a.ActivityName,
       a.PhaseCode, p.PhaseName, a.UnitCode, COALESCE(u.UnitName, a.UnitCode) AS UnitName,
       d.NameStd AS Discipline, a.Tag, a.TagOwn,
       COALESCE(a.ContractorID, mc.ContractorID) AS ContractorID,
       CASE WHEN a.ContractorID IS NOT NULL THEN 'PMS col H' WHEN mc.ContractorID IS NOT NULL THEN 'Linked contractor row' END AS ContractorSource,
       a.SubContractorText, a.SubContractorActivityID,
       a.L2Name, a.L3Name, a.L4Name, a.L5Name, a.L6Name, a.L7Name, a.L8Name,
       a.IsLeaf, a.PlanStart, a.PlanFinish, a.PlanDuration
FROM dim.Activity a
LEFT JOIN dim.Phase p ON p.PhaseCode = a.PhaseCode
LEFT JOIN dim.Unit u ON u.UnitCode = a.UnitCode
LEFT JOIN dim.Discipline d ON d.DisciplineID = a.DisciplineID
OUTER APPLY (SELECT TOP 1 ca.ContractorID FROM map.ContractorToPMS m JOIN dim.ContractorActivity ca ON ca.CActKey = m.CActKey
             WHERE m.ActivityKey = a.ActivityKey GROUP BY ca.ContractorID ORDER BY COUNT(*) DESC) mc;
GO
CREATE VIEW rpt.DimContractorActivity AS
SELECT ca.CActKey, ca.ContractorID, c.Name AS Contractor, ca.Package, ca.ActivityID, ca.ParentActivityID, ca.LVL,
       ca.ActivityName, ca.UnitCode, ca.Discipline, ca.WorkPackage, ca.Tag, ca.P6ID, ca.UOM, ca.Price,
       ca.PlanStart, ca.PlanFinish, ca.PlanDuration, ca.IsLeaf,
       m.ActivityKey AS PMSActivityKey, pa.ActivityID AS PMSActivityID, m.MatchMethod
FROM dim.ContractorActivity ca
JOIN dim.Contractor c ON c.ContractorID = ca.ContractorID
LEFT JOIN map.ContractorToPMS m ON m.CActKey = ca.CActKey
LEFT JOIN dim.Activity pa ON pa.ActivityKey = m.ActivityKey;
GO
CREATE VIEW rpt.DimSnapshot AS
SELECT s.SnapshotID, s.SourceType, s.ContractorID, s.DataDate, s.DateKey, s.FileName, s.LoadedAt, s.PlanVersionID,
       CAST(CASE WHEN l.SnapshotID IS NOT NULL THEN 1 ELSE 0 END AS bit) AS IsLatest
FROM dim.Snapshot s LEFT JOIN rpt.SnapshotLatest l ON l.SnapshotID = s.SnapshotID;
GO
CREATE VIEW rpt.DimTrade AS SELECT * FROM dim.Trade;
GO
CREATE VIEW rpt.DimMachine AS SELECT * FROM dim.Machine;
GO

/* daily PMS progress, every activity and every day loaded.
   EarnedWF / PlannedWF = contribution to the project %, use only on leaf rows (IsLeaf = 1) when summing. */
CREATE VIEW rpt.FactActivityDaily AS
SELECT f.SnapshotID, f.DateKey, f.ActivityKey, a.LVL, a.IsLeaf, f.WV, f.WF,
       f.PlanLast, f.ActualLast, f.PlanToday, f.ActualToday, f.PlanCum, f.ActualCum,
       f.ActualCum - f.PlanCum AS Variance,
       CASE WHEN f.PlanCum > 0 THEN f.ActualCum / f.PlanCum END AS SPI,
       f.WF * f.PlanCum AS PlannedWF, f.WF * f.ActualCum AS EarnedWF,
       f.WF * f.ActualToday AS EarnedTodayWF,
       f.ActualStart, f.ActualFinish
FROM fact.ActivityProgress f JOIN dim.Activity a ON a.ActivityKey = f.ActivityKey;
GO
/* baseline plan curve (latest version) for S-curves into the future */
/* the curve is stored as change points (first day, each change, last day); every day is filled in here */
CREATE VIEW rpt.PlanCurveDaily AS
-- fact.PlanVersionActivity says which version's rows hold each activity's points (unchanged curves are stored once)
WITH p AS (
    SELECT c.PlanVersionID, c.ActivityKey, c.DateKey, c.PlanCum,
           LEAD(c.DateKey) OVER (PARTITION BY c.PlanVersionID, c.ActivityKey ORDER BY c.DateKey) AS NextKey
    FROM fact.ActivityPlanCurve c)
SELECT v.PlanVersionID, p.ActivityKey, d.DateKey, CAST(p.PlanCum AS float) AS PlanCum
FROM fact.PlanVersionActivity v
JOIN p ON p.PlanVersionID = v.SourceVersionID AND p.ActivityKey = v.ActivityKey
JOIN dim.[Date] d ON d.DateKey >= p.DateKey AND d.DateKey < ISNULL(p.NextKey, p.DateKey + 1);
GO
-- latest version, read from the ready table (rpt.PlanCurveDaily is slow over all activities x days)
CREATE VIEW rpt.FactPlanCurve AS
SELECT c.ActivityKey, c.DateKey, CAST(c.PlanCum AS float) AS PlanCum, v.PlanVersionID, v.VersionName
FROM fact.PlanCurveLatest c
JOIN dim.PlanVersion v ON v.PlanVersionID = c.PlanVersionID;
GO
CREATE VIEW rpt.FactContractorProgress AS
SELECT f.SnapshotID, f.DateKey, s.SourceType, CASE WHEN s.SourceType = 'DailyPMS' THEN 'Daily' ELSE 'Weekly' END AS Frequency,
       f.CActKey, ca.ContractorID, ca.Package, f.SourceSheet, f.WV, f.WF,
       f.EstContract, f.EstNew, COALESCE(f.EstNew, f.EstContract) AS Estimate,
       f.QtyLast, f.QtyPeriod, f.QtyCum, f.PlanQtyCum,
       COALESCE(f.EstNew, f.EstContract) - f.QtyCum AS QtyRemain,
       f.ActualLast, f.PlanPeriod, f.ActualPeriod, f.PlanCum, f.ActualCum,
       f.ActualCum - f.PlanCum AS Variance,
       CASE WHEN f.PlanCum > 0 THEN f.ActualCum / f.PlanCum END AS SPI,
       f.PlanCumAlt, f.ActualCumAlt, f.ContractorPct, f.ActualStart, f.ActualFinish, f.Remark
FROM fact.ContractorProgress f
JOIN dim.Snapshot s ON s.SnapshotID = f.SnapshotID
JOIN dim.ContractorActivity ca ON ca.CActKey = f.CActKey;
GO
CREATE VIEW rpt.FactWeeklyKPI AS
SELECT k.ContractorID, k.Package, k.WeekLabel, k.WeekEndDate,
       CONVERT(int, FORMAT(k.WeekEndDate, 'yyyyMMdd')) AS DateKey, k.PlanValue, k.ActualValue, k.SPI, k.Basis, k.SnapshotID
FROM fact.ContractorWeeklyKPI k
WHERE k.SnapshotID = (SELECT MAX(k2.SnapshotID) FROM fact.ContractorWeeklyKPI k2
                      WHERE k2.ContractorID = k.ContractorID AND k2.Package = k.Package AND k2.WeekEndDate = k.WeekEndDate AND k2.Basis = k.Basis);
GO
CREATE VIEW rpt.FactManpower AS
SELECT m.SnapshotID, m.DateKey, m.ContractorID, m.TradeCode, t.GroupName, t.DirectIndirect,
       CASE WHEN m.IsLocal = 1 THEN 'Local' ELSE 'Non Local' END AS Origin,
       CASE m.Shift WHEN 'D' THEN 'Day' WHEN 'N' THEN 'Night' ELSE 'Rest' END AS Shift,
       m.Headcount,
       CASE WHEN m.Shift IN ('D', 'N') THEN m.Headcount ELSE 0 END AS OnSite,
       CASE WHEN m.Shift IN ('D', 'N') THEN m.Headcount * 10 ELSE 0 END AS ManHours10h
FROM fact.Manpower m JOIN dim.Trade t ON t.TradeCode = m.TradeCode;
GO
CREATE VIEW rpt.FactMachinery AS
SELECT m.SnapshotID, m.DateKey, m.ContractorID, m.MachineCode, mc.Class, mc.MachineName,
       CASE m.Status WHEN 'D' THEN 'Day' WHEN 'N' THEN 'Night' WHEN 'I' THEN 'Idle' ELSE 'Repair' END AS Status,
       m.Qty, CASE WHEN m.Status IN ('D', 'N') THEN m.Qty ELSE 0 END AS Working
FROM fact.Machinery m JOIN dim.Machine mc ON mc.MachineCode = m.MachineCode;
GO
CREATE VIEW rpt.FactMobilization AS
SELECT f.SnapshotID, f.DateKey, d.Building, d.ActivityName, d.IsBuildingRow, f.RowNo, f.WF, f.PlanPct, f.ActualPct,
       f.ActualPct - f.PlanPct AS Variance, CASE WHEN f.PlanPct > 0 THEN f.ActualPct / f.PlanPct END AS SPI,
       f.PlanStart, f.PlanFinish, f.Duration, f.Priority, f.MaterialStatus, f.RequestNo, f.Responsible, f.IsCritical
FROM fact.MobProgress f JOIN dim.MobActivity d ON d.MobActivityKey = f.MobActivityKey;
GO
CREATE VIEW rpt.FactSiteDaily AS SELECT * FROM fact.SiteDaily;
GO
/* 2026-11-05: tag quantities (Piling / Concrete Pouring / Steel Structure), one row per tag per day */
CREATE VIEW rpt.FactTagQuantity AS
SELECT q.SnapshotID, q.DateKey, q.SourceSheet AS Sheet, q.Tag, q.UnitCode, q.Phase, q.Category, q.SubContractor,
       q.Priority, q.Side, q.Maker, q.Remark,
       MAX(CASE WHEN q.Measure = 'Estimate' THEN q.Value END)          AS Estimate,
       MAX(CASE WHEN q.Measure = 'DWG Received' THEN q.Value END)      AS DwgReceived,
       MAX(CASE WHEN q.Measure = 'Material Received' THEN q.Value END) AS MaterialReceived,
       MAX(CASE WHEN q.Measure = 'Done' THEN q.Value END)              AS Done,
       MAX(CASE WHEN q.Measure = 'Remain' THEN q.Value END)            AS Remain,
       MAX(CASE WHEN q.Measure = 'Front' THEN q.Value END)             AS Front,
       CASE WHEN MAX(CASE WHEN q.Measure = 'Estimate' THEN q.Value END) > 0
            THEN ISNULL(MAX(CASE WHEN q.Measure = 'Done' THEN q.Value END), 0) / MAX(CASE WHEN q.Measure = 'Estimate' THEN q.Value END) END AS DonePct
FROM fact.TagQuantity q
GROUP BY q.SnapshotID, q.DateKey, q.SourceSheet, q.RowNo, q.Tag, q.UnitCode, q.Phase, q.Category, q.SubContractor,
         q.Priority, q.Side, q.Maker, q.Remark;
GO
/* daily done per tag = today's Done minus the previous loaded day's Done */
CREATE VIEW rpt.FactTagDailyDone AS
WITH t AS (
    SELECT DateKey, Sheet, Tag, UnitCode, SubContractor, Done,
           LAG(Done) OVER (PARTITION BY Sheet, Tag ORDER BY DateKey) AS PrevDone
    FROM rpt.FactTagQuantity)
SELECT DateKey, Sheet, Tag, UnitCode, SubContractor, Done, ISNULL(Done, 0) - ISNULL(PrevDone, 0) AS DoneToday
FROM t;
GO
CREATE VIEW rpt.FactNarrative AS
SELECT n.SnapshotID, n.DateKey, n.Section, n.LineNum, n.[Text], n.UnitCode, n.Tag FROM fact.Narrative n;
GO
CREATE VIEW rpt.FactContractorDaily AS
SELECT c.SnapshotID, c.DateKey, c.RowNo, c.ContractorText, c.ContractorID, k.Name AS ContractorName,
       c.JobPhase, c.UOM, c.[Type], c.TodayValue, c.TotalDone, c.MonthlyQty
FROM fact.ContractorDaily c LEFT JOIN dim.Contractor k ON k.ContractorID = c.ContractorID;
GO
/* one searchable list: every activity, contractor activity, tag and narrative line, with the days it appears */
CREATE VIEW rpt.SearchIndex AS
SELECT 'PMS activity' AS Kind, a.ActivityID AS Code, a.ActivityName AS [Text], a.UnitCode, a.TagOwn AS Tag,
       NULL AS FirstDateKey, NULL AS LastDateKey
FROM dim.Activity a
UNION ALL
SELECT 'Contractor activity', ca.ActivityID, ca.ActivityName, ca.UnitCode, ca.Tag, NULL, NULL
FROM dim.ContractorActivity ca
UNION ALL
SELECT 'Tag (' + q.SourceSheet + ')', q.Tag, MIN(q.SubContractor), MIN(q.UnitCode), q.Tag, MIN(q.DateKey), MAX(q.DateKey)
FROM fact.TagQuantity q GROUP BY q.SourceSheet, q.Tag
UNION ALL
SELECT 'Narrative: ' + n.Section, NULL, n.[Text], MIN(n.UnitCode), MIN(n.Tag), MIN(n.DateKey), MAX(n.DateKey)
FROM fact.Narrative n GROUP BY n.Section, n.[Text];
GO

/* ================================================ analysis views (latest data) */
/* project tree down to discipline, with change over 1 day / 7 days / since period start (26th) */
CREATE VIEW rpt.ProjectStatus AS
WITH cur AS (SELECT * FROM rpt.SnapshotLatest WHERE SourceType = 'DailyPMS'),
prev AS (
    SELECT (SELECT TOP 1 s.SnapshotID FROM dim.Snapshot s, cur WHERE s.SourceType = 'DailyPMS' AND s.DataDate < cur.DataDate ORDER BY s.DataDate DESC) AS D1,
           (SELECT TOP 1 s.SnapshotID FROM dim.Snapshot s, cur WHERE s.SourceType = 'DailyPMS' AND s.DataDate <= DATEADD(day, -7, cur.DataDate) ORDER BY s.DataDate DESC) AS W1,
           (SELECT TOP 1 s.SnapshotID FROM dim.Snapshot s, cur, dim.[Date] d
             WHERE d.[Date] = cur.DataDate AND s.SourceType = 'DailyPMS' AND s.DataDate <= DATEADD(month, -1, d.PeriodEnd) ORDER BY s.DataDate DESC) AS M1)
SELECT cur.DataDate, a.ActivityID, a.LVL, a.RowNo, a.ActivityName, a.PhaseName, a.UnitCode, a.UnitName, a.Discipline,
       f.WF, f.PlanCum, f.ActualCum, COALESCE(f.ActualCum, 0) - f.PlanCum AS Variance,
       CASE WHEN f.PlanCum > 0 THEN COALESCE(f.ActualCum, 0) / f.PlanCum END AS SPI,
       f.PlanToday, f.ActualToday,
       f.ActualCum - w.ActualCum AS ActualLast7Days, f.PlanCum - w.PlanCum AS PlanLast7Days,
       f.ActualCum - m.ActualCum AS ActualThisPeriod, f.PlanCum - m.PlanCum AS PlanThisPeriod,
       a.PlanStart, a.PlanFinish
FROM cur
JOIN fact.ActivityProgress f ON f.SnapshotID = cur.SnapshotID
JOIN rpt.DimActivity a ON a.ActivityKey = f.ActivityKey
CROSS JOIN prev
LEFT JOIN fact.ActivityProgress w ON w.SnapshotID = prev.W1 AND w.ActivityKey = f.ActivityKey
LEFT JOIN fact.ActivityProgress m ON m.SnapshotID = prev.M1 AND m.ActivityKey = f.ActivityKey
WHERE a.LVL <= 4;
GO
CREATE VIEW rpt.UnitStatus AS
SELECT DataDate, PhaseName, UnitCode, UnitName, WF AS UnitWeight, PlanCum, ActualCum, Variance, SPI,
       ActualLast7Days, PlanLast7Days, ActualThisPeriod, PlanThisPeriod, PlanStart, PlanFinish,
       WF * (ActualCum - PlanCum) AS WeightedVariance
FROM rpt.ProjectStatus WHERE LVL = 3;
GO
CREATE VIEW rpt.DisciplineStatus AS
SELECT DataDate, PhaseName, UnitCode, UnitName, Discipline, ActivityID, WF, PlanCum, ActualCum, Variance, SPI,
       ActualLast7Days, PlanLast7Days, PlanStart, PlanFinish, WF * (ActualCum - PlanCum) AS WeightedVariance
FROM rpt.ProjectStatus WHERE LVL = 4;
GO
/* every tag row of the PMS (equipment / structure level) with its contractor */
CREATE VIEW rpt.TagStatus AS
SELECT s.DataDate, a.UnitCode, a.UnitName, a.Discipline, a.TagOwn AS Tag, a.ActivityID, a.ActivityName, a.LVL,
       c.Name AS Contractor, f.WF, f.PlanCum, f.ActualCum, COALESCE(f.ActualCum, 0) - f.PlanCum AS Variance,
       CASE WHEN f.PlanCum > 0 THEN COALESCE(f.ActualCum, 0) / f.PlanCum END AS SPI,
       f.WF * (COALESCE(f.ActualCum, 0) - f.PlanCum) AS WeightedVariance, f.ActualStart, f.ActualFinish, a.PlanStart, a.PlanFinish
FROM rpt.SnapshotLatest s
JOIN fact.ActivityProgress f ON f.SnapshotID = s.SnapshotID
JOIN rpt.DimActivity a ON a.ActivityKey = f.ActivityKey
LEFT JOIN dim.Contractor c ON c.ContractorID = a.ContractorID
WHERE s.SourceType = 'DailyPMS' AND a.TagOwn IS NOT NULL;
GO
/* the lowest planned activities that cost the project the most (weighted variance, project % points) */
CREATE VIEW rpt.DelayDrivers AS
SELECT s.DataDate, a.UnitCode, a.Discipline, a.Tag, a.ActivityID, a.ActivityName, c.Name AS Contractor,
       f.WF, f.PlanCum, COALESCE(f.ActualCum, 0) AS ActualCum, f.WF * (COALESCE(f.ActualCum, 0) - f.PlanCum) AS WeightedVariance,
       RANK() OVER (ORDER BY f.WF * (COALESCE(f.ActualCum, 0) - f.PlanCum)) AS DelayRank,
       a.PlanStart, a.PlanFinish, f.ActualStart,
       CASE WHEN COALESCE(f.ActualCum, 0) = 0 AND a.PlanStart < s.DataDate THEN DATEDIFF(day, a.PlanStart, s.DataDate) END AS DaysLateToStart,
       CASE WHEN COALESCE(f.ActualCum, 0) < 1 AND a.PlanFinish < s.DataDate THEN DATEDIFF(day, a.PlanFinish, s.DataDate) END AS DaysPastPlanFinish
FROM rpt.SnapshotLatest s
JOIN fact.ActivityProgress f ON f.SnapshotID = s.SnapshotID
JOIN rpt.DimActivity a ON a.ActivityKey = f.ActivityKey
LEFT JOIN dim.Contractor c ON c.ContractorID = a.ContractorID
WHERE s.SourceType = 'DailyPMS' AND f.PlanCum IS NOT NULL AND f.WF * (COALESCE(f.ActualCum, 0) - f.PlanCum) < 0
  -- lowest level that carries a plan: no child row of it has a plan
  AND NOT EXISTS (SELECT 1 FROM fact.ActivityProgress c JOIN dim.Activity ca ON ca.ActivityKey = c.ActivityKey
                  WHERE c.SnapshotID = f.SnapshotID AND ca.ParentActivityID = a.ActivityID AND c.PlanCum IS NOT NULL);
GO
/* contractor headline: Plan from the latest weekly DB, Actual from the latest daily PMS and from the weekly DB */
CREATE VIEW rpt.ContractorStatus AS
WITH top_rows AS (
    SELECT ca.CActKey, ca.ContractorID, ca.Package, ca.ActivityID, ca.ActivityName, ca.PlanStart, ca.PlanFinish
    FROM dim.ContractorActivity ca
    WHERE ca.LVL = 1 AND ca.ActivityID NOT LIKE 'FRJE.%'),
wk AS (SELECT f.*, s.DataDate FROM fact.ContractorProgress f JOIN rpt.SnapshotLatest s ON s.SnapshotID = f.SnapshotID WHERE s.SourceType LIKE 'Weekly%'),
dy AS (SELECT f.*, s.DataDate FROM fact.ContractorProgress f JOIN rpt.SnapshotLatest s ON s.SnapshotID = f.SnapshotID WHERE s.SourceType = 'DailyPMS'),
kpi AS (SELECT ContractorID, Package, WeekEndDate, SPI, Basis,
               ROW_NUMBER() OVER (PARTITION BY ContractorID, Package, Basis ORDER BY WeekEndDate DESC) rn FROM rpt.FactWeeklyKPI WHERE PlanValue IS NOT NULL)
SELECT c.Name AS Contractor, t.Package, t.ActivityID, t.ActivityName,
       wk.DataDate AS WeeklyDataDate, wk.PlanCum AS WeeklyPlan, wk.ActualCum AS WeeklyActual,
       CASE WHEN wk.PlanCum > 0 THEN wk.ActualCum / wk.PlanCum END AS WeeklySPI,
       dy.DataDate AS DailyDataDate, dy.ActualCum AS DailyActual,
       CASE WHEN wk.PlanCum > 0 THEN dy.ActualCum / wk.PlanCum END AS SPI_DailyActual_vs_WeeklyPlan,
       dy.ActualCum - wk.ActualCum AS ActualGainSinceWeekly,
       k.SPI AS LastWeekSPI, k.Basis AS LastWeekSPIBasis,
       wk.PlanCumAlt AS WeeklyPlanAlt, wk.ActualCumAlt AS WeeklyActualAlt,
       t.PlanStart, t.PlanFinish,
       CASE WHEN COALESCE(dy.ActualCum, wk.ActualCum) < 1 AND t.PlanFinish < COALESCE(dy.DataDate, wk.DataDate)
            THEN DATEDIFF(day, t.PlanFinish, COALESCE(dy.DataDate, wk.DataDate)) END AS DaysPastPlanFinish
FROM top_rows t
JOIN dim.Contractor c ON c.ContractorID = t.ContractorID
LEFT JOIN wk ON wk.CActKey = t.CActKey
LEFT JOIN dy ON dy.CActKey = t.CActKey
LEFT JOIN kpi k ON k.ContractorID = t.ContractorID AND (k.Package = t.Package OR k.Package = 'ALL') AND k.rn = 1;
GO
/* the same contractor row: daily sheet vs weekly DB (differences > 1 point) */
CREATE VIEW rpt.Reconciliation AS
WITH wk AS (SELECT f.*, s.DataDate FROM fact.ContractorProgress f JOIN rpt.SnapshotLatest s ON s.SnapshotID = f.SnapshotID WHERE s.SourceType LIKE 'Weekly%'),
dy AS (SELECT f.*, s.DataDate FROM fact.ContractorProgress f JOIN rpt.SnapshotLatest s ON s.SnapshotID = f.SnapshotID WHERE s.SourceType = 'DailyPMS')
SELECT c.Name AS Contractor, ca.Package, ca.ActivityID, ca.LVL, ca.Tag, ca.ActivityName,
       wk.DataDate AS WeeklyDate, wk.ActualCum AS WeeklyActual, dy.DataDate AS DailyDate, dy.ActualCum AS DailyActual,
       dy.ActualCum - wk.ActualCum AS Difference,
       wk.EstNew AS WeeklyEstimate, COALESCE(dy.EstNew, dy.EstContract) AS DailyEstimate
FROM dim.ContractorActivity ca
JOIN dim.Contractor c ON c.ContractorID = ca.ContractorID
JOIN wk ON wk.CActKey = ca.CActKey
JOIN dy ON dy.CActKey = ca.CActKey
WHERE ABS(COALESCE(dy.ActualCum, 0) - COALESCE(wk.ActualCum, 0)) > 0.01;
GO
CREATE VIEW rpt.ContractorWeeklySPI AS
SELECT c.Name AS Contractor, k.Package, k.WeekLabel, k.WeekEndDate, d.JDate AS WeekEndJalali, k.PlanValue, k.ActualValue, k.SPI, k.Basis
FROM rpt.FactWeeklyKPI k JOIN dim.Contractor c ON c.ContractorID = k.ContractorID
LEFT JOIN dim.[Date] d ON d.[Date] = k.WeekEndDate;
GO
/* actual curve from the newest daily file (daily actual % of every activity since project start) */
CREATE VIEW rpt.FactActualCurve AS
SELECT ActivityKey, DateKey, CAST(ActualCum AS float) AS ActualCum, FromSnapshotID FROM fact.ActivityActualCurve;
GO
/* project S-curve: baseline plan every day; actual = loaded daily file, else the file's own actual curve */
CREATE VIEW rpt.SCurveProject AS
SELECT d.[Date], d.JDate, d.WeekEnd, d.PeriodName,
       pc.PlanCum AS BaselinePlan, COALESCE(f.PlanCum, sd.ProjectPlanCum) AS ReportedPlan,
       COALESCE(f.ActualCum, ac.ActualCum, sd.ProjectActualCum) AS Actual,
       CASE WHEN f.ActualCum IS NOT NULL THEN 'Daily file' WHEN ac.ActualCum IS NOT NULL THEN 'Actual curve'
            WHEN sd.ProjectActualCum IS NOT NULL THEN 'Daily file (cover)' END AS ActualSource
FROM dim.[Date] d
JOIN dim.Activity a ON a.LVL = 1
LEFT JOIN rpt.FactPlanCurve pc ON pc.ActivityKey = a.ActivityKey AND pc.DateKey = d.DateKey
LEFT JOIN rpt.FactActualCurve ac ON ac.ActivityKey = a.ActivityKey AND ac.DateKey = d.DateKey
LEFT JOIN (SELECT f.ActivityKey, f.DateKey, f.PlanCum, f.ActualCum FROM fact.ActivityProgress f
           JOIN dim.Snapshot s ON s.SnapshotID = f.SnapshotID WHERE s.SourceType = 'DailyPMS') f
       ON f.ActivityKey = a.ActivityKey AND f.DateKey = d.DateKey
-- early files (Dec 2024 - Jun 2025) have no PMS-Overall: project Plan/Actual from the cover sheet (Cov-P S21/V21)
LEFT JOIN (SELECT x.DateKey, x.ProjectPlanCum, x.ProjectActualCum FROM fact.SiteDaily x
           JOIN dim.Snapshot s ON s.SnapshotID = x.SnapshotID WHERE s.SourceType = 'DailyPMS') sd
       ON sd.DateKey = d.DateKey
WHERE pc.PlanCum IS NOT NULL OR f.ActualCum IS NOT NULL OR ac.ActualCum IS NOT NULL OR sd.ProjectActualCum IS NOT NULL;
GO
/* the same for every unit (LVL 3) */
CREATE VIEW rpt.SCurveUnit AS
SELECT a.UnitCode, a.UnitName, d.[Date], d.JDate, pc.PlanCum AS BaselinePlan, COALESCE(f.ActualCum, ac.ActualCum) AS Actual
FROM rpt.DimActivity a
JOIN rpt.FactPlanCurve pc ON pc.ActivityKey = a.ActivityKey
JOIN dim.[Date] d ON d.DateKey = pc.DateKey
LEFT JOIN rpt.FactActualCurve ac ON ac.ActivityKey = a.ActivityKey AND ac.DateKey = d.DateKey
LEFT JOIN (SELECT f.ActivityKey, f.DateKey, f.ActualCum FROM fact.ActivityProgress f
           JOIN dim.Snapshot s ON s.SnapshotID = f.SnapshotID WHERE s.SourceType = 'DailyPMS') f
       ON f.ActivityKey = a.ActivityKey AND f.DateKey = d.DateKey
WHERE a.LVL = 3;
GO
CREATE VIEW rpt.ManpowerDaily AS
SELECT d.[Date], d.JDate, d.WeekEnd, d.PeriodName, c.Name AS Contractor, m.DirectIndirect, m.Origin, m.Shift,
       m.GroupName, t.TradeName, m.Headcount, m.OnSite
FROM rpt.FactManpower m JOIN dim.[Date] d ON d.DateKey = m.DateKey
JOIN dim.Contractor c ON c.ContractorID = m.ContractorID JOIN dim.Trade t ON t.TradeCode = m.TradeCode;
GO
CREATE VIEW rpt.ManpowerSummary AS
SELECT d.[Date], d.JDate, c.Name AS Contractor,
       SUM(CASE WHEN m.DirectIndirect = 'Direct' THEN m.Headcount ELSE 0 END) AS Direct,
       SUM(CASE WHEN m.DirectIndirect = 'Indirect' THEN m.Headcount ELSE 0 END) AS Indirect,
       SUM(m.Headcount) AS Total, SUM(m.OnSite) AS OnSiteDayNight,
       SUM(CASE WHEN m.Shift = 'Night' THEN m.Headcount ELSE 0 END) AS Night,
       SUM(CASE WHEN m.Origin = 'Local' THEN m.Headcount ELSE 0 END) AS Local
FROM rpt.FactManpower m JOIN dim.[Date] d ON d.DateKey = m.DateKey JOIN dim.Contractor c ON c.ContractorID = m.ContractorID
GROUP BY d.[Date], d.JDate, c.Name;
GO
CREATE VIEW rpt.MachineryDaily AS
SELECT d.[Date], d.JDate, c.Name AS Contractor, m.MachineCode, m.Class, m.MachineName, m.Status, m.Qty, m.Working
FROM rpt.FactMachinery m JOIN dim.[Date] d ON d.DateKey = m.DateKey JOIN dim.Contractor c ON c.ContractorID = m.ContractorID;
GO
CREATE VIEW rpt.MobStatus AS
SELECT s.DataDate, f.Building, f.ActivityName, f.IsBuildingRow, f.WF, f.PlanPct, f.ActualPct, f.Variance, f.SPI,
       f.PlanStart, f.PlanFinish, f.MaterialStatus, f.Responsible, f.IsCritical
FROM rpt.FactMobilization f JOIN rpt.SnapshotLatest s ON s.SnapshotID = f.SnapshotID;
GO
/* ================================================ quality */
CREATE VIEW rpt.ErrorSummary AS
SELECT s.SourceType, s.DataDate, e.SheetName, e.ErrorType, COUNT(*) AS Cells, MIN(e.CellRef) AS FirstCell
FROM qc.ErrorCell e JOIN dim.Snapshot s ON s.SnapshotID = e.SnapshotID
GROUP BY s.SourceType, s.DataDate, e.SheetName, e.ErrorType;
GO
/* error cells in the latest daily file that were not there in the previous daily file */
CREATE VIEW rpt.NewErrors AS
WITH cur AS (SELECT SnapshotID, DataDate FROM rpt.SnapshotLatest WHERE SourceType = 'DailyPMS'),
prv AS (SELECT TOP 1 s.SnapshotID FROM dim.Snapshot s, cur WHERE s.SourceType = 'DailyPMS' AND s.DataDate < cur.DataDate ORDER BY s.DataDate DESC)
SELECT cur.DataDate, e.SheetName, e.CellRef, e.ErrorType, e.Formula
FROM cur JOIN qc.ErrorCell e ON e.SnapshotID = cur.SnapshotID
WHERE EXISTS (SELECT 1 FROM prv)
  AND NOT EXISTS (SELECT 1 FROM prv JOIN qc.ErrorCell p ON p.SnapshotID = prv.SnapshotID AND p.SheetName = e.SheetName AND p.CellRef = e.CellRef);
GO
CREATE VIEW rpt.CheckStatus AS
SELECT s.SourceType, s.DataDate, s.FileName, c.CheckName, c.Expected, c.Actual, c.Status, c.Detail
FROM qc.CheckResult c JOIN dim.Snapshot s ON s.SnapshotID = c.SnapshotID;
GO
CREATE VIEW rpt.UnmatchedActivities AS
SELECT c.Name AS Contractor, ca.Package, ca.ActivityID, ca.LVL, ca.Tag, ca.Discipline, ca.UnitCode, ca.ActivityName, ca.IsLeaf
FROM dim.ContractorActivity ca JOIN dim.Contractor c ON c.ContractorID = ca.ContractorID
LEFT JOIN map.ContractorToPMS m ON m.CActKey = ca.CActKey
WHERE m.ActivityKey IS NULL;
GO
CREATE VIEW rpt.LoadHistory AS
SELECT s.SnapshotID, s.SourceType, c.Name AS Contractor, s.DataDate, d.JDate, s.DateInFile, s.FileName, s.FileSizeKB,
       s.LoadedAt, s.LoadedBy, s.Notes,
       (SELECT COUNT(*) FROM qc.CheckResult r WHERE r.SnapshotID = s.SnapshotID AND r.Status = 'Error') AS FailedChecks,
       (SELECT COUNT(*) FROM qc.ErrorCell e WHERE e.SnapshotID = s.SnapshotID) AS ErrorCells
FROM dim.Snapshot s LEFT JOIN dim.Contractor c ON c.ContractorID = s.ContractorID LEFT JOIN dim.[Date] d ON d.[Date] = s.DataDate;
GO
/* days with no daily PMS loaded (from the first to the last loaded day) */
CREATE VIEW rpt.MissingDays AS
SELECT d.[Date], d.JDate, d.DayName
FROM dim.[Date] d
WHERE d.[Date] BETWEEN (SELECT MIN(DataDate) FROM dim.Snapshot WHERE SourceType = 'DailyPMS')
                   AND (SELECT MAX(DataDate) FROM dim.Snapshot WHERE SourceType = 'DailyPMS')
  AND NOT EXISTS (SELECT 1 FROM dim.Snapshot s WHERE s.SourceType = 'DailyPMS' AND s.DataDate = d.[Date]);
GO

/* ================================================ export */
/* Primavera P6 progress update for the latest day.
   Columns use P6 field names (task_code, act_start_date, ...) so the sheet can be used with
   P6 "Import from Excel" (Activities, update existing).  Check the field list against your P6 version. */
CREATE VIEW exp.P6_ProgressUpdate AS
SELECT COALESCE(m.task_code, a.ActivityID) AS task_code,
       a.ActivityName AS task_name,
       CASE WHEN COALESCE(f.ActualCum, 0) >= 0.999999 THEN 'Completed'
            WHEN COALESCE(f.ActualCum, 0) > 0 OR f.ActualStart IS NOT NULL THEN 'In Progress'
            ELSE 'Not Started' END AS status_code,
       ROUND(100.0 * COALESCE(f.ActualCum, 0), 2) AS phys_complete_pct,
       f.ActualStart AS act_start_date,
       CASE WHEN COALESCE(f.ActualCum, 0) >= 0.999999 THEN COALESCE(f.ActualFinish, s.DataDate) END AS act_end_date,
       s.DataDate AS data_date,
       a.ActivityID AS pms_activity_id, a.LVL, a.UnitCode, a.Discipline, a.Tag,
       CASE WHEN m.task_code IS NULL THEN 'not linked to P6 yet' ELSE m.MatchMethod END AS p6_link
FROM rpt.SnapshotLatest s
JOIN fact.ActivityProgress f ON f.SnapshotID = s.SnapshotID
JOIN rpt.DimActivity a ON a.ActivityKey = f.ActivityKey
LEFT JOIN map.ActivityToP6 m ON m.ActivityKey = a.ActivityKey
WHERE s.SourceType = 'DailyPMS' AND a.IsLeaf = 1;
GO
/* PMS WBS + activities with weights and plan dates (to build or compare a P6 schedule) */
CREATE VIEW exp.PMS_WBS AS
SELECT a.ActivityID, a.ParentActivityID, a.LVL, a.RowNo, a.ActivityName, a.PhaseName, a.UnitCode, a.Discipline, a.Tag,
       c.Name AS Contractor, a.IsLeaf, f.WV, f.WF, a.PlanStart, a.PlanFinish, a.PlanDuration
FROM rpt.DimActivity a
LEFT JOIN dim.Contractor c ON c.ContractorID = a.ContractorID
LEFT JOIN fact.ActivityProgress f ON f.ActivityKey = a.ActivityKey
     AND f.SnapshotID = (SELECT SnapshotID FROM rpt.SnapshotLatest WHERE SourceType = 'DailyPMS');
GO
/* compare P6 (latest XER) with the PMS for linked activities */
CREATE VIEW exp.P6_vs_PMS AS
WITH lastimp AS (SELECT MAX(P6ImportID) AS id FROM p6.Import)
SELECT m.P6ProjectID, t.task_code, t.task_name, a.ActivityID, t.status_code,
       t.phys_complete_pct / 100.0 AS P6Complete, f.ActualCum AS PMSActual,
       f.ActualCum - t.phys_complete_pct / 100.0 AS Difference,
       t.target_start_date, t.target_end_date, t.act_start_date, t.act_end_date, t.total_float_hr_cnt / 8.0 AS TotalFloatDays
FROM map.ActivityToP6 m
JOIN dim.Activity a ON a.ActivityKey = m.ActivityKey
JOIN lastimp ON 1 = 1
JOIN p6.Task t ON t.P6ImportID = lastimp.id AND t.task_code = m.task_code
LEFT JOIN fact.ActivityProgress f ON f.ActivityKey = a.ActivityKey
     AND f.SnapshotID = (SELECT SnapshotID FROM rpt.SnapshotLatest WHERE SourceType = 'DailyPMS');
GO

/* ================================================ cost (schema cost, file "AC - Monthly.xlsx") 2026-11-05
   Amounts: CBS / AC-Monthly / EV / Contract in CNY (RMB); finance + contracts sheets in IRR.
   Every monthly view has MonthStart (Gregorian 1st of the Jalali month) and JYearMonth ('1405/04') for the time axis.
   Data notes: per-row EV in sheet CBS. is AC/1000 (broken formula), so row EV / CPI are left out; only the total
   row's EV (cumulative progress x contract price) is real. CPI = revenue-based EV / ODCC actual cost. */
CREATE VIEW rpt.CostSnapshotLatest AS
SELECT TOP 1 * FROM dim.Snapshot WHERE SourceType = 'Cost' ORDER BY DataDate DESC;
GO
CREATE VIEW rpt.DimCostCode AS
SELECT c.CostCode, c.ParentCode, c.Lvl, c.CostName, c.SortOrder,
       p.CostName AS ParentName,
       CASE WHEN EXISTS (SELECT 1 FROM cost.Code x WHERE x.ParentCode = c.CostCode) THEN 0 ELSE 1 END AS IsLeaf
FROM cost.Code c LEFT JOIN cost.Code p ON p.CostCode = c.ParentCode;
GO
CREATE VIEW rpt.FactCostCBS AS
SELECT b.SnapshotID, s.DataDate, b.CostCode, b.Weight, b.BAC, b.ACToDate,
       CASE WHEN b.BAC > 0 THEN b.ACToDate / b.BAC END AS BudgetUsedPct,
       b.ACShare,
       CASE WHEN b.CostCode = 'TOTAL' THEN b.EV END  AS EV,     -- row EV is a broken formula in the file
       CASE WHEN b.CostCode = 'TOTAL' THEN b.CV END  AS CV,
       CASE WHEN b.CostCode = 'TOTAL' THEN b.CPI END AS CPI,
       'CNY' AS Currency
FROM cost.CBS b JOIN dim.Snapshot s ON s.SnapshotID = b.SnapshotID;
GO
CREATE VIEW rpt.FactCostMonthly AS
SELECT m.SnapshotID, m.CostCode, m.JYear, m.JMonth,
       CONCAT(m.JYear, '/', RIGHT('0' + CAST(m.JMonth AS varchar(2)), 2)) AS JYearMonth,
       m.MonthStart, m.DateKey, m.Amount, m.Currency,
       SUM(m.Amount) OVER (PARTITION BY m.SnapshotID, m.CostCode ORDER BY m.JYear, m.JMonth ROWS UNBOUNDED PRECEDING) AS AmountCum,
       CASE WHEN m.SnapshotID = (SELECT SnapshotID FROM rpt.CostSnapshotLatest) THEN 1 ELSE 0 END AS IsLatest
FROM cost.ActualMonthly m;
GO
CREATE VIEW rpt.FactCostFinance AS
SELECT f.SnapshotID, f.RowNo, f.CostTitle, f.IsTotal, f.JYear, f.JMonth,
       CONCAT(f.JYear, '/', RIGHT('0' + CAST(f.JMonth AS varchar(2)), 2)) AS JYearMonth,
       f.MonthStart, f.DateKey, f.Amount, f.Currency,
       f.Amount / NULLIF((SELECT Value FROM cost.ProjectFigure p WHERE p.SnapshotID = f.SnapshotID AND p.Item = 'IRR per CNY (file rate)'), 0) AS AmountCNYFileRate,
       CASE WHEN f.SnapshotID = (SELECT SnapshotID FROM rpt.CostSnapshotLatest) THEN 1 ELSE 0 END AS IsLatest
FROM cost.FinanceMonthly f;
GO
CREATE VIEW rpt.FactContractorInvoice AS
SELECT i.SnapshotID, i.RowNo, i.ContractorName, i.ContractorID, COALESCE(k.Name, i.ContractorName) AS ContractorStd,
       CASE WHEN i.ContractorID IS NULL THEN 'General services' ELSE 'Subcontractor' END AS ContractorType, i.ContractNo, i.InvoiceNo,
       i.Discipline, i.UnitCode, i.MainCost, i.Cost, i.Cost - i.MainCost AS Addition, i.Currency,
       i.JYear, i.JMonth, CONCAT(i.JYear, '/', RIGHT('0' + CAST(i.JMonth AS varchar(2)), 2)) AS JYearMonth,
       i.MonthStart, i.DateKey,
       CASE WHEN i.Currency = 'CNY' THEN i.Cost
            ELSE i.Cost / NULLIF((SELECT Value FROM cost.ProjectFigure p WHERE p.SnapshotID = i.SnapshotID AND p.Item = 'IRR per CNY (file rate)'), 0) END AS CostCNYFileRate,
       CASE WHEN i.SnapshotID = (SELECT SnapshotID FROM rpt.CostSnapshotLatest) THEN 1 ELSE 0 END AS IsLatest
FROM cost.ContractorInvoice i LEFT JOIN dim.Contractor k ON k.ContractorID = i.ContractorID;
GO
/* EV by date with the actual cost up to that date (TOTAL row, Jalali months that started on or before the date) */
CREATE VIEW rpt.FactCostEV AS
SELECT e.SnapshotID, e.[Date], e.DateKey, e.CumPct, e.IntervalPct, e.EV,
       ac.ACCum,
       e.EV - ac.ACCum AS CV,
       CASE WHEN ac.ACCum > 0 THEN e.EV / ac.ACCum END AS CPI,
       CASE WHEN e.SnapshotID = (SELECT SnapshotID FROM rpt.CostSnapshotLatest) THEN 1 ELSE 0 END AS IsLatest
FROM cost.EVCurve e
OUTER APPLY (SELECT SUM(m.Amount) AS ACCum FROM cost.ActualMonthly m
             WHERE m.SnapshotID = e.SnapshotID AND m.CostCode = 'TOTAL' AND m.MonthStart <= e.[Date]) ac;
GO
CREATE VIEW rpt.FactCostIncome AS
SELECT i.SnapshotID, i.JYear, i.JMonth, CONCAT(i.JYear, '/', RIGHT('0' + CAST(i.JMonth AS varchar(2)), 2)) AS JYearMonth,
       i.MonthStart, i.DateKey, i.ActualCumPct, i.IntervalPct, i.ProgressDistPct, i.IncomeCNY, i.CNYRateIRR, i.IncomeIRR,
       CASE WHEN i.SnapshotID = (SELECT SnapshotID FROM rpt.CostSnapshotLatest) THEN 1 ELSE 0 END AS IsLatest
FROM cost.IncomeMonthly i;
GO
CREATE VIEW rpt.FactContractUnit AS
SELECT c.SnapshotID, c.RowNo, c.Kind, c.UnitCode, c.ItemNo, c.WorkName, c.WeightPct, c.PriceRMB, c.PriceAltRMB, c.ProgressPct,
       c.PriceRMB * c.ProgressPct AS EarnedRMB,
       CASE WHEN c.SnapshotID = (SELECT SnapshotID FROM rpt.CostSnapshotLatest) THEN 1 ELSE 0 END AS IsLatest
FROM cost.ContractUnit c;
GO
CREATE VIEW rpt.FactCostStatement AS
SELECT s.SnapshotID, s.RowNo, s.Section, s.Description, s.Amount, s.Currency, s.Note, s.IsTotal, s.Remark,
       s.ColH, s.ColI, s.ColX, s.ColZ
FROM cost.Statement s;
GO
CREATE VIEW rpt.CostProjectFigure AS
SELECT p.SnapshotID, s.DataDate, p.Item, p.Value, p.Currency, p.TextValue, p.SourceCell
FROM cost.ProjectFigure p JOIN dim.Snapshot s ON s.SnapshotID = p.SnapshotID;
GO
/* latest cost status per package: budget, actual to date, last month, last 3 months */
CREATE VIEW rpt.CostStatus AS
WITH cur AS (SELECT SnapshotID, DataDate FROM rpt.CostSnapshotLatest),
lastm AS (SELECT TOP 1 m.JYear, m.JMonth FROM cost.ActualMonthly m JOIN cur ON cur.SnapshotID = m.SnapshotID
          WHERE m.Amount <> 0 ORDER BY m.JYear DESC, m.JMonth DESC)
SELECT cur.DataDate, c.CostCode, c.ParentCode, c.Lvl, c.CostName, b.Weight, b.BAC, b.ACToDate,
       CASE WHEN b.BAC > 0 THEN b.ACToDate / b.BAC END AS BudgetUsedPct,
       b.BAC - b.ACToDate AS BudgetRemaining,
       (SELECT SUM(m.Amount) FROM cost.ActualMonthly m, lastm WHERE m.SnapshotID = cur.SnapshotID AND m.CostCode = c.CostCode
           AND m.JYear = lastm.JYear AND m.JMonth = lastm.JMonth) AS LastMonth,
       (SELECT SUM(m.Amount) FROM cost.ActualMonthly m, lastm WHERE m.SnapshotID = cur.SnapshotID AND m.CostCode = c.CostCode
           AND (m.JYear * 12 + m.JMonth) > (lastm.JYear * 12 + lastm.JMonth - 3)
           AND (m.JYear * 12 + m.JMonth) <= (lastm.JYear * 12 + lastm.JMonth)) AS Last3Months,
       (SELECT CONCAT(JYear, '/', RIGHT('0' + CAST(JMonth AS varchar(2)), 2)) FROM lastm) AS LastMonthLabel,
       CASE WHEN c.CostCode = 'TOTAL' THEN b.EV END AS EV, CASE WHEN c.CostCode = 'TOTAL' THEN b.CPI END AS CPI,
       'CNY' AS Currency
FROM cur JOIN cost.CBS b ON b.SnapshotID = cur.SnapshotID JOIN cost.Code c ON c.CostCode = b.CostCode;
GO
