/* =====================================================================
   PPC_Soleh schema.  Re-running this file DROPS ALL DATA.
   sqlcmd -S .\DATABASE_POWERBI -E -C -d PPC_Soleh -i sql\02_schema.sql
   Layers:
     stg  scratch tables the loader bulk-copies into (emptied every load)
     dim  lists (dates, contractors, units, activities, trades, machines...)
     fact numbers, one row per snapshot (file) x item
     map  links between sources (contractor activity -> PMS activity -> P6)
     p6   Primavera P6 data imported from XER files
     qc   data-quality: error cells, check results, change log
     rpt  views for Power BI / Excel          (sql\04_views.sql)
     exp  views shaped for export (P6, Excel)  (sql\04_views.sql)
   Percentages are stored 0..1.  Every fact row has SnapshotID + DateKey.
   ===================================================================== */
SET NOCOUNT ON;
GO
-- drop everything (views first, then tables) ---------------------------
DECLARE @s nvarchar(max) = N'';
SELECT @s += N'DROP VIEW ' + QUOTENAME(SCHEMA_NAME(schema_id)) + N'.' + QUOTENAME(name) + N';'
FROM sys.views WHERE SCHEMA_NAME(schema_id) IN (N'rpt', N'exp');
EXEC (@s);
SET @s = N'';
SELECT @s += N'DROP PROCEDURE ' + QUOTENAME(SCHEMA_NAME(schema_id)) + N'.' + QUOTENAME(name) + N';'
FROM sys.procedures WHERE SCHEMA_NAME(schema_id) IN (N'etl');
EXEC (@s);
SET @s = N'';
SELECT @s += N'ALTER TABLE ' + QUOTENAME(SCHEMA_NAME(t.schema_id)) + N'.' + QUOTENAME(t.name)
           + N' DROP CONSTRAINT ' + QUOTENAME(f.name) + N';'
FROM sys.foreign_keys f JOIN sys.tables t ON t.object_id = f.parent_object_id;
EXEC (@s);
SET @s = N'';
SELECT @s += N'DROP TABLE ' + QUOTENAME(SCHEMA_NAME(schema_id)) + N'.' + QUOTENAME(name) + N';'
FROM sys.tables WHERE SCHEMA_NAME(schema_id) IN (N'stg', N'dim', N'fact', N'map', N'p6', N'qc');
EXEC (@s);
GO
IF SCHEMA_ID(N'stg')  IS NULL EXEC (N'CREATE SCHEMA stg');
IF SCHEMA_ID(N'dim')  IS NULL EXEC (N'CREATE SCHEMA dim');
IF SCHEMA_ID(N'fact') IS NULL EXEC (N'CREATE SCHEMA fact');
IF SCHEMA_ID(N'map')  IS NULL EXEC (N'CREATE SCHEMA map');
IF SCHEMA_ID(N'p6')   IS NULL EXEC (N'CREATE SCHEMA p6');
IF SCHEMA_ID(N'qc')   IS NULL EXEC (N'CREATE SCHEMA qc');
IF SCHEMA_ID(N'rpt')  IS NULL EXEC (N'CREATE SCHEMA rpt');
IF SCHEMA_ID(N'exp')  IS NULL EXEC (N'CREATE SCHEMA exp');
IF SCHEMA_ID(N'etl')  IS NULL EXEC (N'CREATE SCHEMA etl');
GO

