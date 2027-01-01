// Update.cs and Report.cs against a server of its own on 127.0.0.1: no GitHub, no real reports, no database. Exit code = number of failures.
// csc -target:exe -out:%TEMP%\t\Test.exe -r:System.Web.Extensions.dll -r:System.Windows.Forms.dll host\test\Test.cs host\Update.cs host\Report.cs   (test.yml runs it)
using System;
using System.CodeDom.Compiler;
using System.Collections.Generic;
using System.IO;
using System.Net;
using System.Security.Cryptography;
using System.Text;
using System.Threading;

[assembly: System.Reflection.AssemblyVersion("1.0.0.0")]
static class BuildInfo { public static readonly string Repo = "test/test"; }
static class U { public const string Name = "test"; public static string DataDir, VerText = "1.0.0"; }

static class Test
{
    static int fails;
    static void Ok(bool ok, string what) { Console.WriteLine((ok ? "ok    " : "FAIL  ") + what); if (!ok) fails++; }
    static bool Throws(Action a) { try { a(); return false; } catch (Exception e) { Console.WriteLine("      (" + e.Message + ")"); return true; } }

    /* a little program of a given version: --check ends with <code>, --updated leaves a file */
    static byte[] App(string dir, string ver, int code)
    {
        string f = Path.Combine(dir, "make" + ver + ".exe");
        CompilerParameters p = new CompilerParameters { GenerateExecutable = true, OutputAssembly = f };
        CompilerResults r = CodeDomProvider.CreateProvider("CSharp").CompileAssemblyFromSource(p,
            "[assembly: System.Reflection.AssemblyVersion(\"" + ver + ".0\")] class P { static int Main(string[] a) { if (a[0] == \"--updated\") System.IO.File.WriteAllText(\"started.txt\", \"" + ver + "\"); return a[0] == \"--check\" ? " + code + " : 0; } }");
        if (r.Errors.HasErrors) throw new Exception(r.Errors[0].ToString());
        return File.ReadAllBytes(f);
    }

