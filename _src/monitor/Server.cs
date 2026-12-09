// PMS MANAGER Site Monitor - the local web server (127.0.0.1 only) that feeds the app window, the embedded UI, JSON and
// the database access. The window, start-up and self-update are in App.cs. Every query is a fixed SELECT.
using System;
using System.Collections.Generic;
using System.Data;
using System.Data.SqlClient;
using System.Diagnostics;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Net;
using System.Net.Sockets;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

static class Http
{
    static Dictionary<string, string> mime = new Dictionary<string, string> {
        { ".html", "text/html; charset=utf-8" }, { ".js", "application/javascript; charset=utf-8" }, { ".css", "text/css; charset=utf-8" },
        { ".png", "image/png" }, { ".ico", "image/x-icon" }, { ".ttf", "font/ttf" }, { ".svg", "image/svg+xml" }, { ".json", "application/json" }, { ".mjs", "application/javascript; charset=utf-8" }, { ".pdf", "application/pdf" } };

    public static void Serve(TcpClient client)
    {
        try
        {
            client.ReceiveTimeout = 30000;
            using (client)
            using (NetworkStream ns = client.GetStream())
            {
                // read the header
                MemoryStream head = new MemoryStream();
                int b, state = 0;
                while (state < 4 && (b = ns.ReadByte()) >= 0)
                {
                    head.WriteByte((byte)b);
                    if ((state % 2 == 0 && b == '\r') || (state % 2 == 1 && b == '\n')) state++; else state = b == '\r' ? 1 : 0;
                    if (head.Length > 65536) return;
                }
                string[] lines = Encoding.UTF8.GetString(head.ToArray()).Split(new string[] { "\r\n" }, StringSplitOptions.None);
                string[] rl = lines[0].Split(' ');
                if (rl.Length < 2) return;
                string method = rl[0], target = rl[1];
                Dictionary<string, string> hdr = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
                for (int i = 1; i < lines.Length; i++)
                {
                    int k = lines[i].IndexOf(':');
                    if (k > 0) hdr[lines[i].Substring(0, k).Trim()] = lines[i].Substring(k + 1).Trim();
                }
                string body = "";
                string cl;
                if (hdr.TryGetValue("Content-Length", out cl))
                {
                    int n = Math.Min(int.Parse(cl), 16 << 20);
                    byte[] buf = new byte[n];
                    int got = 0;
                    while (got < n) { int r = ns.Read(buf, got, n - got); if (r <= 0) break; got += r; }
                    body = Encoding.UTF8.GetString(buf, 0, got);
                }
                string path = target, qs = "";
                int q = target.IndexOf('?');
                if (q >= 0) { path = target.Substring(0, q); qs = target.Substring(q + 1); }
                Dictionary<string, string> args = ParseQs(qs);
                if (method == "POST") foreach (KeyValuePair<string, string> kv in ParseQs(body)) args[kv.Key] = kv.Value;

                string cookie;
                hdr.TryGetValue("Cookie", out cookie);
                bool authed = cookie != null && cookie.Contains("=" + App.Token);
                string host;
                hdr.TryGetValue("Host", out host);
                if (host != null && !host.StartsWith("127.0.0.1:") && !host.StartsWith("localhost:")) { Send(ns, 403, "text/plain", Encoding.UTF8.GetBytes("no"), null, false); return; }

                if (path == "/" && args.ContainsKey("k"))
                {
                    if (args["k"] == App.Token)
                    {
                        string h = "HTTP/1.1 302 Found\r\nLocation: /\r\nSet-Cookie: k" + App.Port + "=" + App.Token + "; Path=/; HttpOnly; SameSite=Strict\r\nContent-Length: 0\r\nConnection: close\r\n\r\n";
                        byte[] hb = Encoding.ASCII.GetBytes(h);
                        ns.Write(hb, 0, hb.Length);
                        return;
                    }
                }
                if (path.StartsWith("/api/"))
                {
                    if (!authed) { Send(ns, 401, "application/json", Encoding.UTF8.GetBytes("{\"error\":\"not allowed\"}"), null, false); return; }
                    App.Ping();
                    string json;
                    int code = 200;
                    try { json = Api.Handle(path.Substring(5), args); }
                    catch (NeedLogin e)
                    {
                        code = 401;
                        json = "{\"error\":" + Json.Str(e.Message) + ",\"login\":1}";
                    }
                    catch (Exception e)
                    {
                        code = 500;
                        json = "{\"error\":" + Json.Str(e is SqlException ? Db.Friendly((SqlException)e) : e.Message) + "}";
                    }
                    bool gz = hdr.ContainsKey("Accept-Encoding") && hdr["Accept-Encoding"].Contains("gzip") && json.Length > 4000;
                    Send(ns, code, "application/json; charset=utf-8", Encoding.UTF8.GetBytes(json), "no-store", gz);
                    return;
                }
                if (path == "/file/pdf")
                {
                    // a contractor's PDF, shown by the window's own PDF viewer
                    if (!authed || !Auth.In || Auth.MustChange) { Send(ns, 401, "text/plain", Encoding.UTF8.GetBytes("sign in first"), null, false); return; }
                    try
                    {
                        string nm;
                        long fid = long.Parse(args.ContainsKey("id") ? args["id"] : "0");
                        byte[] pdf = Auth.PdfBytes(fid, out nm);
                        Auth.Log("action", "pdf", "opened PDF " + nm, true);
                        string h = "HTTP/1.1 200 OK\r\nContent-Type: application/pdf\r\nContent-Length: " + pdf.Length + "\r\nContent-Disposition: inline; filename=\"report.pdf\"\r\nCache-Control: no-store\r\nConnection: close\r\n\r\n";
                        byte[] hb = Encoding.ASCII.GetBytes(h);
                        ns.Write(hb, 0, hb.Length);
                        ns.Write(pdf, 0, pdf.Length);
                    }
                    catch (Exception ex) { Send(ns, 404, "text/html; charset=utf-8", Encoding.UTF8.GetBytes("<meta charset=utf-8><body style='font:16px Segoe UI;padding:30px'>" + WebUtility.HtmlEncode(ex.Message)), null, false); }
                    return;
                }
                if (path == "/") path = "/index.html";
                if (path == "/favicon.ico") path = "/img/app.ico";
                if (path == "/model3d.json" || path == "/model3d.bin")   // tag list + overview boxes: the database copy wins over the one in the exe
                {
                    string gz = M3dGz(path.Substring(1));
                    if (gz != null) { SendGzFile(ns, path.EndsWith(".json") ? "application/json" : "application/octet-stream", gz, "no-cache"); return; }
                }
                if (path.StartsWith("/m3ddata/"))          // detailed 3D model files (one per unit) live outside the exe
                {
                    string nm = Path.GetFileName(path);
                    string gz = M3dGz(nm);                             // the database is the master copy (cached + checksum-verified in the data folder)
                    if (gz != null) { SendGzFile(ns, "application/octet-stream", gz, "max-age=600"); return; }
                    string[] dirs = M3dDirs();
                    foreach (string d in dirs)
                    {
                        string f = Path.Combine(d, nm);
                        if (nm.Length > 0 && File.Exists(f))
                        {
                            byte[] big = File.ReadAllBytes(f);
                            Send(ns, 200, "application/octet-stream", big, "max-age=600", false);
                            return;
                        }
                    }
                    Send(ns, 404, "text/plain", Encoding.UTF8.GetBytes("Looked in: " + string.Join(" | ", dirs)), null, false);
                    return;
                }
                byte[] data = Res.Get(path.TrimStart('/'));
                if (data == null) { Send(ns, 404, "text/plain", Encoding.UTF8.GetBytes("not found"), null, false); return; }
                string ext = Path.GetExtension(path).ToLowerInvariant();
                string ct;
                if (!mime.TryGetValue(ext, out ct)) ct = "application/octet-stream";
                if (path == "/index.html" && !authed) { data = Encoding.UTF8.GetBytes("<!doctype html><meta charset=utf-8><title>PMS MANAGER Site Monitor</title><body style='font:16px Segoe UI;padding:40px'>Please start <b>PMS MANAGER Site Monitor.exe</b> again."); }
                Send(ns, 200, ct, data, (ext == ".html" || ext == ".js" || ext == ".mjs" || ext == ".css") ? "no-store" : "max-age=3600", ext == ".html" || ext == ".js" || ext == ".mjs" || ext == ".css");
            }
        }
        catch { }
    }

