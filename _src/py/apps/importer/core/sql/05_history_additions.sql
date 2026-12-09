/* =====================================================================
   2026-11-05  additions for the full history back-fill.  Safe to re-run (keeps data).
   sqlcmd -S .\DATABASE_POWERBI -E -C -d PPC_Soleh -i sql\05_history_additions.sql
   (02_schema.sql holds the same definitions for a rebuild from zero.)
   - fact.SiteDaily: project Plan/Actual from Cov-P S21/V21 (the only project figure in early files
     that have no PMS-Overall sheet)
   - fact.TagQuantity: contractor, priority, side, maker, remark of each tag
   - fact.Narrative: Cov-P "Narrative Report" lines, with unit and tag taken from the text
   - fact.ContractorDaily: Cnt-t rows (contractor x job phase x type), the day's value (column D)
   ===================================================================== */
SET NOCOUNT ON;
GO
IF COL_LENGTH('fact.SiteDaily', 'ProjectPlanCum') IS NULL
    ALTER TABLE fact.SiteDaily ADD ProjectPlanCum float NULL, ProjectActualCum float NULL;
GO
IF COL_LENGTH('fact.TagQuantity', 'SubContractor') IS NULL
    ALTER TABLE fact.TagQuantity ADD SubContractor nvarchar(80) NULL, Priority nvarchar(40) NULL,
        Side nvarchar(20) NULL, Maker nvarchar(120) NULL, Remark nvarchar(300) NULL;
GO
IF OBJECT_ID('fact.Narrative') IS NULL
CREATE TABLE fact.Narrative (
    SnapshotID     int            NOT NULL REFERENCES dim.Snapshot,
    DateKey        int            NOT NULL,
    Section        nvarchar(60)   NOT NULL,   -- Major Activities, Client Remark, ...
    LineNum         int            NOT NULL,
    RowNo          int            NULL,       -- Cov-P row
    [Text]         nvarchar(1000) NOT NULL,
    UnitCode       nvarchar(20)   NULL,       -- "IN UNIT 53" -> 53
    Tag            nvarchar(80)   NULL,       -- last "( ... )" in the line
    CONSTRAINT PK_Narrative PRIMARY KEY (SnapshotID, Section, LineNum)
);
GO
IF OBJECT_ID('fact.ContractorDaily') IS NULL
CREATE TABLE fact.ContractorDaily (
    SnapshotID     int            NOT NULL REFERENCES dim.Snapshot,
    DateKey        int            NOT NULL,
    RowNo          int            NOT NULL,   -- Cnt-t row
    ContractorText nvarchar(80)   NOT NULL,   -- as written (ODCC, EXR-66&86, SOI Civil & UG ...)
    ContractorID   tinyint        NULL REFERENCES dim.Contractor,
    JobPhase       nvarchar(200)  NULL,       -- Rebar, Excavation, ...
    UOM            nvarchar(20)   NULL,       -- Kg, m3 ...
    [Type]         nvarchar(40)   NULL,       -- Actual Progress / Actual QTY / Daily Manpower
    TodayValue     float          NULL,       -- column D = the report day
    TotalDone      float          NULL,
    MonthlyQty     float          NULL,
    CONSTRAINT PK_ContractorDaily PRIMARY KEY (SnapshotID, RowNo)
);
GO
/* plan curve versions: which activities each version has and where its points are stored
   (an activity whose curve did not change keeps pointing to the version that first stored it) */
IF OBJECT_ID('fact.PlanVersionActivity') IS NULL
BEGIN
    CREATE TABLE fact.PlanVersionActivity (
        PlanVersionID   int      NOT NULL REFERENCES dim.PlanVersion,
        ActivityKey     int      NOT NULL REFERENCES dim.Activity,
        ActHash         char(40) NULL,      -- sha1 of the activity's change points (NULL = before 2026-11-05)
        SourceVersionID int      NOT NULL,  -- version whose fact.ActivityPlanCurve rows hold the points
        CONSTRAINT PK_PlanVersionActivity PRIMARY KEY (PlanVersionID, ActivityKey));
    CREATE INDEX IX_PVA_Hash ON fact.PlanVersionActivity (ActivityKey, ActHash) INCLUDE (SourceVersionID);
    -- versions stored before this change hold all their own points
    INSERT fact.PlanVersionActivity (PlanVersionID, ActivityKey, ActHash, SourceVersionID)
    SELECT DISTINCT PlanVersionID, ActivityKey, NULL, PlanVersionID FROM fact.ActivityPlanCurve;
END
GO
/* the latest plan curve, one row per activity per day, ready for Power BI / S-curves
   (filled by etl.usp_RefreshPlanCurveLatest when the newest daily file brings a new curve version) */
IF OBJECT_ID('fact.PlanCurveLatest') IS NULL
    CREATE TABLE fact.PlanCurveLatest (
        PlanVersionID int  NOT NULL,
        ActivityKey   int  NOT NULL,
        DateKey       int  NOT NULL,
        PlanCum       real NOT NULL,
        CONSTRAINT PK_PlanCurveLatest PRIMARY KEY (ActivityKey, DateKey));
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_Narrative_Date')
    CREATE INDEX IX_Narrative_Date ON fact.Narrative (DateKey) INCLUDE (UnitCode, Tag);
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_ContractorDaily_Date')
    CREATE INDEX IX_ContractorDaily_Date ON fact.ContractorDaily (DateKey, ContractorID);
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_TagQuantity_Tag')
    CREATE INDEX IX_TagQuantity_Tag ON fact.TagQuantity (Tag, DateKey) INCLUDE (Measure, Value);
GO
