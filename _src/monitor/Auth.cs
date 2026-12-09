// PMS MANAGER Site Monitor - accounts, sign-in, access log, feedback, people import, contractor PDFs.
// Everything here writes only into schema sitemon (and reads PPC_Soleh_Docs.doc for the PDFs); the rest of the app stays read-only.
using System;
using System.Collections.Generic;
using System.Data;
using System.Data.SqlClient;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Drawing;
using System.Drawing.Imaging;
using System.Windows.Forms;
using System.Xml;

class NeedLogin : Exception { public NeedLogin(string m) : base(m) { } }

static class Auth
{
    public const int Rounds = 50000;
    public static string User, Display, Role = "", AppId = "monitor";
    public static bool MustChange;
    public static bool In { get { return User != null; } }
    public static bool IsAdmin { get { return In && Role == "Admin"; } }

    /* PBKDF2-HMAC-SHA256, one 32-byte block (same result as Python hashlib.pbkdf2_hmac('sha256', pw, salt, 50000, 32)) */
    public static byte[] Pbkdf2(string pw, byte[] salt)
    {
        using (HMACSHA256 h = new HMACSHA256(Encoding.UTF8.GetBytes(pw)))
        {
            byte[] s = new byte[salt.Length + 4];
            Array.Copy(salt, s, salt.Length);
            s[salt.Length + 3] = 1;
            byte[] u = h.ComputeHash(s), t = (byte[])u.Clone();
            for (int i = 1; i < Rounds; i++) { u = h.ComputeHash(u); for (int j = 0; j < t.Length; j++) t[j] ^= u[j]; }
            return t;
        }
    }
    static byte[] NewSalt() { byte[] b = new byte[16]; using (RandomNumberGenerator r = RandomNumberGenerator.Create()) r.GetBytes(b); return b; }
    static string Host { get { return Environment.MachineName; } }
    static string Win { get { return Environment.UserDomainName + "\\" + Environment.UserName; } }
    static string S(Dictionary<string, string> a, string k) { string v; return a.TryGetValue(k, out v) ? v : ""; }
    static object N(string v) { return string.IsNullOrWhiteSpace(v) ? (object)DBNull.Value : v.Trim(); }
    static object B(string v) { return v == "1" || v == "true"; }

    static Dictionary<string, object> P(params object[] kv)
    {
        Dictionary<string, object> d = new Dictionary<string, object>();
        for (int i = 0; i + 1 < kv.Length; i += 2) d[(string)kv[i]] = kv[i + 1];
        return d;
    }

    public static void Log(string ev, string page, string detail, bool ok)
    {
        try { Db.Write("EXEC sitemon.usp_Log @user, @app, @ev, @page, @detail, @ok, @host, @win", P("user", User, "app", AppId, "ev", ev, "page", page, "detail", detail, "ok", ok, "host", Host, "win", Win)); }
        catch { }
    }

    /* "Live view": only while an admin's request for this user/app/host is fresh (sitemon.usp_ViewPending); the
       person always sees a banner while it is, so this is never a hidden capture. shortcut: whole-window bitmap of
       our own Form, not per-tab/off-screen content; a minimized window is skipped, not substituted with whatever is under it. */
    public static bool CheckView()
    {
        return false;      // PMS MANAGER: no Access Manager account exists here to ever request a view, and no screen capture is shipped
    }

    /* routes that need no sign-in / that a person who must change the password may still use */
    public static void Gate(string name)
    {
        if (name == "ping" || name == "viewtick" || name == "status" || name == "setconn" || name == "dbtest" || name == "session" || name == "login" || name == "autologin" || name == "about" || name == "stamp" || name == "checkupdate") return;
        if (!In && !Db.AccountsExist()) return;
        if (!In) throw new NeedLogin("Please sign in.");
        if (MustChange && name != "changepw" && name != "logout") throw new NeedLogin("You must choose a new password first.");
        if (name.StartsWith("adm_")) throw new Exception("User management lives only in the Access Manager app.");
    }

    public static string Session()
    {
        bool cfg = Db.AccountsExist();
        return "{\"in\":" + (In ? 1 : 0) + ",\"user\":" + Json.Str(User) + ",\"name\":" + Json.Str(Display) + ",\"role\":" + Json.Str(Role) + ",\"must\":" + (MustChange ? 1 : 0) +
               ",\"app\":" + Json.Str(AppId) + ",\"accounts\":" + (cfg ? 1 : 0) + ",\"saved\":" + (!In && File.Exists(RememberFile) ? 1 : 0) + "}";
    }