    static Dictionary<string, string> ParseQs(string qs)
    {
        Dictionary<string, string> d = new Dictionary<string, string>();
        foreach (string part in qs.Split('&'))
        {
            if (part.Length == 0) continue;
            int e = part.IndexOf('=');
            string k = Uri.UnescapeDataString((e < 0 ? part : part.Substring(0, e)).Replace('+', ' '));
            string v = e < 0 ? "" : Uri.UnescapeDataString(part.Substring(e + 1).Replace('+', ' '));
            d[k] = v;
        }
        return d;
    }



    // sitemon.Model3D (name, sha) + sitemon.Blob (gzip, as COMPRESS() stored it): fetched still zipped (5-6x less over the LAN than
    // DECOMPRESS on the server), kept as <data>\model3d\<name>.gz + .sha, re-downloaded only when the database has a newer file,
    // and sent to the window as Content-Encoding: gzip (WebView2 unzips it)
    static readonly Dictionary<string, object> m3dLocks = new Dictionary<string, object>();
    static string M3dGz(string nm)
    {
        try
        {
            if (nm.Length == 0 || nm.IndexOfAny(new[] { '/', (char)92 }) >= 0) return null;
            DataSet h = Db.Run("SELECT Sha256 FROM sitemon.Model3D WHERE Name = @n", new Dictionary<string, object> { { "n", nm } }, 20);
            if (h.Tables[0].Rows.Count == 0) return null;
            string sha = Convert.ToString(h.Tables[0].Rows[0][0]).Trim();
            string dir = Path.Combine(App.DataDir, "model3d"); Directory.CreateDirectory(dir);
            string f = Path.Combine(dir, nm + ".gz"), fs = f + ".sha";
            object lk; lock (m3dLocks) { if (!m3dLocks.TryGetValue(nm, out lk)) m3dLocks[nm] = lk = new object(); }
            lock (lk)                                  // a second request for the same file waits for the first download
            {
                if (File.Exists(f) && File.Exists(fs) && File.ReadAllText(fs).Trim().Equals(sha, StringComparison.OrdinalIgnoreCase)) return f;
                DataSet ds = Db.Run("SELECT Content FROM sitemon.Blob WHERE Sha256 = @h", new Dictionary<string, object> { { "h", sha } }, 900);
                byte[] gz = ds.Tables[0].Rows.Count > 0 ? ds.Tables[0].Rows[0][0] as byte[] : null;
                if (gz == null) return null;
                string got;
                using (SHA256 sh = SHA256.Create()) using (GZipStream g = new GZipStream(new MemoryStream(gz), CompressionMode.Decompress)) got = BitConverter.ToString(sh.ComputeHash(g)).Replace("-", "");
                if (!got.Equals(sha, StringComparison.OrdinalIgnoreCase)) return null;
                if (File.Exists(fs)) File.Delete(fs);
                File.WriteAllBytes(f + ".tmp", gz); if (File.Exists(f)) File.Delete(f); File.Move(f + ".tmp", f); File.WriteAllText(fs, sha);
                try { string raw = Path.Combine(dir, nm); if (File.Exists(raw)) File.Delete(raw); if (File.Exists(raw + ".sha")) File.Delete(raw + ".sha"); } catch { }   // the old unzipped cache
                return f;
            }
        }
        catch { return null; }
    }

