// PMS MANAGER Site Monitor - start-up, the app window (WebView2: the Edge engine built into Windows, no browser),
// the self-update from the PPC database (schema sitemon) and the "What is new" news.
// One .exe: the UI and the WebView2 libraries are embedded as resources.
// Build: build.sh (csc from .NET Framework 4, C# 5, x64). Publish a release: tools\sitemon.ps1 publish -Notes "..."
using System;
using System.Collections.Generic;
using System.Data;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

[assembly: AssemblyTitle("PMS MANAGER Site Monitor")]
[assembly: AssemblyProduct("PMS MANAGER Site Monitor")]
[assembly: AssemblyDescription("Read-only daily view of the PMS MANAGER database")]
[assembly: AssemblyCompany("Soleh Iran")]
[assembly: AssemblyCopyright("Developer: Mostafa Davoodi")]
[assembly: AssemblyVersion("1.7.21.0")]
[assembly: AssemblyFileVersion("1.7.21.0")]

static class App
{
    public const string Name = "PMS MANAGER Site Monitor";
    public const string Developer = "Mostafa Davoodi", DevEmail = "chobakk72@gmail.com", DevPhone = "+989035585175";
    public static string DataDir;
    public static string Token = Guid.NewGuid().ToString("N");
    public static int Port;
    public static string UpdatedFrom;          // set after a self-update: the version we came from (for "What is new")
    public static Form Window;
    static TcpListener listener;
    static Mutex mutex;
    public static bool First = true;
    public const int MaxCopies = 6;
    /* MaxCopies copies of this exe already open in this Windows session before this one? */
    public static bool TooMany()
    {
        Process me = Process.GetCurrentProcess(); DateTime t = me.StartTime; int older = 0;     // only copies started before this one count, so a burst of starts keeps exactly the oldest MaxCopies
        foreach (Process p in Process.GetProcessesByName(me.ProcessName))
            try { if (p.Id != me.Id && p.SessionId == me.SessionId && (p.StartTime < t || (p.StartTime == t && p.Id < me.Id))) older++; } catch { }
        return older >= MaxCopies;
    }
    static string RunFile { get { return Environment.GetEnvironmentVariable("PMS_RUN_FILE") ?? (First ? Path.Combine(DataDir, "running.txt") : null); } }      // the Universal host gives each embedded copy its own file
    static Process browser;
    static DateTime lastPing = DateTime.Now;
    static bool edgeMode;

    public static Version Ver { get { return Assembly.GetExecutingAssembly().GetName().Version; } }
    public static string VerText { get { Version v = Ver; return v.Major + "." + v.Minor + "." + v.Build; } }

    [STAThread]
    static void Main(string[] args)
    {
        DataDir = Path.Combine(Environment.GetEnvironmentVariable("PMS_DATA") ?? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "PMS MANAGER"), "monitor");
        Directory.CreateDirectory(DataDir);
        AppDomain.CurrentDomain.AssemblyResolve += ResolveEmbedded;
        int i = Array.IndexOf(args, "--updated");
        if (i >= 0 && i + 1 < args.Length) UpdatedFrom = args[i + 1];
        Updater.CleanOld();

        // --goto <file.json>: show what a user saw (a bug report's place). A running window picks the file up; a new one reads it after sign-in.
        int gi = Array.IndexOf(args, "--goto");
        if (gi >= 0 && gi + 1 < args.Length) { try { File.Copy(args[gi + 1], Path.Combine(DataDir, "goto.json"), true); } catch { } }