/* ============================== dim ============================== */
CREATE TABLE dim.[Date] (
    DateKey          int          NOT NULL PRIMARY KEY,      -- yyyymmdd
    [Date]           date         NOT NULL UNIQUE,
    [Year]           smallint     NOT NULL,
    [Quarter]        tinyint      NOT NULL,
    [Month]          tinyint      NOT NULL,
    MonthName        char(3)      NOT NULL,
    YearMonth        char(7)      NOT NULL,                  -- 2026-11
    [Day]            tinyint      NOT NULL,
    DayOfWeek        tinyint      NOT NULL,                  -- 1=Sat .. 7=Fri (Iranian week)
    DayName          varchar(9)   NOT NULL,
    IsFriday         bit          NOT NULL,
    WeekEnd          date         NOT NULL,                  -- the Friday that closes this week (weekly cut-off)
    ProjectWeekNo    int          NULL,                      -- 1 = week containing 2025-04-22
    ProjectDayNo     int          NULL,                      -- 1 = 2025-04-22
    PeriodEnd        date         NOT NULL,                  -- monthly period 26 -> 25 ; the 25th that closes it
    PeriodName       char(7)      NOT NULL,                  -- e.g. 2026-11 = 26-Oct .. 25-Nov
    JYear            smallint     NOT NULL,
    JMonth           tinyint      NOT NULL,
    JDay             tinyint      NOT NULL,
    JDate            char(10)     NOT NULL,                  -- 1405/08/12
    JYearMonth       char(7)      NOT NULL,                  -- 1405/08
    JMonthName       nvarchar(12) NOT NULL,
    JMonthNameEn     varchar(12)  NOT NULL
);

CREATE TABLE dim.Contractor (
    ContractorID   tinyint       NOT NULL PRIMARY KEY,
    Code           varchar(12)   NOT NULL UNIQUE,
    Name           nvarchar(80)  NOT NULL,
    Role           nvarchar(40)  NULL,          -- Subcontractor / Construction Manager / ...
    Status         varchar(10)   NOT NULL,      -- Active / Settled
    SortOrder      tinyint       NOT NULL
);
CREATE TABLE dim.ContractorAlias (
    Alias          nvarchar(80)  NOT NULL PRIMARY KEY,   -- compared trimmed, case-insensitive
    ContractorID   tinyint       NOT NULL REFERENCES dim.Contractor
);

CREATE TABLE dim.Phase (
    PhaseCode      varchar(20)   NOT NULL PRIMARY KEY,   -- Mob, Construction, Pre-Com, AsC
    PhaseName      nvarchar(80)  NOT NULL,
    ActivityID     varchar(40)   NULL,                   -- O.2.CM ...
    SortOrder      tinyint       NOT NULL
);

CREATE TABLE dim.Unit (
    UnitCode       nvarchar(60)   NOT NULL PRIMARY KEY,   -- '20', '91&92', 'Mob', 'Pre-Com-20'
    UnitNo         varchar(10)   NULL,                   -- '20' for both '20' and 'Pre-Com-20'
    UnitName       nvarchar(120) NULL,
    PhaseCode      varchar(20)   NULL REFERENCES dim.Phase,
    SortOrder      int           NULL
);

CREATE TABLE dim.Discipline (
    DisciplineID   smallint      IDENTITY PRIMARY KEY,
    Name           nvarchar(80)  NOT NULL UNIQUE,        -- as written in the file
    NameStd        nvarchar(80)  NOT NULL                -- harmonised (Fix/Fixed, Instrument/Instrumentation)
);

/* PMS-Overall activity tree (our WBS). One row per Activity ID, kept forever. */
CREATE TABLE dim.Activity (
    ActivityKey            int            IDENTITY PRIMARY KEY,
    ActivityID             varchar(60)    NOT NULL UNIQUE,     -- col K  e.g. O.2.CI.20.CV.0410
    ParentActivityID       varchar(60)    NULL,                -- col J
    LVL                    tinyint        NULL,                -- col B
    RowNo                  int            NULL,                -- col L (row in PMS-Overall)
    ActivityName           nvarchar(300)  NULL,                -- col U
    PhaseCode              varchar(20)    NULL,
    UnitCode               nvarchar(60)    NULL,                -- col F
    DisciplineID           smallint       NULL REFERENCES dim.Discipline,  -- col E
    Tag                    nvarchar(80)   NULL,                -- col G (own or nearest parent)
    TagOwn                 nvarchar(80)   NULL,                -- col G as written on this row
    SubContractorText      nvarchar(80)   NULL,                -- col H as written
    ContractorID           tinyint        NULL REFERENCES dim.Contractor,  -- resolved, inherited down the tree
    SubContractorActivityID varchar(60)   NULL,                -- col I
    L2Name nvarchar(300) NULL, L3Name nvarchar(300) NULL, L4Name nvarchar(300) NULL,
    L5Name nvarchar(300) NULL, L6Name nvarchar(300) NULL, L7Name nvarchar(300) NULL, L8Name nvarchar(300) NULL,
    IsLeaf                 bit            NULL,
    PlanStart              date           NULL,                -- col AN
    PlanFinish             date           NULL,                -- col AO
    PlanDuration           int            NULL,                -- col AR
    FirstSnapshotID        int            NULL,
    LastSnapshotID         int            NULL
);
CREATE INDEX IX_Activity_Parent ON dim.Activity(ParentActivityID);
CREATE INDEX IX_Activity_Unit   ON dim.Activity(UnitCode, DisciplineID);

