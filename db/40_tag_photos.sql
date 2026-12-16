-- 40_tag_photos.sql (2026-12-16): Importer "Tag pictures" menu. Site photos of a PMS tag (rpt.DimActivity.Tag), several per tag, each with the day it
-- was taken. Written by the Importer (PMS MANAGER Importer > Tools > Tag pictures), read by the Site Monitor 3D page (tag panel, newest first).
-- Photo = JPEG at most 1600 px, Thumb = 240 px; the Importer shrinks every picture before it is saved (tools\tagpic.ps1). Nothing is kept on disk.
-- Run: sqlcmd -S <your SQL server> -E -C -b -d PPC_Soleh -i 40_tag_photos.sql      Rollback: 40_tag_photos_rollback.sql
SET ANSI_NULLS ON; SET QUOTED_IDENTIFIER ON;
GO
IF OBJECT_ID('sitemon.TagPhoto') IS NULL
CREATE TABLE sitemon.TagPhoto (
    PhotoID  int IDENTITY(1,1) NOT NULL PRIMARY KEY,
    TagKey   nvarchar(120)  NOT NULL,             -- the tag upper-cased without spaces - _ / . (same key as the Site Monitor's mkey)
    Tag      nvarchar(200)  NOT NULL,
    UnitCode nvarchar(20)   NULL,
    TakenOn  date           NOT NULL,
    Note     nvarchar(400)  NULL,
    Photo    varbinary(max) NOT NULL,
    Thumb    varbinary(max) NOT NULL,
    AddedBy  nvarchar(60)   NOT NULL,
    AddedAt  datetime2(0)   NOT NULL DEFAULT SYSDATETIME()
);
GO
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_TagPhoto_Tag' AND object_id = OBJECT_ID('sitemon.TagPhoto'))
CREATE INDEX IX_TagPhoto_Tag ON sitemon.TagPhoto (TagKey, TakenOn DESC) INCLUDE (UnitCode);
GO
-- every app login reads and adds (Site Monitor and Importer logins); the app limits delete to the adder or an Admin
GRANT SELECT, INSERT, DELETE ON sitemon.TagPhoto TO public;
GO