        bool created;
        mutex = new Mutex(true, "Local\\PMSManagerMonitor_" + Environment.UserName, out created);
        First = created;     // another copy may already run (several users on one PC): only the first one self-updates and owns running.txt
        if (TooMany())
        {
            if (Environment.GetEnvironmentVariable("PMS_EMBEDDED") != "1") MessageBox.Show(MaxCopies + " copies of " + Name + " are already open on this PC. Close one of them first.", Name, MessageBoxButtons.OK, MessageBoxIcon.Information);
            return;
        }
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        Db.Load();
        bool headless = Array.IndexOf(args, "--nowindow") >= 0;     // testing: server only
        if (!headless && First && Array.IndexOf(args, "--noupdate") < 0 && Updater.UpdateAtStart()) return;   // a newer version took over
        StartServer();
        WriteRunning(IntPtr.Zero);
        if (First) Updater.StartBackgroundChecks();
        if (headless) { Application.Run(); return; }
        try { RunWindow(); }
        catch (Exception e)
        {
            // no WebView2 runtime (very old Windows): fall back to an Edge app window
            File.AppendAllText(Path.Combine(DataDir, "log.txt"), DateTime.Now + " window: " + e + "\r\n");
            edgeMode = true;
            OpenEdge(Url());
            System.Windows.Forms.Timer t = new System.Windows.Forms.Timer();
            t.Interval = 5000;
            t.Tick += delegate
            {
                bool alive = false;
                try { alive = browser != null && !browser.HasExited; } catch { }
                double idle = (DateTime.Now - lastPing).TotalSeconds;
                if ((!alive && idle > 40) || idle > 600) Quit();
            };
            t.Start();
            Application.Run();
        }
        Quit();
    }

    [System.Runtime.InteropServices.DllImport("user32.dll")] static extern bool ShowWindow(IntPtr h, int cmd);
    [System.Runtime.InteropServices.DllImport("user32.dll")] static extern bool IsIconic(IntPtr h);
    [System.Runtime.InteropServices.DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr h);

    static void WriteRunning(IntPtr hwnd)
    {
        try { File.WriteAllText(RunFile, Port + "|" + Token + "|" + hwnd.ToInt64()); } catch { }
    }

    /* the WebView2 managed DLLs ship as plain files next to the .exe (not embedded inside it - a bundled native/
       managed DLL blob is exactly what antivirus heuristics flag on a self-updating .exe, same as PMS Desk hit
       2026-11-28): the .NET loader finds them there on its own, so this is only a fallback for the unusual case it does not */
    static Assembly ResolveEmbedded(object sender, ResolveEventArgs e)
    {
        string n = new AssemblyName(e.Name).Name + ".dll";
        byte[] b = Raw("lib/" + n);
        if (b != null) return Assembly.Load(b);
        try { string p = EnsureSideFile(n); return File.Exists(p) ? Assembly.LoadFile(p) : null; } catch { return null; }
    }
    public static byte[] Raw(string res)
    {
        using (Stream s = Assembly.GetExecutingAssembly().GetManifestResourceStream(res))
        {
            if (s == null) return null;
            MemoryStream ms = new MemoryStream();
            s.CopyTo(ms);
            return ms.ToArray();
        }
    }

    public static string Url() { return "http://127.0.0.1:" + Port + "/?k=" + Token; }

    /* ---------------- the window ---------------- */
    static void RunWindow()
    {
        // the WebView2 files (the native loader + the two managed DLLs) ship next to this .exe, in the same folder
        EnsureSideFile("WebView2Loader.dll");
        EnsureSideFile("Microsoft.Web.WebView2.Core.dll");
        EnsureSideFile("Microsoft.Web.WebView2.WinForms.dll");
        string bin = Path.GetDirectoryName(Application.ExecutablePath);
        Window = WebWindow.Create(bin, Url());
        Window.HandleCreated += delegate { WriteRunning(Window.Handle); };
        Application.Run(Window);
    }

    public static void Quit()
    {
        try { File.Delete(RunFile); } catch { }
        try { listener.Stop(); } catch { }
        try { mutex.ReleaseMutex(); mutex.Dispose(); } catch { }
        Environment.Exit(0);
    }

    /* restart into a new .exe (after an update) */
    public static void Restart(string exe, string fromVersion)
    {
        try { listener.Stop(); } catch { }
        try { mutex.ReleaseMutex(); mutex.Dispose(); } catch { }
        try { File.Delete(RunFile); } catch { }
        Process.Start(new ProcessStartInfo(exe, "--updated " + fromVersion) { UseShellExecute = false });
        Environment.Exit(0);
    }

    /* a file that ships next to the exe (not embedded inside it): a WebView2 DLL or the small update helper.
       Normally already there (build.sh copies it into dist\; publish ships it with the release); fetched once
       from the database if a copy is somehow missing it - sitemon.FileContent already exists for exactly this */
    public static string EnsureSideFile(string name)
    {
        string dir = Path.GetDirectoryName(Application.ExecutablePath);
        string path = Path.Combine(dir, name);
        if (File.Exists(path)) return path;
        try
        {
            DataSet ds = Db.Run("SELECT sitemon.FileContent(NULL, @p)", new Dictionary<string, object> { { "p", "dist\\" + name } }, 30);
            byte[] b = ds.Tables[0].Rows.Count > 0 ? ds.Tables[0].Rows[0][0] as byte[] : null;
            if (b != null) File.WriteAllBytes(path, b);
        }
        catch { }
        return path;
    }

    /* hands the staged file to the helper and exits immediately so it can put it in place */
    public static void HandOffAndExit(string stagedFile, string fromVersion)
    {
        string helper = EnsureSideFile("updater.exe");
        string me = Application.ExecutablePath;
        int pid = Process.GetCurrentProcess().Id;
        Process.Start(new ProcessStartInfo(helper, pid + " \"" + me + "\" \"" + stagedFile + "\" --updated \"" + fromVersion + "\"") { UseShellExecute = false });
        Quit();
    }

    public static void Ping() { lastPing = DateTime.Now; }

    static string FindEdge()
    {
        string[] keys = { @"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe", @"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe" };
        foreach (string k in keys)
            foreach (RegistryKey root in new RegistryKey[] { Registry.CurrentUser, Registry.LocalMachine })
            {
                try
                {
                    using (RegistryKey r = root.OpenSubKey(k))
                        if (r != null) { string v = r.GetValue("") as string; if (!string.IsNullOrEmpty(v) && File.Exists(v.Trim('"'))) return v.Trim('"'); }
                }
                catch { }
            }
        return null;
    }

    static void OpenEdge(string url)
    {
        string exe = FindEdge();
        if (exe != null)
        {
            try
            {
                ProcessStartInfo si = new ProcessStartInfo(exe, "--app=\"" + url + "\" --user-data-dir=\"" + Path.Combine(DataDir, "window") + "\" --window-size=1600,960 --no-first-run --no-default-browser-check");
                si.UseShellExecute = false;
                browser = Process.Start(si);
                return;
            }
            catch { }
        }
        try { Process.Start(url); } catch { }
    }

    static void StartServer()
    {
        int[] tries = { 47815, 47816, 47817, 0 };
        foreach (int p in tries)
        {
            try
            {
                listener = new TcpListener(IPAddress.Loopback, p);
                listener.Start();
                Port = ((IPEndPoint)listener.LocalEndpoint).Port;
                break;
            }
            catch { listener = null; }
        }
        ThreadPool.SetMinThreads(32, 32);      // page start-up fires dozens of requests; slow SQL over the LAN must not make them queue
        Thread th = new Thread(delegate ()
        {
            while (true)
            {
                TcpClient c;
                try { c = listener.AcceptTcpClient(); } catch { return; }
                ThreadPool.QueueUserWorkItem(delegate (object o) { Http.Serve((TcpClient)o); }, c);
            }
        });
        th.IsBackground = true;
        th.Start();
    }
}

