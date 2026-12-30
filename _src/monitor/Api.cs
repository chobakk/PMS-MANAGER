// The fixed, read-only queries the viewer can run. No cost tables, ever: nothing here reads cost.*, inv.*, fx.* or WPA.
using System;
using System.Collections.Generic;
using System.Data;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;

static class Api
{
    class Q { public string Sql; public int Ttl; public string[] Ints; public string[] Dates; public string[] Strs; }

    static Dictionary<string, Q> Q_ = new Dictionary<string, Q>();
    static Dictionary<string, KeyValuePair<DateTime, string>> cache = new Dictionary<string, KeyValuePair<DateTime, string>>();
    static string lastStamp = "";

    const string CSHEETS = "('FRJE','FRJP','SOL1','SOL2','Ehds')";
    const string SNAPS = "(SELECT DataDate, MAX(SnapshotID) sid FROM dim.Snapshot WHERE SourceType = 'DailyPMS' AND DataDate BETWEEN @a AND @b GROUP BY DataDate)";

    static void Add(string name, int ttl, string sql, string ints, string dates, string strs)
    {
        Q q = new Q();
        q.Sql = sql; q.Ttl = ttl;
        q.Ints = ints.Length > 0 ? ints.Split(',') : new string[0];
        q.Dates = dates.Length > 0 ? dates.Split(',') : new string[0];
        q.Strs = strs.Length > 0 ? strs.Split(',') : new string[0];
        Q_[name] = q;
    }