/* Contractor's own WBS rows (from their weekly DB and our daily contractor sheets). */
CREATE TABLE dim.ContractorActivity (
    CActKey            int            IDENTITY PRIMARY KEY,
    ContractorID       tinyint        NOT NULL REFERENCES dim.Contractor,
    Package            varchar(20)    NOT NULL,   -- EHD: ED1 ; FRJ: PILING, PR5301, EXTRA ; SOI: PMS1, PMS2
    ActivityID         varchar(80)    NOT NULL,   -- ED1.MO.0100, SI1.CI.45..., FRJE.<tag>
    ParentActivityID   varchar(80)    NULL,
    LVL                tinyint        NULL,
    ActivityName       nvarchar(300)  NULL,
    UnitCode           nvarchar(60)    NULL,
    Discipline         nvarchar(80)   NULL,
    WorkPackage        nvarchar(120)  NULL,
    Tag                nvarchar(80)   NULL,
    P6ID               varchar(60)    NULL,
    UOM                nvarchar(20)   NULL,
    Price              float          NULL,
    PlanStart          date           NULL,
    PlanFinish         date           NULL,
    PlanDuration       int            NULL,
    IsLeaf             bit            NULL,
    FirstSnapshotID    int            NULL,
    LastSnapshotID     int            NULL,
    CONSTRAINT UQ_CAct UNIQUE (ContractorID, Package, ActivityID)
);

CREATE TABLE dim.MobActivity (
    MobActivityKey   int            IDENTITY PRIMARY KEY,
    Building         nvarchar(200)  NOT NULL,   -- group (structure)
    ActivityName     nvarchar(300)  NOT NULL,
    IsBuildingRow    bit            NOT NULL,   -- summary row of the building
    CONSTRAINT UQ_Mob UNIQUE (Building, ActivityName)
);

CREATE TABLE dim.Trade (
    TradeCode      varchar(20)   NOT NULL PRIMARY KEY,   -- DCCB.03
    GroupCode      varchar(10)   NULL,                   -- DCCB
    GroupName      nvarchar(80)  NULL,                   -- Civil & Building
    TradeName      nvarchar(120) NULL,                   -- Bar Bender / Bolt Man
    DirectIndirect varchar(8)    NULL,                   -- Direct / Indirect
    SortOrder      int           NULL
);

CREATE TABLE dim.Machine (
    MachineCode    varchar(20)   NOT NULL PRIMARY KEY,   -- MCV001
    Class          nvarchar(40)  NULL,                   -- Heavy / Workshop / ...
    Discipline     nvarchar(40)  NULL,
    MachineName    nvarchar(120) NULL,
    SortOrder      int           NULL
);