/* kept in its own class so the WebView2 types load only after the embedded libraries can be found */
static class WebWindow
{
    public static Form Create(string loaderDir, string url)
    {
        Microsoft.Web.WebView2.Core.CoreWebView2Environment.SetLoaderDllFolderPath(loaderDir);
        Form f = new Form();
        f.Text = App.Name;
        try { f.Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { }
        f.BackColor = Color.FromArgb(10, 20, 36);
        f.StartPosition = FormStartPosition.Manual;
        Rectangle wa = Screen.PrimaryScreen.WorkingArea;
        Rectangle r = new Rectangle(wa.X + wa.Width / 20, wa.Y + wa.Height / 20, Math.Min(1600, wa.Width * 9 / 10), Math.Min(960, wa.Height * 9 / 10));
        bool max = true;
        try
        {
            string[] p = File.ReadAllText(Path.Combine(App.DataDir, "window.txt")).Split(',');
            Rectangle saved = new Rectangle(int.Parse(p[0]), int.Parse(p[1]), int.Parse(p[2]), int.Parse(p[3]));
            if (Array.Exists(Screen.AllScreens, sc => sc.WorkingArea.IntersectsWith(saved))) r = saved;
            max = p.Length > 4 && p[4] == "1";
        }
        catch { }
        f.Bounds = r;
        if (max) f.WindowState = FormWindowState.Maximized;
        f.MinimumSize = new Size(900, 600);

        Microsoft.Web.WebView2.WinForms.WebView2 wv = new Microsoft.Web.WebView2.WinForms.WebView2();
        wv.Dock = DockStyle.Fill;
        wv.DefaultBackgroundColor = Color.FromArgb(10, 20, 36);
        Microsoft.Web.WebView2.WinForms.CoreWebView2CreationProperties cp = new Microsoft.Web.WebView2.WinForms.CoreWebView2CreationProperties();
        cp.UserDataFolder = Path.Combine(App.DataDir, "webview");
        wv.CreationProperties = cp;
        f.Controls.Add(wv);
        wv.CoreWebView2InitializationCompleted += delegate (object s, Microsoft.Web.WebView2.Core.CoreWebView2InitializationCompletedEventArgs e)
        {
            if (!e.IsSuccess)
            {
                MessageBox.Show(f, "The Edge WebView2 runtime of Windows could not start:\n" + e.InitializationException.Message, App.Name, MessageBoxButtons.OK, MessageBoxIcon.Error);
                return;
            }
            Microsoft.Web.WebView2.Core.CoreWebView2Settings st = wv.CoreWebView2.Settings;
            st.AreDefaultContextMenusEnabled = true;
            st.AreDevToolsEnabled = false;
            st.IsStatusBarEnabled = false;
            st.AreBrowserAcceleratorKeysEnabled = false;
            st.IsZoomControlEnabled = true;
            // links that would open a new window open in the user's browser
            wv.CoreWebView2.NewWindowRequested += delegate (object s2, Microsoft.Web.WebView2.Core.CoreWebView2NewWindowRequestedEventArgs e2)
            {
                e2.Handled = true;
                try { Process.Start(e2.Uri); } catch { }
            };
            wv.CoreWebView2.DocumentTitleChanged += delegate { f.Text = wv.CoreWebView2.DocumentTitle; };
        };
        f.Shown += delegate { wv.Source = new Uri(url); };
        f.FormClosing += delegate
        {
            try
            {
                Rectangle b = f.WindowState == FormWindowState.Normal ? f.Bounds : f.RestoreBounds;
                File.WriteAllText(Path.Combine(App.DataDir, "window.txt"), b.X + "," + b.Y + "," + b.Width + "," + b.Height + "," + (f.WindowState == FormWindowState.Maximized ? "1" : "0"));
            }
            catch { }
        };
        return f;
    }
}

/* ---------------- self-update from the database (schema sitemon) ----------------
   A release = the .exe + its source + notes, stored by tools\sitemon.ps1 publish. The .exe of a release is signed with
   the publisher's private key; the app only installs a release whose signature matches the public key below, so a row
   written into the database by anyone else is never run. */
static class Updater
{
    // two publisher keys are trusted: the first publisher PC (PPC-DEHVARIAN) and localhost. Each PC keeps its own private key (DPAPI, never copied).
    static readonly string[] PublicKeys = { "<RSAKeyValue><Modulus>mvN6H3hMB0h2FbWP4WbDFNy7L7qTAeTbWtis6BqdLk9q5UXeMUioAeK9jPvAsQAnmN4xa8ud/XPrfg5rbKYCBPPsvXkxYm4zhpBQl96E1dTaZ/YjFwrZCCZh3ScJ9XsMMBzwLnbQqMDzcyDid0Q5yLYC6zdQQEw4i0HE1AqC1IzVc11gc9Zhlqu5NLQVmHVKX1KL6FvG35mg2UQZfVl7bIJNz7PX9WLHZoG43DBFjlP+ybZ1FavdhRRXM+9AAvil86JACOyGyY6+YwGI72Xq5K/xhkx7q9DaeG26kE4J1jiBpa7w79rf+jpRRcMu7lHWejdHcWTvFnpD2qKNfta0KQ==</Modulus><Exponent>AQAB</Exponent></RSAKeyValue>",
        "<RSAKeyValue><Modulus>xIFsCiH/1fz6LPkkVqia7dXC4UvZ/ipHQFnZWVJaBoV144k5j25CyCuS51doyGppOSlU+WA5RK9AXgVxwhdJxBoowE7MBk0bat9j7XY/Q8hMia4SXUDiy21lzguCd5w2ti4k2KAlJtPJUJCo/+nSF5onmOb0jzCBZZFZzI6p8ZfSS1KaM2M04hKAYc7ZxVRJVd2nbCFjyio0L64iaZ6yh94JuTxEoJG4H19q4LGdbq1ldRk+HFBJkfYrGi4wOAQJB1OJnVWv13y8RrLz5P/MRNcYSxye+egiskLrUJFSqKNRZQ8zKCKDzc0YBgcZIqDFR3OanCzT3ozPenCGdvnPtQ==</Modulus><Exponent>AQAB</Exponent></RSAKeyValue>" };

