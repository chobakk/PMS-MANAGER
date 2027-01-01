// Reports to the developer's manager app: this PC's name, a device code, the app version and when it was last used; crashes without their message text; feedback the
// person writes. Never user names, project data or file names. Nothing is sent, stored or shown while Url is empty. A failure is silent: the app works the same offline.
using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Net;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Web.Script.Serialization;
using Microsoft.Win32;

class Note { public string Id, Title, Body; }
class Reply { public bool Ok, Blocked, Required; public string Error, Message = ""; public List<Note> Notes = new List<Note>(); }

static class Report
{
    // these can only send reports, never read them: safe in a public program
    public static string Url = "https://ezlmbhfqbwkiylagylrj.supabase.co/rest/v1/rpc/report", ApiKey = "sb_publishable_vIugnWSfIbBjua8WKs13rg_tmnWfXIT";      // empty Url = off
    const string App = "pms", AppKey = "pms_535ff56d97f07571c51248e9";

    public const string Privacy = "This app tells its developer the device's name, a device code, the app version and when the app was last used. If the app crashes, it sends a technical error report. Your own data is not sent.";

    public static bool On { get { return Url.Length > 0; } }
    static string Dir { get { string d = Path.Combine(U.DataDir, "report"); Directory.CreateDirectory(d); return d; } }

    /* ---- this device ---- */
    static object Reg(string key, string name)
    {
        using (RegistryKey b = RegistryKey.OpenBaseKey(RegistryHive.LocalMachine, RegistryView.Registry64)) using (RegistryKey k = b.OpenSubKey(key)) return k == null ? null : k.GetValue(name);
    }

    public static string Hash(string kind, string raw)
    {
        using (SHA256 h = SHA256.Create()) return BitConverter.ToString(h.ComputeHash(Encoding.UTF8.GetBytes("chobakk-manager:" + kind + ":" + raw))).Replace("-", "").ToLowerInvariant();
    }

    static string device;
    public static string Device
    {
        get
        {
            if (device != null) return device;
            string raw = null; try { raw = Reg(@"SOFTWARE\Microsoft\Cryptography", "MachineGuid") as string; } catch { }
            if (!string.IsNullOrEmpty(raw)) return device = Hash("windows", raw.Trim().ToLowerInvariant());
            string f = Path.Combine(Dir, "id.txt");
            if (!File.Exists(f)) File.WriteAllText(f, Guid.NewGuid().ToString());
            return device = Hash("random", File.ReadAllText(f).Trim());
        }
    }

    static string Os()
    {
        try
        {
            const string k = @"SOFTWARE\Microsoft\Windows NT\CurrentVersion";
            string n = Convert.ToString(Reg(k, "ProductName"));
            return int.Parse(Convert.ToString(Reg(k, "CurrentBuildNumber"))) >= 22000 ? n.Replace("Windows 10", "Windows 11") : n;      // Windows 11 still calls itself 10 there
        }
        catch { return "Windows"; }
    }

    /* no U+0000 and no half emoji: the server refuses both */
    public static string Cut(string s, int n) { s = (s ?? "").Replace("\0", ""); return s.Length <= n ? s : s.Substring(0, char.IsHighSurrogate(s[n - 1]) ? n - 1 : n); }

    /* ---- sending ---- */
    static Reply Send(Dictionary<string, object> body)
    {
        body["v"] = 1; body["app"] = App; body["key"] = AppKey; body["device"] = Device; body["name"] = Cut(Environment.MachineName, 80);
        body["platform"] = "windows"; body["os"] = Cut(Os(), 60); body["version"] = U.VerText; body["lang"] = "en";
        ServicePointManager.SecurityProtocol = (SecurityProtocolType)3072;      // TLS 1.2 on .NET 4
        HttpWebRequest q = (HttpWebRequest)WebRequest.Create(Url);
        q.Method = "POST"; q.ContentType = "application/json"; q.Headers["apikey"] = ApiKey; q.Timeout = q.ReadWriteTimeout = 10000;
        byte[] b = Encoding.UTF8.GetBytes(new JavaScriptSerializer().Serialize(body));
        using (Stream s = q.GetRequestStream()) s.Write(b, 0, b.Length);
        using (WebResponse w = q.GetResponse()) using (StreamReader s = new StreamReader(w.GetResponseStream(), Encoding.UTF8)) return Parse(s.ReadToEnd());
    }

    static object Get(object o, string k) { Dictionary<string, object> d = o as Dictionary<string, object>; object v; return d != null && d.TryGetValue(k, out v) ? v : null; }
    static string Text(object pair) { return (Get(pair, "en") ?? Get(pair, "fa") ?? "").ToString(); }

