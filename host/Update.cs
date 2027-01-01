// Self-update from GitHub releases. BuildInfo.Repo ("owner/name") is set by the GitHub build (build.ps1 writes build_info.cs);
// a local build has no repo and never updates. Every time the window opens: ask GitHub for the latest release and download a newer one next to
// this exe in the background (any failure = carry on). It goes in at the next start, or now with the "Update ready" button
// (a running exe can be renamed, so the files are swapped and the app restarts).
using System;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Reflection;
using System.Security.Cryptography;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;

static class Updater
{
    public const string CheckerVersion = "2.0";      // raise when the way of updating changes
    public static string Api = "https://api.github.com/repos/" + BuildInfo.Repo + "/releases/latest";      // the test points it at its own server
    public static string Exe = Application.ExecutablePath;
    static string New { get { return Exe + ".new"; } }      // downloaded and checked, waits for the next start
    static string Bad { get { return Exe + ".bad"; } }      // did not run on this PC: not tried again by itself

    class Rel { public Version V; public string Url, Sha; }

    static bool Off { get { return BuildInfo.Repo.Length == 0 || Environment.GetEnvironmentVariable("PMS_NO_UPDATE") == "1"; } }

    static Version Three(Version v) { return new Version(v.Major, v.Minor, Math.Max(v.Build, 0)); }
    static Version Have { get { return Three(Assembly.GetExecutingAssembly().GetName().Version); } }
    static Version Of(string file) { try { return Three(AssemblyName.GetAssemblyName(file).Version); } catch { return null; } }

    /* the version that waits for a restart, or null */
    public static Version Staged { get { Version v = Of(New); return v != null && v > Have ? v : null; } }

    /* at start: a version downloaded earlier goes in now. true = it was started, this copy must exit */
    public static bool InstallStaged()
    {
        try { File.Delete(Exe + ".old"); } catch { }      // left by the last update
        if (Off) return false;
        if (Staged == null) { try { File.Delete(New); } catch { } return false; }
        try { Install(); return true; } catch { return false; }      // this version opens as always
    }

    /* when the window is open: one check and download; ready() is called when a newer version waits for a restart */
    public static void Background(Action ready)
    {
        if (Off) return;
        Thread t = new Thread(delegate () { try { if (Download(false)) ready(); } catch { } });      // offline, GitHub blocked, folder read-only: the next start tries again
        t.IsBackground = true; t.Start();
    }

    /* true = a newer version is here and checked; false = this is the newest; throws when it cannot be had */
    public static bool Download(bool again)
    {
        Rel r = Latest();
        if (r.V <= Have) return false;
        if (again) File.Delete(Bad); else if (Of(Bad) == r.V) return false;
        if (Of(New) != r.V) Fetch(r);
        return true;
    }

    static Rel Latest()
    {
        ServicePointManager.SecurityProtocol = (SecurityProtocolType)3072;      // TLS 1.2 on .NET 4
        HttpWebRequest q = (HttpWebRequest)WebRequest.Create(Api);
        q.UserAgent = "PMS-MANAGER"; q.Accept = "application/vnd.github+json"; q.Timeout = q.ReadWriteTimeout = 15000;
        string json; using (WebResponse w = q.GetResponse()) using (StreamReader s = new StreamReader(w.GetResponseStream())) json = s.ReadToEnd();
        Match tag = Regex.Match(json, "\"tag_name\"\\s*:\\s*\"v?([0-9.]+)\""), exe = Regex.Match(json, "\"digest\"\\s*:\\s*\"sha256:([0-9a-f]{64})\"[^{}]*?\"browser_download_url\"\\s*:\\s*\"([^\"]+\\.exe)\"");
        Version v;
        if (!Version.TryParse(tag.Groups[1].Value, out v) || !exe.Success) throw new Exception("the latest release has no program file with a checksum");
        return new Rel { V = Three(v), Sha = exe.Groups[1].Value, Url = exe.Groups[2].Value };
    }

    static void Fetch(Rel r)
    {
        string part = Exe + ".part";
        FileStream f;
        try { f = new FileStream(part, FileMode.Create, FileAccess.ReadWrite, FileShare.None); }
        catch (IOException) { throw new Exception("the update is already being downloaded, or the folder of PMS MANAGER cannot be written to. Try again in a few minutes."); }
        try
        {
            using (f)
            {
                HttpWebRequest q = (HttpWebRequest)WebRequest.Create(r.Url); q.UserAgent = "PMS-MANAGER";
                using (WebResponse w = q.GetResponse()) using (Stream s = w.GetResponseStream()) s.CopyTo(f);
                f.Position = 0;
                using (SHA256 h = SHA256.Create())
                    if (!BitConverter.ToString(h.ComputeHash(f)).Replace("-", "").Equals(r.Sha, StringComparison.OrdinalIgnoreCase)) throw new Exception("the download is damaged (checksum)");
            }
            if (Of(part) != r.V) throw new Exception("the downloaded file is not version " + r.V);
            File.Delete(New);
            File.Move(part, New);
        }
        catch { try { File.Delete(part); } catch { } throw; }
    }

    /* swap the files and start the new version; throws with this version back in its place */
    public static void Install()
    {
        if (Staged == null) throw new Exception("the downloaded update is gone (antivirus?)");
        string old = Exe + ".old";
        File.Delete(old);
        File.Move(Exe, old);
        try { File.Move(New, Exe); Try(); Process.Start(new ProcessStartInfo(Exe, "--updated") { UseShellExecute = false, WorkingDirectory = Path.GetDirectoryName(Exe) }); }
        catch      // e.g. the antivirus took the new file
        {
            for (int i = 0; i < 20 && File.Exists(old); i++)      // an antivirus can hold the new file for some seconds: without this the PC is left with no app
            {
                if (i > 0) Thread.Sleep(500);
                if (File.Exists(Exe)) { try { File.Delete(Bad); } catch { } try { File.Move(Exe, Bad); } catch { } }
                try { File.Move(old, Exe); } catch { }
            }
            throw;
        }
    }

    /* does the new file run here? --check ends at once with 0 (U.Main) */
    static void Try()
    {
        using (Process p = Process.Start(new ProcessStartInfo(Exe, "--check") { UseShellExecute = false }))
        {
            if (p.WaitForExit(30000) && p.ExitCode == 0) return;
            try { p.Kill(); p.WaitForExit(5000); } catch { }
            throw new Exception("the new version does not run on this PC (antivirus?)");
        }
    }

    /* About > Check for updates. true = the new version was started: this one must exit */
    public static bool Check()
    {
        if (Off) { Say("This copy was built on a PC, not published: it does not update itself.", MessageBoxIcon.Information); return false; }
        try
        {
            if (!Download(true)) { Say("PMS MANAGER is up to date (" + U.VerText + ").", MessageBoxIcon.Information); return false; }
            if (MessageBox.Show("PMS MANAGER " + Staged + " is downloaded (you have " + U.VerText + ").\r\n\r\nRestart now to update? If not, it goes in the next time the app starts.",
                                U.Name, MessageBoxButtons.YesNo, MessageBoxIcon.Information) != DialogResult.Yes) return false;
            Install(); return true;
        }
        catch (Exception e) { Say("The update did not work: " + e.Message + "\r\n\r\nYou can go on with this version.", MessageBoxIcon.Warning); return false; }
    }

    static void Say(string s, MessageBoxIcon i) { MessageBox.Show(s, U.Name, MessageBoxButtons.OK, i); }
}