    public class Rel { public int Id; public string Version; public string Sha; public byte[] Sig; public string Notes; }
    public static Rel Pending;                 // a newer release found while running
    public static string LastCheck = "", LastError = "";
    public const string CheckerVersion = "1.0";   // raise when the way of updating changes

    /* the previous .exe is still closing when the new one starts: try for a minute */
    public static void CleanOld()
    {
        string old = Application.ExecutablePath + ".old";
        if (!File.Exists(old)) return;
        Thread t = new Thread(delegate ()
        {
            for (int i = 0; i < 30 && File.Exists(old); i++) { try { File.Delete(old); } catch { Thread.Sleep(2000); } }
        });
        t.IsBackground = true;
        t.Start();
    }

    static Rel Latest(int timeoutSec)
    {
        DataSet ds = Db.Run("IF OBJECT_ID('sitemon.Release') IS NOT NULL SELECT TOP 1 ReleaseID, Version, ExeSha256, Signature, Notes FROM sitemon.Release WHERE IsMain = 1 AND AppKey = 'monitor' ORDER BY ReleaseID DESC", null, timeoutSec);
        LastCheck = DateTime.Now.ToString("yyyy-MM-dd HH:mm");
        if (ds.Tables.Count == 0 || ds.Tables[0].Rows.Count == 0) return null;
        DataRow r = ds.Tables[0].Rows[0];
        Rel x = new Rel();
        x.Id = Convert.ToInt32(r[0]); x.Version = Convert.ToString(r[1]); x.Sha = Convert.ToString(r[2]); x.Sig = r[3] as byte[]; x.Notes = Convert.ToString(r[4]);
        return x;
    }

