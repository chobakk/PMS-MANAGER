-- PMS MANAGER databases: PPC_Soleh (+ PPC_Soleh_Docs) = schema-only copies of PPC_Progress / PPC_Contractors. NO data pages are copied;
-- only the generic reference lists below are filled in. Run once:  sqlcmd -S .\DATABASE_POWERBI -E -C -b -I -i db\make_soleh_db.sql
SET NOCOUNT ON;
IF DB_ID('PPC_Soleh') IS NOT NULL OR DB_ID('PPC_Soleh_Docs') IS NOT NULL
BEGIN RAISERROR('PPC_Soleh already exists - nothing done.', 16, 1); SET NOEXEC ON; END
GO
DBCC CLONEDATABASE (PPC_Progress, PPC_Soleh) WITH NO_STATISTICS, NO_QUERYSTORE, VERIFY_CLONEDB;
DBCC CLONEDATABASE (PPC_Contractors, PPC_Soleh_Docs) WITH NO_STATISTICS, NO_QUERYSTORE, VERIFY_CLONEDB;
ALTER DATABASE PPC_Soleh SET READ_WRITE;
ALTER DATABASE PPC_Soleh_Docs SET READ_WRITE;
ALTER DATABASE PPC_Soleh SET RECOVERY SIMPLE;
ALTER DATABASE PPC_Soleh_Docs SET RECOVERY SIMPLE;
GO
-- ODCC's users and logins must not travel with the database
DECLARE @db sysname, @sql nvarchar(max);
DECLARE c CURSOR LOCAL FOR SELECT name FROM (VALUES (N'PPC_Soleh'), (N'PPC_Soleh_Docs')) v(name);
OPEN c; FETCH NEXT FROM c INTO @db;
WHILE @@FETCH_STATUS = 0
BEGIN
    SET @sql = N'USE ' + QUOTENAME(@db) + N'; DECLARE @s nvarchar(max) = N'''';
      SELECT @s += N''DROP USER '' + QUOTENAME(name) + N'';'' FROM sys.database_principals WHERE principal_id > 4 AND type IN (''S'',''U'',''G'');
      EXEC (@s);';
    EXEC (@sql);
    FETCH NEXT FROM c INTO @db;
END
GO
USE PPC_Soleh;
GO
-- reference lists only: calendar, project phases / units / trades, and just Soleh + ODCC in the contractor list
DECLARE @t TABLE (n sysname, w nvarchar(400), o int);
INSERT @t VALUES ('dim.Date', N'1=1', 1), ('dim.Phase', N'1=1', 2), ('dim.Unit', N'1=1', 3), ('dim.Discipline', N'1=1', 4), ('dim.Trade', N'1=1', 5), ('dim.Machine', N'1=1', 6),
  ('map.DisciplineAlias', N'1=1', 7), ('map.PackageDiscipline', N'1=1', 8),
  ('dim.Contractor', N'Code IN (''ODCC'',''ODCC-TEH'',''SOI'',''OTHER'',''PH22'')', 9),
  ('dim.ContractorAlias', N'ContractorID IN (SELECT ContractorID FROM PPC_Progress.dim.Contractor WHERE Code IN (''ODCC'',''ODCC-TEH'',''SOI'',''OTHER'',''PH22''))', 10),
  ('sitemon.App', N'AppKey IN (''monitor'',''importer'')', 11);
DECLARE @n sysname, @w nvarchar(400), @cols nvarchar(max), @sql nvarchar(max), @id bit;
DECLARE c CURSOR LOCAL FOR SELECT n, w FROM @t ORDER BY o;
OPEN c; FETCH NEXT FROM c INTO @n, @w;
WHILE @@FETCH_STATUS = 0
BEGIN
    SELECT @cols = STRING_AGG(CAST(QUOTENAME(name) AS nvarchar(max)), ',') WITHIN GROUP (ORDER BY column_id), @id = MAX(CAST(is_identity AS int))
    FROM sys.columns WHERE object_id = OBJECT_ID(@n) AND is_computed = 0 AND system_type_id <> 189;
    SET @sql = CASE WHEN @id = 1 THEN N'SET IDENTITY_INSERT ' + @n + N' ON; ' ELSE N'' END
             + N'INSERT ' + @n + N' (' + @cols + N') SELECT ' + @cols + N' FROM PPC_Progress.' + @n + N' WHERE ' + @w + N';'
             + CASE WHEN @id = 1 THEN N' SET IDENTITY_INSERT ' + @n + N' OFF;' ELSE N'' END;
    EXEC (@sql);
    FETCH NEXT FROM c INTO @n, @w;
END
UPDATE sitemon.App SET Title = N'Site Monitor' WHERE AppKey = 'monitor';
UPDATE sitemon.App SET Title = N'Importer' WHERE AppKey = 'importer';
GO
-- tables that carry ODCC's own file names / backups, and the bridge between ODCC PCs, do not travel (the importer creates imp.* again as it loads)
DECLARE @db sysname, @sql nvarchar(max);
DECLARE c CURSOR LOCAL FOR SELECT name FROM (VALUES (N'PPC_Soleh'), (N'PPC_Soleh_Docs')) v(name);
OPEN c; FETCH NEXT FROM c INTO @db;
WHILE @@FETCH_STATUS = 0
BEGIN
    SET @sql = N'USE ' + QUOTENAME(@db) + N'; DECLARE @s nvarchar(max) = N'''';
      SELECT @s += N''DROP TABLE '' + QUOTENAME(SCHEMA_NAME(schema_id)) + N''.'' + QUOTENAME(name) + N'';'' FROM sys.tables
       WHERE (SCHEMA_NAME(schema_id) IN (''imp'',''bridge'') AND name NOT IN (''ImportLog'')) OR name LIKE ''zz[_]%'' OR name LIKE ''%[_]Backup[_]%'';
      EXEC (@s);
      DBCC UPDATEUSAGE (0) WITH COUNT_ROWS, NO_INFOMSGS;
      DBCC SHRINKDATABASE (0) WITH NO_INFOMSGS;';
    EXEC (@sql);
    FETCH NEXT FROM c INTO @db;
END
GO
-- what is in the new databases
SELECT 'PPC_Soleh' db, (s.name + '.' + t.name) COLLATE DATABASE_DEFAULT tbl, SUM(p.rows) n FROM PPC_Soleh.sys.tables t JOIN PPC_Soleh.sys.schemas s ON s.schema_id = t.schema_id
  JOIN PPC_Soleh.sys.partitions p ON p.object_id = t.object_id AND p.index_id < 2 GROUP BY s.name, t.name HAVING SUM(p.rows) > 0
UNION ALL
SELECT 'PPC_Soleh_Docs', (s.name + '.' + t.name) COLLATE DATABASE_DEFAULT, SUM(p.rows) FROM PPC_Soleh_Docs.sys.tables t JOIN PPC_Soleh_Docs.sys.schemas s ON s.schema_id = t.schema_id
  JOIN PPC_Soleh_Docs.sys.partitions p ON p.object_id = t.object_id AND p.index_id < 2 GROUP BY s.name, t.name HAVING SUM(p.rows) > 0 ORDER BY 1, 2;
SELECT d.name, f.physical_name FROM sys.master_files f JOIN sys.databases d ON d.database_id = f.database_id WHERE d.name LIKE 'PPC_Soleh%';
