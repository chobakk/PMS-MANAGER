/* 09_dashboard.sql — tables the Power BI dashboard reads that are NOT part of the core PMS load.
   Owned by the dashboard (powerbi\) session. Populated by powerbi\dash_extract.py (TRUNCATE + INSERT) from the
   weekly decks on Z:. Kept in the rpt.Dash* namespace so the dashboard has a single SQL source and depends on no files.
   Safe to re-run: CREATE only if missing; dash_extract.py truncates and reloads. */

IF SCHEMA_ID('rpt') IS NULL EXEC('CREATE SCHEMA rpt');

IF OBJECT_ID('rpt.DashIssues') IS NULL
CREATE TABLE rpt.DashIssues (
    [WeekDate] date, [WeekJDate] nvarchar(20), [Contractor] nvarchar(200), [Kind] nvarchar(50),
    [SlideTitle] nvarchar(1000), [Slide] int, [ItemNo] int, [Text] nvarchar(max));

IF OBJECT_ID('rpt.DashSixMonth') IS NULL
CREATE TABLE rpt.DashSixMonth (
    [WeekDate] date, [WeekJDate] nvarchar(20), [Group] nvarchar(300), [Item] nvarchar(1000), [UOM] nvarchar(200),
    [Total6M] float, [PlanLastWeek] float, [ActualLastWeek] float, [PlanToDate] float, [ActualToDate] float);

IF OBJECT_ID('rpt.DashDelayList') IS NULL
CREATE TABLE rpt.DashDelayList (
    [WeekDate] date, [WeekJDate] nvarchar(20), [ActivityID] nvarchar(100), [Unit] nvarchar(300),
    [Discipline] nvarchar(300), [WorkPackage] nvarchar(300), [Structure] nvarchar(300), [Contractor] nvarchar(300),
    [DelayPct] float, [DelayShare] float, [DelayCategory] nvarchar(300), [Reason] nvarchar(max));

-- Heavy-Lift P6 critical path (loaded by powerbi\extract_critical.py from the newest Heavy-Lift O2.CI.HV*.xer).
-- DashCriticalPath = every activity with IsCritical (Total Float <= 0) + full detail; DashCriticalRel = relationships.
IF OBJECT_ID('rpt.DashCriticalPath') IS NULL
CREATE TABLE rpt.DashCriticalPath (
    [ActivityID] nvarchar(40), [ActivityName] nvarchar(400), [WBSPath] nvarchar(600), [Type] nvarchar(40),
    [Status] nvarchar(30), [PctComplete] float, [IsCritical] bit, [DrivingPath] bit, [TotalFloatDays] float,
    [FreeFloatDays] float, [OrigDurDays] float, [RemDurDays] float, [StartDate] date, [FinishDate] date,
    [LateStart] date, [LateFinish] date, [BLStart] date, [BLFinish] date, [StartJ] nvarchar(12), [FinishJ] nvarchar(12),
    [Constraint] nvarchar(40), [ConstraintDate] date, [FloatPath] int, [FloatPathOrder] int, [CritPathNum] int, [DataDate] date);
IF OBJECT_ID('rpt.DashCriticalRel') IS NULL
CREATE TABLE rpt.DashCriticalRel (
    [FromActivity] nvarchar(40), [ToActivity] nvarchar(40), [Type] nvarchar(6), [LagDays] float, [BothCritical] bit);