    static Api()
    {
        Add("days", 60, "SELECT SnapshotID sid, CONVERT(varchar(10), DataDate, 23) d, FileName f, CONVERT(varchar(19), LoadedAt, 120) loaded, LoadedBy who, " +
            "CONVERT(varchar(19), FileModified, 120) modified FROM dim.Snapshot WHERE SourceType = 'DailyPMS' ORDER BY DataDate, SnapshotID", "", "", "");
        Add("acts", 900, "SELECT ActivityKey k, ActivityID id, ParentActivityID p, LVL lvl, RowNo r, ActivityName nm, UnitCode u, UnitName un, Discipline di, Tag tg, " +
            "ContractorID c, SubContractorText sc, SubContractorActivityID sca, CAST(IsLeaf AS int) leaf, CONVERT(varchar(10), PlanStart, 23) ps, CONVERT(varchar(10), PlanFinish, 23) pf FROM rpt.DimActivity", "", "", "");
        Add("pms", 3600, "SELECT ActivityKey k, WV, WF, PlanLast pl, ActualLast al, PlanToday pt, ActualToday at, PlanCum pc, ActualCum ac, " +
            "CONVERT(varchar(10), ActualStart, 23) ast, CONVERT(varchar(10), ActualFinish, 23) aft FROM fact.ActivityProgress WHERE SnapshotID = @sid", "sid", "", "");
        Add("contractors", 900, "SELECT ContractorID id, Code code, Name name, Status st, SortOrder so FROM dim.Contractor ORDER BY SortOrder", "", "", "");
        Add("csnaps", 300, "SELECT p.SourceSheet sheet, p.SnapshotID sid, CONVERT(varchar(10), s.DataDate, 23) d FROM (SELECT DISTINCT SourceSheet, SnapshotID FROM fact.ContractorProgress " +
            "WHERE SourceSheet IN " + CSHEETS + ") p JOIN dim.Snapshot s ON s.SnapshotID = p.SnapshotID AND s.SourceType = 'DailyPMS' ORDER BY s.DataDate", "", "", "");
        Add("cpms", 3600, "SELECT a.CActKey k, a.ActivityID id, a.ParentActivityID p, a.LVL lvl, a.ActivityName nm, a.UnitCode u, a.Discipline di, a.WorkPackage wp, a.Tag tg, a.UOM uom, " +
            "CONVERT(varchar(10), a.PlanStart, 23) ps, CONVERT(varchar(10), a.PlanFinish, 23) pf, p.WV wv, p.WF wf, p.EstContract ec, p.EstNew en, p.QtyLast ql, p.QtyPeriod qt, p.QtyCum qc, " +
            "p.ActualLast al, p.ActualPeriod at, p.ActualCum ac, p.ContractorPct cp, CONVERT(varchar(10), p.ActualStart, 23) ast, CONVERT(varchar(10), p.ActualFinish, 23) aft, p.Remark rm " +
            "FROM fact.ContractorProgress p JOIN dim.ContractorActivity a ON a.CActKey = p.CActKey WHERE p.SnapshotID = @sid AND p.SourceSheet = @sheet ORDER BY a.CActKey", "sid", "", "sheet");
        Add("croot", 600, "SELECT p.SourceSheet sheet, CONVERT(varchar(10), s.DataDate, 23) d, p.ActualCum ac, p.ContractorPct cp, p.ActualPeriod at FROM fact.ContractorProgress p " +
            "JOIN dim.ContractorActivity a ON a.CActKey = p.CActKey JOIN dim.Snapshot s ON s.SnapshotID = p.SnapshotID AND s.SourceType = 'DailyPMS' " +
            "WHERE ISNULL(a.ParentActivityID, '') = '' AND a.LVL = 1 AND p.SourceSheet IN ('FRJP','SOL1','SOL2','Ehds') ORDER BY s.DataDate", "", "", "");
        Add("tsnaps", 300, "SELECT x.SourceSheet sheet, x.SnapshotID sid, CONVERT(varchar(10), s.DataDate, 23) d, CONVERT(varchar(19), s.LoadedAt, 120) loaded, s.LoadedBy who, s.FileName f " +
            "FROM (SELECT DISTINCT SourceSheet, SnapshotID FROM fact.TagQuantity) x JOIN dim.Snapshot s ON s.SnapshotID = x.SnapshotID AND s.SourceType = 'DailyPMS' ORDER BY s.DataDate", "", "", "");
        Add("tagq", 3600, "SELECT SnapshotID sid, RowNo r, Phase ph, UnitCode u, Category cat, Tag tg, Item it, Side sd, Measure m, Value v, SubContractor sc, Priority pr, Remark rm " +
            "FROM fact.TagQuantity WHERE SourceSheet = @sheet AND SnapshotID IN (@sid, @psid, @bsid)", "sid,psid,bsid", "", "sheet");
        Add("taglog", 600, "SELECT CONVERT(varchar(10), s.DataDate, 23) d, t.SnapshotID sid, t.UnitCode u, t.Category cat, t.Tag tg, t.Item it, t.Side sd, t.SubContractor sc, t.Value v " +
            "FROM fact.TagQuantity t JOIN " + SNAPS.Replace("@a", "DATEADD(day, -15, @a)") + " s ON s.sid = t.SnapshotID WHERE t.SourceSheet = @sheet AND t.Measure = 'Done'", "", "a,b", "sheet");
        // Tag pictures (Importer > Tools > Tag pictures, db/40_tag_photos.sql): k = the tag's mkey; thumbnails newest first, the full picture by id
        Add("tagpics", 60, "IF OBJECT_ID('sitemon.TagPhoto') IS NOT NULL SELECT PhotoID id, CONVERT(varchar(10), TakenOn, 23) d, Note n, AddedBy who, " +
            "CAST('' AS xml).value('xs:base64Binary(sql:column(\"Thumb\"))', 'varchar(max)') th FROM sitemon.TagPhoto WHERE TagKey = @k ORDER BY TakenOn DESC, PhotoID DESC " +
            "ELSE SELECT 0 id WHERE 1 = 0", "", "", "k");
        Add("tagpic", 600, "SELECT CAST('' AS xml).value('xs:base64Binary(sql:column(\"Photo\"))', 'varchar(max)') img FROM sitemon.TagPhoto WHERE PhotoID = @id", "id", "", "");
        Add("trades", 900, "SELECT TradeCode tc, GroupCode gc, GroupName gn, TradeName tn, DirectIndirect di, SortOrder so FROM dim.Trade", "", "", "");
        Add("machines", 900, "SELECT MachineCode mc, Class cl, Discipline di, MachineName mn, SortOrder so FROM dim.Machine", "", "", "");
        Add("mp", 600, "SELECT CONVERT(varchar(10), s.DataDate, 23) d, m.ContractorID c, m.TradeCode tc, CAST(m.IsLocal AS int) loc, m.Shift sh, SUM(m.Headcount) n " +
            "FROM fact.Manpower m JOIN " + SNAPS + " s ON s.sid = m.SnapshotID GROUP BY s.DataDate, m.ContractorID, m.TradeCode, m.IsLocal, m.Shift", "", "a,b", "");
        Add("mpday", 600, "SELECT CONVERT(varchar(10), s.DataDate, 23) d, m.ContractorID c, t.DirectIndirect di, m.Shift sh, CAST(m.IsLocal AS int) loc, SUM(m.Headcount) n " +
            "FROM fact.Manpower m JOIN " + SNAPS + " s ON s.sid = m.SnapshotID LEFT JOIN dim.Trade t ON t.TradeCode = m.TradeCode GROUP BY s.DataDate, m.ContractorID, t.DirectIndirect, m.Shift, m.IsLocal", "", "a,b", "");
        Add("mc", 600, "SELECT CONVERT(varchar(10), s.DataDate, 23) d, m.ContractorID c, m.MachineCode mc, m.Status st, SUM(m.Qty) n " +
            "FROM fact.Machinery m JOIN " + SNAPS + " s ON s.sid = m.SnapshotID GROUP BY s.DataDate, m.ContractorID, m.MachineCode, m.Status", "", "a,b", "");
        Add("mcday", 600, "SELECT CONVERT(varchar(10), s.DataDate, 23) d, m.ContractorID c, m.Status st, SUM(m.Qty) n " +
            "FROM fact.Machinery m JOIN " + SNAPS + " s ON s.sid = m.SnapshotID GROUP BY s.DataDate, m.ContractorID, m.Status", "", "a,b", "");
        Add("curve", 900, "SELECT CONVERT(varchar(10), s.DataDate, 23) d, MAX(x.ProjectPlanCum) p, MAX(x.ProjectActualCum) a FROM fact.SiteDaily x JOIN dim.Snapshot s ON s.SnapshotID = x.SnapshotID " +
            "AND s.SourceType = 'DailyPMS' WHERE x.ProjectActualCum IS NOT NULL GROUP BY s.DataDate ORDER BY 1; " +
            "SELECT CONVERT(varchar(10), d.[Date], 23) d, p.PlanCum p FROM fact.PlanCurveLatest p JOIN dim.Activity a ON a.ActivityKey = p.ActivityKey AND a.LVL = 1 " +
            "JOIN dim.[Date] d ON d.DateKey = p.DateKey ORDER BY 1", "", "", "");
        Add("spi", 600, "SELECT Contractor c, Package pk, WeekLabel wl, CONVERT(varchar(10), WeekEndDate, 23) d, PlanValue p, ActualValue a, SPI spi, Basis b FROM rpt.ContractorWeeklySPI ORDER BY WeekEndDate", "", "", "");
        Add("narr", 3600, "SELECT Section sec, LineNum n, Text t, UnitCode u, Tag tg FROM fact.Narrative WHERE SnapshotID = @sid ORDER BY RowNo", "sid", "", "");
        Add("cdaily", 3600, "SELECT RowNo r, ContractorText ct, ContractorID c, JobPhase jp, UOM uom, Type ty, TodayValue tv, TotalDone td, MonthlyQty mq FROM fact.ContractorDaily WHERE SnapshotID = @sid ORDER BY RowNo", "sid", "", "");
        Add("site", 3600, "SELECT ReportNo rn, Weather w, TempText1 t1, TempText2 t2, ManHoursCum mh, DirectToday dt, IndirectToday it, ProjectPlanCum p, ProjectActualCum a FROM fact.SiteDaily WHERE SnapshotID = @sid", "sid", "", "");
        Add("compare", 3600,
            "SELECT a.ActivityID id, COALESCE(a.ActivityName, a.Tag, a.L6Name, a.L5Name, '') nm, ISNULL(a.UnitCode, '') u, ISNULL(a.Discipline, '') di, a.LVL lvl, ISNULL(fa.ActualCum, 0) a0, ISNULL(fb.ActualCum, 0) a1, " +
            "fb.PlanCum p1, fa.PlanCum p0, ISNULL(fb.WF, fa.WF) wf, a.ContractorID c, a.ParentActivityID par FROM rpt.DimActivity a " +
            "LEFT JOIN fact.ActivityProgress fa ON fa.ActivityKey = a.ActivityKey AND fa.SnapshotID = @a " +
            "LEFT JOIN fact.ActivityProgress fb ON fb.ActivityKey = a.ActivityKey AND fb.SnapshotID = @b " +
            "WHERE (fa.ActivityKey IS NOT NULL OR fb.ActivityKey IS NOT NULL) AND (@leaf = 0 OR a.IsLeaf = 1) " +
            "AND (ABS(ISNULL(fb.ActualCum, 0) - ISNULL(fa.ActualCum, 0)) > 0.000001 " +
            "OR (ISNULL(fb.ActualCum, 0) - fb.PlanCum < -0.000001 AND ISNULL(fa.ActualCum, 0) - ISNULL(fa.PlanCum, 0) >= -0.000001))", "a,b,leaf", "", "");
        Add("momparties", 300, "SELECT Party p, COUNT(*) n FROM doc.Files WHERE Missing = 0 AND Category IN ('MOM','Letter','Template') AND Party IS NOT NULL GROUP BY Party ORDER BY 2 DESC", "", "", "");
        Add("momactparties", 300, "SELECT f.Party p, COUNT(*) n FROM doc.MomAction a JOIN doc.Files f ON f.FileID = a.FileID WHERE f.Party IS NOT NULL GROUP BY f.Party ORDER BY 2 DESC", "", "", "");
        Add("momdoc", 300, "SELECT FileID id, Category cat, SubCategory sub, Party party, Unit u, Topic tp, Path path, Name nm, Ext ext, SizeKB kb, CONVERT(varchar(10), DocDate, 23) d, DocNo no, " +
            "Title ti, ContentOf co, CONVERT(varchar(16), Modified, 120) md FROM doc.Files WHERE FileID = @id AND Category IN ('MOM','Letter','Template'); " +
            "SELECT Part pt, ISNULL(PartTitle, '') ptt, Kind kd, Text t FROM doc.Text WHERE FileID = (SELECT ISNULL(ContentOf, FileID) FROM doc.Files WHERE FileID = @id AND Category IN ('MOM','Letter','Template')) ORDER BY ISNULL(Seq, Part * 1000), Part; " +
            "SELECT a.TableNo tn, a.RowNo rn, CONVERT(varchar(10), a.DueDate, 23) due, a.DueText dt, a.Kind kd, ISNULL(s.Status, CASE WHEN a.Kind = 'info' THEN 'info' ELSE 'open' END) st, a.Responsible resp, a.Section sec, a.ItemNo ino, a.Description ds " +
            "FROM doc.MomAction a LEFT JOIN doc.ActionStatus s ON s.FileID = a.FileID AND s.TableNo = a.TableNo AND s.RowNo = a.RowNo WHERE a.FileID = @id ORDER BY a.TableNo, a.RowNo", "id", "", "");
    }

