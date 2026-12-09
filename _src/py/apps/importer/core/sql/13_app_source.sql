/* 13_app_source.sql - the PMS MANAGER Importer source code, its versions and its notes kept in the database
   (added 2026-11-20; notes, IsMain and self-update 2026-11-21).

   One stored version of the PPC-SQL folder = one row in app.Release. Its files are rows in app.ReleaseFile.
   A file's content is stored once per distinct content (SHA-256) in app.Blob, GZip-compressed with COMPRESS().
   So a new release only adds the files that really changed. IsMain = 0: a version kept aside (a conflict, or a
   syntax error), never given to other PCs. app.Note: notes about this server and the app (facts, rules, decisions,
   changes, important chats).

   START HERE in the database: SELECT Line, Text FROM app.README ORDER BY Line
   Tool: tools\appsource.ps1 (sync / publish / status / list / get / build / join / note / notes / init).
   The app runs "sync" by itself at every start (full PPC-SQL folder only): it takes a newer release from here and
   stores its own changes here. Not stored: loads\ (logs, temp copies, settings, saved connection), __pycache__,
   *.pyc, *.log, built files (*.exe, *.pbix) and secrets (conn.json, passwords.json).

   Safe to run again: it only creates what is missing; the views and the function are (re)defined.
   Nothing else in the database uses schema app, and this script does not touch any other schema. */

IF SCHEMA_ID(N'app') IS NULL EXEC(N'CREATE SCHEMA app AUTHORIZATION dbo');
GO

IF OBJECT_ID(N'app.Blob', N'U') IS NULL
CREATE TABLE app.Blob (
    Sha256      binary(32)     NOT NULL CONSTRAINT PK_app_Blob PRIMARY KEY,    -- SHA-256 of the file bytes
    Size        bigint         NOT NULL,                                        -- bytes before compression
    Content     varbinary(max) NOT NULL,                                        -- COMPRESS(file bytes); read with DECOMPRESS()
    StoredAt    datetime2(0)   NOT NULL CONSTRAINT DF_app_Blob_StoredAt DEFAULT SYSDATETIME()
);
GO

IF OBJECT_ID(N'app.Release', N'U') IS NULL
CREATE TABLE app.Release (
    ReleaseID       int IDENTITY(1, 1) NOT NULL CONSTRAINT PK_app_Release PRIMARY KEY,
    ParentReleaseID int            NULL CONSTRAINT FK_app_Release_Parent REFERENCES app.Release (ReleaseID),
    AppVersion      nvarchar(50)   NULL,          -- VERSION = '...' in importer_app.pyw
    Note            nvarchar(1000) NULL,          -- what is new in this version (shown by the app after an update)
    PublishedAt     datetime2(0)   NOT NULL CONSTRAINT DF_app_Release_At DEFAULT SYSDATETIME(),
    PublishedBy     nvarchar(128)  NOT NULL CONSTRAINT DF_app_Release_By DEFAULT SUSER_SNAME(),
    Machine         nvarchar(128)  NULL,          -- PC the release was published from
    SourceFolder    nvarchar(400)  NULL,          -- folder on that PC
    FileCount       int            NOT NULL,
    TotalBytes      bigint         NOT NULL,
    ManifestSha256  binary(32)     NOT NULL       -- SHA-256 of the sorted "path<TAB>sha256" list: same value = same files
);
GO

IF COL_LENGTH(N'app.Release', N'IsMain') IS NULL
    ALTER TABLE app.Release ADD IsMain bit NOT NULL CONSTRAINT DF_app_Release_IsMain DEFAULT 1;   -- 0 = kept aside
GO

IF OBJECT_ID(N'app.ReleaseFile', N'U') IS NULL
CREATE TABLE app.ReleaseFile (
    ReleaseID   int           NOT NULL CONSTRAINT FK_app_ReleaseFile_Release REFERENCES app.Release (ReleaseID),
    Path        nvarchar(400) NOT NULL,          -- relative to the PPC-SQL folder, e.g. ppc\db.py
    Sha256      binary(32)    NOT NULL CONSTRAINT FK_app_ReleaseFile_Blob REFERENCES app.Blob (Sha256),
    Size        bigint        NOT NULL,
    ModifiedAt  datetime2(0)  NULL,              -- the file's time on the publishing PC
    CONSTRAINT PK_app_ReleaseFile PRIMARY KEY (ReleaseID, Path)
);
GO

IF OBJECT_ID(N'app.Note', N'U') IS NULL
CREATE TABLE app.Note (
    NoteID      int IDENTITY(1, 1) NOT NULL CONSTRAINT PK_app_Note PRIMARY KEY,
    Topic       nvarchar(40)   NOT NULL,         -- server | app | rule | decision | change | chat | todo
    Title       nvarchar(200)  NOT NULL,
    Body        nvarchar(max)  NOT NULL,
    NoteDate    date           NULL,             -- the day it is about
    Source      nvarchar(200)  NULL,             -- where it comes from (a chat, a person, a file)
    ReleaseID   int            NULL CONSTRAINT FK_app_Note_Release REFERENCES app.Release (ReleaseID),
    IsCurrent   bit            NOT NULL CONSTRAINT DF_app_Note_Current DEFAULT 1,     -- 0 = outdated, kept for history
    WrittenAt   datetime2(0)   NOT NULL CONSTRAINT DF_app_Note_At DEFAULT SYSDATETIME(),
    WrittenBy   nvarchar(128)  NOT NULL CONSTRAINT DF_app_Note_By DEFAULT SUSER_SNAME(),
    Machine     nvarchar(128)  NULL
);
GO