    static void SendGzFile(Stream s, string ct, string f, string cache)    // a file that is already gzip: streamed from disk
    {
        using (FileStream fi = File.OpenRead(f))
        {
            byte[] hb = Encoding.ASCII.GetBytes("HTTP/1.1 200 OK\r\nContent-Type: " + ct + "\r\nContent-Length: " + fi.Length + "\r\nContent-Encoding: gzip\r\nCache-Control: " + cache +
                                                "\r\nX-Content-Type-Options: nosniff\r\nConnection: close\r\n\r\n");
            s.Write(hb, 0, hb.Length);
            fi.CopyTo(s, 1 << 20);
        }
    }

    // folders searched for the detailed 3D model files: m3d_path.txt (first line) in the data folder, <data folder>\model3d, <exe folder>\model3d
    static string[] M3dDirs()
    {
        var l = new System.Collections.Generic.List<string>();
        try { string c = Path.Combine(App.DataDir, "m3d_path.txt"); if (File.Exists(c)) { string t = File.ReadAllText(c).Trim().Split('\n')[0].Trim(); if (t.Length > 0) l.Add(t); } } catch { }
        l.Add(Path.Combine(App.DataDir, "model3d"));
        try { l.Add(Path.Combine(Path.GetDirectoryName(System.Reflection.Assembly.GetExecutingAssembly().Location), "model3d")); } catch { }
        return l.ToArray();
    }