    static object P(string v, string kind)
    {
        if (v == null || v.Length == 0) return null;
        if (kind == "int") { long n; if (long.TryParse(v, NumberStyles.Integer, CultureInfo.InvariantCulture, out n)) return n; throw new Exception("bad number: " + v); }
        if (kind == "date") { DateTime d; if (DateTime.TryParseExact(v, "yyyy-MM-dd", CultureInfo.InvariantCulture, DateTimeStyles.None, out d)) return d; throw new Exception("bad date: " + v); }
        return v.Length > 200 ? v.Substring(0, 200) : v;
    }

    static string Cached(string key, int ttl, Func<string> make)
    {
        lock (cache)
        {
            KeyValuePair<DateTime, string> e;
            if (ttl > 0 && cache.TryGetValue(key, out e) && e.Key > DateTime.Now) return e.Value;
        }
        string v = make();
        if (ttl > 0) lock (cache) { cache[key] = new KeyValuePair<DateTime, string>(DateTime.Now.AddSeconds(ttl), v); }
        return v;
    }

    public static string SetsOf(DataSet ds) { return Sets(ds); }
    static string Sets(DataSet ds)
    {
        if (ds.Tables.Count == 1) return Json.Table(ds.Tables[0]);
        StringBuilder sb = new StringBuilder("{\"sets\":[");
        for (int i = 0; i < ds.Tables.Count; i++) { if (i > 0) sb.Append(','); sb.Append(Json.Table(ds.Tables[i])); }
        return sb.Append("]}").ToString();
    }