/* One loaded file = one snapshot.  Reloading the same SourceType + DataDate replaces it. */
CREATE TABLE dim.Snapshot (
    SnapshotID     int            IDENTITY PRIMARY KEY,
    SourceType     varchar(20)    NOT NULL,   -- DailyPMS, WeeklyEHD, WeeklyFRJ, WeeklySOI, Mobilization, P6
    ContractorID   tinyint        NULL REFERENCES dim.Contractor,
    DataDate       date           NOT NULL,
    DateKey        int            NOT NULL,
    DateInFile     date           NULL,       -- date read inside the file (to compare with the name)
    FileName       nvarchar(260)  NOT NULL,
    FilePath       nvarchar(400)  NULL,
    FileModified   datetime2(0)   NULL,
    FileSizeKB     int            NULL,
    FileSHA1       char(40)       NULL,
    LoadedAt       datetime2(0)   NOT NULL DEFAULT SYSDATETIME(),
    LoadedBy       nvarchar(80)   NOT NULL DEFAULT SUSER_SNAME(),
    Notes          nvarchar(400)  NULL,
    PlanVersionID  int            NULL,       -- baseline curve this daily file carries
    CONSTRAINT UQ_Snapshot UNIQUE (SourceType, DataDate)
);

/* ============================== fact ============================== */
/* PMS-Overall: one row per snapshot x activity (all levels). */
CREATE TABLE fact.ActivityProgress (
    SnapshotID     int     NOT NULL REFERENCES dim.Snapshot,
    DateKey        int     NOT NULL,
    ActivityKey    int     NOT NULL REFERENCES dim.Activity,
    WV             float   NULL,   -- weight vs parent  (col V)
    WF             float   NULL,   -- weight vs project (col W)
    PlanLast       float   NULL,   -- Up to Last Plan%  (Z)
    ActualLast     float   NULL,   -- Up to Last Actual% (AA)
    PlanToday      float   NULL,   -- (AB)
    ActualToday    float   NULL,   -- (AC)
    PlanCum        float   NULL,   -- Up to Now Plan%   (AD)
    ActualCum      float   NULL,   -- Up to Now Actual% (AE)
    ActualStart    date    NULL,   -- (AW)
    ActualFinish   date    NULL,   -- (AX)
    CONSTRAINT PK_ActivityProgress PRIMARY KEY (SnapshotID, ActivityKey)
);
CREATE INDEX IX_AP_Activity ON fact.ActivityProgress(ActivityKey, DateKey) INCLUDE (PlanCum, ActualCum, WF);

/* PMS-Overall plan curve (cols AZ:...), one version per baseline. Loaded only when it changes. */
CREATE TABLE dim.PlanVersion (
    PlanVersionID  int            IDENTITY PRIMARY KEY,
    SourceType     varchar(20)    NOT NULL,   -- DailyPMS / WeeklyEHD / ...
    ContractorID   tinyint        NULL,
    Package        varchar(20)    NULL,
    VersionName    nvarchar(120)  NOT NULL,
    CurveSHA1      char(40)       NOT NULL,
    FromSnapshotID int            NULL,
    FirstUsed      date           NULL,
    LoadedAt       datetime2(0)   NOT NULL DEFAULT SYSDATETIME(),
    CONSTRAINT UQ_PlanVersion UNIQUE (SourceType, ContractorID, Package, CurveSHA1)
);
CREATE TABLE fact.ActivityPlanCurve (
    PlanVersionID  int     NOT NULL,
    ActivityKey    int     NOT NULL,
    DateKey        int     NOT NULL,
    PlanCum        real    NOT NULL
);
CREATE CLUSTERED COLUMNSTORE INDEX CCI_ActivityPlanCurve ON fact.ActivityPlanCurve;
/* PMS-Overall actual curve (block 'Actual', right of the plan curve): daily actual % of every activity
   since 2025-04-22.  Kept only from the newest daily file (replaced when a newer file loads). */
CREATE TABLE fact.ActivityActualCurve (
    FromSnapshotID int     NOT NULL,
    ActivityKey    int     NOT NULL,
    DateKey        int     NOT NULL,
    ActualCum      real    NOT NULL
);
CREATE CLUSTERED COLUMNSTORE INDEX CCI_ActivityActualCurve ON fact.ActivityActualCurve;

