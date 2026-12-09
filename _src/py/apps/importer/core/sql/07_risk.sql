/* =====================================================================
   2026-11-05  Risk management (project risk committee).  Safe to re-run: tables are created only if missing,
   reference lists are merged, procedures and views are replaced.  Committee data is never deleted here.
   sqlcmd -S .\DATABASE_POWERBI -E -C -b -d PPC_Soleh -i sql\07_risk.sql

   risk.Category / ScaleProbability / ScaleImpact / LevelBand   the 5x5 matrix and its definitions
   risk.Register      one row per risk (threat or opportunity): cause -> event -> consequence, owner, response
   risk.Assessment    every scoring of a risk (Inherent / Residual / Target), kept as history -> trend
   risk.Action        response actions with owner and due date
   risk.Scope         extra links of a risk to units / PMS activities / contractors / tags
   risk.Meeting, MeetingItem   committee meetings and their decisions
   risk.Indicator, IndicatorValue   key risk indicators (KRI) computed from the progress data every load
   risk.usp_RefreshIndicators  computes the KRIs for the newest daily PMS and proposes risks for red KRIs
   ===================================================================== */
SET NOCOUNT ON;
GO
IF SCHEMA_ID('risk') IS NULL EXEC ('CREATE SCHEMA risk');
GO
/* ------------------------------------------------------------ reference lists */
IF OBJECT_ID('risk.Category') IS NULL
CREATE TABLE risk.Category (
    CategoryCode   varchar(5)    NOT NULL PRIMARY KEY,
    CategoryName   nvarchar(60)  NOT NULL,
    CategoryNameFa nvarchar(60)  NOT NULL,
    SortOrder      tinyint       NOT NULL
);
GO
MERGE risk.Category t USING (VALUES
 ('SCH','Schedule & Planning',            N'زمان‌بندی و برنامه‌ریزی',1),
 ('SUB','Subcontractor Performance',      N'عملکرد پیمانکاران',2),
 ('CON','Construction & Installation',    N'اجرا و نصب',3),
 ('ENG','Engineering & Design',           N'مهندسی و طراحی',4),
 ('PRC','Procurement & Supply',           N'تأمین کالا',5),
 ('RES','Resources (Manpower/Machinery)', N'منابع (نیروی انسانی/ماشین‌آلات)',6),
 ('SIT','Site Facilities & Mobilization', N'تجهیز کارگاه',7),
 ('HSE','Health, Safety & Environment',   N'ایمنی، بهداشت و محیط زیست',8),
 ('QUA','Quality',                        N'کیفیت',9),
 ('FIN','Financial & Payment',            N'مالی و پرداخت',10),
 ('CNT','Contractual & Claims',           N'قراردادی و ادعا',11),
 ('INT','Interface & Client',             N'اینترفیس و کارفرما',12),
 ('EXT','External (Sanctions, FX, Security)', N'عوامل بیرونی (تحریم، ارز، امنیت)',13),
 ('COM','Pre-Commissioning & Commissioning', N'پیش‌راه‌اندازی و راه‌اندازی',14),
 ('DAT','Data & Reporting',               N'داده و گزارش‌دهی',15)
) s (CategoryCode, CategoryName, CategoryNameFa, SortOrder) ON t.CategoryCode = s.CategoryCode
WHEN MATCHED THEN UPDATE SET CategoryName = s.CategoryName, CategoryNameFa = s.CategoryNameFa, SortOrder = s.SortOrder
WHEN NOT MATCHED THEN INSERT VALUES (s.CategoryCode, s.CategoryName, s.CategoryNameFa, s.SortOrder);
GO
IF OBJECT_ID('risk.ScaleProbability') IS NULL
CREATE TABLE risk.ScaleProbability (
    Score       tinyint      NOT NULL PRIMARY KEY,
    Label       nvarchar(30) NOT NULL,
    LabelFa     nvarchar(30) NOT NULL,
    PctFrom     float        NOT NULL,
    PctTo       float        NOT NULL,
    PctMid      float        NOT NULL,     -- used for expected value (EMV)
    Description nvarchar(200) NULL
);
GO
MERGE risk.ScaleProbability t USING (VALUES
 (1,'Rare',          N'نادر',          0.00,0.10,0.05,'Not expected; may happen only in exceptional conditions'),
 (2,'Unlikely',      N'بعید',          0.10,0.30,0.20,'Could happen but not expected during the project'),
 (3,'Possible',      N'ممکن',          0.30,0.50,0.40,'Might happen; has happened on similar projects'),
 (4,'Likely',        N'محتمل',         0.50,0.70,0.60,'Will probably happen; early signs already seen'),
 (5,'Almost certain',N'تقریباً قطعی',  0.70,1.00,0.85,'Expected to happen or already developing')
) s (Score, Label, LabelFa, PctFrom, PctTo, PctMid, Description) ON t.Score = s.Score
WHEN MATCHED THEN UPDATE SET Label = s.Label, LabelFa = s.LabelFa, PctFrom = s.PctFrom, PctTo = s.PctTo, PctMid = s.PctMid, Description = s.Description
WHEN NOT MATCHED THEN INSERT VALUES (s.Score, s.Label, s.LabelFa, s.PctFrom, s.PctTo, s.PctMid, s.Description);
GO
IF OBJECT_ID('risk.ScaleImpact') IS NULL
CREATE TABLE risk.ScaleImpact (
    Score         tinyint       NOT NULL PRIMARY KEY,
    Label         nvarchar(30)  NOT NULL,
    LabelFa       nvarchar(30)  NOT NULL,
    ScheduleText  nvarchar(150) NOT NULL,   -- delay to a key milestone / project finish
    ScheduleDays  int           NOT NULL,   -- representative days for EMV
    CostText      nvarchar(150) NOT NULL,   -- share of the project budget (BAC)
    CostPct       float         NOT NULL,
    HSEText       nvarchar(150) NOT NULL,
    QualityText   nvarchar(150) NOT NULL,
    ReputationText nvarchar(150) NOT NULL
);
GO
MERGE risk.ScaleImpact t USING (VALUES
 (1,'Insignificant',N'ناچیز', '< 1 week',            3, '< 0.1% of BAC',   0.0005,'First aid case',                       'Minor defect, fixed on the spot',            'Internal note only'),
 (2,'Minor',        N'جزئی',  '1-2 weeks',           10,'0.1-0.5% of BAC', 0.003, 'Medical treatment case',               'Local rework, no schedule effect',           'Client remark in weekly meeting'),
 (3,'Moderate',     N'متوسط', '2-4 weeks',           22,'0.5-1% of BAC',   0.0075,'Lost time injury / reportable spill',  'NCR with rework of a work package',          'Formal client letter'),
 (4,'Major',        N'زیاد',  '1-2 months',          45,'1-3% of BAC',     0.02,  'Permanent disability / major release', 'Major rework, retest, hold point failed',    'Escalation to client top management'),
 (5,'Severe',       N'بحرانی','> 2 months on finish',90,'> 3% of BAC',     0.04,  'Fatality / fire / explosion',          'Failure in operation or rejection of a unit','Contract termination / penalties / media')
) s (Score, Label, LabelFa, ScheduleText, ScheduleDays, CostText, CostPct, HSEText, QualityText, ReputationText) ON t.Score = s.Score
WHEN MATCHED THEN UPDATE SET Label = s.Label, LabelFa = s.LabelFa, ScheduleText = s.ScheduleText, ScheduleDays = s.ScheduleDays,
     CostText = s.CostText, CostPct = s.CostPct, HSEText = s.HSEText, QualityText = s.QualityText, ReputationText = s.ReputationText
