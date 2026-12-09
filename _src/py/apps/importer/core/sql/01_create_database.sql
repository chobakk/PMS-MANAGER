/* PPC_Soleh - ARUP Phase 2-2 progress database
   Run once:  sqlcmd -S .\DATABASE_POWERBI -E -C -i sql\01_create_database.sql   */
IF DB_ID(N'PPC_Soleh') IS NULL
    CREATE DATABASE PPC_Soleh COLLATE Persian_100_CI_AS;
GO
ALTER DATABASE PPC_Soleh SET RECOVERY SIMPLE;
GO