/* Contractor progress: one row per snapshot x contractor activity. */
CREATE TABLE fact.ContractorProgress (
    SnapshotID        int     NOT NULL REFERENCES dim.Snapshot,
    DateKey           int     NOT NULL,
    CActKey           int     NOT NULL REFERENCES dim.ContractorActivity,
    SourceSheet       varchar(30) NOT NULL,   -- SOL1, Ehds, PMS 1, WBS -REV01 ...
    WV                float   NULL,
    WF                float   NULL,
    EstContract       float   NULL,
    EstNew            float   NULL,
    QtyLast           float   NULL,   -- up to last (day or week)
    ActualLast        float   NULL,   -- actual % up to last (day or week)
    QtyPeriod         float   NULL,   -- today (daily) or this week (weekly)
    QtyCum            float   NULL,   -- up to now
    PlanQtyCum        float   NULL,
    PlanPeriod        float   NULL,   -- plan % of this week (weekly DBs)
    ActualPeriod      float   NULL,   -- actual % of this week / today
    PlanCum           float   NULL,   -- official cumulative plan %
    ActualCum         float   NULL,   -- official cumulative actual %
    PlanCumAlt        float   NULL,   -- the file's second 'up to now' figure (re-plan basis), kept for reference
    ActualCumAlt      float   NULL,
    ContractorPct     float   NULL,   -- 'Subcontractor Pro%' in our daily sheets
    ActualStart       date    NULL,
    ActualFinish      date    NULL,
    Remark            nvarchar(300) NULL,
    CONSTRAINT PK_ContractorProgress PRIMARY KEY (SnapshotID, CActKey, SourceSheet)
);
CREATE INDEX IX_CP_CAct ON fact.ContractorProgress(CActKey, DateKey);

/* Weekly SPI history as reported in each contractor DB (lets us back-fill weeks never loaded). */
CREATE TABLE fact.ContractorWeeklyKPI (
    SnapshotID     int          NOT NULL REFERENCES dim.Snapshot,
    ContractorID   tinyint      NOT NULL,
    Package        varchar(20)  NOT NULL,
    WeekLabel      nvarchar(20) NULL,
    WeekEndDate    date         NOT NULL,
    PlanValue      float        NULL,
    ActualValue    float        NULL,
    SPI            float        NULL,
    Basis          varchar(10)  NOT NULL,     -- Pct or Count
    CONSTRAINT PK_CWK PRIMARY KEY (SnapshotID, Package, WeekEndDate, Basis)
);

CREATE TABLE fact.Manpower (
    SnapshotID     int          NOT NULL REFERENCES dim.Snapshot,
    DateKey        int          NOT NULL,
    ContractorID   tinyint      NOT NULL REFERENCES dim.Contractor,
    TradeCode      varchar(20)  NOT NULL REFERENCES dim.Trade,
    IsLocal        bit          NOT NULL,
    Shift          char(1)      NOT NULL,     -- D day, N night, R rest
    Headcount      float        NOT NULL,
    CONSTRAINT PK_Manpower PRIMARY KEY (SnapshotID, ContractorID, TradeCode, IsLocal, Shift)
);

CREATE TABLE fact.Machinery (
    SnapshotID     int          NOT NULL REFERENCES dim.Snapshot,
    DateKey        int          NOT NULL,
    ContractorID   tinyint      NOT NULL REFERENCES dim.Contractor,
    MachineCode    varchar(20)  NOT NULL REFERENCES dim.Machine,
    Status         char(1)      NOT NULL,     -- D day, N night, I idle, R repair
    Qty            float        NOT NULL,
    CONSTRAINT PK_Machinery PRIMARY KEY (SnapshotID, ContractorID, MachineCode, Status)
);

