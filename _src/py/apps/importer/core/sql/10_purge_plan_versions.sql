/* =====================================================================
   Remove plan-curve versions that no daily snapshot uses any more (left behind when a day is reloaded).
   A version is kept when a snapshot points to it, or when a kept version takes its points from it
   (fact.PlanVersionActivity.SourceVersionID).  Safe to re-run.  Run only when no load is running.
   sqlcmd -S .\DATABASE_POWERBI -E -C -d PPC_Soleh -i sql\10_purge_plan_versions.sql
   ===================================================================== */
SET NOCOUNT ON; SET XACT_ABORT ON;
DECLARE @keep TABLE (PlanVersionID int PRIMARY KEY);
INSERT @keep SELECT DISTINCT PlanVersionID FROM dim.Snapshot WHERE PlanVersionID IS NOT NULL;
INSERT @keep SELECT DISTINCT v.SourceVersionID FROM fact.PlanVersionActivity v
WHERE v.PlanVersionID IN (SELECT PlanVersionID FROM @keep) AND v.SourceVersionID NOT IN (SELECT PlanVersionID FROM @keep);

DECLARE @drop TABLE (PlanVersionID int PRIMARY KEY);
INSERT @drop SELECT PlanVersionID FROM dim.PlanVersion
WHERE SourceType = 'DailyPMS' AND PlanVersionID NOT IN (SELECT PlanVersionID FROM @keep);

SELECT (SELECT COUNT(*) FROM dim.PlanVersion WHERE SourceType = 'DailyPMS') AS VersionsBefore,
       (SELECT COUNT(*) FROM @drop) AS VersionsToDrop,
       (SELECT COUNT_BIG(*) FROM fact.ActivityPlanCurve WHERE PlanVersionID IN (SELECT PlanVersionID FROM @drop)) AS CurveRowsToDrop;

BEGIN TRAN;
DELETE fact.PlanVersionActivity WHERE PlanVersionID IN (SELECT PlanVersionID FROM @drop);
DELETE fact.ActivityPlanCurve   WHERE PlanVersionID IN (SELECT PlanVersionID FROM @drop);
DELETE dim.PlanVersion          WHERE PlanVersionID IN (SELECT PlanVersionID FROM @drop);
COMMIT;

SELECT (SELECT COUNT(*) FROM dim.PlanVersion WHERE SourceType = 'DailyPMS') AS VersionsAfter,
       (SELECT COUNT_BIG(*) FROM fact.ActivityPlanCurve) AS CurveRowsAfter;
