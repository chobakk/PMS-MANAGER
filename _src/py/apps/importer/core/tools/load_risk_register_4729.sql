/* 2026-12-05  One-off: "risk management.xlsx" (imp.risk_management, ImportID 4729) -> risk.Register / Assessment / Action.
   Safe to re-run: rows already loaded (tag in Notes) are skipped.  Dry run unless -v COMMIT=1.
   sqlcmd -S .\DATABASE_POWERBI -E -C -b -d PPC_Soleh -v COMMIT=0 -i tools\load_risk_register_4729.sql
   Undo: delete risk.Action, risk.Assessment, risk.Register for rows with Notes LIKE N'[[]XLSX 4729 row %' */
SET NOCOUNT ON; SET XACT_ABORT ON; SET QUOTED_IDENTIFIER ON; SET ANSI_NULLS ON;

SELECT _RowNo AS RowNo,
       CAST([نام_شیت_مبدا] AS nvarchar(100)) AS Sh,
       CAST([واحد_/_حوزه] AS nvarchar(300)) AS Area,
       CAST([فرآیند_یا_فعالیت_مرتبط] AS nvarchar(500)) AS Proc_,
       CAST([شرح_ریسک_(رویداد_نامطمئن)] AS nvarchar(max)) AS Ev,
       CAST([علت_/_محرک_احتمالی] AS nvarchar(max)) AS Cause,
       CAST([پیامد_احتمالی] AS nvarchar(max)) AS Conseq,
       CAST([حوزه_اثر] AS nvarchar(300)) AS ImpArea,
       CAST(TRY_CONVERT(float, [احتمال_وقوع_(۱_تا_۵)]) AS int) AS P,
       CAST(TRY_CONVERT(float, [شدت_اثر_(۱_تا_۵)]) AS int) AS I,
       CAST([کنترل‌های_موجود] AS nvarchar(max)) AS Ctl,
       CAST([اقدام_پیشنهادی_پاسخ_به_ریسک] AS nvarchar(max)) AS Resp,
       CAST([مسئول_پیگیری_/_مالک_ریسک] AS nvarchar(max)) AS Own,
       CAST([موعد_اقدام] AS nvarchar(300)) AS Due,
       LTRIM(RTRIM(CAST([وضعیت_اقدام] AS nvarchar(200)))) AS St,
       CAST([توضیحات] AS nvarchar(max)) AS Rem,
       CAST([واحد_مربوطه] AS nvarchar(100)) AS Disc,
       CONCAT('[XLSX 4729 row ', _RowNo, ']') AS Tag
INTO #s FROM imp.risk_management WHERE _ImportID = 4729;

/* category: source sheet first; technical-office rows by impact area, then by process */
SELECT s.*, CASE s.Sh WHEN 'HSE' THEN 'HSE' WHEN 'QC' THEN 'QUA' WHEN N'اجرا' THEN 'CON' WHEN 'ICT' THEN 'DAT'
                      WHEN N'منابع انسانی' THEN 'RES' WHEN N'پشتیبانی' THEN 'RES'
                      ELSE COALESCE(k1.Cat, k2.Cat, 'ENG') END AS Cat
INTO #m FROM #s s
OUTER APPLY (SELECT TOP 1 Cat FROM (VALUES (1,N'%راه%انداز%','COM'),(2,N'%قرارداد%','CNT'),(3,N'%ادعا%','CNT'),(4,N'%تأمین%','PRC'),(5,N'%تامین%','PRC'),
     (6,N'%تدارکات%','PRC'),(7,N'%هزینه%','FIN'),(8,N'%مالی%','FIN'),(9,N'%تداخل%','INT'),(10,N'%کیفیت%','QUA'),(6.5,N'%زمان%','SCH'),
     (12,N'%مهندسی%','ENG'),(13,N'%HSE%','HSE'),(14,N'%ایمنی%','HSE'),(15,N'%منابع%','RES')) v(o,pat,Cat)
     WHERE s.ImpArea LIKE v.pat ORDER BY o) k1
OUTER APPLY (SELECT TOP 1 Cat FROM (VALUES (1,N'%راه%انداز%','COM'),(2,N'%قرارداد%','CNT'),(3,N'%تأمین%','PRC'),(4,N'%تامین%','PRC'),
     (5,N'%هزینه%','FIN'),(6,N'%زمان%بندی%','SCH'),(7,N'%مهندسی%','ENG')) v(o,pat,Cat)
     WHERE s.Proc_ LIKE v.pat ORDER BY o) k2;