CREATE TABLE fact.SiteDaily (
    SnapshotID     int           NOT NULL PRIMARY KEY REFERENCES dim.Snapshot,
    DateKey        int           NOT NULL,
    ReportNo       varchar(10)   NULL,
    Weather        nvarchar(40)  NULL,
    TempText1      nvarchar(20)  NULL,
    TempText2      nvarchar(20)  NULL,
    ManHoursCum    float         NULL,       -- Cov-P M13
    DirectToday    float         NULL,       -- Cov-P R13
    IndirectToday  float         NULL,       -- Cov-P T13
    ProjectPlanCum float         NULL,       -- Cov-P S21 (2026-11-05)
    ProjectActualCum float       NULL        -- Cov-P V21
);

CREATE TABLE fact.MobProgress (
    SnapshotID      int            NOT NULL REFERENCES dim.Snapshot,
    DateKey         int            NOT NULL,
    MobActivityKey  int            NOT NULL REFERENCES dim.MobActivity,
    RowNo           int            NULL,
    WF              float          NULL,
    PlanPct         float          NULL,
    ActualPct       float          NULL,
    PlanStart       date           NULL,
    PlanFinish      date           NULL,
    Duration        int            NULL,
    Priority        nvarchar(20)   NULL,
    MaterialStatus  nvarchar(200)  NULL,
    RequestNo       nvarchar(60)   NULL,
    Responsible     nvarchar(120)  NULL,
    IsCritical      bit            NULL,
    CONSTRAINT PK_MobProgress PRIMARY KEY (SnapshotID, MobActivityKey)
);

/* Tag quantity status sheets of the daily PMS (Piling, Concrete Pouring, Steel Structure, Summary). */
CREATE TABLE fact.TagQuantity (
    SnapshotID     int            NOT NULL REFERENCES dim.Snapshot,
    DateKey        int            NOT NULL,
    SourceSheet    varchar(30)    NOT NULL,
    RowNo          int            NOT NULL,
    Phase          nvarchar(40)   NULL,
    UnitCode       nvarchar(60)    NULL,
    Category       nvarchar(60)   NULL,
    Tag            nvarchar(80)   NULL,
    Item           nvarchar(200)  NULL,
    Measure        nvarchar(60)   NOT NULL,   -- Estimate, DWG Received, Done, Remain, Front, ...
    Value          float          NOT NULL,
    SubContractor  nvarchar(80)   NULL,
    Priority       nvarchar(40)   NULL,
    Side           nvarchar(20)   NULL,
    Maker          nvarchar(120)  NULL,
    Remark         nvarchar(300)  NULL,
    CONSTRAINT PK_TagQuantity PRIMARY KEY (SnapshotID, SourceSheet, RowNo, Measure)
);
-- fact.Narrative and fact.ContractorDaily: see sql\05_history_additions.sql (run after this file)

/* ============================== map ============================== */
CREATE TABLE map.ContractorToPMS (
    CActKey        int           NOT NULL PRIMARY KEY REFERENCES dim.ContractorActivity,
    ActivityKey    int           NULL REFERENCES dim.Activity,   -- NULL = checked, no PMS row
    MatchMethod    varchar(20)   NOT NULL,   -- SubActID, TagName, Tag, Manual
    IsManual       bit           NOT NULL DEFAULT 0,
    Note           nvarchar(200) NULL,
    UpdatedAt      datetime2(0)  NOT NULL DEFAULT SYSDATETIME()
);
CREATE TABLE map.ActivityToP6 (
    ActivityKey    int           NOT NULL REFERENCES dim.Activity,
    P6ProjectID    nvarchar(40)  NOT NULL,
    task_code      nvarchar(60)  NOT NULL,
    MatchMethod    varchar(20)   NOT NULL,
    IsManual       bit           NOT NULL DEFAULT 0,
    CONSTRAINT PK_ActivityToP6 PRIMARY KEY (ActivityKey, P6ProjectID)
);

