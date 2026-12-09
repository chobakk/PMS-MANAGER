-- Access Manager: admin procedures that check the administrator's own password hash on every call
-- (the older usp_AdminSave / usp_FeedbackSet trust the name only). Idempotent.
CREATE OR ALTER PROCEDURE sitemon.usp_AdminAuth @actor nvarchar(60), @actorhash varbinary(32) AS
BEGIN SET NOCOUNT ON; SET XACT_ABORT ON;
  IF NOT EXISTS (SELECT 1 FROM sitemon.Account WHERE Username = @actor AND Hash = @actorhash AND Role = 'Admin' AND Active = 1 AND MustChange = 0
                 AND (LockedUntil IS NULL OR LockedUntil < SYSDATETIME()))
  BEGIN INSERT sitemon.AuditLog (Username, App, Event, Detail, Ok) VALUES (@actor, 'manager', 'login_failed', N'admin check failed', 0);
        THROW 50001, N'Administrator check failed.', 1; END
END
GO
CREATE OR ALTER PROCEDURE sitemon.usp_AdminSaveSecure @actor nvarchar(60), @actorhash varbinary(32), @id int, @user nvarchar(60), @first nvarchar(100), @last nvarchar(100), @phone nvarchar(40),
  @job nvarchar(150), @jobgroup nvarchar(150), @role varchar(12), @apps varchar(20), @active bit, @salt varbinary(16) = NULL, @hash varbinary(32) = NULL AS
BEGIN SET NOCOUNT ON; SET XACT_ABORT ON;
  EXEC sitemon.usp_AdminAuth @actor, @actorhash;
  EXEC sitemon.usp_AdminSave @actor, @id, @user, @first, @last, @phone, @job, @jobgroup, @role, @apps, @active, @salt, @hash;
END
GO
CREATE OR ALTER PROCEDURE sitemon.usp_AdminUnlockSecure @actor nvarchar(60), @actorhash varbinary(32), @id int AS
BEGIN SET NOCOUNT ON; SET XACT_ABORT ON;
  EXEC sitemon.usp_AdminAuth @actor, @actorhash;
  UPDATE sitemon.Account SET Failed = 0, LockedUntil = NULL WHERE AccountID = @id;
  INSERT sitemon.AuditLog (Username, App, Event, Detail) SELECT @actor, 'manager', 'account', N'unlocked ' + Username FROM sitemon.Account WHERE AccountID = @id;
END
GO
CREATE OR ALTER PROCEDURE sitemon.usp_AdminFeedbackSecure @actor nvarchar(60), @actorhash varbinary(32), @id int, @st varchar(12), @note nvarchar(1000) AS
BEGIN SET NOCOUNT ON; SET XACT_ABORT ON;
  EXEC sitemon.usp_AdminAuth @actor, @actorhash;
  EXEC sitemon.usp_FeedbackSet @id, @st, @note, @actor;
END
GO
-- the Access Manager is for administrators only (no Apps entry needed)
CREATE OR ALTER PROCEDURE sitemon.usp_Login @user nvarchar(60), @hash varbinary(32), @app varchar(20), @host nvarchar(100) = NULL, @win nvarchar(120) = NULL AS
BEGIN SET NOCOUNT ON; SET XACT_ABORT ON;
  DECLARE @id int, @active bit, @role varchar(12), @lock datetime2(0), @h varbinary(32), @apps varchar(20), @msg nvarchar(200), @ok bit = 0;
  SELECT @id = AccountID, @role = Role, @active = Active, @lock = LockedUntil, @h = Hash, @apps = Apps FROM sitemon.Account WHERE Username = @user;
  IF @id IS NULL SET @msg = N'Wrong username or password.';
  ELSE IF @active = 0 SET @msg = N'This account is switched off. Ask the administrator.';
  ELSE IF @lock IS NOT NULL AND @lock > SYSDATETIME() SET @msg = N'Too many wrong passwords. Locked until ' + CONVERT(nvarchar(16), @lock, 120) + N'.';
  ELSE IF @app = 'manager' AND @role <> 'Admin' SET @msg = N'Only administrators can open the Access Manager.';
  ELSE IF @app <> 'manager' AND ',' + @apps + ',' NOT LIKE '%,' + @app + ',%' SET @msg = N'This account has no access to this app.';
  ELSE IF @h <> @hash BEGIN SET @msg = N'Wrong username or password.';
    UPDATE sitemon.Account SET Failed = Failed + 1, LockedUntil = CASE WHEN Failed + 1 >= 5 THEN DATEADD(minute, 15, SYSDATETIME()) ELSE LockedUntil END WHERE AccountID = @id; END
  ELSE BEGIN SET @ok = 1; SET @msg = N'';
    UPDATE sitemon.Account SET Failed = 0, LockedUntil = NULL, LastLogin = SYSDATETIME(), LastApp = @app WHERE AccountID = @id; END
  INSERT sitemon.AuditLog (Username, App, Event, Detail, Ok, Host, WinUser) VALUES (@user, @app, CASE WHEN @ok = 1 THEN 'login' ELSE 'login_failed' END, CASE WHEN @ok = 1 THEN NULL ELSE @msg END, @ok, @host, @win);
  SELECT @ok AS Ok, @msg AS Msg, a.AccountID, a.Username, LTRIM(ISNULL(a.FirstName, N'') + N' ' + ISNULL(a.LastName, N'')) AS DisplayName, a.Role, a.MustChange, a.Apps
  FROM (SELECT 1 x) d LEFT JOIN sitemon.Account a ON a.AccountID = CASE WHEN @ok = 1 THEN @id END; END
GO
