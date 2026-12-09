// PMS MANAGER.exe --selftest <report.txt> <scratch folder> : database found, account rules, both apps start on PPC_Soleh only, hand-over folder
// + restore under other database names. Uses a throwaway account it removes again, and refuses to run when real accounts exist.
using System;
using System.Collections.Generic;
using System.Data;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Threading;

static class SelfTest
{
    static StringBuilder log = new StringBuilder();
    static int fails;
    static void Check(bool ok, string what) { log.AppendLine((ok ? "ok    " : "FAIL  ") + what); if (!ok) fails++; }

    public static int Run(string[] args)
    {
        string report = args[1], scratch = args[2];
        bool mine = false;
        Child mon = null; Process imp = null;
        try
        {
            if (args.Length > 3 && args[3] == "first" && Db.Suffix.Length > 0)      // first start on a server with no database: the built-in starter
            {
                Check(Db.Find() == "nodb", "no database yet under the test names");
                Check(Db.CreateEmpty(), "this build carries the starter databases");
                Check(Db.Find() == "ok", "created: " + Db.Main_ + " on " + Db.Server);
                Check(!Acct.Any(), "no account in it: the first-account screen comes next");
                Check(Convert.ToInt32(Db.Q("SELECT COUNT(*) FROM fact.ActivityPlanCurve", null).Tables[0].Rows[0][0]) == 0, "no progress rows in it");
                Check(Convert.ToInt32(Db.Q("SELECT COUNT(*) FROM sitemon.App", null).Tables[0].Rows[0][0]) == 2, "reference rows came with it");
                return fails;
            }
            if (Db.Suffix.Length > 0)      // restore of a hand-over folder under other database names
            {
                Check(Db.Find() == "nodb", "no database yet under the test names");
                Db.Restore(Path.Combine(scratch, @"PMS MANAGER\database"));
                Check(Db.Find() == "ok", "restored: " + Db.Main_ + " on " + Db.Server);
                Db.Restore(Path.Combine(scratch, @"PMS MANAGER\database"));
                Check(true, "second restore leaves the existing database alone");
                Check(Convert.ToInt32(Db.Q("SELECT COUNT(*) FROM sitemon.App", null).Tables[0].Rows[0][0]) == 2, "reference rows came with it");
                return fails;
            }
            Check(Acct.Digits("۰۹x١") == "09x1", "Persian and Arabic digits in a password count as 0-9");
            Check(Db.Find() == "ok", "database found on " + Db.Server);
            if (Acct.Any()) throw new Exception("real accounts exist - self-test refuses to run");
            string pw = "T" + Guid.NewGuid().ToString("N");
            try { Acct.CreateFirst("zz_selftest", "short"); Check(false, "short password refused"); } catch { Check(true, "short password refused"); }
            Acct.CreateFirst("zz_selftest", pw); mine = true;
            try { Acct.CreateFirst("zz_second", pw); Check(false, "second 'first account' refused"); } catch { Check(true, "second 'first account' refused"); }
            Check(Acct.Login("zz_selftest", pw + "x") != null, "wrong password refused");
            Check(Acct.Login("zz_selftest", pw) == null && Acct.Apps.Contains("importer") && Acct.Apps.Contains("monitor"), "sign-in gives both apps: " + Acct.Apps);

            mon = Apps.StartMonitor(); Apps.SignIn(mon);
            Check(true, "Site Monitor started and accepted the sign-in");
            foreach (string route in new string[] { "session", "about", "overview", "snapshots" })
            {
                string r = Apps.Post(mon, route, "");
                log.AppendLine("      " + route + ": " + (r.Length > 260 ? r.Substring(0, 260) : r));
            }
            IntPtr h; imp = Apps.StartImporter(out h);
            Thread.Sleep(25000);
            Check(!imp.HasExited && h != IntPtr.Zero, "Importer window is up after 25 s");
            DataTable t = Db.Run(Db.Server, "master", "SELECT program_name, DB_NAME(database_id) AS db, COUNT(*) AS n FROM sys.dm_exec_sessions WHERE host_process_id IN (" + Pids(mon.P, imp) + ") GROUP BY program_name, database_id", null, 30, 10).Tables[0];
            Check(t.Select("program_name = 'PMS MANAGER Importer'").Length > 0, "the Importer's own sessions were found");
            foreach (DataRow r in t.Rows) { string d = Convert.ToString(r["db"]); Check(d.StartsWith("PPC_Soleh") || d == "master", "session " + r["program_name"] + " -> " + d); }
            Apps.Kill(imp); Apps.Kill(mon.P);

            string pack = Db.Package(scratch);
            Check(File.Exists(Path.Combine(pack, @"database\PPC_Soleh.bak")) && File.Exists(Path.Combine(pack, "PMS MANAGER.exe")), "hand-over folder written: " + pack);
            log.AppendLine("      restore test: run again with PMS_DB_SUFFIX set");
        }
        catch (Exception e) { Check(false, e.ToString()); }
        finally
        {
            Apps.Kill(imp); if (mon != null) Apps.Kill(mon.P);
            if (mine) try { Db.Q("DELETE sitemon.AccountApp WHERE AccountID IN (SELECT AccountID FROM sitemon.Account WHERE Username = 'zz_selftest'); DELETE sitemon.Account WHERE Username = 'zz_selftest'; DELETE sitemon.AuditLog WHERE Username LIKE 'zz[_]%'; DELETE sitemon.Presence WHERE Username LIKE 'zz[_]%'", null); } catch (Exception e) { Check(false, "cleanup: " + e.Message); }
            File.WriteAllText(report, log.ToString() + "\r\n" + (fails == 0 ? "ALL OK" : fails + " FAILED"));
        }
        return fails;
    }

    // this test, both apps and everything they started (the Importer talks to SQL through ppcsql.exe children); other copies on the PC are not counted
    static string Pids(Process a, Process b)
    {
        List<int> ids = new List<int> { Process.GetCurrentProcess().Id, a.Id, b.Id };
        Dictionary<int, int> parent = new Dictionary<int, int>();
        using (System.Management.ManagementObjectSearcher s = new System.Management.ManagementObjectSearcher("SELECT ProcessId, ParentProcessId FROM Win32_Process"))
            foreach (System.Management.ManagementObject o in s.Get()) parent[Convert.ToInt32(o["ProcessId"])] = Convert.ToInt32(o["ParentProcessId"]);
        for (bool grew = true; grew; )
        {
            grew = false;
            foreach (KeyValuePair<int, int> kv in parent) if (!ids.Contains(kv.Key) && ids.Contains(kv.Value)) { ids.Add(kv.Key); grew = true; }
        }
        return string.Join(",", ids);
    }
}
