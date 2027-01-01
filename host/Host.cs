// PMS MANAGER - Soleh Iran's own copy of the PPC Importer + Site Monitor in ONE window, on its OWN database (PPC_Soleh) on a local SQL Server.
// Local database only, no stored password (Windows login). Self-update from GitHub releases: Update.cs.
// ONE file: PMS MANAGER.exe carries Site Monitor, the Importer (a zip of its folder) and the WebView2 DLLs, and unpacks them once per build
// into %LOCALAPPDATA%\PMS MANAGER\bin\<build>. A hand-over package is PMS MANAGER.exe + database\.
// Build: build.ps1 (csc, .NET Framework 4, C# 5).
using System;
using System.Collections.Generic;
using System.Data;
using System.Data.SqlClient;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Windows.Forms;

[assembly: AssemblyTitle("PMS MANAGER")]
[assembly: AssemblyProduct("PMS MANAGER")]
[assembly: AssemblyDescription("Importer and Site Monitor for Soleh Iran")]
[assembly: AssemblyCompany("Soleh Iran")]
[assembly: AssemblyCopyright("Developer: Mostafa Davoodi")]
// AssemblyVersion and BuildInfo.Repo: build_info.cs, written by build.ps1 (GitHub build: 1.1.<run number> + the repo)

class Child { public Process P; public int Port; public string Token; public bool SignedIn; }