    /* "Remember me": user name + password kept only in this Windows account's own data folder, encrypted with DPAPI (CurrentUser).
       Nothing is stored in the browser or the database. Sign out, or a refused password, removes it. */
    static string RememberFile { get { return Path.Combine(App.DataDir, "remember.dat"); } }
    static bool PendingRemember;
    static void RememberSave(string u, string pw)
    {
        try { File.WriteAllText(RememberFile, Convert.ToBase64String(ProtectedData.Protect(Encoding.UTF8.GetBytes(u + "\n" + pw), null, DataProtectionScope.CurrentUser))); } catch { }
    }
    static void RememberClear() { PendingRemember = false; try { if (File.Exists(RememberFile)) File.Delete(RememberFile); } catch { } }
    public static string AutoLogin()
    {
        if (In) return Session();
        string[] up;
        try { up = Encoding.UTF8.GetString(ProtectedData.Unprotect(Convert.FromBase64String(File.ReadAllText(RememberFile)), null, DataProtectionScope.CurrentUser)).Split('\n'); }
        catch { RememberClear(); throw new Exception("Please sign in."); }
        try { return Login(new Dictionary<string, string> { { "user", up[0] }, { "pw", up[1] }, { "remember", "1" } }); }
        catch (Exception e) { if (!(e is SqlException)) RememberClear(); throw; }     // password changed elsewhere / account locked: ask again (a network error keeps it)
    }

    public static string Login(Dictionary<string, string> a)
    {
        string u = S(a, "user").Trim(), pw = S(a, "pw");
        if (u.Length == 0 || pw.Length == 0) throw new Exception("Type your username and password.");
        DataSet ss = Db.Write("EXEC sitemon.usp_GetSalt @user", P("user", u));
        byte[] salt = (byte[])ss.Tables[0].Rows[0][0];
        byte[] hash = Pbkdf2(pw, salt);
        DataSet ds = Db.Write("EXEC sitemon.usp_Login @user, @hash, @app, @host, @win", P("user", u, "hash", hash, "app", AppId, "host", Host, "win", Win));
        DataRow r = ds.Tables[0].Rows[0];
        if (!Convert.ToBoolean(r["Ok"])) throw new Exception(Convert.ToString(r["Msg"]));
        User = Convert.ToString(r["Username"]); Display = Convert.ToString(r["DisplayName"]); Role = Convert.ToString(r["Role"]); MustChange = Convert.ToBoolean(r["MustChange"]);
        if (Display.Trim().Length == 0) Display = User;
        PendingRemember = S(a, "remember") == "1";
        if (PendingRemember && !MustChange) RememberSave(User, pw); else if (!PendingRemember) RememberClear();
        return Session();
    }

    public static string Logout() { Log("logout", null, null, true); RememberClear(); User = null; Display = null; Role = ""; MustChange = false; return "{\"ok\":1}"; }

    public static string ChangePw(Dictionary<string, string> a)
    {
        string oldp = S(a, "old"), np = S(a, "pw");
        if (np.Length < 6) throw new Exception("The new password needs at least 6 characters.");
        if (np == oldp) throw new Exception("Choose a password that is different from the old one.");
        byte[] os = (byte[])Db.Write("EXEC sitemon.usp_GetSalt @user", P("user", User)).Tables[0].Rows[0][0];
        byte[] ns = NewSalt();
        DataSet ds = Db.Write("EXEC sitemon.usp_ChangePassword @user, @oh, @ns, @nh, @app, @host", P("user", User, "oh", Pbkdf2(oldp, os), "ns", ns, "nh", Pbkdf2(np, ns), "app", AppId, "host", Host));
        DataRow r = ds.Tables[0].Rows[0];
        if (!Convert.ToBoolean(r["Ok"])) throw new Exception(Convert.ToString(r["Msg"]));
        MustChange = false;
        if (PendingRemember) RememberSave(User, np);
        return "{\"ok\":1}";
    }

    public static string Track(Dictionary<string, string> a)
    {
        if (!In) return "{\"ok\":0}";
        Log(S(a, "ev").Length > 0 ? S(a, "ev") : "page", S(a, "page"), S(a, "detail"), true);
        return "{\"ok\":1}";
    }

    public static string Feedback(Dictionary<string, string> a)
    {
        string text = S(a, "text").Trim();
        if (text.Length < 3) throw new Exception("Please write a few words.");
        Db.Write("EXEC sitemon.usp_AddFeedback @user, @app, @kind, @page, @target, @text, @ctx", P("user", User, "app", AppId, "kind", S(a, "kind") == "idea" ? "idea" : "bug", "page", S(a, "page"), "target", S(a, "target"), "text", text, "ctx", S(a, "ctx")));
        return "{\"ok\":1}";
    }