    static int Main()
    {
        string dir = Path.Combine(Path.GetTempPath(), "pmstest_" + Guid.NewGuid().ToString("N")); Directory.CreateDirectory(dir);
        string app = Path.Combine(dir, "app"); Directory.CreateDirectory(app);
        U.DataDir = Path.Combine(dir, "data");

        string latest = "{}", reply = "{\"ok\":true,\"blocked\":false,\"update\":null,\"announcements\":[]}"; byte[] file = null; int downloads = 0, status = 200; List<string> posts = new List<string>();
        HttpListener web = new HttpListener(); string root = "http://127.0.0.1:48977/"; web.Prefixes.Add(root); web.Start();
        new Thread(delegate ()
        {
            while (true)
            {
                HttpListenerContext c = web.GetContext(); byte[] b;
                if (c.Request.HttpMethod == "POST") { string s = new StreamReader(c.Request.InputStream, Encoding.UTF8).ReadToEnd(); lock (posts) posts.Add(c.Request.Headers["apikey"] + " " + s); b = Encoding.UTF8.GetBytes(reply); c.Response.StatusCode = status; }
                else if (c.Request.Url.AbsolutePath == "/latest") b = Encoding.UTF8.GetBytes(latest);
                else { downloads++; b = file; }
                c.Response.OutputStream.Write(b, 0, b.Length); c.Response.Close();
            }
        }) { IsBackground = true }.Start();

        /* ---- update ---- */
        Updater.Api = root + "latest"; Updater.Exe = Path.Combine(app, "app.exe");
        byte[] v1 = App(dir, "1.0.0", 0), v2 = App(dir, "1.2.3", 0), v3 = App(dir, "1.2.4", 1), v4 = App(dir, "1.2.5", 0);
        File.WriteAllBytes(Updater.Exe, v1);
        Func<string, byte[], string> rel = (tag, b) => "{\"tag_name\":\"v" + tag + "\",\"assets\":[{\"name\":\"x.exe\",\"uploader\":{\"id\":1},\"size\":1,\"digest\":\"sha256:" +
            BitConverter.ToString(SHA256.Create().ComputeHash(b)).Replace("-", "").ToLowerInvariant() + "\",\"browser_download_url\":\"" + root + "x.exe\"}]}";

        latest = rel("1.0.0", v1); file = v1;
        Ok(!Updater.Download(false) && downloads == 0, "same version: nothing is downloaded");
        latest = rel("1.2.3", v2); file = v1;
        Ok(Throws(() => Updater.Download(false)) && Updater.Staged == null && !File.Exists(Updater.Exe + ".part"), "wrong checksum refused, nothing left behind");
        latest = rel("9.9.9", v2); file = v2;
        Ok(Throws(() => Updater.Download(false)) && Updater.Staged == null, "a file of another version than its release refused");
        latest = rel("1.2.3", v2);
        Ok(Updater.Download(false) && Updater.Staged == new Version(1, 2, 3), "newer version downloaded and waiting");
        int n = downloads; Ok(Updater.Download(false) && downloads == n, "not downloaded twice");
        Ok(Updater.InstallStaged(), "the next start installs it");
        for (int i = 0; i < 50 && !File.Exists("started.txt") && !File.Exists(Path.Combine(app, "started.txt")); i++) Thread.Sleep(100);
        Ok(File.Exists(Path.Combine(app, "started.txt")) && File.ReadAllBytes(Updater.Exe).Length == v2.Length && Updater.Staged == null, "the new version runs in its place");
        latest = rel("1.2.4", v3); file = v3;
        Ok(Updater.Download(false) && !Updater.InstallStaged() && System.Reflection.AssemblyName.GetAssemblyName(Updater.Exe).Version.Build == 3, "a version that does not run here is taken back");
        n = downloads; Ok(!Updater.Download(false) && downloads == n && Updater.Staged == null, "and not tried again by itself");
        Ok(Throws(Updater.Install) && File.Exists(Updater.Exe) && File.Exists(Updater.Exe + ".bad"), "nothing downloaded: nothing is swapped");
        latest = rel("1.2.5", v4); file = v4;
        Ok(Updater.Download(false) && Updater.InstallStaged(), "a later version is");
        latest = "{\"message\":\"rate limit\"}"; Ok(Throws(() => Updater.Download(false)), "GitHub refusing = an error the caller can show");

        /* ---- reports ---- */
        Report.Url = "";      // never the real address
        Ok(Report.Hash("windows", "4c4c4544-0042-3510-8056-b4c04f4d3132") == "51b9b45bad1766ecfda704a6d084377a580f02fc1daf128109fff6f26271592c", "device code as in the contract");
        Exception x = null; try { try { int.Parse("secret@x.com"); } catch (Exception e) { throw new InvalidOperationException("cell of 'Ali' 123456", e); } } catch (Exception e) { x = e; }
        Report.Crash(x, "window"); Report.Start(delegate { Ok(false, "off means off"); });
        Ok(!Directory.Exists(Path.Combine(U.DataDir, "report")) && posts.Count == 0 && !Report.Blocked, "no address: nothing stored, nothing sent");

        Report.Url = root + "r"; Report.ApiKey = "pub";
        for (int i = 0; i < 7; i++) { Report.Crash(x, "window"); Thread.Sleep(3); }
        Ok(Directory.GetFiles(Path.Combine(U.DataDir, "report"), "crash-*").Length == 5, "at most 5 crashes wait");
        reply = "{\"ok\":false,\"error\":\"busy\"}";
        status = 400; Ok(Throws(() => Report.Feedback("x", "")) && Directory.GetFiles(Path.Combine(U.DataDir, "report"), "feedback-*").Length == 0, "HTTP 400: not kept, and the person is told");
        status = 500; Ok(!Report.Feedback("x", "") && Directory.GetFiles(Path.Combine(U.DataDir, "report"), "feedback-*").Length == 1, "HTTP 500: kept for later");
        status = 200; File.Delete(Directory.GetFiles(Path.Combine(U.DataDir, "report"), "feedback-*")[0]); lock (posts) posts.Clear();
        Ok(Report.Cut("a\0b\ud83d\ude00", 3) == "ab" && Report.Cut("ab\ud83d\ude00", 4).Length == 4, "no zero character, no half emoji");
        Ok(!Report.Feedback("salam \u0633\u0644\u0627\u0645", "me"), "feedback the server did not take waits");
        Ok(posts[0].StartsWith("pub {") && posts[0].Contains("\"app\":\"pms\"") && posts[0].Contains("\"type\":\"feedback\"") && posts[0].Contains("\"contact\":\"me\""), "the request has the contract's fields");
        reply = "{\"ok\":true,\"blocked\":true,\"more\":1,\"update\":{\"latest\":null,\"required\":true,\"message\":{\"fa\":\"F\"}},\"announcements\":[{\"id\":12,\"title\":{\"en\":\"T\"},\"body\":{\"en\":\"B\",\"fa\":\"F\"}}]}";
        Reply got = null; Report.Start(r => got = r);
        for (int i = 0; i < 100 && Directory.GetFiles(Path.Combine(U.DataDir, "report"), "*-*.json").Length > 0; i++) Thread.Sleep(100);
        lock (posts)
        {
            Ok(posts.Count == 8 && posts[1].Contains("\"type\":\"open\""), "first open, then what waited: " + posts.Count);
            string all = string.Join("\n", posts.ToArray());
            Ok(all.Contains("InvalidOperationException") && all.Contains("FormatException") && !all.Contains("Ali") && !all.Contains("secret") && all.Contains("\"data\":{\"error\"") && all.Contains("\"where\":\"window\",\"version\":\"1.0.0\""), "a crash has the error types, never the message");
        }
        Ok(got != null && got.Required && got.Message == "F" && got.Notes.Count == 1 && got.Notes[0].Title == "T" && got.Notes[0].Body == "B", "reply read, the other language when one is missing");
        Ok(Report.FirstTime(got.Notes[0]) && !Report.FirstTime(got.Notes[0]), "an announcement shows once");
        Ok(Report.Blocked, "a block is remembered");
        Ok(!Report.Parse("{\"ok\":false,\"blocked\":true}").Blocked, "a refused report blocks nobody");
        Ok(Report.Clean("at A.B() in D:\\x y\\Ali.cs:line 12 a@b.com \"q\" 'r' 12345 1234") == "at A.B() in *:line 12 * * * * 1234", Report.Clean("at A.B() in D:\\x y\\Ali.cs:line 12 a@b.com \"q\" 'r' 12345 1234"));

        try { Directory.Delete(dir, true); } catch { }
        Console.WriteLine(fails + " failed"); return fails;
    }
}
