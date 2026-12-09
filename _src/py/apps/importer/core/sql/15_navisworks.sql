/* 15_navisworks.sql - Navisworks models (.nwd / .nwf / .nwc) kept in the database (added 2026-11-25).

   One uploaded file = one row in nav.Model. The file bytes are cut into 8 MB pieces in nav.ModelChunk (a 500 MB model
   is never one huge value; an upload that stops half way leaves Status = 'uploading' and is removed by the app).
   NWD files are already compressed, so the pieces are stored as they are.
   Upload / download: tools\ppcsql.exe putfile / getfile (menu Navisworks in the PMS MANAGER Importer).
   Safe to run again. Nothing else in the database uses schema nav. */

IF SCHEMA_ID(N'nav') IS NULL EXEC(N'CREATE SCHEMA nav AUTHORIZATION dbo');
GO
IF OBJECT_ID(N'nav.Model', N'U') IS NULL
CREATE TABLE nav.Model (
    ModelID      int IDENTITY(1,1) NOT NULL CONSTRAINT PK_nav_Model PRIMARY KEY,
    FileName     nvarchar(260)  NOT NULL,
    Ext          varchar(8)     NOT NULL,
    Project      nvarchar(40)   NULL,                 -- first part of the name, e.g. ARP
    ModelDate    date           NULL,                 -- date in the file name (ARP_2026-11-9-MAC -> 2026-11-09)
    SizeBytes    bigint         NOT NULL,
    Sha256       binary(32)     NULL,                 -- filled when the upload is complete
    FileModified datetime2(0)   NULL,                 -- last-write time of the original file
    SourcePath   nvarchar(500)  NULL,
    ChunkCount   int            NULL,
    Status       varchar(12)    NOT NULL CONSTRAINT DF_nav_Model_Status DEFAULT 'uploading',   -- uploading | stored
    Note         nvarchar(500)  NULL,
    UploadedAt   datetime2(0)   NOT NULL CONSTRAINT DF_nav_Model_At DEFAULT SYSDATETIME(),
    UploadedBy   nvarchar(128)  NOT NULL CONSTRAINT DF_nav_Model_By DEFAULT SUSER_SNAME()
);
GO
IF OBJECT_ID(N'nav.ModelChunk', N'U') IS NULL
CREATE TABLE nav.ModelChunk (
    ModelID int            NOT NULL CONSTRAINT FK_nav_Chunk_Model REFERENCES nav.Model(ModelID) ON DELETE CASCADE,
    Seq     int            NOT NULL,
    Data    varbinary(max) NOT NULL,
    CONSTRAINT PK_nav_ModelChunk PRIMARY KEY (ModelID, Seq)
);
GO
CREATE OR ALTER VIEW nav.vModel AS
SELECT m.ModelID, m.FileName, m.Ext, m.Project, m.ModelDate, CAST(m.SizeBytes / 1048576.0 AS decimal(12,1)) AS SizeMB,
       m.FileModified, m.ChunkCount, m.Status, m.Note, m.UploadedAt, m.UploadedBy, m.SourcePath,
       CONVERT(varchar(64), m.Sha256, 2) AS Sha256Hex,
       CASE WHEN m.Status = 'stored' AND m.ModelID = MAX(CASE WHEN m.Status = 'stored' THEN m.ModelID END)
                 OVER (PARTITION BY m.Project, m.Ext) THEN 1 ELSE 0 END AS IsLatest
FROM nav.Model m;
GO