    // ------------------------------------------------------------------ per-user save file (map marks, drawings, notes, settings)
    // The username is ALWAYS the signed-in one (never taken from the request), so nobody can read or write another person's data.
    public static string UserDataGet()
    {
        if (!In) return "{\"anon\":1,\"d\":{}}";
        DataSet ds = Db.Write("EXEC sitemon.usp_UserDataGet @user", P("user", User));
        StringBuilder sb = new StringBuilder("{\"user\":" + Json.Str(User) + ",\"d\":{");
        bool first = true;
        foreach (DataRow r in ds.Tables[0].Rows)
        {
            if (!first) sb.Append(',');
            first = false;
            sb.Append(Json.Str(Convert.ToString(r["K"]))).Append(":{\"j\":").Append(Json.Str(Convert.ToString(r["Json"]))).Append(",\"r\":").Append(Convert.ToInt32(r["Rev"])).Append(",\"at\":").Append(Json.Str(Convert.ToString(r["At"]))).Append('}');
        }
        return sb.Append("}}").ToString();
    }

    public static string UserDataPut(Dictionary<string, string> a)
    {
        if (!In) return "{\"ok\":0,\"anon\":1}";
        string k = S(a, "k"), j = S(a, "j");
        if (k.Length == 0 || k.Length > 40 || !System.Text.RegularExpressions.Regex.IsMatch(k, "^[a-z0-9_]+$")) throw new Exception("bad key");
        if (j.Length > 12 * 1024 * 1024) throw new Exception("Too much data to save (limit 12 MB).");
        if (S(a, "n") != j.Length.ToString()) throw new Exception("The save arrived incomplete - nothing was changed.");
        Db.Write("EXEC sitemon.usp_UserDataPut @user, @k, @json, @host", P("user", User, "k", k, "json", j, "host", Host));
        return "{\"ok\":1}";
    }

    // ------------------------------------------------------------------ contractor PDFs (PPC_Soleh_Docs.doc)
    public static string PdfList(Dictionary<string, string> a)
    {
        string w = "f.Missing = 0 AND f.Ext = '.pdf' AND f.Category IN ('ContractorDaily', 'ContractorOther') AND f.DocDate IS NOT NULL";
        Dictionary<string, object> p = new Dictionary<string, object>();
        if (S(a, "a").Length > 0) { w += " AND f.DocDate >= @a"; p["a"] = DateTime.ParseExact(S(a, "a"), "yyyy-MM-dd", CultureInfo.InvariantCulture); }
        if (S(a, "b").Length > 0) { w += " AND f.DocDate <= @b"; p["b"] = DateTime.ParseExact(S(a, "b"), "yyyy-MM-dd", CultureInfo.InvariantCulture); }
        if (S(a, "party").Length > 0 && S(a, "party") != "All") { w += " AND f.Party = @party"; p["party"] = S(a, "party"); }
        if (S(a, "q").Length > 0) { w += " AND (f.Name LIKE @q OR f.Party LIKE @q OR f.Unit LIKE @q)"; p["q"] = "%" + S(a, "q") + "%"; }
        DataSet ds = Db.Write("SELECT TOP 2000 f.FileID id, CONVERT(varchar(10), f.DocDate, 23) d, f.Party party, f.Unit u, f.Name nm, f.SizeKB kb, f.Path path, CAST(CASE WHEN b.FileID IS NULL THEN 0 ELSE 1 END AS int) stored " +
            "FROM PPC_Soleh_Docs.doc.Files f LEFT JOIN PPC_Soleh_Docs.doc.FileBlob b ON b.FileID = f.FileID WHERE " + w + " ORDER BY f.DocDate DESC, f.Party, f.Name;" +
            "SELECT Party p, COUNT(*) n FROM PPC_Soleh_Docs.doc.Files WHERE Missing = 0 AND Ext = '.pdf' AND Category IN ('ContractorDaily', 'ContractorOther') AND Party IS NOT NULL GROUP BY Party ORDER BY 2 DESC", p);
        return Api.SetsOf(ds);
    }

    /* the bytes of one PDF: from the database, else from its share path */
    public static byte[] PdfBytes(long id, out string name)
    {
        DataSet ds = Db.Write("SELECT f.Name, f.Path, b.Content FROM PPC_Soleh_Docs.doc.Files f LEFT JOIN PPC_Soleh_Docs.doc.FileBlob b ON b.FileID = f.FileID WHERE f.FileID = @id AND f.Ext = '.pdf'", P("id", id));
        if (ds.Tables[0].Rows.Count == 0) throw new Exception("PDF not found");
        DataRow r = ds.Tables[0].Rows[0];
        name = Convert.ToString(r[0]);
        if (!(r[2] is DBNull)) return (byte[])r[2];
        string p = Convert.ToString(r[1]);
        if (File.Exists(p)) return File.ReadAllBytes(p);
        throw new Exception("This PDF is not stored in the database yet and the share is not reachable from this PC. Ask PPC to run \"Store contractor PDFs\" in the PMS MANAGER Importer.");
    }
}