    static void Send(Stream s, int code, string ct, byte[] data, string cache, bool gzip)
    {
        if (gzip)
        {
            MemoryStream ms = new MemoryStream();
            using (GZipStream g = new GZipStream(ms, CompressionMode.Compress, true)) g.Write(data, 0, data.Length);
            data = ms.ToArray();
        }
        string reason = code == 200 ? "OK" : code == 404 ? "Not Found" : code == 401 ? "Unauthorized" : "Error";
        string h = "HTTP/1.1 " + code + " " + reason + "\r\nContent-Type: " + ct + "\r\nContent-Length: " + data.Length + "\r\n" +
                   (gzip ? "Content-Encoding: gzip\r\n" : "") + (cache != null ? "Cache-Control: " + cache + "\r\n" : "") +
                   "X-Content-Type-Options: nosniff\r\nConnection: close\r\n\r\n";
        byte[] hb = Encoding.ASCII.GetBytes(h);
        s.Write(hb, 0, hb.Length);
        s.Write(data, 0, data.Length);
    }
}

static class Res
{
    static Dictionary<string, byte[]> cache = new Dictionary<string, byte[]>();
    public static byte[] Get(string name)
    {
        name = name.Replace('\\', '/');
        if (name.Contains("..")) return null;
        string devDir = Environment.GetEnvironmentVariable("PPCVIEW_WEB");   // development: files from disk first
        if (devDir != null && File.Exists(Path.Combine(devDir, name))) return File.ReadAllBytes(Path.Combine(devDir, name));
        lock (cache)
        {
            byte[] b;
            if (cache.TryGetValue(name, out b)) return b;
            Stream s = Assembly.GetExecutingAssembly().GetManifestResourceStream("web/" + name);
            if (s == null)
            {
                // development: serve from the src\web folder next to the exe if it exists (PPCVIEW_WEB)
                string dev = Environment.GetEnvironmentVariable("PPCVIEW_WEB");
                if (dev != null && File.Exists(Path.Combine(dev, name))) return File.ReadAllBytes(Path.Combine(dev, name));
                return null;
            }
            using (s) { MemoryStream ms = new MemoryStream(); s.CopyTo(ms); b = ms.ToArray(); }
            if (Environment.GetEnvironmentVariable("PPCVIEW_WEB") == null) cache[name] = b;
            return b;
        }
    }
}

// ------------------------------------------------------------------ JSON writer
static class Json
{
    public static string Str(string s)
    {
        if (s == null) return "null";
        StringBuilder sb = new StringBuilder(s.Length + 2);
        sb.Append('"');
        foreach (char c in s)
        {
            switch (c)
            {
                case '"': sb.Append("\\\""); break;
                case '\\': sb.Append("\\\\"); break;
                case '\n': sb.Append("\\n"); break;
                case '\r': sb.Append("\\r"); break;
                case '\t': sb.Append("\\t"); break;
                default:
                    if (c < 32 || c == (char)0x2028 || c == (char)0x2029 || c == '<') sb.Append("\\u").Append(((int)c).ToString("x4"));
                    else sb.Append(c);
                    break;
            }
        }
        sb.Append('"');
        return sb.ToString();
    }

    public static string Val(object v)
    {
        if (v == null || v is DBNull) return "null";
        if (v is string) return Str((string)v);
        if (v is bool) return (bool)v ? "1" : "0";
        if (v is DateTime)
        {
            DateTime d = (DateTime)v;
            return Str(d.TimeOfDay.Ticks == 0 ? d.ToString("yyyy-MM-dd") : d.ToString("yyyy-MM-dd HH:mm:ss"));
        }
        if (v is double)
        {
            double d = (double)v;
            if (double.IsNaN(d) || double.IsInfinity(d)) return "null";
            return d.ToString("R", CultureInfo.InvariantCulture);
        }
        if (v is float)
        {
            float f = (float)v;
            if (float.IsNaN(f) || float.IsInfinity(f)) return "null";
            return ((double)f).ToString("R", CultureInfo.InvariantCulture);
        }
        if (v is decimal) return ((decimal)v).ToString(CultureInfo.InvariantCulture);
        if (v is int || v is long || v is short || v is byte) return Convert.ToString(v, CultureInfo.InvariantCulture);
        if (v is Guid) return Str(v.ToString());
        if (v is byte[]) return "null";
        return Str(Convert.ToString(v, CultureInfo.InvariantCulture));
    }