static class U
{
    public const string Name = "PMS MANAGER", Company = "Soleh Iran";
    public const string Developer = "Mostafa Davoodi", DevEmail = "chobakk72@gmail.com", DevPhone = "+989035585175";
    public const string Odcc = "ODCC - Oil Design and Construction Co. | Planning & Project Control";
    /* the last 10 changes: written by build.ps1 from the git history (date + what changed, for users) */
    public static string[] Changes { get { return BuildInfo.Changes.Length > 0 ? BuildInfo.Changes : new string[] { "2026-12-02\r\nFirst version: Importer and Site Monitor in one window, own database, move the database to another PC." }; } }
    public static readonly string DataDir = Environment.GetEnvironmentVariable("PMS_DATA") ?? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), Name);      // the variable is for tests
    public static string AppDir, BinDir;
    public static string VerText { get { Version v = Assembly.GetExecutingAssembly().GetName().Version; return v.Major + "." + v.Minor + "." + v.Build; } }

    public static void Init()
    {
        AppDir = AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\');
        BinDir = Path.Combine(Path.Combine(DataDir, "bin"), VerText + "_" + File.GetLastWriteTimeUtc(Application.ExecutablePath).Ticks);      // a new build -> a fresh folder
        Directory.CreateDirectory(Path.Combine(DataDir, "importer"));
        Extract();
        AppDomain.CurrentDomain.AssemblyResolve += delegate (object s, ResolveEventArgs e)
        {
            string p = Path.Combine(BinDir, new AssemblyName(e.Name).Name + ".dll");
            return File.Exists(p) ? Assembly.LoadFrom(p) : null;
        };
    }

    /* "bin/<file>" resources -> BinDir, "bin/<name>.zip" unpacked into BinDir\<name>; a "done" file marks a complete unpack; older build folders are removed */
    static void Extract()
    {
        string done = Path.Combine(BinDir, "done");
        if (!File.Exists(done))
        {
            if (Directory.Exists(BinDir)) Directory.Delete(BinDir, true);      // a half unpack from a crash
            Directory.CreateDirectory(BinDir);
            foreach (string n in Assembly.GetExecutingAssembly().GetManifestResourceNames())
            {
                if (!n.StartsWith("bin/")) continue;
                using (Stream s = Assembly.GetExecutingAssembly().GetManifestResourceStream(n))
                {
                    if (n.EndsWith(".zip")) using (ZipArchive z = new ZipArchive(s)) z.ExtractToDirectory(Path.Combine(BinDir, Path.GetFileNameWithoutExtension(n.Substring(4))));
                    else using (FileStream f = File.Create(Path.Combine(BinDir, n.Substring(4)))) s.CopyTo(f);
                }
            }
            File.WriteAllText(done, "");
        }
        foreach (string d in Directory.GetDirectories(Path.GetDirectoryName(BinDir)))
            if (!string.Equals(d, BinDir, StringComparison.OrdinalIgnoreCase)) try { Directory.Delete(d, true); } catch { }      // in use by another open copy: next time
    }

    [STAThread]
    static int Main(string[] args)
    {
        if (Array.IndexOf(args, "--check") >= 0) return 0;      // the version before asks "do you run on this PC?" (Updater.Try)
        /* an error that would close the app without a word: write it to crash.log next to the data, and say where */
        Application.SetUnhandledExceptionMode(UnhandledExceptionMode.CatchException);
        Application.ThreadException += delegate (object s, ThreadExceptionEventArgs e) { Crash(e.Exception, false); };
        AppDomain.CurrentDomain.UnhandledException += delegate (object s, UnhandledExceptionEventArgs e) { Crash(e.ExceptionObject as Exception, true); };
        if (Array.IndexOf(args, "--check-updates") >= 0)      // About > Check for updates in the Importer or Site Monitor
        {
            Application.EnableVisualStyles();
            if (Updater.Check()) CloseOlderCopies();
            return 0;
        }
        bool created;
        using (Mutex mutex = new Mutex(true, "Local\\PMSManager_" + Environment.UserName, out created))
        {
            if (!created && Array.IndexOf(args, "--updated") >= 0)      // started by the update: wait for the old copy to close
                try { created = mutex.WaitOne(30000); } catch (AbandonedMutexException) { created = true; }
            if (!created) { MessageBox.Show("PMS MANAGER is already open.", Name); return 1; }
#if SELFTEST
            if (args.Length > 0 && args[0] == "--selftest") { Init(); return SelfTest.Run(args); }
#endif
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            if (Updater.InstallStaged()) return 0;      // a version downloaded earlier was installed and started
            Init();      // after the check: only one copy unpacks
            Run();
        }
        return 0;
    }

    static void Crash(Exception e, bool ending)
    {
        string log = Path.Combine(DataDir, "crash.log");
        try { Directory.CreateDirectory(Path.GetDirectoryName(log)); File.AppendAllText(log, DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss") + "  " + VerText + "\r\n" + e + "\r\n\r\n"); } catch { }
        Report.Crash(e, "window");
        try { MessageBox.Show("PMS MANAGER hit an error" + (ending ? " and has to close" : "") + ":\r\n" + (e == null ? "unknown" : e.Message) + "\r\n\r\nDetails: " + log, Name, MessageBoxButtons.OK, MessageBoxIcon.Error); } catch { }
    }

    /* the update started the new version: close the open (older) PMS MANAGER windows so it can take over */
    static void CloseOlderCopies()
    {
        Process me = Process.GetCurrentProcess();
        foreach (Process p in Process.GetProcessesByName(me.ProcessName))
            try
            {
                if (p.Id == me.Id || p.StartTime > me.StartTime) continue;      // the new copy started after this one
                p.CloseMainWindow();
                if (!p.WaitForExit(15000)) p.Kill();
            }
            catch { }
    }

    static void Run() { Application.Run(new MainForm()); }      // own method: MainForm needs the WebView2 DLLs, found only after Init()

    public static byte[] Raw(string res)
    {
        using (Stream s = Assembly.GetExecutingAssembly().GetManifestResourceStream(res))
        {
            if (s == null) return null;
            MemoryStream ms = new MemoryStream(); s.CopyTo(ms); return ms.ToArray();
        }
    }
}

/* ---------------- the local database: Windows login, nothing saved but the server name ---------------- */
static class Db
{
    public static readonly string Suffix = Environment.GetEnvironmentVariable("PMS_DB_SUFFIX") ?? "";      // for tests of the restore
    public static string Main_ { get { return "PPC_Soleh" + Suffix; } }
    public static readonly string[] Bases = { "PPC_Soleh", "PPC_Soleh_Docs" };
    public static string Server;
    public const string DefaultServer = @"DESKTOP-F1N473V.SIA.Local\DATABASE_SOLE";
    static string ServerFile { get { return Path.Combine(U.DataDir, "server.txt"); } }

    static string ConnStr(string server, string db, int timeout)
    {
        SqlConnectionStringBuilder b = new SqlConnectionStringBuilder();
        b.DataSource = server; b.InitialCatalog = db; b.IntegratedSecurity = true; b.Encrypt = false; b.ConnectTimeout = timeout; b.ApplicationName = U.Name;
        return b.ConnectionString;
    }

    /* the saved server, then the usual local instances: the one that holds the database wins, else the first that answers.
       -> "ok" (database there), "nodb" (server only), "noserver" */
    public static string Find()
    {
        List<string> list = new List<string>();
        string env = Environment.GetEnvironmentVariable("PMS_SERVER");      // tests only
        if (env != null) list.Add(env);
        list.Add(DefaultServer);      // THE default: Soleh Iran's SQL Server, always tried first
        try { list.Add(File.ReadAllText(ServerFile).Trim()); } catch { }      // remembered from last time
        int known = list.Count;
        string[] soleh = { "172.17.85.61,1433" };      // the same server by address (fixed port 1433), if the name does not resolve
        list.AddRange(soleh);
        list.AddRange(new string[] { @".\DATABASE_SOLE", @".\SQLEXPRESS", ".", @".\DATABASE_POWERBI" });
        for (int k = list.Count - 1; k > 0; k--) if (list.IndexOf(list[k]) < k) { list.RemoveAt(k); if (k < known) known--; }      // each server once
        string first = null;
        for (int i = 0; i < list.Count; i++)
        {
            string s = list[i];
            try
            {
                // a known server gets 20 s (a busy PC can take longer than 4 s to answer, which showed "No SQL Server" by mistake), Soleh's server 10 s
                DataTable t = Run(s, "master", "SELECT CASE WHEN DB_ID(@n) IS NULL THEN 0 ELSE 1 END", P("n", Main_), 30, i < known ? 20 : i < known + soleh.Length ? 10 : 4).Tables[0];
                if (first == null) first = s;
                if (Convert.ToInt32(t.Rows[0][0]) == 1) { Use(s); return "ok"; }
            }
            catch { }
        }
        if (first == null) return "noserver";
        Use(first); return "nodb";
    }

    static void Use(string s) { Server = s; try { File.WriteAllText(ServerFile, s); } catch { } }

    public static DataSet Run(string server, string db, string sql, Dictionary<string, object> p, int timeout, int connectTimeout)
    {
        using (SqlConnection c = new SqlConnection(ConnStr(server, db, connectTimeout)))
        {
            c.Open();
            using (SqlCommand cmd = c.CreateCommand())
            {
                cmd.CommandText = sql; cmd.CommandTimeout = timeout;
                if (p != null) foreach (KeyValuePair<string, object> kv in p) cmd.Parameters.AddWithValue("@" + kv.Key, kv.Value ?? DBNull.Value);
                DataSet ds = new DataSet();
                new SqlDataAdapter(cmd).Fill(ds);
                return ds;
            }
        }
    }
    public static DataSet Q(string sql, Dictionary<string, object> p) { return Run(Server, Main_, sql, p, 30, 10); }
    static DataSet Master(string sql, Dictionary<string, object> p) { return Run(Server, "master", sql, p, 3600, 10); }

    public static Dictionary<string, object> P(params object[] kv)
    {
        Dictionary<string, object> d = new Dictionary<string, object>();
        for (int i = 0; i + 1 < kv.Length; i += 2) d[(string)kv[i]] = kv[i + 1];
        return d;
    }

    /* backups travel through a Public folder: the SQL Server service can read and write there, a person's Desktop it usually cannot */
    static string Transfer()
    {
        string d = Path.Combine(Environment.GetEnvironmentVariable("PUBLIC") ?? Path.GetTempPath(), @"PMS MANAGER\transfer");
        Directory.CreateDirectory(d);
        return d;
    }

    /* the databases -> <folder>\<name>.bak */
    public static void Backup(string folder)
    {
        Directory.CreateDirectory(folder);
        foreach (string n in Bases)
        {
            string tmp = Path.Combine(Transfer(), n + "_" + Guid.NewGuid().ToString("N") + ".bak");
            try
            {
                Master("BACKUP DATABASE [" + n + Suffix + "] TO DISK = @f WITH COPY_ONLY, INIT, FORMAT, CHECKSUM", P("f", tmp));
                File.Copy(tmp, Path.Combine(folder, n + ".bak"), true);
            }
            finally { try { File.Delete(tmp); } catch { } }
        }
    }

    /* <folder>\<name>.bak -> the databases. A database that already exists is never replaced. */
    public static void Restore(string folder)
    {
        foreach (string n in Bases)
            if (!File.Exists(Path.Combine(folder, n + ".bak"))) throw new Exception("The folder has no " + n + ".bak.");
        foreach (string n in Bases)
        {
            string db = n + Suffix;
            if (Master("SELECT 1 WHERE DB_ID(@n) IS NOT NULL", P("n", db)).Tables[0].Rows.Count > 0) continue;
            string tmp = Path.Combine(Transfer(), n + "_" + Guid.NewGuid().ToString("N") + ".bak");
            try
            {
                File.Copy(Path.Combine(folder, n + ".bak"), tmp, true);
                DataRow paths = Master("SELECT CAST(SERVERPROPERTY('InstanceDefaultDataPath') AS nvarchar(400)), CAST(SERVERPROPERTY('InstanceDefaultLogPath') AS nvarchar(400))", null).Tables[0].Rows[0];
                Dictionary<string, object> p = P("f", tmp);
                StringBuilder move = new StringBuilder();
                int i = 0;
                foreach (DataRow r in Master("RESTORE FILELISTONLY FROM DISK = @f", P("f", tmp)).Tables[0].Rows)
                {
                    bool log = Convert.ToString(r["Type"]) == "L";
                    p["l" + i] = Convert.ToString(r["LogicalName"]);
                    p["t" + i] = Path.Combine(Convert.ToString(paths[log ? 1 : 0]), db + (i == 0 ? "" : "_" + i) + (log ? ".ldf" : ".mdf"));
                    move.Append(", MOVE @l" + i + " TO @t" + i);
                    i++;
                }
                Master("RESTORE DATABASE [" + db + "] FROM DISK = @f WITH CHECKSUM" + move, p);
            }
            catch (SqlException e) { throw new Exception("SQL Server could not restore " + n + " (it must be SQL Server 2025 or newer, and your Windows account allowed to create databases):\n" + e.Message); }
            finally { try { File.Delete(tmp); } catch { } }
        }
    }

    /* moves the data + log files of the databases into <folder> on the SQL Server PC itself (C: full): per database
       single-user -> verified backup into <folder> -> drop (frees the old files) -> restore with the files in <folder>.
       A restore that fails goes back to the old paths from the same backup, which is kept then. */
    public static string MoveFiles(string folder, Action<string> status)
    {
        if (!string.Equals(Convert.ToString(Master("SELECT CAST(SERVERPROPERTY('MachineName') AS nvarchar(200))", null).Tables[0].Rows[0][0]), Environment.MachineName, StringComparison.OrdinalIgnoreCase))
            throw new Exception("The SQL Server runs on another PC. Do this on the SQL Server PC itself.");
        folder = Path.GetFullPath(folder);
        Directory.CreateDirectory(folder);
        GrantService(folder);
        StringBuilder done = new StringBuilder();
        foreach (string n in Bases)
        {
            string db = n + Suffix;
            DataTable files = Master("SELECT name, physical_name, CAST(size AS bigint) * 8192 FROM sys.master_files WHERE database_id = DB_ID(@n)", P("n", db)).Tables[0];
            if (files.Rows.Count == 0) continue;
            bool there = true; long bytes = 0;
            foreach (DataRow r in files.Rows) { there &= string.Equals(Path.GetDirectoryName(Convert.ToString(r[1])), folder, StringComparison.OrdinalIgnoreCase); bytes += Convert.ToInt64(r[2]); }
            if (there) { done.AppendLine(db + ": already there"); continue; }
            long free = new DriveInfo(Path.GetPathRoot(folder)).AvailableFreeSpace;
            if (free < bytes * 2 + (1L << 30)) throw new Exception(db + " needs about " + (bytes * 2 >> 30) + " GB free on " + Path.GetPathRoot(folder) + " (backup + files); there are " + (free >> 30) + " GB.");
            string bak = Path.Combine(folder, db + "_move.bak");
            status("Moving " + db + ": backup ...");
            Master("ALTER DATABASE [" + db + "] SET SINGLE_USER WITH ROLLBACK IMMEDIATE", null);
            try
            {
                Master("BACKUP DATABASE [" + db + "] TO DISK = @f WITH COPY_ONLY, INIT, FORMAT, CHECKSUM", P("f", bak));
                Master("RESTORE VERIFYONLY FROM DISK = @f WITH CHECKSUM", P("f", bak));
            }
            catch { try { Master("ALTER DATABASE [" + db + "] SET MULTI_USER", null); } catch { } try { File.Delete(bak); } catch { } throw; }
            status("Moving " + db + ": files ...");
            try { Master("ALTER DATABASE [" + db + "] SET SINGLE_USER WITH ROLLBACK IMMEDIATE; DROP DATABASE [" + db + "]", null); }
            catch { try { Master("ALTER DATABASE [" + db + "] SET MULTI_USER", null); } catch { } try { File.Delete(bak); } catch { } throw; }
            try { RestoreAt(db, bak, files, folder); }
            catch (Exception e)
            {
                try { RestoreAt(db, bak, files, null); }      // back where it was
                catch (Exception e2) { throw new Exception(db + " could not be restored. Its full backup is " + bak + " - keep that file and restore it with SQL Server Management Studio:\n" + e.Message + "\n" + e2.Message); }
                throw new Exception(db + " could not be put in " + folder + " and is back in its old place (backup kept: " + bak + "):\n" + e.Message);
            }
            try { File.Delete(bak); } catch { }
            done.AppendLine(db + ": moved");
        }
        return done.ToString();
    }

    static void RestoreAt(string db, string bak, DataTable files, string folder)
    {
        Dictionary<string, object> p = P("f", bak); StringBuilder move = new StringBuilder();
        for (int i = 0; i < files.Rows.Count; i++)
        {
            string old = Convert.ToString(files.Rows[i][1]);
            p["l" + i] = Convert.ToString(files.Rows[i][0]); p["t" + i] = folder == null ? old : Path.Combine(folder, Path.GetFileName(old));
            move.Append(", MOVE @l" + i + " TO @t" + i);
        }
        Master("RESTORE DATABASE [" + db + "] FROM DISK = @f WITH CHECKSUM, REPLACE" + move, p);      // REPLACE: over a half-done try
        Master("ALTER DATABASE [" + db + "] SET MULTI_USER", null);
    }

    /* the SQL Server service account must read and write <folder> (a new folder on D: only lets the person who made it in) */
    static void GrantService(string folder)
    {
        string inst = Convert.ToString(Master("SELECT CAST(ISNULL(SERVERPROPERTY('InstanceName'), 'MSSQLSERVER') AS nvarchar(200))", null).Tables[0].Rows[0][0]);
        string svc = inst == "MSSQLSERVER" ? @"NT SERVICE\MSSQLSERVER" : @"NT SERVICE\MSSQL$" + inst;
        try
        {
            System.Security.AccessControl.DirectorySecurity s = Directory.GetAccessControl(folder);
            s.AddAccessRule(new System.Security.AccessControl.FileSystemAccessRule(svc, System.Security.AccessControl.FileSystemRights.Modify,
                System.Security.AccessControl.InheritanceFlags.ContainerInherit | System.Security.AccessControl.InheritanceFlags.ObjectInherit,
                System.Security.AccessControl.PropagationFlags.None, System.Security.AccessControl.AccessControlType.Allow));
            Directory.SetAccessControl(folder, s);
        }
        catch { }      // not allowed to change it: the backup step then says what is wrong
    }

    /* first start on a new server: the empty starter databases built into the exe (db\template, made by db\make_template.sql).
       false when this build carries none (GitHub builds: backups are never committed) */
    public static bool CreateEmpty()
    {
        foreach (string n in Bases) if (U.Raw("db/" + n + ".bak") == null) return false;
        string dir = Path.Combine(U.DataDir, "starter");
        Directory.CreateDirectory(dir);
        try
        {
            foreach (string n in Bases) File.WriteAllBytes(Path.Combine(dir, n + ".bak"), U.Raw("db/" + n + ".bak"));
            Restore(dir);
        }
        finally { try { Directory.Delete(dir, true); } catch { } }
        return true;
    }

    /* the hand-over folder: this app + a backup of the databases */
    public static string Package(string where)
    {
        string dst = Path.GetFullPath(Path.Combine(where, U.Name));
        Directory.CreateDirectory(dst);
        string exe = Path.Combine(dst, U.Name + ".exe");
        if (!string.Equals(Path.GetFullPath(exe), Application.ExecutablePath, StringComparison.OrdinalIgnoreCase)) File.Copy(Application.ExecutablePath, exe, true);
        Backup(Path.Combine(dst, "database"));
        return dst;
    }
}

static class Acct
{
    public static string User = "", Display = "", Role = "", Pw = "", Apps = "";
    public static bool In { get { return User.Length > 0; } }
    static string Host { get { return Environment.MachineName; } }
    static string Win { get { return Environment.UserDomainName + "\\" + Environment.UserName; } }

    /* Persian (U+06F0..) and Arabic (U+0660..) digits -> 0-9: the number row types different digits under the Persian keyboard layout */
    public static string Digits(string pw)
    {
        char[] c = pw.ToCharArray();
        for (int i = 0; i < c.Length; i++)
            if (c[i] >= '۰' && c[i] <= '۹') c[i] = (char)('0' + c[i] - '۰');
            else if (c[i] >= '٠' && c[i] <= '٩') c[i] = (char)('0' + c[i] - '٠');
        return new string(c);
    }

    public static byte[] Pbkdf2(string pw, byte[] salt)
    {
        pw = Digits(pw);
        using (HMACSHA256 h = new HMACSHA256(Encoding.UTF8.GetBytes(pw)))
        {
            byte[] s = new byte[salt.Length + 4]; Array.Copy(salt, s, salt.Length); s[salt.Length + 3] = 1;
            byte[] u = h.ComputeHash(s), t = (byte[])u.Clone();
            for (int i = 1; i < 50000; i++) { u = h.ComputeHash(u); for (int j = 0; j < t.Length; j++) t[j] ^= u[j]; }
            return t;
        }
    }

    public static bool Any() { return Convert.ToInt32(Db.Q("SELECT COUNT(*) FROM sitemon.Account", null).Tables[0].Rows[0][0]) > 0; }

    /* the very first account of an empty database: the person types their own password (8+) */
    public static void CreateFirst(string user, string pw)
    {
        user = (user ?? "").Trim();
        if (user.Length < 3 || user.Length > 60) throw new Exception("The username needs 3 to 60 characters.");
        if ((pw ?? "").Length < 8) throw new Exception("The password needs at least 8 characters.");
        byte[] salt = new byte[16];
        using (RandomNumberGenerator g = RandomNumberGenerator.Create()) g.GetBytes(salt);
        Db.Q("SET XACT_ABORT ON; BEGIN TRAN; IF EXISTS (SELECT 1 FROM sitemon.Account WITH (TABLOCKX)) THROW 50000, 'An account already exists.', 1; " +
             "INSERT sitemon.Account (Username, FirstName, Role, Active, Salt, Hash, MustChange, CreatedBy) VALUES (@u, @u, 'Admin', 1, @s, @h, 0, N'first start'); " +
             "INSERT sitemon.AccountApp (AccountID, AppKey, GrantedBy) SELECT SCOPE_IDENTITY(), AppKey, N'first start' FROM sitemon.App; COMMIT",
             Db.P("u", user, "s", salt, "h", Pbkdf2(pw, salt)));
    }

    /* -> null when signed in, else the message for the person */
    public static string Login(string user, string pw)
    {
        user = (user ?? "").Trim();
        if (user.Length == 0 || string.IsNullOrEmpty(pw)) return "Enter your username and password.";
        byte[] hash = Pbkdf2(pw, (byte[])Db.Q("EXEC sitemon.usp_GetSalt @user", Db.P("user", user)).Tables[0].Rows[0][0]);
        DataRow r = Db.Q("EXEC sitemon.usp_UnivLogin @user, @hash, @host, @win", Db.P("user", user, "hash", hash, "host", Host, "win", Win)).Tables[0].Rows[0];
        if (!Convert.ToBoolean(r["Ok"])) return Convert.ToString(r["Msg"]);
        User = Convert.ToString(r["Username"]); Role = Convert.ToString(r["Role"]); Apps = Convert.ToString(r["Apps"]); Pw = Digits(pw);      // Site Monitor hashes it again without the digit fix
        Display = Convert.ToString(r["DisplayName"]).Trim(); if (Display.Length == 0) Display = User;
        return null;
    }

    public static void Clear() { User = Display = Role = Pw = Apps = ""; }

    /* "Remember me": DPAPI (this Windows account only) in the data folder */
    static string RememberFile { get { return Path.Combine(U.DataDir, "remember.dat"); } }
    public static void RememberSave(string u, string pw) { try { File.WriteAllText(RememberFile, Convert.ToBase64String(ProtectedData.Protect(Encoding.UTF8.GetBytes(u + "\n" + pw), null, DataProtectionScope.CurrentUser))); } catch { } }
    public static void RememberClear() { try { File.Delete(RememberFile); } catch { } }
    public static string[] RememberLoad()
    {
        try { return Encoding.UTF8.GetString(ProtectedData.Unprotect(Convert.FromBase64String(File.ReadAllText(RememberFile)), null, DataProtectionScope.CurrentUser)).Split(new char[] { '\n' }, 2); } catch { return null; }
    }
}

static class Json
{
    public static string Str(string s)
    {
        if (s == null) return "null";
        StringBuilder b = new StringBuilder("\"");
        foreach (char c in s)
        {
            if (c == '"') b.Append("\\\""); else if (c == '\\') b.Append("\\\\"); else if (c == '\n') b.Append("\\n"); else if (c == '\r') b.Append("\\r");
            else if (c < 32 || (int)c == 0x2028 || (int)c == 0x2029) b.Append("\\u" + ((int)c).ToString("x4")); else b.Append(c);
        }
        return b.Append('"').ToString();
    }
}