/* what changed in each release compared with the release it was based on */
CREATE OR ALTER VIEW app.vReleaseChange AS
SELECT r.ReleaseID, r.ParentReleaseID, x.Path, x.Change, x.NewSize, x.OldSize
FROM app.Release AS r
CROSS APPLY (
    SELECT COALESCE(n.Path, o.Path) AS Path,
           CASE WHEN o.Path IS NULL THEN 'added' WHEN n.Path IS NULL THEN 'removed' ELSE 'changed' END AS Change,
           n.Size AS NewSize, o.Size AS OldSize
    FROM (SELECT Path, Sha256, Size FROM app.ReleaseFile WHERE ReleaseID = r.ReleaseID) AS n
    FULL JOIN (SELECT Path, Sha256, Size FROM app.ReleaseFile WHERE ReleaseID = r.ParentReleaseID) AS o
        ON o.Path = n.Path
    WHERE o.Path IS NULL OR n.Path IS NULL OR o.Sha256 <> n.Sha256
) AS x;
GO

/* one row per release; IsLatest 1 = the newest main release (the one every PC updates to) */
CREATE OR ALTER VIEW app.vRelease AS
SELECT r.ReleaseID, r.ParentReleaseID, r.IsMain, r.AppVersion, r.PublishedAt, r.PublishedBy, r.Machine,
       r.FileCount, CAST(r.TotalBytes / 1048576.0 AS decimal(10, 2)) AS TotalMB,
       (SELECT COUNT(*) FROM app.vReleaseChange AS c WHERE c.ReleaseID = r.ReleaseID AND c.Change = 'added')   AS Added,
       (SELECT COUNT(*) FROM app.vReleaseChange AS c WHERE c.ReleaseID = r.ReleaseID AND c.Change = 'changed') AS Changed,
       (SELECT COUNT(*) FROM app.vReleaseChange AS c WHERE c.ReleaseID = r.ReleaseID AND c.Change = 'removed') AS Removed,
       r.Note, r.SourceFolder,
       CASE WHEN r.ReleaseID = (SELECT MAX(ReleaseID) FROM app.Release WHERE IsMain = 1) THEN 1 ELSE 0 END AS IsLatest
FROM app.Release AS r;
GO

/* the files of the newest main release, with the size they take in the database */
CREATE OR ALTER VIEW app.vLatestFile AS
SELECT f.ReleaseID, f.Path, f.Size, DATALENGTH(b.Content) AS StoredBytes, f.ModifiedAt,
       CONVERT(char(64), f.Sha256, 2) AS Sha256Hex
FROM app.ReleaseFile AS f
JOIN app.Blob AS b ON b.Sha256 = f.Sha256
WHERE f.ReleaseID = (SELECT MAX(ReleaseID) FROM app.Release WHERE IsMain = 1);
GO

/* one file's bytes: SELECT Content FROM app.FileContent(NULL, N'README.md')   (NULL = newest main release) */
CREATE OR ALTER FUNCTION app.FileContent (@ReleaseID int, @Path nvarchar(400))
RETURNS TABLE AS RETURN
SELECT f.ReleaseID, f.Path, f.Size, DECOMPRESS(b.Content) AS Content
FROM app.ReleaseFile AS f
JOIN app.Blob AS b ON b.Sha256 = f.Sha256
WHERE f.ReleaseID = COALESCE(@ReleaseID, (SELECT MAX(ReleaseID) FROM app.Release WHERE IsMain = 1))
  AND f.Path = @Path;
GO

/* the notes: SELECT NoteID, Topic, Title, NoteDate, Body FROM app.vNote WHERE IsCurrent = 1 ORDER BY NoteID DESC */
CREATE OR ALTER VIEW app.vNote AS
SELECT NoteID, Topic, Title, NoteDate, Body, Source, ReleaseID, IsCurrent, WrittenAt, WrittenBy, Machine
FROM app.Note;
GO

/* START HERE: how to get and build the app from this database, for a person or for Claude Code.
   SELECT Line, Text FROM app.README ORDER BY Line
   Lines 1-28 are fixed; from line 101 on it is the guide file "SOURCE IN DATABASE.md" of the newest main release
   (that file is kept ASCII so it reads correctly here). */