WHEN NOT MATCHED THEN INSERT VALUES (s.Score, s.Label, s.LabelFa, s.ScheduleText, s.ScheduleDays, s.CostText, s.CostPct, s.HSEText, s.QualityText, s.ReputationText);
GO
IF OBJECT_ID('risk.LevelBand') IS NULL
CREATE TABLE risk.LevelBand (
    LevelCode    varchar(8)    NOT NULL PRIMARY KEY,
    LevelName    nvarchar(20)  NOT NULL,
    LevelNameFa  nvarchar(20)  NOT NULL,
    MinScore     tinyint       NOT NULL,
    MaxScore     tinyint       NOT NULL,
    ColorHex     char(7)       NOT NULL,
    ReviewEvery  nvarchar(40)  NOT NULL,
    EscalateTo   nvarchar(80)  NOT NULL,
    SortOrder    tinyint       NOT NULL
);
GO
MERGE risk.LevelBand t USING (VALUES
 ('LOW',    'Low',    N'کم',      1, 4,'#63BE7B','Quarterly',                'Risk owner',                     4),
 ('MEDIUM', 'Medium', N'متوسط',   5, 9,'#FFEB84','Monthly (committee)',      'Risk committee',                 3),
 ('HIGH',   'High',   N'زیاد',   10,16,'#F8A35A','Weekly + monthly committee','Project manager',               2),
 ('EXTREME','Extreme',N'بحرانی', 17,25,'#E5554F','Weekly, immediate action', 'Project director / client',     1)
) s (LevelCode, LevelName, LevelNameFa, MinScore, MaxScore, ColorHex, ReviewEvery, EscalateTo, SortOrder) ON t.LevelCode = s.LevelCode
WHEN MATCHED THEN UPDATE SET LevelName = s.LevelName, LevelNameFa = s.LevelNameFa, MinScore = s.MinScore, MaxScore = s.MaxScore,
     ColorHex = s.ColorHex, ReviewEvery = s.ReviewEvery, EscalateTo = s.EscalateTo, SortOrder = s.SortOrder
WHEN NOT MATCHED THEN INSERT VALUES (s.LevelCode, s.LevelName, s.LevelNameFa, s.MinScore, s.MaxScore, s.ColorHex, s.ReviewEvery, s.EscalateTo, s.SortOrder);
GO
/* ------------------------------------------------------------ committee data */
IF OBJECT_ID('risk.Indicator') IS NULL
CREATE TABLE risk.Indicator (
    IndicatorCode  varchar(20)   NOT NULL PRIMARY KEY,
    IndicatorName  nvarchar(100) NOT NULL,
    IndicatorNameFa nvarchar(100) NOT NULL,
    ScopeType      varchar(12)   NOT NULL,     -- Project / Unit / Contractor / Building / Data
    CategoryCode   varchar(5)    NOT NULL REFERENCES risk.Category,
    UnitOfMeasure  varchar(10)   NOT NULL,     -- ratio / days / count / pts
    Direction      varchar(14)   NOT NULL,     -- LowerIsWorse / HigherIsWorse
    AmberAt        float         NOT NULL,
    RedAt          float         NOT NULL,
    DefaultImpact  tinyint       NOT NULL,     -- schedule impact used when a red KRI proposes a risk
    HowCalculated  nvarchar(400) NOT NULL,
    IsActive       bit           NOT NULL DEFAULT 1
);
GO
MERGE risk.Indicator t USING (VALUES
 ('PRJ_SPI',      'Project cumulative SPI',                N'SPI تجمعی پروژه',              'Project',   'SCH','ratio','LowerIsWorse', 0.95,0.90,5,'Actual / Plan of PMS-Overall LVL 1 (newest daily PMS)'),
 ('PRJ_SPI4W',    'Project SPI, last 4 weeks',             N'SPI چهار هفته اخیر پروژه',     'Project',   'SCH','ratio','LowerIsWorse', 0.90,0.80,4,'Actual gain / plan gain over the last 28 days (actual curve vs baseline curve)'),
 ('UNIT_SPI',     'Unit cumulative SPI',                   N'SPI تجمعی واحد',               'Unit',      'SCH','ratio','LowerIsWorse', 0.90,0.75,4,'Construction units with Plan >= 2%: Actual / Plan'),
 ('UNIT_SPI4W',   'Unit SPI, last 4 weeks',                N'SPI چهار هفته اخیر واحد',      'Unit',      'SCH','ratio','LowerIsWorse', 0.80,0.50,3,'Construction units with plan gain >= 0.5 pt in 28 days: actual gain / plan gain'),
 ('UNIT_NOSTART', 'Unit planned but not started (plan %)', N'واحد شروع‌نشده (درصد برنامه)', 'Unit',      'SCH','pts',  'HigherIsWorse',0.02,0.05,3,'Plan % of construction units whose Actual = 0'),
 ('CTR_SPI',      'Contractor cumulative SPI',             N'SPI تجمعی پیمانکار',           'Contractor','SUB','ratio','LowerIsWorse', 0.90,0.80,4,'Daily PMS actual / weekly DB plan per contractor package'),
 ('CTR_WSPI_LOW', 'Contractor weeks with SPI < 0.8 (last 4)',N'تعداد هفته‌های SPI زیر ۰٫۸', 'Contractor','SUB','count','HigherIsWorse',2,   3,   4,'Weekly SPI history of the contractor DB, last 4 weeks'),
 ('CTR_OVERDUE',  'Contractor days past plan finish',      N'روز گذشته از پایان برنامه',   'Contractor','SUB','days', 'HigherIsWorse',1,   30,  5,'Daily data date - plan finish, when actual < 100%'),
 ('MOB_SPI',      'Site facility building SPI',            N'SPI ساختمان‌های تجهیز کارگاه', 'Building',  'SIT','ratio','LowerIsWorse', 0.85,0.70,2,'Mobilization file: Actual / Plan per building (plan > 0)'),
 ('MOB_STOPPED',  'Site facility items stopped',           N'اقلام متوقف تجهیز کارگاه',    'Project',   'SIT','count','HigherIsWorse',1,   2,   2,'Mobilization rows whose status text starts with "stopped" (متوقف)'),
 ('LATE_START',   'Leaf activities > 30 days late to start',N'فعالیت‌های با تأخیر شروع بیش از ۳۰ روز','Project','SCH','count','HigherIsWorse',30,60,3,'rpt.DelayDrivers: DaysLateToStart > 30'),
 ('DATA_REF',     '#REF! cells in the daily PMS',          N'سلول‌های #REF! در PMS روزانه', 'Data',      'DAT','count','HigherIsWorse',1,   100, 2,'qc.ErrorCell #REF! + hidden #REF! of the newest daily PMS'),
 ('DATA_RECON',   'Contractor rows daily vs weekly differ > 1 pt',N'اختلاف روزانه و هفتگی پیمانکار','Data','DAT','count','HigherIsWorse',5,20,2,'rpt.Reconciliation row count')
) s (IndicatorCode, IndicatorName, IndicatorNameFa, ScopeType, CategoryCode, UnitOfMeasure, Direction, AmberAt, RedAt, DefaultImpact, HowCalculated)
ON t.IndicatorCode = s.IndicatorCode
WHEN MATCHED THEN UPDATE SET IndicatorName = s.IndicatorName, IndicatorNameFa = s.IndicatorNameFa, ScopeType = s.ScopeType,
     CategoryCode = s.CategoryCode, UnitOfMeasure = s.UnitOfMeasure, Direction = s.Direction, HowCalculated = s.HowCalculated
     -- thresholds and DefaultImpact are left as the committee set them
