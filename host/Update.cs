// Self-update from GitHub releases. BuildInfo.Repo ("owner/name") is set by the GitHub build (build.ps1 writes build_info.cs);
// a local build has no repo and never updates. At start: ask GitHub for the latest release (8 s limit, any failure = carry on),
// if its version is newer offer it, download the exe next to this one, swap the files (a running exe can be renamed) and restart.
using System;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Reflection;
using System.Text.RegularExpressions;
using System.Windows.Forms;

static class Updater
{
    public const string CheckerVersion = "1.1";      // raise when the way of updating changes
    public static string Exe { get { return Application.ExecutablePath; } }

    /* true = a new copy was started: this one must exit. manual (About > Check for updates): also say when there is nothing new */
    public static bool Check(bool manual = false)
    {
        try { File.Delete(Exe + ".old"); } catch { }      // left by the last update
        if (string.IsNullOrEmpty(BuildInfo.Repo) || Environment.GetEnvironmentVariable("PMS_NO_UPDATE") == "1")
        {
            if (manual) MessageBox.Show("This copy was built on a PC, not published: it does not update itself.", U.Name, MessageBoxButtons.OK, MessageBoxIcon.Information);
            return false;
        }
        string json, url, tag;
        try
        {
            ServicePointManager.SecurityProtocol = (SecurityProtocolType)3072;      // TLS 1.2 on .NET 4
            json = Get("https://api.github.com/repos/" + BuildInfo.Repo + "/releases/latest", 8000);
            tag = Regex.Match(json, "\"tag_name\"\\s*:\\s*\"v?([0-9.]+)\"").Groups[1].Value;
            url = Regex.Match(json, "\"browser_download_url\"\\s*:\\s*\"([^\"]+\\.exe)\"").Groups[1].Value;
        }
        catch (Exception e)      // offline, GitHub blocked, no release yet
        {
            if (manual) MessageBox.Show("Could not reach GitHub to check for updates:\r\n" + e.Message, U.Name, MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return false;
        }
        Version have = Assembly.GetExecutingAssembly().GetName().Version, got;
        if (tag == "" || url == "" || !Version.TryParse(tag, out got)) return false;
        if (new Version(got.Major, got.Minor, Math.Max(got.Build, 0)) <= new Version(have.Major, have.Minor, have.Build))
        {
            if (manual) MessageBox.Show("PMS MANAGER is up to date (" + U.VerText + ").", U.Name, MessageBoxButtons.OK, MessageBoxIcon.Information);
            return false;
        }

        if (MessageBox.Show("A new version of PMS MANAGER is ready: " + tag + " (you have " + U.VerText + ").\r\n\r\nUpdate now? It takes a minute and the app restarts.",
                            U.Name, MessageBoxButtons.YesNo, MessageBoxIcon.Information) != DialogResult.Yes) return false;
        string nw = Exe + ".new";
        try
        {
            Cursor.Current = Cursors.WaitCursor;
            using (WebClient w = new WebClient()) { w.Headers["User-Agent"] = "PMS-MANAGER"; w.DownloadFile(url, nw); }
            if (new FileInfo(nw).Length < 1000000) throw new Exception("the download is too small");
            File.Move(Exe, Exe + ".old");
            File.Move(nw, Exe);
        }
        catch (Exception e)
        {
            try { if (!File.Exists(Exe) && File.Exists(Exe + ".old")) File.Move(Exe + ".old", Exe); } catch { }
            try { File.Delete(nw); } catch { }
            MessageBox.Show("The update could not be installed: " + e.Message + "\r\n\r\nThe current version opens now.", U.Name, MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return false;
        }
        Process.Start(new ProcessStartInfo(Exe, "--updated") { UseShellExecute = false, WorkingDirectory = Path.GetDirectoryName(Exe) });
        return true;
    }

    static string Get(string url, int ms)
    {
        HttpWebRequest r = (HttpWebRequest)WebRequest.Create(url);
        r.UserAgent = "PMS-MANAGER"; r.Accept = "application/vnd.github+json"; r.Timeout = r.ReadWriteTimeout = ms;
        using (WebResponse resp = r.GetResponse()) using (StreamReader sr = new StreamReader(resp.GetResponseStream())) return sr.ReadToEnd();
    }
}