IF EXISTS (SELECT 1 FROM #m WHERE ISNULL(Ev,'') = '' OR P IS NULL OR I IS NULL OR P NOT BETWEEN 1 AND 5 OR I NOT BETWEEN 1 AND 5)
    THROW 50001, 'Rows without description or with probability/impact outside 1-5', 1;

BEGIN TRAN;
DECLARE @before int = (SELECT COUNT(*) FROM risk.Register), @today date = '2026-12-05';

;WITH n AS (
    SELECT m.*, ROW_NUMBER() OVER (PARTITION BY m.Cat ORDER BY m.RowNo)
              + ISNULL((SELECT MAX(TRY_CONVERT(int, RIGHT(r.RiskID, 3))) FROM risk.Register r WITH (TABLOCKX, HOLDLOCK) WHERE r.RiskID LIKE 'R-' + m.Cat + '-%'), 0) AS Seq
    FROM #m m WHERE NOT EXISTS (SELECT 1 FROM risk.Register r WHERE CHARINDEX(m.Tag, r.Notes) = 1))
INSERT risk.Register (RiskID, Title, Cause, RiskEvent, Consequence, CategoryCode, RiskOwner, Source, IdentifiedDate, IdentifiedBy, Status, ResponsePlan, Notes)
SELECT 'R-' + Cat + '-' + RIGHT('00' + CAST(Seq AS varchar(4)), 3), LEFT(Ev, 200), LEFT(Cause, 1500), LEFT(Ev, 1500), LEFT(Conseq, 1500), Cat,
       LEFT(Own, 80), 'Workshop', @today, 'risk management.xlsx', 'Proposed', LEFT(Resp, 2000),
       LEFT(CONCAT(Tag, N' Sheet: ', Sh, N' | Area: ', Area, N' | Process: ', Proc_, N' | Impact area: ', ImpArea, N' | Discipline: ', Disc,
                   N' | Due: ', Due, N' | Action status: ', St, CASE WHEN LEN(Own) > 80 THEN N' | Owner: ' + Own END,
                   N' | Existing controls: ', Ctl, N' | Remarks: ', Rem), 2000)
FROM n;
DECLARE @added int = @@ROWCOUNT;

SELECT m.*, r.RiskKey, r.RiskID INTO #n FROM #m m JOIN risk.Register r ON CHARINDEX(m.Tag, r.Notes) = 1;

INSERT risk.Assessment (RiskKey, AssessDate, Basis, Probability, ImpactSchedule, ImpactCost, ImpactHSE, ImpactQuality, AssessedBy, Note)
SELECT n.RiskKey, @today, 'Inherent', n.P,
       CASE WHEN n.Cat NOT IN ('HSE','QUA','FIN') THEN n.I END, CASE WHEN n.Cat = 'FIN' THEN n.I END,
       CASE WHEN n.Cat = 'HSE' THEN n.I END, CASE WHEN n.Cat = 'QUA' THEN n.I END, 'risk management.xlsx', n.Tag
FROM #n n WHERE NOT EXISTS (SELECT 1 FROM risk.Assessment a WHERE a.RiskKey = n.RiskKey);

INSERT risk.Action (ActionID, RiskKey, Description, ActionOwner, RaisedDate, Status, Note)
SELECT n.RiskID + '-A1', n.RiskKey, LEFT(n.Resp, 1000), LEFT(n.Own, 80), @today,
       CASE WHEN n.St IN (N'اقدام انجام شد', N'تکمیل شده', N'انجام شده') THEN 'Done'
            WHEN n.St IN (N'در حال اقدام', N'در حال انجام') THEN 'In Progress' ELSE 'Open' END,
       LEFT(CONCAT(N'Due: ', n.Due, N' | Status in file: ', n.St), 1000)
FROM #n n WHERE ISNULL(n.Resp, '') <> '' AND NOT EXISTS (SELECT 1 FROM risk.Action a WHERE a.RiskKey = n.RiskKey);

/* self-check */
IF (SELECT COUNT(*) FROM #n) <> (SELECT COUNT(*) FROM #s)
   OR (SELECT COUNT(*) FROM risk.Register) <> @before + @added
   OR EXISTS (SELECT 1 FROM #n n LEFT JOIN risk.Assessment a ON a.RiskKey = n.RiskKey AND a.Basis = 'Inherent' WHERE a.RiskKey IS NULL OR a.Score <> n.P * n.I)
    THROW 50002, 'Self-check failed', 1;

SELECT @added AS Added, (SELECT COUNT(*) FROM risk.Register) AS RegisterTotal,
       (SELECT COUNT(*) FROM risk.Action a JOIN #n n ON n.RiskKey = a.RiskKey) AS Actions;
SELECT Cat, COUNT(*) AS Risks FROM #n GROUP BY Cat ORDER BY 2 DESC;
SELECT a.Status, COUNT(*) AS Actions FROM risk.Action a JOIN #n n ON n.RiskKey = a.RiskKey GROUP BY a.Status;
SELECT d.LevelName, COUNT(*) AS Risks FROM rpt.DimRisk d JOIN #n n ON n.RiskKey = d.RiskKey GROUP BY d.LevelName;
SELECT SUM(IIF(LEN(Ev) > 1500 OR LEN(Cause) > 1500 OR LEN(Conseq) > 1500 OR LEN(Resp) > 1000, 1, 0)) AS CutText,
       SUM(IIF(LEN(Ctl) + LEN(Rem) > 1500, 1, 0)) AS LongNotes, SUM(IIF(LEN(Ev) > 200, 1, 0)) AS CutTitles,
       COUNT(*) - COUNT(DISTINCT Ev) AS DuplicateDescriptions FROM #m;
SELECT TOP 3 RiskID, Title, CategoryCode FROM risk.Register WHERE Notes LIKE N'[[]XLSX 4729 row %' ORDER BY RiskKey;

IF '$(COMMIT)' = '1' BEGIN COMMIT; PRINT 'COMMITTED'; END ELSE BEGIN ROLLBACK; PRINT 'DRY RUN - rolled back'; END