WHEN NOT MATCHED THEN INSERT (IndicatorCode, IndicatorName, IndicatorNameFa, ScopeType, CategoryCode, UnitOfMeasure, Direction, AmberAt, RedAt, DefaultImpact, HowCalculated)
     VALUES (s.IndicatorCode, s.IndicatorName, s.IndicatorNameFa, s.ScopeType, s.CategoryCode, s.UnitOfMeasure, s.Direction, s.AmberAt, s.RedAt, s.DefaultImpact, s.HowCalculated);
GO
IF OBJECT_ID('risk.Meeting') IS NULL
CREATE TABLE risk.Meeting (
    MeetingKey   int IDENTITY  PRIMARY KEY,
    MeetingNo    int           NOT NULL UNIQUE,
    MeetingDate  date          NOT NULL,
    MeetingType  varchar(20)   NOT NULL DEFAULT 'Committee',   -- Committee / Workshop / Weekly review
    Chair        nvarchar(80)  NULL,
    Secretary    nvarchar(80)  NULL,
    Attendees    nvarchar(1000) NULL,
    Agenda       nvarchar(2000) NULL,
    MinutesPath  nvarchar(400) NULL,
    Note         nvarchar(1000) NULL
);
GO
IF OBJECT_ID('risk.Register') IS NULL
CREATE TABLE risk.Register (
    RiskKey          int IDENTITY  PRIMARY KEY,
    RiskID           varchar(20)   NOT NULL UNIQUE,            -- R-SUB-001
    Title            nvarchar(200) NOT NULL,
    Cause            nvarchar(1500) NULL,
    RiskEvent        nvarchar(1500) NULL,
    Consequence      nvarchar(1500) NULL,
    RiskType         varchar(12)   NOT NULL DEFAULT 'Threat',   -- Threat / Opportunity
    CategoryCode     varchar(5)    NOT NULL REFERENCES risk.Category,
    PhaseCode        varchar(20)   NULL,
    UnitCode         nvarchar(20)  NULL,                       -- main unit (more in risk.Scope)
    ContractorID     tinyint       NULL REFERENCES dim.Contractor,
    ActivityID       varchar(40)   NULL,                       -- main PMS activity
    Tag              nvarchar(60)  NULL,
    RiskOwner        nvarchar(80)  NULL,
    Source           varchar(20)   NOT NULL DEFAULT 'Workshop', -- Workshop / KRI / Data analysis / Weekly meeting / Client / Lessons learned
    IdentifiedDate   date          NOT NULL,
    IdentifiedBy     nvarchar(80)  NULL,
    Status           varchar(12)   NOT NULL DEFAULT 'Proposed', -- Proposed / Open / Monitoring / Occurred / Closed / Rejected
    ResponseStrategy varchar(10)   NULL,                       -- Avoid / Mitigate / Transfer / Accept / Escalate ; Exploit / Enhance / Share
    ResponsePlan     nvarchar(2000) NULL,
    ContingencyPlan  nvarchar(1000) NULL,
    TriggerText      nvarchar(500) NULL,
    ProximityDate    date          NULL,                       -- when the risk may happen
    IndicatorCode    varchar(20)   NULL REFERENCES risk.Indicator,
    IndicatorScope   nvarchar(60)  NULL,                       -- 'Project', unit code, 'SOI/PMS2' ...
    ClosedDate       date          NULL,
    CloseReason      nvarchar(500) NULL,
    Notes            nvarchar(2000) NULL,
    CreatedAt        datetime2(0)  NOT NULL DEFAULT SYSDATETIME(),
    UpdatedAt        datetime2(0)  NOT NULL DEFAULT SYSDATETIME(),
    CONSTRAINT CK_RiskStatus CHECK (Status IN ('Proposed','Open','Monitoring','Occurred','Closed','Rejected')),
    CONSTRAINT CK_RiskType CHECK (RiskType IN ('Threat','Opportunity'))
);
GO
IF OBJECT_ID('risk.Assessment') IS NULL
CREATE TABLE risk.Assessment (
    AssessmentKey   int IDENTITY PRIMARY KEY,
    RiskKey         int          NOT NULL REFERENCES risk.Register,
    AssessDate      date         NOT NULL,
    Basis           varchar(10)  NOT NULL,     -- Inherent (before response) / Residual (now, after response) / Target
    Probability     tinyint      NOT NULL CHECK (Probability BETWEEN 1 AND 5),
    ImpactSchedule  tinyint      NULL CHECK (ImpactSchedule BETWEEN 1 AND 5),
    ImpactCost      tinyint      NULL CHECK (ImpactCost BETWEEN 1 AND 5),
    ImpactHSE       tinyint      NULL CHECK (ImpactHSE BETWEEN 1 AND 5),
    ImpactQuality   tinyint      NULL CHECK (ImpactQuality BETWEEN 1 AND 5),
    ImpactReputation tinyint     NULL CHECK (ImpactReputation BETWEEN 1 AND 5),
    Impact AS CAST(GREATEST(ISNULL(ImpactSchedule,1), ISNULL(ImpactCost,1), ISNULL(ImpactHSE,1), ISNULL(ImpactQuality,1), ISNULL(ImpactReputation,1)) AS tinyint) PERSISTED,
    Score  AS CAST(Probability * GREATEST(ISNULL(ImpactSchedule,1), ISNULL(ImpactCost,1), ISNULL(ImpactHSE,1), ISNULL(ImpactQuality,1), ISNULL(ImpactReputation,1)) AS tinyint) PERSISTED,
    ScheduleDaysMin int          NULL,         -- three-point estimate for later Monte Carlo
    ScheduleDaysML  int          NULL,
    ScheduleDaysMax int          NULL,
    CostML          float        NULL,
    Currency        varchar(4)   NULL,
    AssessedBy      nvarchar(80) NULL,
    MeetingKey      int          NULL REFERENCES risk.Meeting,
    Note            nvarchar(1000) NULL,
    CONSTRAINT UQ_RiskAssessment UNIQUE (RiskKey, AssessDate, Basis),
    CONSTRAINT CK_RiskBasis CHECK (Basis IN ('Inherent','Residual','Target'))
);
GO
IF OBJECT_ID('risk.Action') IS NULL
CREATE TABLE risk.Action (
    ActionKey      int IDENTITY PRIMARY KEY,
    ActionID       varchar(25)   NOT NULL UNIQUE,     -- R-SUB-001-A1
    RiskKey        int           NOT NULL REFERENCES risk.Register,
    Description    nvarchar(1000) NOT NULL,
    ActionType     varchar(12)   NOT NULL DEFAULT 'Preventive',  -- Preventive / Corrective / Contingency / Monitoring
    ActionOwner    nvarchar(80)  NULL,
    ContractorID   tinyint       NULL REFERENCES dim.Contractor,
    RaisedDate     date          NOT NULL,
    DueDate        date          NULL,
    RevisedDueDate date          NULL,
    Status         varchar(12)   NOT NULL DEFAULT 'Open',        -- Open / In Progress / Done / Cancelled
    PctComplete    float         NULL,
    CompletedDate  date          NULL,
    MeetingKey     int           NULL REFERENCES risk.Meeting,
    Note           nvarchar(1000) NULL,
    UpdatedAt      datetime2(0)  NOT NULL DEFAULT SYSDATETIME(),
    CONSTRAINT CK_RiskActionStatus CHECK (Status IN ('Open','In Progress','Done','Cancelled'))
);
GO
IF OBJECT_ID('risk.Scope') IS NULL
CREATE TABLE risk.Scope (
    RiskKey    int          NOT NULL REFERENCES risk.Register,
    ScopeType  varchar(12)  NOT NULL,    -- Unit / Activity / Contractor / Tag / P6
    ScopeValue nvarchar(60) NOT NULL,
    CONSTRAINT PK_RiskScope PRIMARY KEY (RiskKey, ScopeType, ScopeValue)
);
GO
IF OBJECT_ID('risk.MeetingItem') IS NULL
CREATE TABLE risk.MeetingItem (
    MeetingKey int           NOT NULL REFERENCES risk.Meeting,
    ItemNo     smallint      NOT NULL,
    RiskKey    int           NULL REFERENCES risk.Register,
    ActionKey  int           NULL REFERENCES risk.Action,
    Decision   nvarchar(1500) NOT NULL,
    CONSTRAINT PK_RiskMeetingItem PRIMARY KEY (MeetingKey, ItemNo)
);
GO
IF OBJECT_ID('risk.IndicatorValue') IS NULL
CREATE TABLE risk.IndicatorValue (
    DataDate      date          NOT NULL,
    IndicatorCode varchar(20)   NOT NULL REFERENCES risk.Indicator,
    ScopeKey      nvarchar(60)  NOT NULL,     -- 'Project', unit code, 'SOI/PMS2', building name
    ScopeName     nvarchar(200) NULL,
    Value         float         NULL,
    RAG           char(1)       NOT NULL,     -- G / A / R
    Detail        nvarchar(400) NULL,
    RefreshedAt   datetime2(0)  NOT NULL DEFAULT SYSDATETIME(),
    CONSTRAINT PK_RiskIndicatorValue PRIMARY KEY (DataDate, IndicatorCode, ScopeKey)
);
GO
/* ------------------------------------------------------------ helpers */
CREATE OR ALTER FUNCTION risk.fn_Level (@Score int)
RETURNS TABLE AS RETURN
SELECT LevelCode, LevelName, LevelNameFa, ColorHex, SortOrder AS LevelOrder
FROM risk.LevelBand WHERE @Score BETWEEN MinScore AND MaxScore;
GO
/* baseline plan % of LVL 1-3 activities on a day, from the stored curve of the newest daily PMS */
CREATE OR ALTER FUNCTION risk.fn_PlanAt (@DateKey int)
RETURNS TABLE AS RETURN
WITH pv AS (SELECT TOP 1 PlanVersionID FROM dim.Snapshot WHERE SourceType = 'DailyPMS' AND PlanVersionID IS NOT NULL ORDER BY DataDate DESC)
SELECT a.ActivityKey, a.LVL, a.UnitCode,
       (SELECT TOP 1 c.PlanCum FROM fact.ActivityPlanCurve c
         WHERE c.PlanVersionID = v.SourceVersionID AND c.ActivityKey = v.ActivityKey AND c.DateKey <= @DateKey
         ORDER BY c.DateKey DESC) AS PlanCum