    public static string Handle(string name, Dictionary<string, string> a)
    {
        string v;
        Auth.Gate(name);
        if (name == "ping") { if (Auth.In) Auth.Log("beat", null, null, true); return "{\"ok\":1}"; }
        if (name == "viewtick") { bool w = Auth.In && Auth.CheckView(); return "{\"ok\":1,\"watched\":" + (w ? 1 : 0) + "}"; }
        if (name == "session") return Auth.Session();
        if (name == "goto")
        {
            string gf = Path.Combine(App.DataDir, "goto.json");
            if (!File.Exists(gf)) return "{\"none\":1}";
            string gj = File.ReadAllText(gf, Encoding.UTF8);
            try { File.Delete(gf); } catch { }
            return gj.Trim().StartsWith("{") ? gj : "{\"none\":1}";
        }
        if (name == "dbtest") { try { Db.Reset(); Db.Run("SELECT 1", null, 8); return "{\"ok\":1,\"server\":" + Json.Str(Db.Server) + ",\"version\":" + Json.Str(App.VerText) + "}"; } catch (Exception e) { return "{\"ok\":0,\"version\":" + Json.Str(App.VerText) + ",\"server\":" + Json.Str(Db.Server) + ",\"error\":" + Json.Str(e is System.Data.SqlClient.SqlException ? Db.Friendly((System.Data.SqlClient.SqlException)e) : e.Message) + "}"; } }
        if (name == "login") return Auth.Login(a);
        if (name == "autologin") return Auth.AutoLogin();
        if (name == "logout") return Auth.Logout();
        if (name == "changepw") return Auth.ChangePw(a);
        if (name == "track") return Auth.Track(a);
        if (name == "feedback") return Auth.Feedback(a);
        if (name == "udget") return Auth.UserDataGet();
        if (name == "udput") return Auth.UserDataPut(a);
        // users, passwords, access log and reports are managed only in the Access Manager app (no adm_* routes here)
        if (name == "pdfs") return Auth.PdfList(a);
        if (name == "status")
        {
            return "{\"server\":" + Json.Str(Db.Server) + ",\"database\":" + Json.Str(Db.Database) + ",\"auth\":" + Json.Str(Db.Auth) + ",\"user\":" + Json.Str(Db.User) +
                   ",\"me\":" + Json.Str(Environment.UserDomainName + "\\" + Environment.UserName) + ",\"error\":" + Json.Str(Db.LastError) + "}";
        }
        if (name == "setconn")
        {
            if (a.TryGetValue("server", out v) && v.Trim().Length > 0) Db.Server = v.Trim();
            if (a.TryGetValue("auth", out v)) Db.Auth = v == "sql" ? "sql" : "windows";
            if (a.TryGetValue("user", out v)) Db.User = v;
            if (a.TryGetValue("pw", out v) && v.Length > 0) Db.Pw = v;
            Db.Save();
            Db.Reset();
            lock (cache) cache.Clear();
            Db.Run("SELECT 1", null, 15);
            return "{\"ok\":1,\"server\":" + Json.Str(Db.Server) + "}";
        }
        if (name == "stamp")
        {
            DataSet ds = Db.Run("SELECT (SELECT MAX(SnapshotID) FROM dim.Snapshot) s, (SELECT CONVERT(varchar(19), MAX(LoadedAt), 120) FROM dim.Snapshot) l, " +
                                "(SELECT COUNT(*) FROM dim.Snapshot) n, (SELECT MAX(FileID) FROM doc.Files) f, (SELECT CONVERT(varchar(23), MAX(Changed), 121) FROM doc.ActionStatus) x, " +
                                "CONVERT(varchar(19), SYSDATETIME(), 120) now", null, 20);
            DataRow r = ds.Tables[0].Rows[0];
            string st = r[0] + "|" + r[1] + "|" + r[2] + "|" + r[3] + "|" + r[4];
            bool changed = false;
            lock (cache)
            {
                if (st != lastStamp) { if (lastStamp.Length > 0) changed = true; lastStamp = st; cache.Clear(); }
            }
            return "{\"stamp\":" + Json.Str(st) + ",\"loaded\":" + Json.Val(r[1]) + ",\"now\":" + Json.Val(r[5]) + ",\"changed\":" + (changed ? "1" : "0") + ",\"server\":" + Json.Str(Db.Server) +
                   ",\"upd\":" + (Updater.Pending == null ? "null" : Json.Str(Updater.Pending.Version)) + "}";
        }
        if (name == "ccurve") return CCurve(a);
        if (name == "about") return About();
        if (name == "checkupdate" && Environment.GetEnvironmentVariable("PMS_HOST_EXE") != null)      // inside PMS MANAGER: its own GitHub update covers this page too
        { System.Diagnostics.Process.Start(Environment.GetEnvironmentVariable("PMS_HOST_EXE"), "--check-updates"); return "{\"pending\":null,\"host\":1}"; }
        if (name == "checkupdate") { Updater.Rel r = Updater.CheckNow(); return "{\"pending\":" + (r == null ? "null" : Json.Str(r.Version)) + ",\"version\":" + Json.Str(App.VerText) + "}"; }
        if (name == "applyupdate") { Updater.InstallPendingAndRestart(); return "{\"ok\":1}"; }
        if (name == "newsseen") { App.UpdatedFrom = null; return "{\"ok\":1}"; }
        if (name == "momdocs") return MomDocs(a);
        if (name == "momactions") return MomActions(a);
        if (name == "momreg") return MomReg(a);
        if (name == "momfull") return MomFull();
        if (name == "openfile")
        {
            DataSet ds = Db.Run("SELECT Path FROM doc.Files WHERE FileID = @id AND (Category IN ('MOM','Letter','Template') OR FileID IN (SELECT ToFileID FROM doc.Link WHERE Kind = 'Mentions' UNION SELECT FileID FROM doc.Link WHERE Kind = 'Mentions'))", Args(a, new string[] { "id" }, null, null), 20);
            if (ds.Tables[0].Rows.Count == 0) throw new Exception("file not found");
            string p = Convert.ToString(ds.Tables[0].Rows[0][0]);
            if (!File.Exists(p)) throw new Exception("This file is on the PPC share and cannot be reached from this PC: " + p);
            Process.Start(p);
            return "{\"ok\":1}";
        }

        Q q;
        if (!Q_.TryGetValue(name, out q)) throw new Exception("unknown: " + name);
        Dictionary<string, object> prm = Args(a, q.Ints, q.Dates, q.Strs);
        StringBuilder key = new StringBuilder(name);
        foreach (KeyValuePair<string, object> kv in prm) key.Append('|').Append(kv.Key).Append('=').Append(kv.Value is DateTime ? ((DateTime)kv.Value).ToString("yyyy-MM-dd") : Convert.ToString(kv.Value, CultureInfo.InvariantCulture));
        return Cached(key.ToString(), q.Ttl, delegate { return Sets(Db.Run(q.Sql, prm, 180)); });
    }

    static Dictionary<string, object> Args(Dictionary<string, string> a, string[] ints, string[] dates, string[] strs)
    {
        Dictionary<string, object> prm = new Dictionary<string, object>();
        string v;
        if (ints != null) foreach (string k in ints) { a.TryGetValue(k, out v); prm[k] = P(v, "int"); if (prm[k] == null) prm[k] = 0L; }
        if (dates != null) foreach (string k in dates) { a.TryGetValue(k, out v); prm[k] = P(v, "date") ?? (object)DateTime.Today; }
        if (strs != null) foreach (string k in strs) { a.TryGetValue(k, out v); prm[k] = v ?? ""; }
        return prm;
    }

    // ------------------------------------------------------------------ about / releases / notes (schema sitemon)
    static string About()
    {
        string rel = "{\"cols\":[],\"rows\":[]}", notes = rel;
        try
        {
            DataSet ds = Db.Run("IF OBJECT_ID('sitemon.Release') IS NOT NULL BEGIN " +
                "SELECT ReleaseID id, Version v, CONVERT(varchar(16), CreatedAt, 120) at, CreatedBy who, Notes notes FROM sitemon.Release WHERE IsMain = 1 AND AppKey = 'monitor' ORDER BY ReleaseID DESC; " +
                "SELECT NoteID id, CONVERT(varchar(16), CreatedAt, 120) at, Topic tp, Title ti, Text tx FROM sitemon.Note WHERE RetiredAt IS NULL ORDER BY NoteID DESC END", null, 30);
            if (ds.Tables.Count > 1) { rel = Json.Table(ds.Tables[0]); notes = Json.Table(ds.Tables[1]); }
        }
        catch { }
        string host = Environment.GetEnvironmentVariable("PMS_VERSION");      // inside PMS MANAGER: its one version, update checker and last 10 changes
        if (host != null)
            try
            {
                StringBuilder r = new StringBuilder();
                foreach (string ln in System.IO.File.ReadAllLines(Environment.GetEnvironmentVariable("PMS_CHANGES")))
                {
                    string[] p = ln.Split(new char[] { '\t' }, 2);
                    if (p.Length == 2) r.Append(r.Length == 0 ? "" : ",").Append("[\"\"," + Json.Str(p[0]) + "," + Json.Str(p[1]) + "]");
                }
                rel = "{\"cols\":[\"v\",\"at\",\"notes\"],\"rows\":[" + r + "]}";
            }
            catch { }
        return "{\"name\":" + Json.Str(App.Name) + ",\"version\":" + Json.Str(host ?? App.VerText) + ",\"host\":" + (host == null ? "0" : "1") + ",\"developer\":" + Json.Str(App.Developer) + ",\"email\":" + Json.Str(App.DevEmail) +
               ",\"phone\":" + Json.Str(App.DevPhone) + ",\"checker\":" + Json.Str(Environment.GetEnvironmentVariable("PMS_CHECKER") ?? Updater.CheckerVersion) + ",\"exe\":" + Json.Str(System.Windows.Forms.Application.ExecutablePath) + ",\"updatedFrom\":" + Json.Str(App.UpdatedFrom) +
               ",\"pending\":" + (Updater.Pending == null ? "null" : Json.Str(Updater.Pending.Version)) + ",\"lastCheck\":" + Json.Str(Updater.LastCheck) + ",\"updError\":" + Json.Str(Updater.LastError) +
               ",\"server\":" + Json.Str(Db.Server) + ",\"releases\":" + rel + ",\"notes\":" + notes + "}";
    }