/* ============================== p6 (from XER) ============================== */
CREATE TABLE p6.Import (
    P6ImportID     int            IDENTITY PRIMARY KEY,
    SnapshotID     int            NULL REFERENCES dim.Snapshot,
    FileName       nvarchar(260)  NOT NULL,
    ExportDate     datetime2(0)   NULL,
    LoadedAt       datetime2(0)   NOT NULL DEFAULT SYSDATETIME()
);
CREATE TABLE p6.Project (
    P6ImportID     int            NOT NULL REFERENCES p6.Import,
    proj_id        int            NOT NULL,
    proj_short_name nvarchar(60)  NULL,
    last_recalc_date datetime2(0) NULL,     -- data date
    plan_start_date datetime2(0)  NULL,
    scd_end_date   datetime2(0)   NULL,
    CONSTRAINT PK_p6Project PRIMARY KEY (P6ImportID, proj_id)
);
CREATE TABLE p6.WBS (
    P6ImportID     int            NOT NULL REFERENCES p6.Import,
    wbs_id         int            NOT NULL,
    proj_id        int            NULL,
    parent_wbs_id  int            NULL,
    wbs_short_name nvarchar(60)   NULL,
    wbs_name       nvarchar(200)  NULL,
    seq_num        int            NULL,
    CONSTRAINT PK_p6WBS PRIMARY KEY (P6ImportID, wbs_id)
);
CREATE TABLE p6.Task (
    P6ImportID           int            NOT NULL REFERENCES p6.Import,
    task_id              int            NOT NULL,
    proj_id              int            NULL,
    wbs_id               int            NULL,
    task_code            nvarchar(60)   NULL,
    task_name            nvarchar(300)  NULL,
    task_type            nvarchar(30)   NULL,
    status_code          nvarchar(30)   NULL,
    complete_pct_type    nvarchar(30)   NULL,
    phys_complete_pct    float          NULL,
    target_drtn_hr_cnt   float          NULL,
    remain_drtn_hr_cnt   float          NULL,
    total_float_hr_cnt   float          NULL,
    target_start_date    datetime2(0)   NULL,
    target_end_date      datetime2(0)   NULL,
    early_start_date     datetime2(0)   NULL,
    early_end_date       datetime2(0)   NULL,
    late_start_date      datetime2(0)   NULL,
    late_end_date        datetime2(0)   NULL,
    act_start_date       datetime2(0)   NULL,
    act_end_date         datetime2(0)   NULL,
    restart_date         datetime2(0)   NULL,
    reend_date           datetime2(0)   NULL,
    driving_path_flag    nvarchar(2)    NULL,
    CONSTRAINT PK_p6Task PRIMARY KEY (P6ImportID, task_id)
);
CREATE TABLE p6.TaskPred (
    P6ImportID     int            NOT NULL REFERENCES p6.Import,
    task_pred_id   int            NOT NULL,
    task_id        int            NULL,
    pred_task_id   int            NULL,
    pred_type      nvarchar(10)   NULL,
    lag_hr_cnt     float          NULL,
    CONSTRAINT PK_p6TaskPred PRIMARY KEY (P6ImportID, task_pred_id)
);

/* ============================== qc ============================== */
CREATE TABLE qc.ErrorCell (
    SnapshotID     int            NOT NULL REFERENCES dim.Snapshot,
    SheetName      nvarchar(60)   NOT NULL,
    CellRef        varchar(12)    NOT NULL,
    ErrorType      varchar(40)    NOT NULL,   -- #REF!, #N/A, #VALUE!, #DIV/0!, HiddenREF (inside IFERROR)
    Formula        nvarchar(1000) NULL,
    CONSTRAINT PK_ErrorCell PRIMARY KEY (SnapshotID, SheetName, CellRef)
);
CREATE TABLE qc.CheckResult (
    SnapshotID     int            NOT NULL REFERENCES dim.Snapshot,
    CheckName      nvarchar(120)  NOT NULL,
    Expected       nvarchar(100)  NULL,
    Actual         nvarchar(100)  NULL,
    Status         varchar(8)     NOT NULL,   -- Ok / Warning / Error
    Detail         nvarchar(400)  NULL,
    CONSTRAINT PK_CheckResult PRIMARY KEY (SnapshotID, CheckName)
);
CREATE TABLE qc.ChangeLog (
    ChangeID       int            IDENTITY PRIMARY KEY,
    SnapshotID     int            NOT NULL REFERENCES dim.Snapshot,
    ContractorID   tinyint        NULL,
    ChangeDate     nvarchar(20)   NULL,       -- as written (Jalali or Excel date)
    Item           nvarchar(200)  NULL,
    Description    nvarchar(400)  NULL,
    OldValue       nvarchar(100)  NULL,
    NewValue       nvarchar(100)  NULL,
    CoordinatedBy  nvarchar(200)  NULL
);
GO