FROM pv JOIN fact.PlanVersionActivity v ON v.PlanVersionID = pv.PlanVersionID
JOIN dim.Activity a ON a.ActivityKey = v.ActivityKey AND a.LVL <= 3;
GO
CREATE OR ALTER FUNCTION risk.fn_ActualAt (@DateKey int)
RETURNS TABLE AS RETURN
SELECT a.ActivityKey, a.LVL, a.UnitCode,
       (SELECT TOP 1 c.ActualCum FROM fact.ActivityActualCurve c
         WHERE c.ActivityKey = a.ActivityKey AND c.DateKey <= @DateKey ORDER BY c.DateKey DESC) AS ActualCum
FROM dim.Activity a WHERE a.LVL <= 3;
GO
/* ------------------------------------------------------------ KRI refresh
   EXEC risk.usp_RefreshIndicators;               -- newest daily PMS, and propose risks for red KRIs
   EXEC risk.usp_RefreshIndicators @Propose = 0;  -- only the values */
CREATE OR ALTER PROCEDURE risk.usp_RefreshIndicators @Propose bit = 1
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    DECLARE @SID int, @Date date;
    SELECT TOP 1 @SID = SnapshotID, @Date = DataDate FROM dim.Snapshot WHERE SourceType = 'DailyPMS' ORDER BY DataDate DESC;
    IF @SID IS NULL RETURN;
    DECLARE @DK int = CONVERT(int, FORMAT(@Date, 'yyyyMMdd')),
            @DK4 int = CONVERT(int, FORMAT(DATEADD(day, -28, @Date), 'yyyyMMdd'));

    CREATE TABLE #v (IndicatorCode varchar(20) COLLATE DATABASE_DEFAULT, ScopeKey nvarchar(60) COLLATE DATABASE_DEFAULT,
                     ScopeName nvarchar(200) COLLATE DATABASE_DEFAULT, Value float, Detail nvarchar(400) COLLATE DATABASE_DEFAULT);

    -- project and units, cumulative
    INSERT #v SELECT 'PRJ_SPI', 'Project', 'Phase 2-2', SPI,
        CONCAT('Plan ', FORMAT(PlanCum, 'P2'), ' / Actual ', FORMAT(ActualCum, 'P2'))
    FROM rpt.ProjectStatus WHERE LVL = 1;
    INSERT #v SELECT 'UNIT_SPI', UnitCode, UnitName, SPI,
        CONCAT('Plan ', FORMAT(PlanCum, 'P1'), ' / Actual ', FORMAT(ActualCum, 'P1'), '; project points ', FORMAT(WeightedVariance * 100, 'N2'))
    FROM rpt.UnitStatus WHERE PhaseName LIKE 'Construction%' AND PlanCum >= 0.02;
    INSERT #v SELECT 'UNIT_NOSTART', UnitCode, UnitName, PlanCum,
        CONCAT('Plan ', FORMAT(PlanCum, 'P1'), ' since ', FORMAT(PlanStart, 'yyyy-MM-dd'), ', no actual')
    FROM rpt.UnitStatus WHERE PhaseName LIKE 'Construction%' AND PlanCum > 0 AND ISNULL(ActualCum, 0) < 0.0005;

    -- last 4 weeks (baseline curve vs actual curve)
    SELECT p1.ActivityKey, p1.LVL, p1.UnitCode, p1.PlanCum - p0.PlanCum AS PlanGain, a1.ActualCum - a0.ActualCum AS ActualGain
    INTO #g
    FROM risk.fn_PlanAt(@DK) p1 JOIN risk.fn_PlanAt(@DK4) p0 ON p0.ActivityKey = p1.ActivityKey
    JOIN risk.fn_ActualAt(@DK) a1 ON a1.ActivityKey = p1.ActivityKey
    JOIN risk.fn_ActualAt(@DK4) a0 ON a0.ActivityKey = p1.ActivityKey
    WHERE p1.LVL IN (1, 3);
    INSERT #v SELECT 'PRJ_SPI4W', 'Project', 'Phase 2-2', ActualGain / NULLIF(PlanGain, 0),
        CONCAT('28 days: plan +', FORMAT(PlanGain * 100, 'N2'), ' pt, actual +', FORMAT(ActualGain * 100, 'N2'), ' pt')
    FROM #g WHERE LVL = 1;
    INSERT #v SELECT 'UNIT_SPI4W', g.UnitCode, u.UnitName, g.ActualGain / NULLIF(g.PlanGain, 0),
        CONCAT('28 days: plan +', FORMAT(g.PlanGain * 100, 'N2'), ' pt, actual +', FORMAT(g.ActualGain * 100, 'N2'), ' pt')
    FROM #g g JOIN rpt.UnitStatus u ON u.UnitCode = g.UnitCode
    WHERE g.LVL = 3 AND u.PhaseName LIKE 'Construction%' AND g.PlanGain >= 0.005
      AND ISNULL(u.SPI, 0) < 1.10;     -- a unit well ahead of plan is not at risk from one slow month

    -- contractors
    INSERT #v SELECT 'CTR_SPI', c.Code + '/' + s.Package, s.Contractor + ' ' + s.Package, s.SPI_DailyActual_vs_WeeklyPlan,
        CONCAT('Weekly plan ', FORMAT(s.WeeklyPlan, 'P1'), ' / daily actual ', FORMAT(s.DailyActual, 'P1'), ' (', s.ActivityName, ')')
    FROM rpt.ContractorStatus s JOIN dim.Contractor c ON c.Name = s.Contractor
    WHERE s.WeeklyPlan > 0 AND s.DailyActual IS NOT NULL;
    INSERT #v SELECT 'CTR_OVERDUE', c.Code + '/' + s.Package, s.Contractor + ' ' + s.Package, s.DaysPastPlanFinish,
        CONCAT('Plan finish ', FORMAT(s.PlanFinish, 'yyyy-MM-dd'), ', actual ', FORMAT(s.DailyActual, 'P1'))
    FROM rpt.ContractorStatus s JOIN dim.Contractor c ON c.Name = s.Contractor
    WHERE s.DaysPastPlanFinish > 0 AND ISNULL(s.DailyActual, 0) < 0.999;
    ;WITH w AS (SELECT Contractor, Package, SPI, ROW_NUMBER() OVER (PARTITION BY Contractor, Package ORDER BY WeekEndDate DESC) rn
                FROM rpt.ContractorWeeklySPI WHERE SPI IS NOT NULL)
    INSERT #v SELECT 'CTR_WSPI_LOW', c.Code + '/' + w.Package, w.Contractor + ' ' + w.Package,
        SUM(CASE WHEN w.SPI < 0.8 THEN 1 ELSE 0 END),
        'Last 4 weekly SPI: ' + STRING_AGG(FORMAT(w.SPI, 'N2'), ' ') WITHIN GROUP (ORDER BY w.rn DESC)
    FROM w JOIN dim.Contractor c ON c.Name = w.Contractor WHERE w.rn <= 4 GROUP BY c.Code, w.Contractor, w.Package;

    -- site facilities
    INSERT #v SELECT 'MOB_SPI', LEFT(Building, 60), Building, SPI,
        CONCAT('Plan ', FORMAT(PlanPct, 'P0'), ' / Actual ', FORMAT(ActualPct, 'P0'), ', finish ', FORMAT(PlanFinish, 'yyyy-MM-dd'))
    FROM rpt.MobStatus WHERE IsBuildingRow = 1 AND PlanPct > 0 AND SPI IS NOT NULL;
    INSERT #v SELECT 'MOB_STOPPED', 'Project', 'Mobilization', COUNT(*), LEFT(STRING_AGG(CAST(LEFT(Building, 40) AS nvarchar(max)), N' | '), 400)
    FROM rpt.MobStatus WHERE IsBuildingRow = 1 AND MaterialStatus LIKE N'متوقف%';

    -- delays and data quality
    INSERT #v SELECT 'LATE_START', 'Project', 'Phase 2-2', COUNT(*),
        CONCAT('Project points lost: ', FORMAT(-SUM(WeightedVariance) * 100, 'N2'))
    FROM rpt.DelayDrivers WHERE DaysLateToStart > 30;
    INSERT #v SELECT 'DATA_REF', 'Project', 'Daily PMS', COUNT(*),
        LEFT('Sheets: ' + (SELECT STRING_AGG(SheetName, ', ') FROM (SELECT DISTINCT TOP 10 e2.SheetName FROM qc.ErrorCell e2
              WHERE e2.SnapshotID = @SID AND e2.ErrorType IN ('#REF!', 'HiddenREF')) x), 400)
    FROM qc.ErrorCell WHERE SnapshotID = @SID AND ErrorType IN ('#REF!', 'HiddenREF');
    INSERT #v SELECT 'DATA_RECON', 'Project', 'Contractor sheets', COUNT(*), NULL FROM rpt.Reconciliation;

    BEGIN TRAN;
    DELETE risk.IndicatorValue WHERE DataDate = @Date;
    INSERT risk.IndicatorValue (DataDate, IndicatorCode, ScopeKey, ScopeName, Value, RAG, Detail)
    SELECT @Date, v.IndicatorCode, v.ScopeKey, MIN(v.ScopeName), MIN(v.Value),
        CASE WHEN MIN(v.Value) IS NULL THEN 'G'
             WHEN i.Direction = 'LowerIsWorse' AND MIN(v.Value) <  i.RedAt   THEN 'R'
             WHEN i.Direction = 'LowerIsWorse' AND MIN(v.Value) <  i.AmberAt THEN 'A'
             WHEN i.Direction = 'HigherIsWorse' AND MIN(v.Value) >= i.RedAt   THEN 'R'
             WHEN i.Direction = 'HigherIsWorse' AND MIN(v.Value) >= i.AmberAt THEN 'A' ELSE 'G' END,
        MIN(v.Detail)
    FROM #v v JOIN risk.Indicator i ON i.IndicatorCode = v.IndicatorCode AND i.IsActive = 1
    GROUP BY v.IndicatorCode, v.ScopeKey, i.Direction, i.RedAt, i.AmberAt;

    -- red KRI with no live risk on it -> proposed risk for the committee
    IF @Propose = 1
    BEGIN
        DECLARE @code varchar(20), @scope nvarchar(60), @sname nvarchar(200), @val float, @det nvarchar(400),
                @cat varchar(5), @iname nvarchar(100), @imp tinyint, @n int, @rid varchar(20), @rk int, @unit nvarchar(20), @ctr tinyint;
        DECLARE c CURSOR LOCAL FAST_FORWARD FOR
            SELECT v.IndicatorCode, v.ScopeKey, v.ScopeName, v.Value, v.Detail, i.CategoryCode, i.IndicatorName, i.DefaultImpact
            FROM risk.IndicatorValue v JOIN risk.Indicator i ON i.IndicatorCode = v.IndicatorCode
            WHERE v.DataDate = @Date AND v.RAG = 'R'
              -- same KRI and scope (a blank scope covers every scope of the KRI)
              AND NOT EXISTS (SELECT 1 FROM risk.Register r WHERE r.IndicatorCode = v.IndicatorCode
                              AND (r.IndicatorScope = v.ScopeKey OR r.IndicatorScope IS NULL)
                              AND r.Status NOT IN ('Closed', 'Rejected'))
              -- a live risk of the same category on the same contractor covers contractor KRIs
              AND NOT EXISTS (SELECT 1 FROM risk.Register r JOIN dim.Contractor k ON k.ContractorID = r.ContractorID
                              WHERE r.Status NOT IN ('Closed', 'Rejected') AND r.CategoryCode = i.CategoryCode
                                AND i.ScopeType = 'Contractor' AND k.Code = LEFT(v.ScopeKey, CHARINDEX('/', v.ScopeKey + '/') - 1))
              -- a risk already on the same unit / contractor for the same category also covers it
              AND NOT EXISTS (SELECT 1 FROM risk.Register r LEFT JOIN risk.Scope s ON s.RiskKey = r.RiskKey
                              WHERE r.Status NOT IN ('Closed', 'Rejected') AND r.CategoryCode = i.CategoryCode
                                AND i.ScopeType = 'Unit' AND (r.UnitCode = v.ScopeKey OR (s.ScopeType = 'Unit' AND s.ScopeValue = v.ScopeKey)))
            ORDER BY v.IndicatorCode, v.ScopeKey;
        OPEN c; FETCH c INTO @code, @scope, @sname, @val, @det, @cat, @iname, @imp;
        WHILE @@FETCH_STATUS = 0
        BEGIN
            SELECT @n = ISNULL(MAX(TRY_CONVERT(int, RIGHT(RiskID, 3))), 0) + 1 FROM risk.Register WHERE RiskID LIKE 'R-' + @cat + '-%';
            SET @rid = 'R-' + @cat + '-' + RIGHT('00' + CAST(@n AS varchar(3)), 3);
            SET @unit = CASE WHEN EXISTS (SELECT 1 FROM risk.Indicator WHERE IndicatorCode = @code AND ScopeType = 'Unit') THEN @scope END;
            SET @ctr = (SELECT ContractorID FROM dim.Contractor WHERE Code = LEFT(@scope, CHARINDEX('/', @scope + '/') - 1)
                        AND EXISTS (SELECT 1 FROM risk.Indicator WHERE IndicatorCode = @code AND ScopeType = 'Contractor'));
            INSERT risk.Register (RiskID, Title, Cause, RiskEvent, Consequence, CategoryCode, UnitCode, ContractorID, Source,
                                  IdentifiedDate, IdentifiedBy, Status, IndicatorCode, IndicatorScope, Notes)
            VALUES (@rid, LEFT(CONCAT(@iname, ' red: ', @sname), 200),
                    CONCAT('KRI ', @code, ' = ', FORMAT(@val, 'N2'), '. ', @det),
                    CONCAT('Progress of ', @sname, ' keeps falling behind the baseline'),
                    'Delay to the unit / package finish and to the project key dates',
                    @cat, @unit, @ctr, 'KRI', @Date, 'risk.usp_RefreshIndicators', 'Proposed', @code, @scope,
                    'Proposed automatically from a red KRI. The committee must review: accept (Open) or reject.');
            SET @rk = SCOPE_IDENTITY();
            INSERT risk.Assessment (RiskKey, AssessDate, Basis, Probability, ImpactSchedule, AssessedBy, Note)
            VALUES (@rk, @Date, 'Inherent', 4, @imp, 'KRI (automatic)', 'Probability 4: the indicator is already red');
            FETCH c INTO @code, @scope, @sname, @val, @det, @cat, @iname, @imp;
        END
        CLOSE c; DEALLOCATE c;
    END
    COMMIT;
    SELECT @Date AS DataDate, RAG, COUNT(*) AS Indicators FROM risk.IndicatorValue WHERE DataDate = @Date GROUP BY RAG;
