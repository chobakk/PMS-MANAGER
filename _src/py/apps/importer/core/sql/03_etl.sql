/* =====================================================================
   Staging tables + load procedures.  Safe to re-run (keeps data).
   sqlcmd -S .\DATABASE_POWERBI -E -C -d PPC_Soleh -i sql\03_etl.sql
   Flow per file:  python parses -> TSV -> bcp into stg.* -> EXEC etl.usp_LoadSnapshot
   ===================================================================== */
SET NOCOUNT ON;
GO
DECLARE @s nvarchar(max) = N'';
SELECT @s += N'DROP PROCEDURE etl.' + QUOTENAME(name) + N';' FROM sys.procedures WHERE SCHEMA_NAME(schema_id) = N'etl';
SELECT @s += N'DROP TABLE stg.' + QUOTENAME(name) + N';' FROM sys.tables WHERE SCHEMA_NAME(schema_id) = N'stg';
EXEC (@s);
GO
CREATE TABLE stg.Activity (
    ActivityID varchar(60), ParentActivityID varchar(60), LVL tinyint, RowNo int,
    ActivityName nvarchar(300), UnitCode nvarchar(60), Discipline nvarchar(80), TagOwn nvarchar(80),
    SubContractorText nvarchar(80), SubContractorActivityID varchar(60),
    PlanStart date, PlanFinish date, PlanDuration int,
    WV float, WF float, PlanLast float, ActualLast float, PlanToday float, ActualToday float,
    PlanCum float, ActualCum float, ActualStart date, ActualFinish date);
CREATE TABLE stg.CAct (
    ContractorCode varchar(12), Package varchar(20), SourceSheet varchar(30), ActivityID varchar(80),
    ParentActivityID varchar(80), LVL tinyint, ActivityName nvarchar(300), UnitCode nvarchar(60),
    Discipline nvarchar(80), WorkPackage nvarchar(120), Tag nvarchar(80), P6ID varchar(60), UOM nvarchar(20),
    Price float, PlanStart date, PlanFinish date, PlanDuration int,
    WV float, WF float, EstContract float, EstNew float, QtyLast float, ActualLast float, QtyPeriod float, QtyCum float,
    PlanQtyCum float, PlanPeriod float, ActualPeriod float, PlanCum float, ActualCum float,
    PlanCumAlt float, ActualCumAlt float, ContractorPct float, ActualStart date, ActualFinish date,
    Remark nvarchar(300));
CREATE TABLE stg.Manpower (
    ContractorAlias nvarchar(80), TradeCode varchar(20), GroupCode varchar(10), GroupName nvarchar(80),
    TradeName nvarchar(120), DirectIndirect varchar(8), SortOrder int, IsLocal bit, Shift char(1), Headcount float);
CREATE TABLE stg.Machinery (
    ContractorAlias nvarchar(80), MachineCode varchar(20), Class nvarchar(40), Discipline nvarchar(40),
    MachineName nvarchar(120), SortOrder int, Status char(1), Qty float);
CREATE TABLE stg.SiteDaily (
    ReportNo varchar(10), Weather nvarchar(40), TempText1 nvarchar(20), TempText2 nvarchar(20),
    ManHoursCum float, DirectToday float, IndirectToday float, ProjectPlanCum float, ProjectActualCum float);
CREATE TABLE stg.Narrative (Section nvarchar(60), LineNum int, RowNo int, [Text] nvarchar(1000), UnitCode nvarchar(20), Tag nvarchar(80));
CREATE TABLE stg.CntDaily (RowNo int, Contractor nvarchar(80), JobPhase nvarchar(200), UOM nvarchar(20), [Type] nvarchar(40),
    Today float, TotalDone float, MonthlyQty float);
CREATE TABLE stg.ErrorCell (SheetName nvarchar(60), CellRef varchar(12), ErrorType varchar(40), Formula nvarchar(1000));
CREATE TABLE stg.CheckResult (CheckName nvarchar(120), Expected nvarchar(100), Actual nvarchar(100), Status varchar(8), Detail nvarchar(400));
CREATE TABLE stg.WeeklyKPI (ContractorCode varchar(12), Package varchar(20), WeekLabel nvarchar(20), WeekEndDate date,
    PlanValue float, ActualValue float, SPI float, Basis varchar(10));
CREATE TABLE stg.ChangeLog (ContractorCode varchar(12), ChangeDate nvarchar(20), Item nvarchar(200), Description nvarchar(400),
    OldValue nvarchar(100), NewValue nvarchar(100), CoordinatedBy nvarchar(200));
CREATE TABLE stg.Mob (Building nvarchar(200), ActivityName nvarchar(300), IsBuildingRow bit, RowNo int, WF float,
    PlanPct float, ActualPct float, PlanStart date, PlanFinish date, Duration int, Priority nvarchar(20),
    MaterialStatus nvarchar(200), RequestNo nvarchar(60), Responsible nvarchar(120), IsCritical bit);
CREATE TABLE stg.TagQuantity (SourceSheet varchar(30), RowNo int, Phase nvarchar(40), UnitCode nvarchar(60), Category nvarchar(60),
    Tag nvarchar(80), Item nvarchar(200), Measure nvarchar(60), Value float,
    SubContractor nvarchar(80), Priority nvarchar(40), Side nvarchar(20), Maker nvarchar(120), Remark nvarchar(300));