    public static string Table(DataTable t)
    {
        StringBuilder sb = new StringBuilder();
        sb.Append("{\"cols\":[");
        for (int i = 0; i < t.Columns.Count; i++) { if (i > 0) sb.Append(','); sb.Append(Str(t.Columns[i].ColumnName)); }
        sb.Append("],\"rows\":[");
        bool first = true;
        foreach (DataRow r in t.Rows)
        {
            if (!first) sb.Append(',');
            first = false;
            sb.Append('[');
            for (int i = 0; i < t.Columns.Count; i++) { if (i > 0) sb.Append(','); sb.Append(Val(r[i])); }
            sb.Append(']');
        }
        sb.Append("]}");
        return sb.ToString();
    }
}

// ------------------------------------------------------------------ database
static class Db
{
    public static string Server = Environment.GetEnvironmentVariable("PMS_SERVER") ?? @".\SQLEXPRESS";
    public static string Database = Environment.GetEnvironmentVariable("PPC_DB") ?? "PPC_Soleh";      // the window passes its database (PPC_Soleh, or PPC_Soleh_Demo for the demo)
    public static string Auth = "windows", User = "", Pw = "";
    public static string LastError = "";
    public static string[] Alternates = { };
    static string File_ { get { return Path.Combine(App.DataDir, "connection.txt"); } }

    public static void Load()
    {
        try
        {
            foreach (string line in File.ReadAllLines(File_))
            {
                int e = line.IndexOf('=');
                if (e < 0) continue;
                string k = line.Substring(0, e), v = line.Substring(e + 1);
                if (k == "server") Server = v;
                else if (k == "database") Database = v;
                else if (k == "auth") Auth = v;
                else if (k == "user") User = v;
                else if (k == "pw")
                {
                    try { Pw = Encoding.UTF8.GetString(ProtectedData.Unprotect(Convert.FromBase64String(v), null, DataProtectionScope.CurrentUser)); } catch { Pw = ""; }
                }
            }
        }
        catch { }
    }

    public static void Save()
    {
        string pw = "";
        if (Pw.Length > 0) pw = Convert.ToBase64String(ProtectedData.Protect(Encoding.UTF8.GetBytes(Pw), null, DataProtectionScope.CurrentUser));
        File.WriteAllLines(File_, new string[] { "server=" + Server, "database=" + Database, "auth=" + Auth, "user=" + User, "pw=" + pw });
    }

    public static string ConnStr(string server, string db, int timeout) { return ConnStr(server, db, timeout, false); }
    public static string ConnStr(string server, string db, int timeout, bool write)
    {
        SqlConnectionStringBuilder b = new SqlConnectionStringBuilder();
        b.DataSource = server;
        b.InitialCatalog = db;
        b.ConnectTimeout = Math.Max(timeout, 60);      // the first sign-in of a new program can take 20-50 s on a busy PC (secure handshake); 15 s gave "Cannot reach"
        b.ApplicationName = write ? "PMS MANAGER Site Monitor (accounts / log)" : "PMS MANAGER Site Monitor (read only)";
        b.Encrypt = false;
        b.TrustServerCertificate = true;
        if (!write) b.ApplicationIntent = ApplicationIntent.ReadOnly;
        if (Auth == "sql") { b.UserID = User; b.Password = Pw; }
        else b.IntegratedSecurity = true;
        return b.ConnectionString;
    }

    static bool tested = false;
    static readonly object testLock = new object();

    // The Windows login of the person comes first. On a PC whose Windows account has no rights on the database, the read-only SQL login that was
    // compiled into this .exe (conn.dat; it can only read what this app shows and run its own sign-in procedures) is used instead: nothing to type.
    static string embUser = "", embPw = "";
    static void LoadEmbedded()
    {
        try
        {
            byte[] b = App.Raw("conn.dat");
            if (b == null) return;
            foreach (string line in Encoding.UTF8.GetString(b).Split(new char[] { (char)10 }))
            {
                string t = line.Trim(new char[] { (char)13, ' ', (char)65279 });
                int e = t.IndexOf('=');
                if (e < 0) continue;
                string k = t.Substring(0, e), v = t.Substring(e + 1);
                if (k == "user") embUser = v; else if (k == "password") embPw = v;
            }
        }
        catch { }
    }

    static bool TryServers()
    {
        List<string> list = new List<string>();
        list.Add(Server);
        foreach (string a in Alternates) if (!list.Contains(a)) list.Add(a);
        foreach (string s in list)
        {
            try
            {
                using (SqlConnection c = new SqlConnection(ConnStr(s, Database, 6)))
                {
                    c.Open();
                    Server = s;
                    tested = true;
                    LastError = "";
                    return true;
                }
            }
            catch (Exception e) { LastError = e.Message; }
        }
        return false;
    }