    // ------------------------------------------------------------------ MOM documents / actions (words are parameters)
    static string Words(Dictionary<string, string> a, Dictionary<string, object> prm, string fmt)
    {
        string v;
        if (!a.TryGetValue("q", out v)) return "";
        StringBuilder sb = new StringBuilder();
        int i = 0;
        foreach (string w in v.Split(new char[] { ' ' }, StringSplitOptions.RemoveEmptyEntries))
        {
            if (i >= 6) break;
            prm["w" + i] = "%" + w + "%";
            sb.Append(" AND ").Append(fmt.Replace("@W", "@w" + i));
            i++;
        }
        return sb.ToString();
    }

    static string MomDocs(Dictionary<string, string> a)
    {
        Dictionary<string, object> prm = new Dictionary<string, object>();
        string v, w = "f.Missing = 0 AND f.Category IN ('MOM','Letter','Template')";
        if (a.TryGetValue("kind", out v) && (v == "MOM" || v == "Letter" || v == "Template")) { w += " AND f.Category = @kind"; prm["kind"] = v; }
        if (a.TryGetValue("party", out v) && v.Length > 0 && v != "All") { w += " AND f.Party = @party"; prm["party"] = v; }
        if (a.TryGetValue("a", out v) && v.Length > 0) { w += " AND f.DocDate >= @a"; prm["a"] = P(v, "date"); }
        if (a.TryGetValue("b", out v) && v.Length > 0) { w += " AND f.DocDate <= @b"; prm["b"] = P(v, "date"); }
        bool inside = a.TryGetValue("inside", out v) && v == "1";
        w += Words(a, prm, inside ? "(f.Name LIKE @W OR f.DocNo LIKE @W OR f.Title LIKE @W OR f.Party LIKE @W OR f.FileID IN (SELECT FileID FROM doc.Text WHERE Text LIKE @W) OR ISNULL(f.ContentOf, f.FileID) IN (SELECT FileID FROM doc.Text WHERE Text LIKE @W))"
                                  : "(f.Name LIKE @W OR f.DocNo LIKE @W OR f.Title LIKE @W OR f.Party LIKE @W OR f.Folder LIKE @W)");
        string sql = "SELECT TOP 3000 f.FileID id, f.Category cat, CONVERT(varchar(10), f.DocDate, 23) d, f.DocNo no, f.Party party, f.SubCategory sub, f.Title ti, f.Name nm, f.Ext ext, " +
                     "(SELECT COUNT(*) FROM doc.MomAction m WHERE m.FileID = f.FileID) acts FROM doc.Files f WHERE " + w + " ORDER BY f.DocDate DESC, f.Name";
        return Sets(Db.Run(sql, prm, 120));
    }

    static string MomActions(Dictionary<string, string> a)
    {
        Dictionary<string, object> prm = new Dictionary<string, object>();
        string v, st = "ISNULL(s.Status, CASE WHEN a.Kind = 'info' THEN 'info' ELSE 'open' END)";
        string w = "f.Missing = 0";
        if (a.TryGetValue("party", out v) && v.Length > 0 && v != "All") { w += " AND f.Party = @party"; prm["party"] = v; }
        if (a.TryGetValue("a", out v) && v.Length > 0) { w += " AND f.DocDate >= @a"; prm["a"] = P(v, "date"); }
        if (a.TryGetValue("b", out v) && v.Length > 0) { w += " AND f.DocDate <= @b"; prm["b"] = P(v, "date"); }
        a.TryGetValue("state", out v);
        if (v == "open") w += " AND " + st + " = 'open'";
        else if (v == "overdue") w += " AND " + st + " = 'open' AND a.DueDate < CAST(GETDATE() AS date)";
        else if (v == "done") w += " AND " + st + " = 'done'";
        w += Words(a, prm, "(a.Description LIKE @W OR a.Responsible LIKE @W OR f.Name LIKE @W)");
        string sql = "SELECT a.FileID id, a.TableNo tn, a.RowNo rn, CONVERT(varchar(10), a.DueDate, 23) due, a.DueText dt, a.Kind kd, " + st + " st, a.Responsible resp, " +
                     "a.Section sec, a.ItemNo ino, a.Description ds, CONVERT(varchar(10), f.DocDate, 23) md, f.DocNo no, f.Party party, f.Name nm, ISNULL(s.Note, '') note " +
                     "FROM doc.MomAction a JOIN doc.Files f ON f.FileID = a.FileID LEFT JOIN doc.ActionStatus s ON s.FileID = a.FileID AND s.TableNo = a.TableNo AND s.RowNo = a.RowNo " +
                     "WHERE " + w + " ORDER BY CASE WHEN a.DueDate IS NULL THEN 1 ELSE 0 END, a.DueDate, f.DocDate DESC, a.RowNo";
        return Sets(Db.Run(sql, prm, 120));
    }


    // ------------------------------------------------------------------ MOM & Letters register (same data and search as the PMS MANAGER Importer's table)
    const string MOMCAT = "('MOM','Letter')";
    const string FA_DIG = "۰۱۲۳۴۵۶۷۸۹", AR_DIG = "٠١٢٣٤٥٦٧٨٩";