CREATE TABLE stg.Curve (ActivityID varchar(60), DateKey int, PlanCum real);
CREATE TABLE stg.CurveAct (ActivityID varchar(60), ActHash char(40));
CREATE TABLE stg.ActualCurve (ActivityID varchar(60), DateKey int, ActualCum real);
GO

/* ---------------------------------------------------------------------
   etl.usp_LoadSnapshot: one transaction; replaces an existing snapshot
   with the same SourceType + DataDate; reads whatever stg tables hold rows.
   --------------------------------------------------------------------- */
CREATE PROCEDURE etl.usp_LoadSnapshot
    @SourceType varchar(20), @ContractorCode varchar(12) = NULL, @DataDate date, @DateInFile date = NULL,
    @FileName nvarchar(260), @FilePath nvarchar(400) = NULL, @FileModified datetime2(0) = NULL,
    @FileSizeKB int = NULL, @FileSHA1 char(40) = NULL, @Notes nvarchar(400) = NULL,
    @CurveVersionName nvarchar(120) = NULL, @CurveSHA1 char(40) = NULL
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    DECLARE @DateKey int = CONVERT(int, FORMAT(@DataDate, 'yyyyMMdd'));
    DECLARE @CID tinyint = (SELECT ContractorID FROM dim.Contractor WHERE Code = @ContractorCode);
    DECLARE @Old int = (SELECT SnapshotID FROM dim.Snapshot WHERE SourceType = @SourceType AND DataDate = @DataDate);
    DECLARE @SID int;
    -- an older file (back-fill) adds its numbers but does not overwrite names / tree taken from newer files
    DECLARE @IsNewest bit = CASE WHEN @DataDate >= ISNULL((SELECT MAX(DataDate) FROM dim.Snapshot WHERE SourceType = @SourceType AND DataDate <> @DataDate), '19000101') THEN 1 ELSE 0 END;

    BEGIN TRAN;
    IF @Old IS NOT NULL
    BEGIN
        DELETE fact.ActivityProgress   WHERE SnapshotID = @Old;
        DELETE fact.ContractorProgress WHERE SnapshotID = @Old;
        DELETE fact.ContractorWeeklyKPI WHERE SnapshotID = @Old;
        DELETE fact.Manpower           WHERE SnapshotID = @Old;
        DELETE fact.Machinery          WHERE SnapshotID = @Old;
        DELETE fact.SiteDaily          WHERE SnapshotID = @Old;
        DELETE fact.MobProgress        WHERE SnapshotID = @Old;
        DELETE fact.TagQuantity        WHERE SnapshotID = @Old;
        DELETE fact.Narrative          WHERE SnapshotID = @Old;
        DELETE fact.ContractorDaily    WHERE SnapshotID = @Old;
        DELETE qc.ErrorCell            WHERE SnapshotID = @Old;
        DELETE qc.CheckResult          WHERE SnapshotID = @Old;
        DELETE qc.ChangeLog            WHERE SnapshotID = @Old;
        UPDATE dim.PlanVersion SET FromSnapshotID = NULL WHERE FromSnapshotID = @Old;
        UPDATE p6.Import SET SnapshotID = NULL WHERE SnapshotID = @Old;
        DELETE dim.Snapshot WHERE SnapshotID = @Old;
    END

    INSERT dim.Snapshot (SourceType, ContractorID, DataDate, DateKey, DateInFile, FileName, FilePath, FileModified, FileSizeKB, FileSHA1, Notes)
    VALUES (@SourceType, @CID, @DataDate, @DateKey, @DateInFile, @FileName, @FilePath, @FileModified, @FileSizeKB, @FileSHA1, @Notes);
    SET @SID = SCOPE_IDENTITY();

    /* ---------------- PMS-Overall activities ---------------- */
    IF EXISTS (SELECT 1 FROM stg.Activity)
    BEGIN
        INSERT dim.Discipline (Name, NameStd)
        SELECT DISTINCT s.Discipline,
               CASE WHEN s.Discipline LIKE N'Mechanical (Fix%' THEN N'Mechanical (Fixed Equipment)'
                    WHEN s.Discipline LIKE N'Instrument%' THEN N'Instrumentation'
                    ELSE s.Discipline END
        FROM stg.Activity s
        WHERE s.Discipline IS NOT NULL AND NOT EXISTS (SELECT 1 FROM dim.Discipline d WHERE d.Name = s.Discipline);

        MERGE dim.Activity AS t
        USING (SELECT s.*, d.DisciplineID FROM stg.Activity s LEFT JOIN dim.Discipline d ON d.Name = s.Discipline) AS s
          ON t.ActivityID = s.ActivityID
        WHEN MATCHED AND @IsNewest = 1 THEN UPDATE SET
            ParentActivityID = s.ParentActivityID, LVL = s.LVL, RowNo = s.RowNo, ActivityName = s.ActivityName,
            UnitCode = s.UnitCode, DisciplineID = s.DisciplineID, TagOwn = s.TagOwn, SubContractorText = s.SubContractorText,
            SubContractorActivityID = s.SubContractorActivityID, PlanStart = s.PlanStart, PlanFinish = s.PlanFinish,
            PlanDuration = s.PlanDuration, LastSnapshotID = @SID
        WHEN NOT MATCHED THEN INSERT (ActivityID, ParentActivityID, LVL, RowNo, ActivityName, UnitCode, DisciplineID, TagOwn,
            SubContractorText, SubContractorActivityID, PlanStart, PlanFinish, PlanDuration, FirstSnapshotID, LastSnapshotID)
          VALUES (s.ActivityID, s.ParentActivityID, s.LVL, s.RowNo, s.ActivityName, s.UnitCode, s.DisciplineID, s.TagOwn,
            s.SubContractorText, s.SubContractorActivityID, s.PlanStart, s.PlanFinish, s.PlanDuration, @SID, @SID);

        -- ancestors (self included) of every activity in this file
        ;WITH anc AS (
            SELECT a.ActivityID, a.ActivityID AS AncID, a.ParentActivityID AS NextID, 0 AS Depth
            FROM stg.Activity a
            UNION ALL
            SELECT anc.ActivityID, p.ActivityID, p.ParentActivityID, anc.Depth + 1
            FROM anc JOIN stg.Activity p ON p.ActivityID = anc.NextID
            WHERE anc.Depth < 12)
        SELECT anc.ActivityID, anc.Depth, p.LVL, p.ActivityName, p.TagOwn, p.SubContractorText, p.UnitCode, p.ActivityID AS AncID
        INTO #anc FROM anc JOIN stg.Activity p ON p.ActivityID = anc.AncID
        OPTION (MAXRECURSION 20);

        UPDATE a SET
            L2Name = (SELECT TOP 1 ActivityName FROM #anc x WHERE x.ActivityID = a.ActivityID AND x.LVL = 2),
            L3Name = (SELECT TOP 1 ActivityName FROM #anc x WHERE x.ActivityID = a.ActivityID AND x.LVL = 3),
            L4Name = (SELECT TOP 1 ActivityName FROM #anc x WHERE x.ActivityID = a.ActivityID AND x.LVL = 4),
            L5Name = (SELECT TOP 1 ActivityName FROM #anc x WHERE x.ActivityID = a.ActivityID AND x.LVL = 5),
            L6Name = (SELECT TOP 1 ActivityName FROM #anc x WHERE x.ActivityID = a.ActivityID AND x.LVL = 6),
            L7Name = (SELECT TOP 1 ActivityName FROM #anc x WHERE x.ActivityID = a.ActivityID AND x.LVL = 7),
            L8Name = (SELECT TOP 1 ActivityName FROM #anc x WHERE x.ActivityID = a.ActivityID AND x.LVL = 8),
            Tag    = (SELECT TOP 1 TagOwn FROM #anc x WHERE x.ActivityID = a.ActivityID AND x.TagOwn IS NOT NULL ORDER BY Depth),
            ContractorID = (SELECT TOP 1 al.ContractorID FROM #anc x JOIN dim.ContractorAlias al ON al.Alias = LTRIM(RTRIM(x.SubContractorText))
                            WHERE x.ActivityID = a.ActivityID ORDER BY x.Depth),
            PhaseCode = (SELECT TOP 1 ph.PhaseCode FROM #anc x JOIN dim.Phase ph ON ph.ActivityID = x.AncID WHERE x.ActivityID = a.ActivityID),
            IsLeaf = CASE WHEN EXISTS (SELECT 1 FROM stg.Activity c WHERE c.ParentActivityID = a.ActivityID) THEN 0 ELSE 1 END
        FROM dim.Activity a JOIN stg.Activity s ON s.ActivityID = a.ActivityID
        WHERE @IsNewest = 1 OR a.FirstSnapshotID = @SID;

        -- units
        MERGE dim.Unit AS t
        USING (SELECT a.UnitCode, MIN(a.PhaseCode) AS PhaseCode,
                      MIN(CASE WHEN a.LVL = 3 THEN a.ActivityName END) AS UnitName, MIN(a.RowNo) AS SortOrder
               FROM dim.Activity a JOIN stg.Activity s ON s.ActivityID = a.ActivityID
               WHERE a.UnitCode IS NOT NULL GROUP BY a.UnitCode) AS s
          ON t.UnitCode = s.UnitCode
        WHEN MATCHED THEN UPDATE SET PhaseCode = s.PhaseCode, UnitName = COALESCE(s.UnitName, t.UnitName), SortOrder = s.SortOrder
        WHEN NOT MATCHED THEN INSERT (UnitCode, UnitNo, UnitName, PhaseCode, SortOrder)
          VALUES (s.UnitCode, CASE WHEN s.UnitCode LIKE '[0-9]%' THEN s.UnitCode WHEN s.UnitCode LIKE 'Pre-Com-[0-9]%' THEN SUBSTRING(s.UnitCode, 9, 10) END, s.UnitName, s.PhaseCode, s.SortOrder);

        INSERT fact.ActivityProgress (SnapshotID, DateKey, ActivityKey, WV, WF, PlanLast, ActualLast, PlanToday, ActualToday,
                                      PlanCum, ActualCum, ActualStart, ActualFinish)
        SELECT @SID, @DateKey, a.ActivityKey, s.WV, s.WF, s.PlanLast, s.ActualLast, s.PlanToday, s.ActualToday,
               s.PlanCum, s.ActualCum, s.ActualStart, s.ActualFinish
        FROM stg.Activity s JOIN dim.Activity a ON a.ActivityID = s.ActivityID;
        DROP TABLE #anc;
    END

    /* ---------------- PMS-Overall plan curve: new version only when the curve changed ---------------- */
    IF @CurveSHA1 IS NOT NULL
    BEGIN
        IF NOT EXISTS (SELECT 1 FROM dim.PlanVersion WHERE SourceType = @SourceType AND ContractorID IS NULL AND Package IS NULL AND CurveSHA1 = @CurveSHA1)
           AND EXISTS (SELECT 1 FROM stg.Curve)
        BEGIN
            DECLARE @PV int;
            INSERT dim.PlanVersion (SourceType, VersionName, CurveSHA1, FromSnapshotID, FirstUsed)
            VALUES (@SourceType, COALESCE(@CurveVersionName, N'PMS curve from ' + @FileName), @CurveSHA1, @SID, @DataDate);
            SET @PV = SCOPE_IDENTITY();
            -- per activity: reuse the points of any earlier version with the same curve (same hash),
            -- store points only for activities whose curve is new
            INSERT fact.PlanVersionActivity (PlanVersionID, ActivityKey, ActHash, SourceVersionID)
            SELECT @PV, a.ActivityKey, MIN(h.ActHash),
                   COALESCE((SELECT TOP 1 p.SourceVersionID FROM fact.PlanVersionActivity p
                             WHERE p.ActivityKey = a.ActivityKey AND p.ActHash = MIN(h.ActHash)), @PV)
            FROM stg.CurveAct h JOIN dim.Activity a ON a.ActivityID = h.ActivityID
            GROUP BY a.ActivityKey;
            INSERT fact.ActivityPlanCurve (PlanVersionID, ActivityKey, DateKey, PlanCum)
            SELECT @PV, a.ActivityKey, c.DateKey, MIN(c.PlanCum)
            FROM stg.Curve c JOIN dim.Activity a ON a.ActivityID = c.ActivityID
            JOIN fact.PlanVersionActivity p ON p.PlanVersionID = @PV AND p.ActivityKey = a.ActivityKey AND p.SourceVersionID = @PV
            GROUP BY a.ActivityKey, c.DateKey;
        END
        UPDATE dim.Snapshot SET PlanVersionID = (SELECT PlanVersionID FROM dim.PlanVersion
                                                 WHERE SourceType = @SourceType AND ContractorID IS NULL AND Package IS NULL AND CurveSHA1 = @CurveSHA1)
        WHERE SnapshotID = @SID;
    END

    /* ---------------- actual curve: one value per activity x day, the newest file wins ---------------- */
    IF EXISTS (SELECT 1 FROM stg.ActualCurve)
    BEGIN
        SELECT a.ActivityKey, c.DateKey, c.ActualCum INTO #ac
        FROM stg.ActualCurve c JOIN dim.Activity a ON a.ActivityID = c.ActivityID;
        -- replace values that came from an older (or the same) file
        DELETE t FROM fact.ActivityActualCurve t
        JOIN #ac n ON n.ActivityKey = t.ActivityKey AND n.DateKey = t.DateKey
        LEFT JOIN dim.Snapshot s ON s.SnapshotID = t.FromSnapshotID
        WHERE s.SnapshotID IS NULL OR s.DataDate <= @DataDate;
        INSERT fact.ActivityActualCurve (FromSnapshotID, ActivityKey, DateKey, ActualCum)
        SELECT @SID, n.ActivityKey, n.DateKey, n.ActualCum FROM #ac n
        WHERE NOT EXISTS (SELECT 1 FROM fact.ActivityActualCurve t WHERE t.ActivityKey = n.ActivityKey AND t.DateKey = n.DateKey);
        DROP TABLE #ac;
    END

    /* ---------------- contractor activities ---------------- */
    IF EXISTS (SELECT 1 FROM stg.CAct)
    BEGIN
        ;WITH s AS (
            SELECT c.ContractorID, x.*, ROW_NUMBER() OVER (PARTITION BY c.ContractorID, x.Package, x.ActivityID ORDER BY x.SourceSheet) AS rn
            FROM stg.CAct x JOIN dim.Contractor c ON c.Code = x.ContractorCode)
        MERGE dim.ContractorActivity AS t
        USING (SELECT * FROM s WHERE rn = 1) AS s
          ON t.ContractorID = s.ContractorID AND t.Package = s.Package AND t.ActivityID = s.ActivityID
        WHEN MATCHED AND @IsNewest = 1 THEN UPDATE SET
            ParentActivityID = COALESCE(s.ParentActivityID, t.ParentActivityID), LVL = COALESCE(s.LVL, t.LVL),
            ActivityName = COALESCE(s.ActivityName, t.ActivityName), UnitCode = COALESCE(s.UnitCode, t.UnitCode),
            Discipline = COALESCE(s.Discipline, t.Discipline), WorkPackage = COALESCE(s.WorkPackage, t.WorkPackage),
            Tag = COALESCE(s.Tag, t.Tag), P6ID = COALESCE(s.P6ID, t.P6ID), UOM = COALESCE(s.UOM, t.UOM),
            Price = COALESCE(s.Price, t.Price), PlanStart = COALESCE(s.PlanStart, t.PlanStart),
            PlanFinish = COALESCE(s.PlanFinish, t.PlanFinish), PlanDuration = COALESCE(s.PlanDuration, t.PlanDuration),
            LastSnapshotID = @SID
        WHEN NOT MATCHED THEN INSERT (ContractorID, Package, ActivityID, ParentActivityID, LVL, ActivityName, UnitCode, Discipline,
            WorkPackage, Tag, P6ID, UOM, Price, PlanStart, PlanFinish, PlanDuration, FirstSnapshotID, LastSnapshotID)
          VALUES (s.ContractorID, s.Package, s.ActivityID, s.ParentActivityID, s.LVL, s.ActivityName, s.UnitCode, s.Discipline,
            s.WorkPackage, s.Tag, s.P6ID, s.UOM, s.Price, s.PlanStart, s.PlanFinish, s.PlanDuration, @SID, @SID);

        UPDATE t SET IsLeaf = CASE WHEN EXISTS (SELECT 1 FROM dim.ContractorActivity c
                                                WHERE c.ContractorID = t.ContractorID AND c.Package = t.Package
                                                  AND c.ParentActivityID = t.ActivityID) THEN 0 ELSE 1 END
        FROM dim.ContractorActivity t WHERE t.LastSnapshotID = @SID;

        INSERT fact.ContractorProgress (SnapshotID, DateKey, CActKey, SourceSheet, WV, WF, EstContract, EstNew, QtyLast, ActualLast, QtyPeriod,
            QtyCum, PlanQtyCum, PlanPeriod, ActualPeriod, PlanCum, ActualCum, PlanCumAlt, ActualCumAlt, ContractorPct,
            ActualStart, ActualFinish, Remark)
        SELECT @SID, @DateKey, t.CActKey, x.SourceSheet, x.WV, x.WF, x.EstContract, x.EstNew, x.QtyLast, x.ActualLast, x.QtyPeriod,
            x.QtyCum, x.PlanQtyCum, x.PlanPeriod, x.ActualPeriod, x.PlanCum, x.ActualCum, x.PlanCumAlt, x.ActualCumAlt,
            x.ContractorPct, x.ActualStart, x.ActualFinish, x.Remark
        FROM (SELECT *, ROW_NUMBER() OVER (PARTITION BY ContractorCode, Package, ActivityID, SourceSheet ORDER BY (SELECT 0)) rn FROM stg.CAct) x
        JOIN dim.Contractor c ON c.Code = x.ContractorCode
        JOIN dim.ContractorActivity t ON t.ContractorID = c.ContractorID AND t.Package = x.Package AND t.ActivityID = x.ActivityID
        WHERE x.rn = 1;

        EXEC etl.usp_MatchContractorActivities;
    END

    /* ---------------- weekly KPI history ---------------- */
    INSERT fact.ContractorWeeklyKPI (SnapshotID, ContractorID, Package, WeekLabel, WeekEndDate, PlanValue, ActualValue, SPI, Basis)
    SELECT @SID, c.ContractorID, k.Package, MIN(k.WeekLabel), k.WeekEndDate, MIN(k.PlanValue), MIN(k.ActualValue), MIN(k.SPI), k.Basis
    FROM stg.WeeklyKPI k JOIN dim.Contractor c ON c.Code = k.ContractorCode
    GROUP BY c.ContractorID, k.Package, k.WeekEndDate, k.Basis;

    /* ---------------- manpower / machinery ---------------- */
    IF EXISTS (SELECT 1 FROM stg.Manpower)
    BEGIN
        MERGE dim.Trade AS t
        USING (SELECT TradeCode, MIN(GroupCode) GroupCode, MIN(GroupName) GroupName, MIN(TradeName) TradeName,
                      MIN(DirectIndirect) DirectIndirect, MIN(SortOrder) SortOrder FROM stg.Manpower GROUP BY TradeCode) AS s
          ON t.TradeCode = s.TradeCode
        WHEN MATCHED THEN UPDATE SET GroupCode = s.GroupCode, GroupName = s.GroupName, TradeName = s.TradeName,
                                     DirectIndirect = s.DirectIndirect, SortOrder = s.SortOrder
        WHEN NOT MATCHED THEN INSERT VALUES (s.TradeCode, s.GroupCode, s.GroupName, s.TradeName, s.DirectIndirect, s.SortOrder);

        INSERT fact.Manpower (SnapshotID, DateKey, ContractorID, TradeCode, IsLocal, Shift, Headcount)
        SELECT @SID, @DateKey, al.ContractorID, m.TradeCode, m.IsLocal, m.Shift, SUM(m.Headcount)
        FROM stg.Manpower m JOIN dim.ContractorAlias al ON al.Alias = m.ContractorAlias
        WHERE m.Headcount <> 0
        GROUP BY al.ContractorID, m.TradeCode, m.IsLocal, m.Shift;
    END
    IF EXISTS (SELECT 1 FROM stg.Machinery)
    BEGIN
        MERGE dim.Machine AS t
        USING (SELECT MachineCode, MIN(Class) Class, MIN(Discipline) Discipline, MIN(MachineName) MachineName, MIN(SortOrder) SortOrder
               FROM stg.Machinery GROUP BY MachineCode) AS s
          ON t.MachineCode = s.MachineCode
        WHEN MATCHED THEN UPDATE SET Class = s.Class, Discipline = COALESCE(s.Discipline, t.Discipline), MachineName = s.MachineName, SortOrder = s.SortOrder
        WHEN NOT MATCHED THEN INSERT VALUES (s.MachineCode, s.Class, s.Discipline, s.MachineName, s.SortOrder);

        INSERT fact.Machinery (SnapshotID, DateKey, ContractorID, MachineCode, Status, Qty)
        SELECT @SID, @DateKey, al.ContractorID, m.MachineCode, m.Status, SUM(m.Qty)
        FROM stg.Machinery m JOIN dim.ContractorAlias al ON al.Alias = m.ContractorAlias
        WHERE m.Qty <> 0
        GROUP BY al.ContractorID, m.MachineCode, m.Status;
    END

    INSERT fact.SiteDaily (SnapshotID, DateKey, ReportNo, Weather, TempText1, TempText2, ManHoursCum, DirectToday, IndirectToday,
                           ProjectPlanCum, ProjectActualCum)
    SELECT TOP 1 @SID, @DateKey, ReportNo, Weather, TempText1, TempText2, ManHoursCum, DirectToday, IndirectToday,
           ProjectPlanCum, ProjectActualCum FROM stg.SiteDaily;

    /* ---------------- narrative + Cnt-t ---------------- */
    INSERT fact.Narrative (SnapshotID, DateKey, Section, LineNum, RowNo, [Text], UnitCode, Tag)
    SELECT @SID, @DateKey, Section, LineNum, MIN(RowNo), MIN([Text]), MIN(UnitCode), MIN(Tag)
    FROM stg.Narrative GROUP BY Section, LineNum;
    INSERT fact.ContractorDaily (SnapshotID, DateKey, RowNo, ContractorText, ContractorID, JobPhase, UOM, [Type], TodayValue, TotalDone, MonthlyQty)
    SELECT @SID, @DateKey, d.RowNo, MIN(d.Contractor),
           MIN(COALESCE(al.ContractorID, CASE WHEN d.Contractor LIKE 'ODCC%' THEN 1 WHEN d.Contractor LIKE 'SOI%' OR d.Contractor LIKE 'SOL%' THEN 3
                                          WHEN d.Contractor LIKE 'FRJ%' OR d.Contractor LIKE 'SKF%' THEN 4 WHEN d.Contractor LIKE 'Ehd%' THEN 5
                                          WHEN d.Contractor LIKE 'EX%' THEN 6 WHEN d.Contractor LIKE 'IGC%' THEN 7 END)),
           MIN(d.JobPhase), MIN(d.UOM), MIN(d.[Type]), MIN(d.Today), MIN(d.TotalDone), MIN(d.MonthlyQty)
    FROM stg.CntDaily d LEFT JOIN dim.ContractorAlias al ON al.Alias = d.Contractor
    GROUP BY d.RowNo;

    /* ---------------- mobilization ---------------- */
    IF EXISTS (SELECT 1 FROM stg.Mob)
    BEGIN
        INSERT dim.MobActivity (Building, ActivityName, IsBuildingRow)
        SELECT DISTINCT Building, ActivityName, IsBuildingRow FROM stg.Mob m
        WHERE NOT EXISTS (SELECT 1 FROM dim.MobActivity d WHERE d.Building = m.Building AND d.ActivityName = m.ActivityName);
        INSERT fact.MobProgress (SnapshotID, DateKey, MobActivityKey, RowNo, WF, PlanPct, ActualPct, PlanStart, PlanFinish, Duration,
                                 Priority, MaterialStatus, RequestNo, Responsible, IsCritical)
        SELECT @SID, @DateKey, d.MobActivityKey, MIN(m.RowNo), MIN(m.WF), MIN(m.PlanPct), MIN(m.ActualPct), MIN(m.PlanStart), MIN(m.PlanFinish),
               MIN(m.Duration), MIN(m.Priority), MIN(m.MaterialStatus), MIN(m.RequestNo), MIN(m.Responsible), MAX(CAST(m.IsCritical AS tinyint))
        FROM stg.Mob m JOIN dim.MobActivity d ON d.Building = m.Building AND d.ActivityName = m.ActivityName
        GROUP BY d.MobActivityKey;
    END

    INSERT fact.TagQuantity (SnapshotID, DateKey, SourceSheet, RowNo, Phase, UnitCode, Category, Tag, Item, Measure, Value,
                             SubContractor, Priority, Side, Maker, Remark)
    SELECT @SID, @DateKey, SourceSheet, RowNo, MIN(Phase), MIN(UnitCode), MIN(Category), MIN(Tag), MIN(Item), Measure, MIN(Value),
           MIN(SubContractor), MIN(Priority), MIN(Side), MIN(Maker), MIN(Remark)
    FROM stg.TagQuantity GROUP BY SourceSheet, RowNo, Measure;

    /* ---------------- quality ---------------- */
    INSERT qc.ErrorCell (SnapshotID, SheetName, CellRef, ErrorType, Formula)
    SELECT @SID, SheetName, CellRef, MIN(ErrorType), MIN(Formula) FROM stg.ErrorCell GROUP BY SheetName, CellRef;
    INSERT qc.CheckResult (SnapshotID, CheckName, Expected, Actual, Status, Detail)
    SELECT @SID, CheckName, MIN(Expected), MIN(Actual), MIN(Status), MIN(Detail) FROM stg.CheckResult GROUP BY CheckName;
    INSERT qc.ChangeLog (SnapshotID, ContractorID, ChangeDate, Item, Description, OldValue, NewValue, CoordinatedBy)
    SELECT @SID, c.ContractorID, l.ChangeDate, l.Item, l.Description, l.OldValue, l.NewValue, l.CoordinatedBy
    FROM stg.ChangeLog l LEFT JOIN dim.Contractor c ON c.Code = l.ContractorCode;

    COMMIT;

    -- newest daily file with a curve version that the ready table does not hold yet: refresh it (outside the load transaction)
    IF @SourceType = 'DailyPMS' AND @IsNewest = 1
       AND ISNULL((SELECT PlanVersionID FROM dim.Snapshot WHERE SnapshotID = @SID), -1)
           <> ISNULL((SELECT TOP 1 PlanVersionID FROM fact.PlanCurveLatest), -2)
       AND (SELECT PlanVersionID FROM dim.Snapshot WHERE SnapshotID = @SID) IS NOT NULL
        EXEC etl.usp_RefreshPlanCurveLatest;
    SELECT @SID AS SnapshotID;
END
GO

/* fact.PlanCurveLatest = the newest daily file's plan curve, every activity x every day (for Power BI) */
CREATE PROCEDURE etl.usp_RefreshPlanCurveLatest
AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    DECLARE @PV int = (SELECT TOP 1 s.PlanVersionID FROM dim.Snapshot s
                       WHERE s.SourceType = 'DailyPMS' AND s.PlanVersionID IS NOT NULL ORDER BY s.DataDate DESC);
    IF @PV IS NULL RETURN;
    BEGIN TRAN;
    TRUNCATE TABLE fact.PlanCurveLatest;
    ;WITH p AS (
        SELECT c.ActivityKey, c.DateKey, c.PlanCum,
               LEAD(c.DateKey) OVER (PARTITION BY c.ActivityKey ORDER BY c.DateKey) AS NextKey
        FROM fact.PlanVersionActivity v
        JOIN fact.ActivityPlanCurve c ON c.PlanVersionID = v.SourceVersionID AND c.ActivityKey = v.ActivityKey
        WHERE v.PlanVersionID = @PV)
    INSERT fact.PlanCurveLatest WITH (TABLOCK) (PlanVersionID, ActivityKey, DateKey, PlanCum)
    SELECT @PV, p.ActivityKey, d.DateKey, p.PlanCum
    FROM p INNER LOOP JOIN dim.[Date] d ON d.DateKey >= p.DateKey AND d.DateKey < ISNULL(p.NextKey, p.DateKey + 1)
    OPTION (MAXDOP 4);
    COMMIT;
END
GO

/* ---------------------------------------------------------------------
   Link contractor activities to PMS-Overall activities (manual links are never overwritten).
   Priority:
     1 SubActID : the row itself or its nearest parent is named in PMS-Overall col I (Sub Contractors Activity id)
     2 TagDisc  : same Tag (spaces ignored) and same discipline -> lowest-level PMS row
     3 UnitDisc : same Unit and discipline -> the PMS discipline row (LVL 4) of that unit
     4 Tag      : same Tag, any discipline -> lowest-level PMS row (lowest confidence)
   --------------------------------------------------------------------- */
IF OBJECT_ID(N'map.DisciplineAlias') IS NULL
BEGIN
    CREATE TABLE map.DisciplineAlias (Alias nvarchar(80) NOT NULL PRIMARY KEY, NameStd nvarchar(80) NOT NULL);
    INSERT map.DisciplineAlias VALUES (N'CV', N'Civil Works'), (N'Civil', N'Civil Works'), (N'Pil', N'Piling'), (N'Piling', N'Piling'),
        (N'MOB', N'Mobilization & Demobilization'), (N'Piping', N'Piping'), (N'Pi', N'Piping'), (N'Str', N'Steel Structure'),
        (N'ST', N'Steel Structure'), (N'EL', N'Electrical'), (N'IN', N'Instrumentation'), (N'ME', N'Mechanical (Fixed Equipment)');
END
IF OBJECT_ID(N'map.PackageDiscipline') IS NULL
BEGIN
    -- a package whose whole scope is one discipline (overrides the row's own code)
    CREATE TABLE map.PackageDiscipline (ContractorCode varchar(12) NOT NULL, Package varchar(20) NOT NULL, NameStd nvarchar(80) NOT NULL,
        CONSTRAINT PK_PackageDiscipline PRIMARY KEY (ContractorCode, Package));
    INSERT map.PackageDiscipline VALUES ('FRJ', 'PILING', N'Piling'), ('FRJ', 'PR5301', N'Piling'), ('FRJ', 'EXTRA', N'Piling');
END
GO
CREATE PROCEDURE etl.usp_MatchContractorActivities
AS
BEGIN
    SET NOCOUNT ON;
    DELETE m FROM map.ContractorToPMS m WHERE m.IsManual = 0;

    -- contractor rows with inherited tag / discipline / unit
    ;WITH anc AS (
        SELECT c.CActKey, c.ContractorID, c.Package, c.ActivityID AS AncID, c.ParentActivityID AS NextID, 0 AS Depth,
               c.Tag, c.Discipline, c.UnitCode
        FROM dim.ContractorActivity c
        UNION ALL
        SELECT anc.CActKey, anc.ContractorID, anc.Package, p.ActivityID, p.ParentActivityID, anc.Depth + 1, p.Tag, p.Discipline, p.UnitCode
        FROM anc JOIN dim.ContractorActivity p
          ON p.ContractorID = anc.ContractorID AND p.Package = anc.Package AND p.ActivityID = anc.NextID
        WHERE anc.Depth < 12)
    SELECT * INTO #canc FROM anc OPTION (MAXRECURSION 20);

    SELECT c.CActKey, c.ContractorID, k.Code AS ContractorCode, c.Package,
           (SELECT TOP 1 UPPER(REPLACE(x.Tag, N' ', N'')) FROM #canc x WHERE x.CActKey = c.CActKey AND x.Tag IS NOT NULL AND x.Tag NOT IN (N'Gen', N'x') ORDER BY x.Depth) AS TagN,
           COALESCE(pd.NameStd,
                    (SELECT TOP 1 da.NameStd FROM #canc x JOIN map.DisciplineAlias da ON da.Alias = x.Discipline WHERE x.CActKey = c.CActKey ORDER BY x.Depth)) AS DiscStd,
           COALESCE((SELECT TOP 1 x.UnitCode FROM #canc x WHERE x.CActKey = c.CActKey AND x.UnitCode IS NOT NULL ORDER BY x.Depth),
                    CASE WHEN PARSENAME(REPLACE(c.ActivityID, '.', '.'), 1) IS NOT NULL
                          AND c.ActivityID LIKE '%.CI.[0-9][0-9]%' THEN SUBSTRING(c.ActivityID, CHARINDEX('.CI.', c.ActivityID) + 4, 2) END) AS UnitR
    INTO #ca
    FROM dim.ContractorActivity c
    JOIN dim.Contractor k ON k.ContractorID = c.ContractorID
    LEFT JOIN map.PackageDiscipline pd ON pd.ContractorCode = k.Code AND pd.Package = c.Package
    WHERE NOT EXISTS (SELECT 1 FROM map.ContractorToPMS m WHERE m.CActKey = c.CActKey);

    SELECT a.ActivityKey, a.LVL, a.RowNo, a.UnitCode, a.SubContractorActivityID, d.NameStd AS DiscStd,
           UPPER(REPLACE(a.Tag, N' ', N'')) AS TagN
    INTO #pa
    FROM dim.Activity a LEFT JOIN dim.Discipline d ON d.DisciplineID = a.DisciplineID;

    SELECT ca.CActKey, x.ActivityKey, x.Method
    INTO #m
    FROM #ca ca
    CROSS APPLY (
        SELECT TOP 1 ActivityKey, Method FROM (
            SELECT pa.ActivityKey, 'SubActID' AS Method, 1 AS Pri, x.Depth AS O1, 0 AS O2
            FROM #canc x JOIN #pa pa ON pa.SubContractorActivityID = x.AncID
            WHERE x.CActKey = ca.CActKey
            UNION ALL
            SELECT pa.ActivityKey, 'TagDisc', 2, -pa.LVL, pa.RowNo FROM #pa pa
            WHERE ca.TagN IS NOT NULL AND pa.TagN = ca.TagN AND pa.DiscStd = ca.DiscStd
            UNION ALL
            SELECT pa.ActivityKey, 'UnitDisc', 3, 0, pa.RowNo FROM #pa pa
            WHERE ca.TagN IS NULL AND ca.UnitR IS NOT NULL AND pa.LVL = 4 AND pa.UnitCode = ca.UnitR AND pa.DiscStd = ca.DiscStd
            UNION ALL
            SELECT pa.ActivityKey, 'Tag', 4, -pa.LVL, pa.RowNo FROM #pa pa
            WHERE ca.TagN IS NOT NULL AND pa.TagN = ca.TagN
        ) q ORDER BY Pri, O1, O2) x;

    INSERT map.ContractorToPMS (CActKey, ActivityKey, MatchMethod, IsManual)
    SELECT CActKey, ActivityKey, Method, 0 FROM #m;
END
GO

/* ---------------------------------------------------------------------
   Link PMS activities to P6 activities of one XER import (manual links kept):
   task_code = ActivityID, else task_code = SubContractorActivityID.
   --------------------------------------------------------------------- */
CREATE PROCEDURE etl.usp_MatchP6 @P6ImportID int
AS
BEGIN
    SET NOCOUNT ON;
    DECLARE @proj nvarchar(40) = (SELECT TOP 1 CONVERT(nvarchar(40), proj_short_name) FROM p6.Project WHERE P6ImportID = @P6ImportID);
    IF @proj IS NULL SET @proj = CONVERT(nvarchar(40), @P6ImportID);
    DELETE FROM map.ActivityToP6 WHERE P6ProjectID = @proj AND IsManual = 0;
    INSERT map.ActivityToP6 (ActivityKey, P6ProjectID, task_code, MatchMethod)
    SELECT a.ActivityKey, @proj, MIN(t.task_code), MIN(CASE WHEN t.task_code = a.ActivityID THEN 'ActivityID' ELSE 'SubActID' END)
    FROM dim.Activity a
    JOIN p6.Task t ON t.P6ImportID = @P6ImportID AND (t.task_code = a.ActivityID OR t.task_code = a.SubContractorActivityID)
    WHERE NOT EXISTS (SELECT 1 FROM map.ActivityToP6 m WHERE m.ActivityKey = a.ActivityKey AND m.P6ProjectID = @proj)
    GROUP BY a.ActivityKey;
END
GO
