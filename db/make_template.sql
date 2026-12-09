-- Empty starter databases built into the exe (db\template\*.bak): schema of PPC_Soleh / PPC_Soleh_Docs + the reference lists only.
-- No accounts, logs, imports or progress rows: the person makes their own account on first start.
-- Run on this PC:  sqlcmd -S .\DATABASE_POWERBI -E -C -b -I -i db\make_template.sql   then back up (make_template.ps1 does both)
SET NOCOUNT ON;
IF DB_ID('PPC_SolehTpl') IS NOT NULL BEGIN ALTER DATABASE PPC_SolehTpl SET SINGLE_USER WITH ROLLBACK IMMEDIATE; DROP DATABASE PPC_SolehTpl; END
IF DB_ID('PPC_SolehTpl_Docs') IS NOT NULL BEGIN ALTER DATABASE PPC_SolehTpl_Docs SET SINGLE_USER WITH ROLLBACK IMMEDIATE; DROP DATABASE PPC_SolehTpl_Docs; END
GO
DBCC CLONEDATABASE (PPC_Soleh, PPC_SolehTpl) WITH NO_STATISTICS, NO_QUERYSTORE, VERIFY_CLONEDB;
DBCC CLONEDATABASE (PPC_Soleh_Docs, PPC_SolehTpl_Docs) WITH NO_STATISTICS, NO_QUERYSTORE, VERIFY_CLONEDB;
ALTER DATABASE PPC_SolehTpl SET READ_WRITE;
ALTER DATABASE PPC_SolehTpl_Docs SET READ_WRITE;
ALTER DATABASE PPC_SolehTpl SET RECOVERY SIMPLE;
ALTER DATABASE PPC_SolehTpl_Docs SET RECOVERY SIMPLE;
GO
USE PPC_SolehTpl;
GO
DECLARE @t TABLE (n sysname, o int);
INSERT @t VALUES ('dim.Date', 1), ('dim.Phase', 2), ('dim.Unit', 3), ('dim.Discipline', 4), ('dim.Trade', 5), ('dim.Machine', 6),
  ('map.DisciplineAlias', 7), ('map.PackageDiscipline', 8), ('dim.Contractor', 9), ('dim.ContractorAlias', 10), ('sitemon.App', 11);
DECLARE @n sysname, @cols nvarchar(max), @sql nvarchar(max), @id bit;
DECLARE c CURSOR LOCAL FOR SELECT n FROM @t ORDER BY o;
OPEN c; FETCH NEXT FROM c INTO @n;
WHILE @@FETCH_STATUS = 0
BEGIN
    SELECT @cols = STRING_AGG(CAST(QUOTENAME(name) AS nvarchar(max)), ',') WITHIN GROUP (ORDER BY column_id), @id = MAX(CAST(is_identity AS int))
    FROM sys.columns WHERE object_id = OBJECT_ID(@n) AND is_computed = 0 AND system_type_id <> 189;
    SET @sql = CASE WHEN @id = 1 THEN N'SET IDENTITY_INSERT ' + @n + N' ON; ' ELSE N'' END
             + N'INSERT ' + @n + N' (' + @cols + N') SELECT ' + @cols + N' FROM PPC_Soleh.' + @n + N';'
             + CASE WHEN @id = 1 THEN N' SET IDENTITY_INSERT ' + @n + N' OFF;' ELSE N'' END;
    EXEC (@sql);
    FETCH NEXT FROM c INTO @n;
END
GO
-- no database users of this PC travel
DECLARE @db sysname, @sql nvarchar(max);
DECLARE c CURSOR LOCAL FOR SELECT name FROM (VALUES (N'PPC_SolehTpl'), (N'PPC_SolehTpl_Docs')) v(name);
OPEN c; FETCH NEXT FROM c INTO @db;
WHILE @@FETCH_STATUS = 0
BEGIN
    SET @sql = N'USE ' + QUOTENAME(@db) + N'; DECLARE @s nvarchar(max) = N'''';
      SELECT @s += N''DROP USER '' + QUOTENAME(name) + N'';'' FROM sys.database_principals WHERE principal_id > 4 AND type IN (''S'',''U'',''G'');
      EXEC (@s); DBCC SHRINKDATABASE (0) WITH NO_INFOMSGS;';
    EXEC (@sql);
    FETCH NEXT FROM c INTO @db;
END
GO
-- what is in them (must be reference lists only)
SELECT 'PPC_SolehTpl' db, (s.name + '.' + t.name) COLLATE DATABASE_DEFAULT tbl, SUM(p.rows) n FROM PPC_SolehTpl.sys.tables t JOIN PPC_SolehTpl.sys.schemas s ON s.schema_id = t.schema_id
  JOIN PPC_SolehTpl.sys.partitions p ON p.object_id = t.object_id AND p.index_id < 2 GROUP BY s.name, t.name HAVING SUM(p.rows) > 0
UNION ALL
SELECT 'PPC_SolehTpl_Docs', (s.name + '.' + t.name) COLLATE DATABASE_DEFAULT, SUM(p.rows) FROM PPC_SolehTpl_Docs.sys.tables t JOIN PPC_SolehTpl_Docs.sys.schemas s ON s.schema_id = t.schema_id
  JOIN PPC_SolehTpl_Docs.sys.partitions p ON p.object_id = t.object_id AND p.index_id < 2 GROUP BY s.name, t.name HAVING SUM(p.rows) > 0 ORDER BY 1, 2;