END
GO

/* ===================================================================== views */
/* current (= newest Residual, else newest Inherent), inherent, target and previous score of each risk */
CREATE OR ALTER VIEW rpt.DimRisk AS
WITH a AS (
    SELECT x.*, ROW_NUMBER() OVER (PARTITION BY x.RiskKey, x.Basis ORDER BY x.AssessDate DESC) rnb,
           ROW_NUMBER() OVER (PARTITION BY x.RiskKey ORDER BY CASE WHEN x.Basis = 'Target' THEN 1 ELSE 0 END, x.AssessDate DESC,
                                                    CASE x.Basis WHEN 'Residual' THEN 0 ELSE 1 END) rnc
    FROM risk.Assessment x),
act AS (
    SELECT RiskKey, COUNT(*) AS Actions,
           SUM(CASE WHEN Status IN ('Open', 'In Progress') THEN 1 ELSE 0 END) AS OpenActions,
           SUM(CASE WHEN Status IN ('Open', 'In Progress') AND COALESCE(RevisedDueDate, DueDate) < CAST(GETDATE() AS date) THEN 1 ELSE 0 END) AS OverdueActions,
           MIN(CASE WHEN Status IN ('Open', 'In Progress') THEN COALESCE(RevisedDueDate, DueDate) END) AS NextDueDate
    FROM risk.Action GROUP BY RiskKey)