/* ============================== reference data ============================== */
INSERT dim.Contractor (ContractorID, Code, Name, Role, Status, SortOrder) VALUES
 (1,  'ODCC',     N'ODCC',                     N'Construction Manager', 'Active', 1),
 (2,  'ODCC-TEH', N'ODCC - Tehran',            N'Construction Manager', 'Active', 2),
 (3,  'SOI',      N'Soleh Iran',               N'Subcontractor', 'Active', 3),
 (4,  'FRJ',      N'Sekaf & Farjoud',          N'Subcontractor', 'Active', 4),
 (5,  'EHD',      N'Ehdas',                    N'Subcontractor', 'Active', 5),
 (6,  'EXR',      N'Exir Sanat',               N'Subcontractor', 'Settled', 6),
 (7,  'IGC',      N'IGC',                      N'Subcontractor', 'Settled', 7),
 (8,  'IGC-ME',   N'IGC - ME',                 N'Subcontractor', 'Settled', 8),
 (9,  'FRK',      N'FRK',                      N'Subcontractor', 'Active', 9),
 (10, 'PTS',      N'PTS',                      N'Subcontractor', 'Active', 10),
 (11, 'OTHER',    N'Other',                    NULL,             'Active', 11),
 (12, 'PH22',     N'Phase 2-2 (unassigned)',   NULL,             'Active', 12),
 (13, 'MOB',      N'Mobilization (Consortium)',NULL,             'Active', 13);

INSERT dim.ContractorAlias (Alias, ContractorID) VALUES
 (N'ODCC',1),(N'ODCC - Tehran',2),(N'ODCC-Tehran',2),
 (N'SOLE IRAN',3),(N'Soleh Iran',3),(N'Souleh Iran',3),(N'SOI',3),(N'SOL',3),(N'SOL1',3),(N'SOL2',3),(N'Sol 1',3),(N'Sol 2',3),
 (N'SKF & FRJ',4),(N'SKF&FRJ',4),(N'FRJ',4),(N'Sekaf',4),(N'Farjoud',4),(N'Farjood',4),(N'Sekaf & Farjoud',4),(N'Farjoud - Sekaf',4),(N'FRJP',4),(N'FRJE',4),
 (N'Ehdas',5),(N'Ehds',5),(N'EHD',5),
 (N'Exir',6),(N'EXR',6),(N'EXR-P',6),(N'EXR-Mobilization',6),(N'Exir Sanat',6),
 (N'IGC',7),(N'IGC-ME',8),(N'FRK',9),(N'PTS',10),(N'Other',11),
 (N'Phase 2-2*',12),(N'Phase 2-2',12),(N'Mob',13),
 -- shared scopes: first named contractor is used, the full text stays in SubContractorText
 (N'Exir / SKF&FRJ',4),(N'Phase 2-2* / SKF&FRJ',4),(N'IGC / SOLE IRAN',3),(N'Exir / Sole Iran',3);

INSERT dim.Phase (PhaseCode, PhaseName, ActivityID, SortOrder) VALUES
 ('Mob', N'Mobilization & Demobilization', 'O.2.CM', 1),
 ('Construction', N'Construction & Installation - Overall', 'O.2.CI', 2),
 ('Pre-Com', N'Pre-Commissioning', 'O.2.Pre', 3),
 ('AsC', N'Assistance in Commissioning', 'O.2.AsC', 4);
GO