    static List<string> Variants(string term)
    {
        StringBuilder sb = new StringBuilder();
        foreach (char c in term ?? "")
        {
            int i = FA_DIG.IndexOf(c); if (i < 0) i = AR_DIG.IndexOf(c);
            if (i >= 0) sb.Append((char)('0' + i));
            else if (c == 'ي' || c == 'ى') sb.Append('ی');
            else if (c == 'ك') sb.Append('ک');
            else if (c == 'ة' || c == 'ۀ') sb.Append('ه');
            else sb.Append(c);
        }
        string t = sb.ToString();
        List<string> o = new List<string>();
        o.Add(t);
        if (t.IndexOf('‌') >= 0) { o.Add(t.Replace('‌', ' ')); o.Add(t.Replace("‌", "")); }
        if (t.IndexOf('ی') >= 0 || t.IndexOf('ک') >= 0) o.Add(t.Replace('ی', 'ي').Replace('ک', 'ك'));
        if (Regex.IsMatch(t, "[0-9]"))
        {
            StringBuilder f = new StringBuilder(), r = new StringBuilder();
            foreach (char c in t) { if (c >= '0' && c <= '9') { f.Append(FA_DIG[c - '0']); r.Append(AR_DIG[c - '0']); } else { f.Append(c); r.Append(c); } }
            o.Add(f.ToString()); o.Add(r.ToString());
        }
        List<string> res = new List<string>();
        foreach (string x in o) if (x.Length > 0 && !res.Contains(x)) res.Add(x);
        if (res.Count > 6) res.RemoveRange(6, res.Count - 6);
        return res;
    }

    // "safety "land handover" -draft OR hse no:0617"  ->  clauses (AND); a clause = alternatives (OR) of [term, field], maybe negated
    class Clause { public List<string[]> Alts = new List<string[]>(); public bool Neg; }
    static List<Clause> ParseQuery(string text)
    {
        List<Clause> cl = new List<Clause>();
        bool joinOr = false;
        foreach (Match m in Regex.Matches(text ?? "", "(-?)(?:(\\w+):)?\"([^\"]+)\"|(-?)(?:(\\w+):)?(\\S+)"))
        {
            bool quoted = m.Groups[3].Success;
            string neg = quoted ? m.Groups[1].Value : m.Groups[4].Value, f = quoted ? m.Groups[2].Value : m.Groups[5].Value, term = quoted ? m.Groups[3].Value : m.Groups[6].Value;
            if (!quoted && term == "OR" && neg.Length == 0 && f.Length == 0) { joinOr = true; continue; }
            string field = f.ToLowerInvariant();
            bool known = field == "no" || field == "name" || field == "text" || field == "action";
            if (!known) { if (f.Length > 0) term = f + ":" + term; field = ""; }
            if (cl.Count >= 8) break;
            if (joinOr && cl.Count > 0 && neg.Length == 0 && !cl[cl.Count - 1].Neg && cl[cl.Count - 1].Alts.Count < 6) cl[cl.Count - 1].Alts.Add(new string[] { term, field });
            else { Clause c = new Clause(); c.Neg = neg.Length > 0; c.Alts.Add(new string[] { term, field }); cl.Add(c); }
            joinOr = false;
        }
        return cl;
    }

    static string TermSql(string term, string field, bool inside, Dictionary<string, object> prm, ref int n)
    {
        List<string> ps = new List<string>();
        foreach (string v in Variants(term)) { string p = "w" + (n++); prm[p] = "%" + v.Replace("[", "[[]").Replace("%", "[%]").Replace("_", "[_]") + "%"; ps.Add(p); }
        Func<string, string> anyv = delegate (string expr)
        {
            List<string> l = new List<string>();
            foreach (string p in ps) l.Add(expr + " LIKE @" + p);
            return "(" + string.Join(" OR ", l.ToArray()) + ")";
        };
        string own = "ISNULL(f.ContentOf, f.FileID)";
        List<string> parts = new List<string>();
        if (field == "" || field == "name" || field == "no") { parts.Add(anyv("f.Name")); parts.Add(anyv("f.DocNo")); if (field == "") parts.Add(anyv("f.Folder")); }
        if (inside && (field == "" || field == "text"))
        {
            parts.Add(own + " IN (SELECT FileID FROM doc.Text WHERE " + anyv("Text") + ")");
            List<string> cs = new List<string>();
            for (int i = 1; i <= 10; i++) cs.Add(anyv("C" + i));
            parts.Add(own + " IN (SELECT FileID FROM doc.Sheet WHERE " + string.Join(" OR ", cs.ToArray()) + ")");
        }
        if (inside && (field == "" || field == "action"))
            parts.Add("f.FileID IN (SELECT FileID FROM doc.MomAction WHERE " + anyv("Description") + " OR " + anyv("Responsible") + " OR " + anyv("Section") + ")");
        return parts.Count == 0 ? "(1 = 0)" : "(" + string.Join(" OR ", parts.ToArray()) + ")";
    }

