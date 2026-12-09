/* Excel templates kept IN the database (added 2026-11-11): the app rebuilds your own file layouts from here alone.
   tpl.Template  one row per saved template (kind, source file, counts, which one is current)
   tpl.Sheet     its sheets (order, name, visible / hidden, number of cells and formulas)
   tpl.Formula   every formula, cell by cell (searchable: which cells calculate what)
   tpl.Part      every part of the Excel package (sheets, styles, column widths, merged cells, names, macros ...),
                 compressed + base64 - together they rebuild the exact file */
IF SCHEMA_ID('tpl') IS NULL EXEC('CREATE SCHEMA tpl');
GO
IF OBJECT_ID('tpl.Template') IS NULL
CREATE TABLE tpl.Template (
    TemplateID  int IDENTITY PRIMARY KEY,
    Kind        varchar(30)    NOT NULL,          -- DailyPMS, Mobilization, WeeklyEHD ... or Other
    Name        nvarchar(200)  NOT NULL,
    SourceFile  nvarchar(400)  NULL,
    FileExt     varchar(10)    NOT NULL,          -- .xlsx / .xlsm
    FileSHA1    char(40)       NULL,
    FileBytes   bigint         NULL,
    Sheets      int            NULL,
    Formulas    int            NULL,
    Parts       int            NULL,
    IsCurrent   bit            NOT NULL DEFAULT 1, -- the one used for exports of this kind
    SavedAt     datetime2(0)   NOT NULL DEFAULT SYSDATETIME(),
    SavedBy     nvarchar(128)  NOT NULL DEFAULT SUSER_SNAME(),
    Note        nvarchar(400)  NULL);
IF OBJECT_ID('tpl.Sheet') IS NULL
CREATE TABLE tpl.Sheet (
    TemplateID  int NOT NULL REFERENCES tpl.Template ON DELETE CASCADE,
    SheetNo     int NOT NULL,
    SheetName   nvarchar(200) NOT NULL,
    PartName    nvarchar(400) NOT NULL,
    State       varchar(20)   NULL,
    Cells       int NULL,
    Formulas    int NULL,
    CONSTRAINT PK_tplSheet PRIMARY KEY (TemplateID, SheetNo));
IF OBJECT_ID('tpl.Formula') IS NULL
CREATE TABLE tpl.Formula (
    TemplateID  int NOT NULL REFERENCES tpl.Template ON DELETE CASCADE,
    SheetName   nvarchar(200) NOT NULL,
    CellRef     varchar(20)   NOT NULL,
    Formula     nvarchar(max) NULL,               -- empty for a cell that repeats a shared formula
    SharedID    int           NULL,
    SharedRange varchar(40)   NULL);
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_tplFormula')
    CREATE CLUSTERED INDEX IX_tplFormula ON tpl.Formula (TemplateID, SheetName, CellRef);
IF OBJECT_ID('tpl.Part') IS NULL
CREATE TABLE tpl.Part (
    TemplateID  int NOT NULL REFERENCES tpl.Template ON DELETE CASCADE,
    PartName    nvarchar(400) NOT NULL,
    Bytes       bigint        NULL,
    Data        nvarchar(max) NOT NULL,           -- zlib + base64 of the part
    CONSTRAINT PK_tplPart PRIMARY KEY (TemplateID, PartName));
GO
/* 2026-11-11: every loaded weekly / mobilization / cost / 6 Month Plan file is also kept here (IsArchive = 1, with its
   date), so an export for a date rebuilds that exact file from the database */
IF COL_LENGTH('tpl.Template', 'DataDate') IS NULL
    ALTER TABLE tpl.Template ADD DataDate date NULL, SnapshotID int NULL, IsArchive bit NOT NULL CONSTRAINT DF_tplArchive DEFAULT 0;
GO
/* 2026-11-12: every unique layout is a template. tpl.Template.Fingerprint = the layout (sheet names + header text,
   dates / numbers ignored); tpl.SnapshotLayout = which layout each loaded file had, so an export uses its own layout */
IF COL_LENGTH('tpl.Template', 'Fingerprint') IS NULL ALTER TABLE tpl.Template ADD Fingerprint char(40) NULL;
GO
IF OBJECT_ID('tpl.SnapshotLayout') IS NULL
CREATE TABLE tpl.SnapshotLayout (SnapshotID int NOT NULL PRIMARY KEY, Kind varchar(30) NOT NULL, Fingerprint char(40) NOT NULL);
GO