    static bool Newer(Rel r)
    {
        try { return r != null && new Version(r.Version) > new Version(App.VerText); } catch { return false; }
    }

    /* download, check, and stage the new .exe next to this one (not in place of it yet - a separate small helper
       does that swap, see App.HandOffAndExit: a large multi-purpose .exe that overwrites its own running copy is
       exactly the shape antivirus heuristics flag as a dropper) */
    public static string Install(Rel r)
    {
        // fetched zipped and unzipped here: DECOMPRESS on the server sends 2-3x the bytes over the LAN
        DataSet ds = Db.Run("SELECT Content FROM sitemon.Blob WHERE Sha256 = @h", new Dictionary<string, object> { { "h", r.Sha } }, 300);
        byte[] gz = ds.Tables[0].Rows.Count > 0 ? ds.Tables[0].Rows[0][0] as byte[] : null, exe = null;
        if (gz != null) using (System.IO.Compression.GZipStream g = new System.IO.Compression.GZipStream(new MemoryStream(gz), System.IO.Compression.CompressionMode.Decompress)) using (MemoryStream m = new MemoryStream()) { g.CopyTo(m); exe = m.ToArray(); }
        if (exe == null) throw new Exception("the .exe of version " + r.Version + " is missing on the server");
        string sha;
        using (SHA256 h = SHA256.Create()) sha = BitConverter.ToString(h.ComputeHash(exe)).Replace("-", "");
        if (!sha.Equals(r.Sha, StringComparison.OrdinalIgnoreCase)) throw new Exception("the .exe of version " + r.Version + " is damaged (checksum)");
        bool signed = false;
        if (r.Sig != null)
            foreach (string key in PublicKeys)
                using (RSACryptoServiceProvider rsa = new RSACryptoServiceProvider())
                {
                    try { rsa.FromXmlString(key); if (rsa.VerifyData(exe, "SHA256", r.Sig)) { signed = true; break; } } catch { }
                }
        if (!signed) throw new Exception("version " + r.Version + " is not signed by a trusted publisher - not installed");
        string tmp = Application.ExecutablePath + ".new";
        File.WriteAllBytes(tmp, exe);
        return tmp;
    }