    // first use: find an address of the server that answers (saved one first, then the known alternates)
    static void EnsureServer()
    {
        lock (testLock)
        {
            if (tested) return;
            if (embUser.Length == 0 && embPw.Length == 0) LoadEmbedded();
            bool force = Environment.GetEnvironmentVariable("SITEMON_FORCE_SQL") == "1";      // testing: skip the Windows login
            if (!force && TryServers()) return;
            if (embUser.Length > 0 && Auth != "sql")
            {
                string a = Auth, u = User, p = Pw;
                Auth = "sql"; User = embUser; Pw = embPw;
                if (TryServers()) return;
                Auth = a; User = u; Pw = p;
            }
        }
    }

    public static void Reset() { lock (testLock) { tested = false; SqlConnection.ClearAllPools(); } }

    public static DataSet Run(string sql, Dictionary<string, object> prms, int timeout)
    {
        EnsureServer();
        DataSet ds = new DataSet();
        using (SqlConnection c = new SqlConnection(ConnStr(Server, Database, 15)))
        {
            c.Open();
            using (SqlCommand cmd = c.CreateCommand())
            {
                // read-only by construction: every statement is a fixed SELECT from Api; the session is also put in
                // a transaction that is always rolled back, so nothing can ever be changed
                SqlTransaction tx = c.BeginTransaction(IsolationLevel.ReadCommitted);
                cmd.Transaction = tx;
                cmd.CommandTimeout = timeout;
                cmd.CommandText = sql;
                if (prms != null)
                    foreach (KeyValuePair<string, object> kv in prms)
                    {
                        SqlParameter p = cmd.Parameters.AddWithValue("@" + kv.Key, kv.Value ?? DBNull.Value);
                        if (kv.Value is string) { p.SqlDbType = SqlDbType.NVarChar; p.Size = 400; }
                    }
                using (SqlDataAdapter da = new SqlDataAdapter(cmd)) da.Fill(ds);
                tx.Rollback();
            }
        }
        return ds;
    }

    /* the only writing path of the app: accounts, access log, feedback (schema sitemon) and the PDF reads of Auth.cs.
       Statements are fixed texts in Auth.cs; the data travels as parameters. */
    public static DataSet Write(string sql, Dictionary<string, object> prms)
    {
        EnsureServer();
        DataSet ds = new DataSet();
        using (SqlConnection c = new SqlConnection(ConnStr(Server, Database, 15, true)))
        {
            c.Open();
            using (SqlCommand cmd = c.CreateCommand())
            {
                cmd.CommandTimeout = 120;
                cmd.CommandText = sql;
                if (prms != null)
                    foreach (KeyValuePair<string, object> kv in prms)
                    {
                        SqlParameter p = cmd.Parameters.AddWithValue("@" + kv.Key, kv.Value ?? DBNull.Value);
                        if (kv.Value is string) { p.SqlDbType = SqlDbType.NVarChar; p.Size = ((string)kv.Value).Length > 4000 ? -1 : 4000; }
                        else if (kv.Value is byte[]) p.SqlDbType = SqlDbType.VarBinary;
                    }
                using (SqlDataAdapter da = new SqlDataAdapter(cmd)) da.Fill(ds);
            }
        }
        return ds;
    }

    static int accountsKnown = -1;
    public static bool AccountsExist()
    {
        if (accountsKnown == 1) return true;
        try
        {
            DataSet ds = Write("SELECT CASE WHEN OBJECT_ID('sitemon.vAccountCount') IS NOT NULL AND EXISTS (SELECT 1 FROM sitemon.vAccountCount WHERE N > 0) THEN 1 ELSE 0 END", null);
            accountsKnown = Convert.ToInt32(ds.Tables[0].Rows[0][0]);
            return accountsKnown == 1;
        }
        catch { return true; }        // cannot ask: stay closed (a sign-in is required)
    }

    public static string Friendly(SqlException e)
    {
        string m = e.Message;
        if (m.Contains("network-related") || m.Contains("server was not found") || m.Contains("timeout") || m.Contains("Timeout"))
            return "Cannot reach the PPC database server (" + Server + "). Check the network / VPN, or set the server address in Settings. [" + m.Split('\n')[0] + "]";
        if (m.Contains("Login failed")) return "The database refused your Windows login. Ask PPC for read access, or use a SQL login in Settings. [" + m.Split('\n')[0] + "]";
        return m;
    }
}