    static string MomReg(Dictionary<string, string> a)
    {
        string q; a.TryGetValue("q", out q); q = (q ?? "").Trim();
        string ins; a.TryGetValue("inside", out ins);
        bool inside = ins != "0";
        return Cached("momreg|" + inside + "|" + q, q.Length == 0 ? 120 : 30, delegate
        {
            Dictionary<string, object> prm = new Dictionary<string, object>();
            int n = 0;
            List<string> conds = new List<string>();
            List<string> pos = new List<string>();          // LIKE parameters of every positive word (snippet sources)
            foreach (Clause c in ParseQuery(q))
            {
                List<string> alts = new List<string>();
                foreach (string[] t in c.Alts)
                {
                    int n0 = n;
                    alts.Add(TermSql(t[0], t[1], inside, prm, ref n));
                    if (!c.Neg) for (int i = n0; i < n; i++) pos.Add("w" + i);
                }
                conds.Add((c.Neg ? "NOT (" : "(") + string.Join(" OR ", alts.ToArray()) + ")");
            }
            Func<string, string> like = delegate (string col)
            {
                List<string> l = new List<string>();
                foreach (string p in pos) l.Add(col + " LIKE @" + p);
                return "(" + string.Join(" OR ", l.ToArray()) + ")";
            };
            string F = "FROM doc.Files f WHERE f.Missing = 0 AND f.Category IN " + MOMCAT;
            StringBuilder sql = new StringBuilder();
            sql.Append("SELECT f.FileID id, f.Category cat, f.SubCategory sub, f.Party party, CONVERT(varchar(10), f.DocDate, 23) d, f.DocNo no, f.Name nm, f.Ext ext, f.Path path, ISNULL(f.ContentRows, 0) cr, f.OcrPages ocr " + F + "; ");
            sql.Append("SELECT t.FileID id, COUNT(*) n FROM doc.Text t JOIN doc.Files f ON f.FileID = t.FileID WHERE f.Category IN " + MOMCAT + " GROUP BY t.FileID; ");
            sql.Append("SELECT a.FileID id, COUNT(*) tot, SUM(CASE WHEN ISNULL(s.Status, CASE WHEN a.Kind = 'info' THEN 'info' ELSE 'open' END) = 'open' THEN 1 ELSE 0 END) op, " +
                       "SUM(CASE WHEN ISNULL(s.Status, 'open') = 'open' AND a.DueDate < CAST(GETDATE() AS date) THEN 1 ELSE 0 END) od, CONVERT(varchar(10), MIN(CASE WHEN ISNULL(s.Status, 'open') = 'open' THEN a.DueDate END), 23) nx, " +
                       "MIN(LEFT(a.Description, 140)) fa FROM doc.MomAction a LEFT JOIN doc.ActionStatus s ON s.FileID = a.FileID AND s.TableNo = a.TableNo AND s.RowNo = a.RowNo GROUP BY a.FileID; ");
            sql.Append("IF OBJECT_ID('doc.Register') IS NOT NULL SELECT FileID id, Status st, Owner ow, CONVERT(varchar(10), ReplyDue, 23) rd, Note nt FROM doc.Register " +
                       "ELSE SELECT CAST(NULL AS int) id, CAST(NULL AS varchar(12)) st, CAST(NULL AS nvarchar(100)) ow, CAST(NULL AS varchar(10)) rd, CAST(NULL AS nvarchar(1000)) nt WHERE 1 = 0; ");
            sql.Append("SELECT FileID a, ToFileID b FROM doc.Link WHERE Kind = 'Mentions'; ");
            sql.Append("IF OBJECT_ID('doc.TextRef') IS NOT NULL SELECT FileID a, ToFileID b FROM doc.TextRef ELSE SELECT CAST(NULL AS int) a, CAST(NULL AS int) b WHERE 1 = 0; ");
            if (conds.Count > 0)
            {
                sql.Append("SELECT f.FileID id " + F + " AND " + string.Join(" AND ", conds.ToArray()) + "; ");
                if (inside && pos.Count > 0)
                {
                    sql.Append("SELECT TOP 3000 f.FileID id, t.Kind kd, ISNULL(t.PartTitle, '') ptt, LEFT(t.Text, 3000) t FROM doc.Files f JOIN doc.Text t ON t.FileID = ISNULL(f.ContentOf, f.FileID) " +
                               "WHERE f.Missing = 0 AND f.Category IN " + MOMCAT + " AND " + like("t.Text") + " ORDER BY t.FileID, t.Part, t.Seq; ");
                    sql.Append("SELECT TOP 3000 a.FileID id, LEFT(a.Description, 1500) ds FROM doc.MomAction a JOIN doc.Files f ON f.FileID = a.FileID WHERE f.Missing = 0 AND f.Category IN " + MOMCAT +
                               " AND (" + like("a.Description") + " OR " + like("a.Responsible") + "); ");
                }
                else sql.Append("SELECT CAST(NULL AS int) id, CAST(NULL AS varchar(10)) kd, CAST(NULL AS nvarchar(400)) ptt, CAST(NULL AS nvarchar(10)) t WHERE 1 = 0; SELECT CAST(NULL AS int) id, CAST(NULL AS nvarchar(10)) ds WHERE 1 = 0; ");
            }
            else sql.Append("SELECT CAST(NULL AS int) id WHERE 1 = 0; SELECT CAST(NULL AS int) id, CAST(NULL AS varchar(10)) kd, CAST(NULL AS nvarchar(400)) ptt, CAST(NULL AS nvarchar(10)) t WHERE 1 = 0; SELECT CAST(NULL AS int) id, CAST(NULL AS nvarchar(10)) ds WHERE 1 = 0; ");
            // files outside MOM / letters that a MOM / letter names (attachments in other folders)
            sql.Append("SELECT x.FileID id, x.Category cat, CONVERT(varchar(10), x.DocDate, 23) d, x.Name nm, x.Folder folder, x.Path path, x.Ext ext FROM doc.Files x WHERE x.Missing = 0 AND x.Category NOT IN " + MOMCAT +
                       " AND x.FileID IN (SELECT l.ToFileID FROM doc.Link l JOIN doc.Files f ON f.FileID = l.FileID WHERE l.Kind = 'Mentions' AND f.Category IN " + MOMCAT +
                       " UNION SELECT l.FileID FROM doc.Link l JOIN doc.Files f ON f.FileID = l.ToFileID WHERE l.Kind = 'Mentions' AND f.Category IN " + MOMCAT + ")");
            return Sets(Db.Run(sql.ToString(), prm, 120));
        });
    }

    // everything for the Excel export of the register: all actions and all text of the MOMs / letters
    static string MomFull()
    {
        return Cached("momfull", 120, delegate
        {
            string st = "ISNULL(s.Status, CASE WHEN a.Kind = 'info' THEN 'info' ELSE 'open' END)";
            string sql = "SELECT a.FileID id, CONVERT(varchar(10), a.DueDate, 23) due, a.DueText dt, a.Kind kd, " + st + " st, a.Responsible resp, a.Description ds, a.Section sec, a.ItemNo ino, ISNULL(s.Note, '') note " +
                         "FROM doc.MomAction a JOIN doc.Files f ON f.FileID = a.FileID LEFT JOIN doc.ActionStatus s ON s.FileID = a.FileID AND s.TableNo = a.TableNo AND s.RowNo = a.RowNo " +
                         "WHERE f.Missing = 0 AND f.Category IN " + MOMCAT + " ORDER BY f.DocDate DESC, f.DocNo, a.RowNo; " +
                         "SELECT f.FileID id, t.Kind kd, t.Part pt, ISNULL(t.PartTitle, '') ptt, t.Text t FROM doc.Files f JOIN doc.Text t ON t.FileID = ISNULL(f.ContentOf, f.FileID) " +
                         "WHERE f.Missing = 0 AND f.Category IN " + MOMCAT + " ORDER BY f.DocDate DESC, f.FileID, t.Part, t.Seq";
            return Sets(Db.Run(sql, null, 180));
        });
    }