SELECT r.RiskKey, r.RiskID, r.Title, r.RiskType, r.Status,
       CASE WHEN r.Status IN ('Proposed', 'Open', 'Monitoring', 'Occurred') THEN 1 ELSE 0 END AS IsLive,
       r.CategoryCode, cat.CategoryName, cat.CategoryNameFa,
       r.UnitCode, u.UnitName, r.ContractorID, k.Name AS Contractor, r.ActivityID, r.Tag,
       r.Cause, r.RiskEvent, r.Consequence, r.RiskOwner, r.Source, r.IdentifiedDate, r.ResponseStrategy, r.ResponsePlan,
       r.ContingencyPlan, r.TriggerText, r.ProximityDate, r.IndicatorCode, r.IndicatorScope, r.ClosedDate,
       cur.AssessDate AS LastAssessDate, cur.Basis AS CurrentBasis,
       cur.Probability, cur.ImpactSchedule, cur.ImpactCost, cur.ImpactHSE, cur.ImpactQuality, cur.ImpactReputation,
       cur.Impact, cur.Score, lv.LevelCode, lv.LevelName, lv.LevelNameFa, lv.ColorHex, lv.LevelOrder,
       inh.Score AS InherentScore, tgt.Score AS TargetScore,
       prv.Score AS PreviousScore,
       CASE WHEN prv.Score IS NULL THEN 'New' WHEN cur.Score > prv.Score THEN 'Up' WHEN cur.Score < prv.Score THEN 'Down' ELSE 'Same' END AS Trend,
       sp.PctMid AS ProbabilityPct,
       COALESCE(cur.ScheduleDaysML, si.ScheduleDays) AS ScheduleDaysML,
       CASE WHEN r.RiskType = 'Threat' THEN sp.PctMid * COALESCE(cur.ScheduleDaysML, si.ScheduleDays) END AS ExpectedDelayDays,
       ISNULL(act.Actions, 0) AS Actions, ISNULL(act.OpenActions, 0) AS OpenActions, ISNULL(act.OverdueActions, 0) AS OverdueActions,
       act.NextDueDate, r.Notes, r.UpdatedAt