CREATE OR ALTER VIEW app.README AS
SELECT CAST(h.Line AS bigint) AS Line, h.Text
FROM (VALUES
    (1,  N'PMS MANAGER IMPORTER - THE APP''S SOURCE CODE, ITS VERSIONS AND ITS NOTES ARE KEPT IN THIS DATABASE (schema app).'),
    (2,  N'NOTES about this SQL Server and the app (facts, rules, decisions, changes, important chats), newest first:'),
    (3,  N'   SELECT NoteID, Topic, Title, NoteDate, Body FROM app.vNote WHERE IsCurrent = 1 ORDER BY NoteID DESC'),
    (4,  N'Claude Code, or anyone who changes the app or the server: read those notes first, and add a note for every important'),
    (5,  N'   change or decision:  powershell -ExecutionPolicy Bypass -File tools\appsource.ps1 note -Topic decision -Title "..." -Text "..."'),
    (6,  N''),
    (7,  N'THE APP UPDATES ITSELF. At every start it compares its folder with the newest main release here. A newer release is'),
    (8,  N'   written into the folder (tools\ppcsql.exe is rebuilt when its C# source changed), then the app restarts and shows'),
    (9,  N'   what is new (the release notes). The folder''s own changes are stored here as a new release. Both happen at once when'),
    (10, N'   they touch different files; when the same file changed on both sides, the local version is kept aside (IsMain = 0,'),
    (11, N'   not given to other PCs) for a merge by hand. Python files with a syntax error are never given to other PCs.'),
    (12, N''),
    (13, N'BUILD IT ON A NEW WINDOWS PC. Needs: Windows PowerShell 5.1 and the C# compiler (both come with Windows), Python 3'),
    (14, N'   (python.org, install "for me only", no admin), and a Windows login that reaches .\DATABASE_POWERBI. No password.'),
    (15, N'STEP 1 - fetch the tool from this database (paste into Windows PowerShell):'),
    (16, N'$c = New-Object Data.SqlClient.SqlConnection ''Server=.\DATABASE_POWERBI;Database=PPC_Soleh;Integrated Security=True;Encrypt=True;TrustServerCertificate=True''; $c.Open(); $k = $c.CreateCommand(); $k.CommandText = "SELECT Content FROM app.FileContent(NULL, N''tools\appsource.ps1'')"; [IO.File]::WriteAllBytes("$env:TEMP\appsource.ps1", $k.ExecuteScalar()); $c.Close()'),
    (17, N'STEP 2 - write the newest release into an EMPTY folder and compile it (every file is checked against its SHA-256):'),
    (18, N'   powershell -ExecutionPolicy Bypass -File "$env:TEMP\appsource.ps1" get -To D:\CLAUDE\PPC-SQL -Build'),
    (19, N'STEP 3 - start D:\CLAUDE\PMS MANAGER Importer\PMS MANAGER Importer.exe (or pythonw importer_app.pyw in that folder). It keeps itself up to date.'),
    (20, N'   The launcher only starts importer_app.pyw from that folder with this PC''s Python (build it again: appsource.ps1 build).'),
    (21, N''),
    (22, N'AN EXISTING COPY THAT IS NOT IN STEP YET (e.g. the author''s copy on localhost): STEP 1, then'),
    (23, N'   powershell -ExecutionPolicy Bypass -File "$env:TEMP\appsource.ps1" join -Folder D:\CLAUDE\PPC-SQL'),
    (24, N'   It adds the update tools and the start hook (a few lines in importer_app.pyw), stores the copy''s own changes here'),
    (25, N'   and keeps that copy in step from then on.'),
    (26, N''),
    (27, N'Releases: app.vRelease   Files: app.vLatestFile   Changes: app.vReleaseChange   Notes: app.vNote.  Importing from a new PC'),
    (28, N'   writes into this warehouse: agree it with the PPC team (M. Davoodi) first. Full guide below (SOURCE IN DATABASE.md):')
) AS h (Line, Text)
UNION ALL
SELECT 100 + s.ordinal, s.value
FROM app.ReleaseFile AS f
JOIN app.Blob AS b ON b.Sha256 = f.Sha256
CROSS APPLY STRING_SPLIT(REPLACE(CAST(CAST(DECOMPRESS(b.Content) AS varchar(max)) AS nvarchar(max)), NCHAR(13), N''), NCHAR(10), 1) AS s
WHERE f.ReleaseID = (SELECT MAX(ReleaseID) FROM app.Release WHERE IsMain = 1)
  AND f.Path = N'SOURCE IN DATABASE.md';
GO

/* a description on the schema, so database tools show where to start */
DECLARE @d sql_variant = N'PMS MANAGER Importer: source code (every version), self-update and notes about this server and the app. Start here: SELECT Line, Text FROM app.README ORDER BY Line';
IF EXISTS (SELECT 1 FROM sys.extended_properties WHERE class = 3 AND major_id = SCHEMA_ID(N'app') AND minor_id = 0 AND name = N'MS_Description')
    EXEC sys.sp_updateextendedproperty @name = N'MS_Description', @value = @d, @level0type = N'SCHEMA', @level0name = N'app';
ELSE
    EXEC sys.sp_addextendedproperty @name = N'MS_Description', @value = @d, @level0type = N'SCHEMA', @level0name = N'app';
GO