    /* at start: a newer release -> install and restart into it. Gives up quickly when the server is far away. */
    public static bool UpdateAtStart()
    {
        // a copy installed in the app data folder (read-only start folder) that is newer than this one: use it
        try
        {
            string copy = Path.Combine(Path.Combine(App.DataDir, "app"), App.Name + ".exe");
            if (File.Exists(copy) && !copy.Equals(Application.ExecutablePath, StringComparison.OrdinalIgnoreCase) &&
                new Version(FileVersionInfo.GetVersionInfo(copy).FileVersion) > App.Ver)
            { App.Restart(copy, App.VerText); return true; }
        }
        catch { }
        Rel r = null;
        Thread t = new Thread(delegate () { try { r = Latest(8); } catch (Exception e) { LastError = e.Message; } });
        t.IsBackground = true;
        t.Start();
        if (!t.Join(9000) || !Newer(r)) return false;
        Form splash = Splash("Updating to version " + r.Version + " ...");
        try
        {
            string staged = Install(r);
            App.HandOffAndExit(staged, App.VerText);
            return true;
        }
        catch (Exception e)
        {
            LastError = e.Message;
            try { File.AppendAllText(Path.Combine(App.DataDir, "log.txt"), DateTime.Now + " update: " + e.Message + "\r\n"); } catch { }
            return false;
        }
        finally { try { splash.Close(); } catch { } }
    }

    static Form Splash(string text)
    {
        Form f = new Form();
        f.FormBorderStyle = FormBorderStyle.None; f.StartPosition = FormStartPosition.CenterScreen; f.Size = new Size(420, 120);
        f.BackColor = Color.FromArgb(14, 27, 49); f.TopMost = true; f.ShowInTaskbar = false;
        Label l = new Label(); l.Dock = DockStyle.Fill; l.ForeColor = Color.White; l.Font = new Font("Segoe UI", 12f);
        l.TextAlign = ContentAlignment.MiddleCenter; l.Text = App.Name + "\n" + text;
        f.Controls.Add(l);
        f.Show(); Application.DoEvents();
        return f;
    }

    /* while running: look again every 20 minutes; the page shows "a new version is ready" */
    public static void StartBackgroundChecks() { if (Environment.GetEnvironmentVariable("PMS_EMBEDDED") == "1") return; StartBackgroundChecks2(); }
    static void StartBackgroundChecks2()
    {
        Thread t = new Thread(delegate ()
        {
            Thread.Sleep(60000);
            while (true)
            {
                try { Rel r = Latest(30); Pending = Newer(r) ? r : null; LastError = ""; } catch (Exception e) { LastError = e.Message; }
                Thread.Sleep(20 * 60000);
            }
        });
        t.IsBackground = true;
        t.Start();
    }

    public static Rel CheckNow() { Rel r = Latest(30); Pending = Newer(r) ? r : null; return Pending; }

    public static void InstallPendingAndRestart()
    {
        Rel r = Pending ?? CheckNow();
        if (r == null) throw new Exception("this is already the newest version (" + App.VerText + ")");
        string staged = Install(r);
        string from = App.VerText;
        ThreadPool.QueueUserWorkItem(delegate { Thread.Sleep(400); App.HandOffAndExit(staged, from); });
    }
}