FROM risk.Register r
JOIN risk.Category cat ON cat.CategoryCode = r.CategoryCode
LEFT JOIN dim.Unit u ON u.UnitCode = r.UnitCode
LEFT JOIN dim.Contractor k ON k.ContractorID = r.ContractorID
LEFT JOIN a cur ON cur.RiskKey = r.RiskKey AND cur.rnc = 1 AND cur.Basis <> 'Target'
LEFT JOIN a inh ON inh.RiskKey = r.RiskKey AND inh.Basis = 'Inherent' AND inh.rnb = 1
LEFT JOIN a tgt ON tgt.RiskKey = r.RiskKey AND tgt.Basis = 'Target' AND tgt.rnb = 1
LEFT JOIN a prv ON prv.RiskKey = r.RiskKey AND prv.rnc = 2 AND prv.Basis <> 'Target'
LEFT JOIN risk.ScaleProbability sp ON sp.Score = cur.Probability
LEFT JOIN risk.ScaleImpact si ON si.Score = cur.ImpactSchedule
LEFT JOIN act ON act.RiskKey = r.RiskKey
OUTER APPLY risk.fn_Level(cur.Score) lv;
GO
/* every assessment (history) for trend charts */
CREATE OR ALTER VIEW rpt.FactRiskAssessment AS
SELECT x.AssessmentKey, x.RiskKey, r.RiskID, x.AssessDate, CONVERT(int, FORMAT(x.AssessDate, 'yyyyMMdd')) AS DateKey, x.Basis,
       x.Probability, x.ImpactSchedule, x.ImpactCost, x.ImpactHSE, x.ImpactQuality, x.ImpactReputation, x.Impact, x.Score,
       lv.LevelCode, lv.LevelName, x.ScheduleDaysML, x.CostML, x.Currency, x.AssessedBy, m.MeetingNo, x.Note
FROM risk.Assessment x JOIN risk.Register r ON r.RiskKey = x.RiskKey
LEFT JOIN risk.Meeting m ON m.MeetingKey = x.MeetingKey
OUTER APPLY risk.fn_Level(x.Score) lv;
GO
/* 5 x 5 matrix, every cell, with the number of live threats now and before response */
CREATE OR ALTER VIEW rpt.RiskHeatMap AS
SELECT p.Score AS Probability, p.Label AS ProbabilityLabel, i.Score AS Impact, i.Label AS ImpactLabel,
       p.Score * i.Score AS CellScore, lv.LevelCode, lv.LevelName, lv.ColorHex,
       (SELECT COUNT(*) FROM rpt.DimRisk d WHERE d.IsLive = 1 AND d.RiskType = 'Threat' AND d.Probability = p.Score AND d.Impact = i.Score) AS CurrentRisks,
       (SELECT STRING_AGG(d.RiskID, ', ') FROM rpt.DimRisk d WHERE d.IsLive = 1 AND d.RiskType = 'Threat' AND d.Probability = p.Score AND d.Impact = i.Score) AS CurrentRiskIDs,
       (SELECT COUNT(*) FROM risk.Assessment x JOIN risk.Register r ON r.RiskKey = x.RiskKey
         WHERE r.Status IN ('Proposed', 'Open', 'Monitoring', 'Occurred') AND r.RiskType = 'Threat' AND x.Basis = 'Inherent'
           AND x.Probability = p.Score AND x.Impact = i.Score
           AND x.AssessDate = (SELECT MAX(y.AssessDate) FROM risk.Assessment y WHERE y.RiskKey = x.RiskKey AND y.Basis = 'Inherent')) AS InherentRisks
FROM risk.ScaleProbability p CROSS JOIN risk.ScaleImpact i
OUTER APPLY risk.fn_Level(p.Score * i.Score) lv;
GO
/* live threats ranked: score, then expected delay */
CREATE OR ALTER VIEW rpt.RiskTop AS
SELECT RANK() OVER (ORDER BY Score DESC, ExpectedDelayDays DESC, RiskID) AS RiskRank,
       RiskID, Title, Status, CategoryName, UnitCode, Contractor, RiskOwner, Probability, Impact, Score, LevelName,
       Trend, PreviousScore, InherentScore, TargetScore, ExpectedDelayDays, ResponseStrategy, OpenActions, OverdueActions, NextDueDate, ProximityDate
FROM rpt.DimRisk WHERE IsLive = 1 AND RiskType = 'Threat';
GO
CREATE OR ALTER VIEW rpt.RiskActions AS
SELECT a.ActionID, r.RiskID, r.Title AS RiskTitle, a.Description, a.ActionType, a.ActionOwner, k.Name AS Contractor,
       a.RaisedDate, a.DueDate, a.RevisedDueDate, COALESCE(a.RevisedDueDate, a.DueDate) AS CurrentDueDate,
       a.Status, a.PctComplete, a.CompletedDate,
       CASE WHEN a.Status IN ('Open', 'In Progress') AND COALESCE(a.RevisedDueDate, a.DueDate) < CAST(GETDATE() AS date)
            THEN DATEDIFF(day, COALESCE(a.RevisedDueDate, a.DueDate), CAST(GETDATE() AS date)) END AS DaysOverdue,
       CASE WHEN a.Status IN ('Open', 'In Progress') AND COALESCE(a.RevisedDueDate, a.DueDate) < CAST(GETDATE() AS date) THEN 'Overdue'
            WHEN a.Status IN ('Open', 'In Progress') AND COALESCE(a.RevisedDueDate, a.DueDate) <= DATEADD(day, 7, CAST(GETDATE() AS date)) THEN 'Due in 7 days'
            ELSE a.Status END AS DueStatus,
       m.MeetingNo, a.Note
