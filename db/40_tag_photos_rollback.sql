-- Rollback of 40_tag_photos.sql: drops every tag picture (copy sitemon.TagPhoto out first if the pictures are needed).
IF OBJECT_ID('sitemon.TagPhoto') IS NOT NULL DROP TABLE sitemon.TagPhoto;
