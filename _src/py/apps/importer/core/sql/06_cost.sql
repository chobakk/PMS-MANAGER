/* =====================================================================
   2026-11-05  Cost database (file "AC - Monthly.xlsx", 22-BI\...\Data).  Safe to re-run (keeps data).
   sqlcmd -S .\DATABASE_POWERBI -E -C -d PPC_Soleh -i sql\06_cost.sql
   One load = one dim.Snapshot row with SourceType 'Cost'; DataDate = last day of the last Jalali month
   that has actual cost, so each monthly file is kept and a reload of the same month replaces it.
   Amounts: CBS / AC-Monthly / EV are in CNY (the file converts Rial at a fixed IRR-per-CNY rate);
   the finance and contracts sheets are in IRR (column Currency says so).
   ===================================================================== */
SET NOCOUNT ON;
GO
IF SCHEMA_ID('cost') IS NULL EXEC ('CREATE SCHEMA cost');
GO
IF OBJECT_ID('cost.Code') IS NULL
CREATE TABLE cost.Code (                       -- cost breakdown structure (CBS)
    CostCode    nvarchar(20)  NOT NULL PRIMARY KEY,   -- 1, 1.3, 1.3.2.1 ... ; TOTAL
    ParentCode  nvarchar(20)  NULL,
    Lvl         tinyint       NOT NULL,
    CostName    nvarchar(200) NOT NULL,
    SortOrder   int           NOT NULL
);
GO
IF OBJECT_ID('cost.CBS') IS NULL
CREATE TABLE cost.CBS (                        -- sheet CBS.: status of each cost package
    SnapshotID  int           NOT NULL REFERENCES dim.Snapshot,
    CostCode    nvarchar(20)  NOT NULL REFERENCES cost.Code,
    Weight      float NULL,                    -- ارزش وزنی
    BAC         float NULL,                    -- بودجه مصوب
    ACToDate    float NULL,                    -- هزینه واقعی ثبت‌شده تا کنون
    EV          float NULL,                    -- ارزش کسب‌شده
    CV          float NULL,                    -- انحراف هزینه (EV - AC)
    CPI         float NULL,                    -- EV / AC
    ACShare     float NULL,                    -- column I: share of the total actual cost
    CONSTRAINT PK_CostCBS PRIMARY KEY (SnapshotID, CostCode)
);
GO
IF OBJECT_ID('cost.ActualMonthly') IS NULL
CREATE TABLE cost.ActualMonthly (              -- sheet AC-Monthly: actual cost per package per Jalali month
    SnapshotID  int           NOT NULL REFERENCES dim.Snapshot,
    CostCode    nvarchar(20)  NOT NULL REFERENCES cost.Code,
    JYear       smallint      NOT NULL,
    JMonth      tinyint       NOT NULL,
    MonthStart  date          NOT NULL,        -- Gregorian date of the 1st of the Jalali month
    DateKey     int           NOT NULL,
    Amount      float         NOT NULL,
    Currency    varchar(4)    NOT NULL DEFAULT 'CNY',
    CONSTRAINT PK_CostActualMonthly PRIMARY KEY (SnapshotID, CostCode, JYear, JMonth)
);
GO
IF OBJECT_ID('cost.FinanceMonthly') IS NULL
CREATE TABLE cost.FinanceMonthly (             -- sheet واحد مالی: finance unit cost titles per month (IRR)
    SnapshotID  int           NOT NULL REFERENCES dim.Snapshot,
    RowNo       int           NOT NULL,
    CostTitle   nvarchar(200) NOT NULL,
    JYear       smallint      NOT NULL,
    JMonth      tinyint       NOT NULL,
    MonthStart  date          NOT NULL,
    DateKey     int           NOT NULL,
    Amount      float         NOT NULL,
    Currency    varchar(4)    NOT NULL DEFAULT 'IRR',
    IsTotal     bit           NOT NULL DEFAULT 0,
    CONSTRAINT PK_CostFinanceMonthly PRIMARY KEY (SnapshotID, RowNo, JYear, JMonth)
);
GO
IF OBJECT_ID('cost.ContractorInvoice') IS NULL
CREATE TABLE cost.ContractorInvoice (          -- sheet امورقراردادها: contractor invoices by unit
    SnapshotID     int           NOT NULL REFERENCES dim.Snapshot,
    RowNo          int           NOT NULL,
    ContractorName nvarchar(80)  NOT NULL,
    ContractorID   tinyint       NULL REFERENCES dim.Contractor,
    ContractNo     nvarchar(40)  NULL,         -- ContractorPreNo, e.g. ARUP-CN-C-202
    InvoiceNo      nvarchar(20)  NULL,
    Discipline     nvarchar(60)  NULL,
    UnitCode       nvarchar(20)  NULL,         -- 45, 53 ... or All Unit
    MainCost       float         NULL,
    Cost           float         NULL,
    Currency       varchar(4)    NULL,
    JYear          smallint      NULL,
    JMonth         tinyint       NULL,
    MonthStart     date          NULL,
    DateKey        int           NULL,
    CONSTRAINT PK_CostContractorInvoice PRIMARY KEY (SnapshotID, RowNo)
);
GO
IF OBJECT_ID('cost.EVCurve') IS NULL
CREATE TABLE cost.EVCurve (                    -- sheet EV, columns A-E: progress and earned value by date
    SnapshotID  int     NOT NULL REFERENCES dim.Snapshot,
    DateKey     int     NOT NULL,
    [Date]      date    NOT NULL,
    CumPct      float   NULL,
    IntervalPct float   NULL,
    EV          float   NULL,
    CONSTRAINT PK_CostEVCurve PRIMARY KEY (SnapshotID, DateKey)
);
GO
IF OBJECT_ID('cost.IncomeMonthly') IS NULL
CREATE TABLE cost.IncomeMonthly (              -- sheet EV, columns T-Z: monthly progress and income
    SnapshotID      int      NOT NULL REFERENCES dim.Snapshot,
    JYear           smallint NOT NULL,
    JMonth          tinyint  NOT NULL,
    MonthStart      date     NOT NULL,
    DateKey         int      NOT NULL,
    ActualCumPct    float    NULL,             -- Actual % cumulative
    IntervalPct     float    NULL,             -- Actual % in the month
    ProgressDistPct float    NULL,             -- share of the year's progress
    IncomeCNY       float    NULL,
    CNYRateIRR      float    NULL,             -- IRR per CNY in the month
    IncomeIRR       float    NULL,
    CONSTRAINT PK_CostIncomeMonthly PRIMARY KEY (SnapshotID, JYear, JMonth)
);
GO
IF OBJECT_ID('cost.Statement') IS NULL
CREATE TABLE cost.Statement (                  -- sheet درآمد خالص: progress statements / liquidity received
    SnapshotID  int            NOT NULL REFERENCES dim.Snapshot,
    RowNo       int            NOT NULL,
    Section     nvarchar(200)  NULL,
    Description nvarchar(300)  NOT NULL,
    Amount      float          NULL,           -- NULL where the file shows #REF!
    Currency    nvarchar(20)   NULL,           -- دلار / یوآن / ریال as written
    Note        nvarchar(100)  NULL,           -- ناخالص / خالص
    ColH        float NULL, ColI float NULL, ColX float NULL, ColZ float NULL,
    Remark      nvarchar(300)  NULL,
    IsTotal     bit            NOT NULL DEFAULT 0,
    CONSTRAINT PK_CostStatement PRIMARY KEY (SnapshotID, RowNo)
);
GO
IF OBJECT_ID('cost.ProjectFigure') IS NULL
CREATE TABLE cost.ProjectFigure (              -- single figures: contract amount, budget, totals, CPI ...
    SnapshotID  int           NOT NULL REFERENCES dim.Snapshot,
    Item        nvarchar(80)  NOT NULL,
    Value       float         NULL,
    Currency    varchar(4)    NULL,
    SourceCell  varchar(30)   NULL,
    CONSTRAINT PK_CostProjectFigure PRIMARY KEY (SnapshotID, Item)
);
GO
IF COL_LENGTH('cost.ProjectFigure', 'TextValue') IS NULL
    ALTER TABLE cost.ProjectFigure ADD TextValue nvarchar(200) NULL;   -- invoice no, invoice date, work period
GO
IF OBJECT_ID('cost.ContractUnit') IS NULL
CREATE TABLE cost.ContractUnit (               -- sheet Contract (client invoice): price and progress per unit / phase
    SnapshotID   int           NOT NULL REFERENCES dim.Snapshot,
    RowNo        int           NOT NULL,
    Kind         varchar(10)   NOT NULL,       -- Unit / Phase
    UnitCode     nvarchar(20)  NULL,           -- 52, 59,79, 91,92 ...
    ItemNo       int           NULL,
    WorkName     nvarchar(200) NOT NULL,
    WeightPct    float         NULL,           -- H: % of total planned work
    PriceRMB     float         NULL,           -- I
    PriceAltRMB  float         NULL,           -- P (alternate price)
    ProgressPct  float         NULL,           -- N: unit progress
    CONSTRAINT PK_CostContractUnit PRIMARY KEY (SnapshotID, RowNo)
);
GO