FROM risk.Action a JOIN risk.Register r ON r.RiskKey = a.RiskKey
LEFT JOIN dim.Contractor k ON k.ContractorID = a.ContractorID
LEFT JOIN risk.Meeting m ON m.MeetingKey = a.MeetingKey;
GO
/* newest value of every KRI, and whether a live risk covers it */
CREATE OR ALTER VIEW rpt.RiskIndicatorStatus AS
SELECT v.DataDate, v.IndicatorCode, i.IndicatorName, i.IndicatorNameFa, i.ScopeType, v.ScopeKey, v.ScopeName, v.Value,
       i.UnitOfMeasure, i.Direction, i.AmberAt, i.RedAt, v.RAG,
       CASE v.RAG WHEN 'R' THEN 'Red' WHEN 'A' THEN 'Amber' ELSE 'Green' END AS RAGName, v.Detail,
       pv.Value AS PreviousValue, pv.DataDate AS PreviousDate,
       (SELECT STRING_AGG(x.RiskID, ', ') FROM (
            SELECT r.RiskID FROM risk.Register r
            WHERE r.Status NOT IN ('Closed', 'Rejected') AND r.IndicatorCode = v.IndicatorCode
              AND (r.IndicatorScope = v.ScopeKey OR r.IndicatorScope IS NULL)
            UNION   -- same category on the same unit (main unit or extra scope)
            SELECT r.RiskID FROM risk.Register r
            WHERE r.Status NOT IN ('Closed', 'Rejected') AND r.CategoryCode = i.CategoryCode AND i.ScopeType = 'Unit'
              AND (r.UnitCode = v.ScopeKey OR EXISTS (SELECT 1 FROM risk.Scope s WHERE s.RiskKey = r.RiskKey AND s.ScopeType = 'Unit' AND s.ScopeValue = v.ScopeKey))
            UNION   -- same category on the same contractor
            SELECT r.RiskID FROM risk.Register r JOIN dim.Contractor k ON k.ContractorID = r.ContractorID
            WHERE r.Status NOT IN ('Closed', 'Rejected') AND r.CategoryCode = i.CategoryCode AND i.ScopeType = 'Contractor'
              AND k.Code = LEFT(v.ScopeKey, CHARINDEX('/', v.ScopeKey + '/') - 1)) x) AS CoveredBy
FROM risk.IndicatorValue v JOIN risk.Indicator i ON i.IndicatorCode = v.IndicatorCode
OUTER APPLY (SELECT TOP 1 p.Value, p.DataDate FROM risk.IndicatorValue p
             WHERE p.IndicatorCode = v.IndicatorCode AND p.ScopeKey = v.ScopeKey AND p.DataDate < v.DataDate ORDER BY p.DataDate DESC) pv
WHERE v.DataDate = (SELECT MAX(DataDate) FROM risk.IndicatorValue);
GO
/* KRI history for trend charts */
CREATE OR ALTER VIEW rpt.FactRiskIndicator AS
SELECT v.DataDate, CONVERT(int, FORMAT(v.DataDate, 'yyyyMMdd')) AS DateKey, v.IndicatorCode, i.IndicatorName, v.ScopeKey, v.ScopeName,
       v.Value, v.RAG, i.AmberAt, i.RedAt
FROM risk.IndicatorValue v JOIN risk.Indicator i ON i.IndicatorCode = v.IndicatorCode;
GO
/* per construction unit: progress status beside its live risks (main unit or extra scope) */
CREATE OR ALTER VIEW rpt.RiskByUnit AS
WITH ru AS (
    SELECT d.RiskKey, d.UnitCode FROM rpt.DimRisk d WHERE d.IsLive = 1 AND d.UnitCode IS NOT NULL
    UNION
    SELECT s.RiskKey, s.ScopeValue FROM risk.Scope s JOIN rpt.DimRisk d ON d.RiskKey = s.RiskKey AND d.IsLive = 1 WHERE s.ScopeType = 'Unit')
SELECT u.UnitCode, u.UnitName, u.UnitWeight, u.PlanCum, u.ActualCum, u.SPI, u.WeightedVariance,
       COUNT(d.RiskKey) AS LiveRisks,
       SUM(CASE WHEN d.LevelCode IN ('HIGH', 'EXTREME') THEN 1 ELSE 0 END) AS HighRisks,
       MAX(d.Score) AS MaxScore, SUM(d.ExpectedDelayDays) AS ExpectedDelayDays,
       STRING_AGG(d.RiskID, ', ') WITHIN GROUP (ORDER BY d.Score DESC) AS RiskIDs
FROM rpt.UnitStatus u
LEFT JOIN ru ON ru.UnitCode = u.UnitCode
LEFT JOIN rpt.DimRisk d ON d.RiskKey = ru.RiskKey
WHERE u.PhaseName LIKE 'Construction%'
GROUP BY u.UnitCode, u.UnitName, u.UnitWeight, u.PlanCum, u.ActualCum, u.SPI, u.WeightedVariance;
GO
/* counts for the dashboard: by category / contractor / status / level */
CREATE OR ALTER VIEW rpt.RiskSummary AS
SELECT 'Category' AS GroupBy, CategoryName AS GroupValue, COUNT(*) AS LiveRisks,
       SUM(CASE WHEN LevelCode = 'EXTREME' THEN 1 ELSE 0 END) AS Extreme, SUM(CASE WHEN LevelCode = 'HIGH' THEN 1 ELSE 0 END) AS High,
       SUM(CASE WHEN LevelCode = 'MEDIUM' THEN 1 ELSE 0 END) AS Medium, SUM(CASE WHEN LevelCode = 'LOW' THEN 1 ELSE 0 END) AS Low,
       SUM(OverdueActions) AS OverdueActions, SUM(ExpectedDelayDays) AS ExpectedDelayDays
FROM rpt.DimRisk WHERE IsLive = 1 GROUP BY CategoryName
UNION ALL
SELECT 'Contractor', ISNULL(Contractor, '(project-wide)'), COUNT(*),
       SUM(CASE WHEN LevelCode = 'EXTREME' THEN 1 ELSE 0 END), SUM(CASE WHEN LevelCode = 'HIGH' THEN 1 ELSE 0 END),
       SUM(CASE WHEN LevelCode = 'MEDIUM' THEN 1 ELSE 0 END), SUM(CASE WHEN LevelCode = 'LOW' THEN 1 ELSE 0 END),
       SUM(OverdueActions), SUM(ExpectedDelayDays)
FROM rpt.DimRisk WHERE IsLive = 1 GROUP BY Contractor
UNION ALL
SELECT 'Status', Status, COUNT(*),
       SUM(CASE WHEN LevelCode = 'EXTREME' THEN 1 ELSE 0 END), SUM(CASE WHEN LevelCode = 'HIGH' THEN 1 ELSE 0 END),
       SUM(CASE WHEN LevelCode = 'MEDIUM' THEN 1 ELSE 0 END), SUM(CASE WHEN LevelCode = 'LOW' THEN 1 ELSE 0 END),
       SUM(OverdueActions), SUM(ExpectedDelayDays)
FROM rpt.DimRisk GROUP BY Status;
GO