    // ------------------------------------------------------------------ S-curve of one contractor, from the overall PMS
    // A node belongs to a contractor through its own ContractorID or the nearest ancestor's. Past = weighted plan/actual
    // of its leaves in each daily file; future plan = the baseline curves of the biggest nodes that are wholly that contractor's.
    static string CCurve(Dictionary<string, string> a)
    {
        string cs;
        a.TryGetValue("c", out cs);
        int c = int.Parse(cs ?? "0", CultureInfo.InvariantCulture);
        return Cached("ccurve|" + c, 1800, delegate
        {
            DataTable acts = Db.Run("SELECT d.ActivityKey, d.ActivityID, d.ParentActivityID, d.ContractorID, CAST(d.IsLeaf AS int) leaf, f.WF FROM rpt.DimActivity d " +
                "JOIN fact.ActivityProgress f ON f.ActivityKey = d.ActivityKey AND f.SnapshotID = (SELECT MAX(SnapshotID) FROM dim.Snapshot WHERE SourceType = 'DailyPMS' " +
                "AND DataDate = (SELECT MAX(DataDate) FROM dim.Snapshot WHERE SourceType = 'DailyPMS'))", null, 120).Tables[0];
            Dictionary<string, DataRow> byId = new Dictionary<string, DataRow>();
            foreach (DataRow r in acts.Rows) byId[Convert.ToString(r[1])] = r;
            Func<DataRow, int> eff = null;
            Dictionary<string, int> memo = new Dictionary<string, int>();
            eff = delegate (DataRow r)
            {
                string id = Convert.ToString(r[1]);
                int res;
                if (memo.TryGetValue(id, out res)) return res;
                memo[id] = 0;
                if (!(r[3] is DBNull)) res = Convert.ToInt32(r[3]);
                else
                {
                    DataRow p;
                    string pid = Convert.ToString(r[2]);
                    res = pid.Length > 0 && pid != id && byId.TryGetValue(pid, out p) ? eff(p) : 0;
                }
                memo[id] = res;
                return res;
            };
            // leaves of this contractor; "pure" nodes = all leaves below belong to it
            Dictionary<string, List<string>> kids = new Dictionary<string, List<string>>();
            foreach (DataRow r in acts.Rows)
            {
                string pid = Convert.ToString(r[2]);
                if (!kids.ContainsKey(pid)) kids[pid] = new List<string>();
                kids[pid].Add(Convert.ToString(r[1]));
            }
            List<string> leafKeys = new List<string>();
            Dictionary<string, int> pure = new Dictionary<string, int>();   // 1 pure, 0 mixed/none
            Func<string, int> purity = null;
            purity = delegate (string id)
            {
                int pr;
                if (pure.TryGetValue(id, out pr)) return pr;
                pure[id] = 0;   // guards against loops (an activity that is its own parent)
                DataRow r = byId[id];
                List<string> ch;
                if (!kids.TryGetValue(id, out ch) || ch.Count == 0) pr = eff(r) == c ? 1 : 0;
                else { pr = 1; foreach (string k in ch) if (k != id && purity(k) == 0) pr = 0; }
                pure[id] = pr;
                return pr;
            };
            foreach (DataRow r in acts.Rows)
                if (Convert.ToInt32(r[4]) == 1 && eff(r) == c) leafKeys.Add(Convert.ToString(r[0]));
            List<string> top = new List<string>();
            double wsum = 0;
            StringBuilder vals = new StringBuilder();
            foreach (DataRow r in acts.Rows)
            {
                string id = Convert.ToString(r[1]);
                if (purity(id) != 1) continue;
                DataRow p;
                string pid = Convert.ToString(r[2]);
                if (pid.Length > 0 && pid != id && byId.TryGetValue(pid, out p) && purity(pid) == 1) continue;
                double wf = r[5] is DBNull ? 0 : Convert.ToDouble(r[5]);
                if (wf <= 0) continue;
                if (vals.Length > 0) vals.Append(',');
                vals.Append('(').Append(Convert.ToString(r[0])).Append(',').Append(wf.ToString("R", CultureInfo.InvariantCulture)).Append(')');
                wsum += wf;
            }
            if (leafKeys.Count == 0) return "{\"past\":{\"cols\":[],\"rows\":[]},\"plan\":{\"cols\":[],\"rows\":[]},\"leaves\":0}";
            string keys = string.Join(",", leafKeys.ToArray());   // integers produced by the database itself
            string sql = "SELECT CONVERT(varchar(10), s.DataDate, 23) d, SUM(f.WF * f.PlanCum) / NULLIF(SUM(CASE WHEN f.PlanCum IS NOT NULL THEN f.WF END), 0) p, " +
                         "SUM(f.WF * ISNULL(f.ActualCum, 0)) / NULLIF(SUM(f.WF), 0) a, SUM(f.WF) w FROM fact.ActivityProgress f " +
                         "JOIN (SELECT DataDate, MAX(SnapshotID) sid FROM dim.Snapshot WHERE SourceType = 'DailyPMS' GROUP BY DataDate) s ON s.sid = f.SnapshotID " +
                         "WHERE f.ActivityKey IN (" + keys + ") GROUP BY s.DataDate ORDER BY 1";
            if (vals.Length > 0)
                // a node's curve covers its own start..finish: before = 0, after = 1
                sql += "; WITH v(k, w) AS (SELECT * FROM (VALUES " + vals + ") x(k, w)), " +
                       "r AS (SELECT p.ActivityKey k, MIN(p.DateKey) mn, MAX(p.DateKey) mx FROM fact.PlanCurveLatest p JOIN v ON v.k = p.ActivityKey GROUP BY p.ActivityKey), " +
                       "t AS (SELECT SUM(v.w) tw FROM v JOIN r ON r.k = v.k) " +
                       "SELECT CONVERT(varchar(10), d.[Date], 23) d, SUM(v.w * CASE WHEN d.DateKey > r.mx THEN 1.0 WHEN d.DateKey < r.mn THEN 0.0 ELSE ISNULL(p.PlanCum, 0) END) / MAX(t.tw) p " +
                       "FROM dim.[Date] d CROSS JOIN t JOIN r ON d.DateKey BETWEEN (SELECT MIN(mn) FROM r) AND (SELECT MAX(mx) FROM r) JOIN v ON v.k = r.k " +
                       "LEFT JOIN fact.PlanCurveLatest p ON p.ActivityKey = r.k AND p.DateKey = d.DateKey GROUP BY d.[Date] ORDER BY 1";
            DataSet ds = Db.Run(sql, null, 180);
            return "{\"past\":" + Json.Table(ds.Tables[0]) + ",\"plan\":" + (ds.Tables.Count > 1 ? Json.Table(ds.Tables[1]) : "{\"cols\":[],\"rows\":[]}") +
                   ",\"leaves\":" + leafKeys.Count + ",\"weight\":" + wsum.ToString("R", CultureInfo.InvariantCulture) + "}";
        });
    }
}