    public static Reply Parse(string json)
    {
        object o = new JavaScriptSerializer().DeserializeObject(json), up = Get(o, "update");
        Reply r = new Reply { Ok = true.Equals(Get(o, "ok")), Error = Get(o, "error") as string };
        if (!r.Ok) return r;
        r.Blocked = true.Equals(Get(o, "blocked")); r.Required = true.Equals(Get(up, "required")); r.Message = Text(Get(up, "message"));
        foreach (object a in Get(o, "announcements") as object[] ?? new object[0]) r.Notes.Add(new Note { Id = Convert.ToString(Get(a, "id")), Title = Text(Get(a, "title")), Body = Text(Get(a, "body")) });
        return r;
    }

    /* "open" now, then "beat" every 2 minutes; got = every good reply */
    public static void Start(Action<Reply> got)
    {
        if (!On) return;
        Thread t = new Thread(delegate ()
        {
            bool first = true, sent = false;
            while (true)
            {
                try
                {
                    Reply r = Send(new Dictionary<string, object> { { "type", first ? "open" : "beat" } });
                    first = false;
                    if (r.Ok) { Blocked = r.Blocked; got(r); if (!sent) { sent = true; Flush(); } }
                }
                catch { first = false; }
                Thread.Sleep(120000);
            }
        });
        t.IsBackground = true; t.Start();
    }

    /* ---- feedback and crashes: saved first, one file each, gone once the server has them ---- */
    static string Save(string type, int max, Dictionary<string, object> data)
    {
        string[] old = Directory.GetFiles(Dir, type + "-*.json"); Array.Sort(old);
        for (int i = 0; i <= old.Length - max; i++) File.Delete(old[i]);
        string id = Guid.NewGuid().ToString(), f = Path.Combine(Dir, type + "-" + DateTime.UtcNow.ToString("yyyyMMddHHmmssfff") + "-" + id + ".json");
        File.WriteAllText(f, new JavaScriptSerializer().Serialize(new Dictionary<string, object> { { "type", type }, { "id", id }, { "data", data } }));
        return f;
    }

    static bool SendFile(string f)
    {
        Reply r;
        try { r = Send(new JavaScriptSerializer().Deserialize<Dictionary<string, object>>(File.ReadAllText(f))); }
        catch (WebException e)
        {
            HttpWebResponse w = e.Response as HttpWebResponse;
            if (w == null || w.StatusCode != HttpStatusCode.BadRequest) throw;
            r = new Reply { Error = "bad_request" };
        }
        if (r.Ok || r.Error == "bad_request") File.Delete(f);      // refused for good: sending it again would not help
        return r.Ok;
    }

    public static void Flush()
    {
        foreach (string f in Directory.GetFiles(Dir, "*-*.json")) try { SendFile(f); } catch { }
    }

    /* true = the server has it, false = it goes with a later start; throws when it is lost */
    public static bool Feedback(string text, string contact)
    {
        string f = Save("feedback", 20, new Dictionary<string, object> { { "text", Cut(text, 4000) }, { "contact", Cut(contact, 200) } });
        bool ok = false; try { ok = SendFile(f); } catch { }
        if (!ok && !File.Exists(f)) throw new Exception("the server did not accept it.");
        return ok;
    }

    /* an exception's message can hold project data (a cell, a name, a SQL value): only the types and the stack go out */
    public static void Crash(Exception e, string where)
    {
        if (!On || e == null) return;
        StringBuilder s = new StringBuilder();
        for (Exception x = e; x != null; x = x.InnerException) s.Append(x.GetType().FullName).Append('\n').Append(x.StackTrace).Append('\n');
        try { Save("crash", 5, new Dictionary<string, object> { { "error", Cut(e.GetType().FullName, 300) }, { "stack", Cut(Clean(s.ToString()), 8000) }, { "where", where }, { "version", U.VerText } }); } catch { }      // the version that crashed: an update may come before it is sent
    }

    public static string Clean(string s)
    {
        return Regex.Replace(s, @"[A-Za-z]:\\[^\r\n:*?""<>|]*|\\\\[^\r\n:*?""<>|]+|[\w.+-]+@[\w-]+\.[\w.-]+|""[^""\r\n]*""|'[^'\r\n]*'|\u00ab[^\u00bb\r\n]*\u00bb|\u201c[^\u201d\r\n]*\u201d|\d{5,}", "*");
    }

    /* ---- remembered between starts ---- */
    static string BlockFile { get { return Path.Combine(Dir, "blocked"); } }
    public static bool Blocked
    {
        get { return On && File.Exists(BlockFile); }
        private set { try { if (value) File.WriteAllText(BlockFile, ""); else File.Delete(BlockFile); } catch { } }
    }

    /* true the first time only */
    public static bool FirstTime(Note n)
    {
        string f = Path.Combine(Dir, "seen.txt");
        try { if (File.Exists(f) && Array.IndexOf(File.ReadAllLines(f), n.Id) >= 0) return false; File.AppendAllText(f, n.Id + "\r\n"); return true; } catch { return false; }
    }
}
