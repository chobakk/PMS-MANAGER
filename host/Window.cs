// The one window: a slim bar, and below it either the WebView2 (sign-in / tiles / Site Monitor) or the docked Importer window.
using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Net;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;

/* starting the two apps: used by the window and by the self-test */
static class Apps
{
    static void Env(ProcessStartInfo si)
    {
        si.UseShellExecute = false; si.CreateNoWindow = true;
        string conn = Path.Combine(U.DataDir, @"importer\conn.json");
        File.WriteAllText(conn, "{\"server\":" + Json.Str(Db.Server) + ",\"database\":" + Json.Str(Db.Main_) + ",\"auth\":\"windows\"}");
        si.EnvironmentVariables["PMS_DATA"] = U.DataDir;
        si.EnvironmentVariables["PMS_SERVER"] = Db.Server;
        si.EnvironmentVariables["PMS_EMBEDDED"] = "1";
        si.EnvironmentVariables["PMS_HOST_EXE"] = Application.ExecutablePath;      // About > Check for updates in the Importer / Site Monitor runs it with --check-updates
        si.EnvironmentVariables["PMS_VERSION"] = U.VerText; si.EnvironmentVariables["PMS_CHECKER"] = Updater.CheckerVersion;      // the About of both apps shows the one PMS MANAGER version
        string changes = Path.Combine(U.DataDir, "changes.txt");      // and its last 10 changes, one "date<TAB>text" a line
        try { File.WriteAllLines(changes, Array.ConvertAll(U.Changes, c => c.Replace("\r\n", "\t"))); si.EnvironmentVariables["PMS_CHANGES"] = changes; } catch { }
        si.EnvironmentVariables["UNIV_DATA"] = U.DataDir;
        si.EnvironmentVariables["PPC_DATA"] = Path.Combine(U.DataDir, "importer");
        si.EnvironmentVariables["PPC_CONN_FILE"] = conn;
        si.EnvironmentVariables["PPC_SERVER"] = Db.Server;
        si.EnvironmentVariables["PPC_DB"] = Db.Main_;
        si.EnvironmentVariables["PPC_NO_SOURCE_SYNC"] = "1";
        si.EnvironmentVariables["UNIV_USER"] = Acct.User; si.EnvironmentVariables["UNIV_DISPLAY"] = Acct.Display; si.EnvironmentVariables["UNIV_ROLE"] = Acct.Role;
    }

    /* Site Monitor as a hidden local server (127.0.0.1) */
    public static Child StartMonitor()
    {
        string running = Path.Combine(U.DataDir, @"monitor\running.txt");
        try { File.Delete(running); } catch { }
        ProcessStartInfo si = new ProcessStartInfo(Path.Combine(U.BinDir, "PMS Monitor.exe"), "--nowindow --noupdate");
        Env(si); si.WindowStyle = ProcessWindowStyle.Hidden;
        Child c = new Child(); c.P = Process.Start(si);
        DateTime end = DateTime.Now.AddSeconds(40);
        while (DateTime.Now < end)
        {
            if (c.P.HasExited) throw new Exception("Site Monitor did not start.");
            try
            {
                string[] p = File.ReadAllText(running).Split('|');
                c.Port = int.Parse(p[0]); c.Token = p[1];
                using (System.Net.Sockets.TcpClient t = new System.Net.Sockets.TcpClient()) t.Connect("127.0.0.1", c.Port);
                return c;
            }
            catch { Thread.Sleep(250); }
        }
        try { c.P.Kill(); } catch { }
        throw new Exception("Site Monitor did not start (no answer from its local engine).");
    }

    public static string Post(Child c, string route, string form)
    {
        HttpWebRequest rq = (HttpWebRequest)WebRequest.Create("http://127.0.0.1:" + c.Port + "/api/" + route);
        rq.Method = "POST"; rq.ContentType = "application/x-www-form-urlencoded"; rq.Headers["Cookie"] = "k=" + c.Token; rq.Timeout = 60000;
        byte[] body = Encoding.UTF8.GetBytes(form);
        using (Stream s = rq.GetRequestStream()) s.Write(body, 0, body.Length);
        try { using (WebResponse r = rq.GetResponse()) using (StreamReader sr = new StreamReader(r.GetResponseStream(), Encoding.UTF8)) return sr.ReadToEnd(); }
        catch (WebException we) { if (we.Response == null) throw; return new StreamReader(we.Response.GetResponseStream(), Encoding.UTF8).ReadToEnd(); }
    }

    /* the same sign-in Site Monitor's own login page does */
    public static void SignIn(Child c)
    {
        string txt = Post(c, "login", "user=" + Uri.EscapeDataString(Acct.User) + "&pw=" + Uri.EscapeDataString(Acct.Pw));
        Match m = Regex.Match(txt, "\"error\"\\s*:\\s*\"((?:[^\"\\\\]|\\\\.)*)\"");
        if (m.Success) throw new Exception(Regex.Unescape(m.Groups[1].Value));
        if (!Regex.IsMatch(txt, "\"in\"\\s*:\\s*1")) throw new Exception("Site Monitor did not accept the sign-in.");
    }

    [DllImport("user32.dll")] static extern IntPtr FindWindow(string cls, string title);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);

    public static Process StartImporter(out IntPtr wnd)
    {
        ProcessStartInfo si = new ProcessStartInfo(Path.Combine(U.BinDir, "PMS Importer", "PMS Importer.exe"), "--importer-window");
        Env(si);
        Process p = Process.Start(si);
        DateTime end = DateTime.Now.AddSeconds(90);
        while (DateTime.Now < end)
        {
            wnd = FindWindow("TkTopLevel", "PMS MANAGER Importer");
            if (wnd != IntPtr.Zero) return p;
            if (p.HasExited) break;
            Thread.Sleep(300);
        }
        Kill(p);
        throw new Exception("The Importer did not start.");
    }

    /* with its child processes (the loaders) */
    public static void Kill(Process p)
    {
        if (p == null || p.HasExited) return;
        try { Process.Start(new ProcessStartInfo("taskkill", "/T /F /PID " + p.Id) { CreateNoWindow = true, UseShellExecute = false }).WaitForExit(10000); } catch { }
    }
}

class MainForm : Form
{
    static readonly Color Navy = Color.FromArgb(10, 20, 36), Navy2 = Color.FromArgb(22, 40, 74), Blue = Color.FromArgb(31, 111, 235);
    Panel bar, stage, imp;
    Label lblUser, lblTitle;
    Button btnApps, btnOut, btnAbout, btnMove, btnUpd;
    Microsoft.Web.WebView2.WinForms.WebView2 wv;
    string current = "";
    Child mon;
    Process impProc; IntPtr impWnd;
    System.Windows.Forms.Timer watch;

    [DllImport("user32.dll")] static extern IntPtr SetParent(IntPtr child, IntPtr parent);
    [DllImport("user32.dll")] static extern int SetWindowLong(IntPtr h, int i, int v);
    [DllImport("user32.dll")] static extern int GetWindowLong(IntPtr h, int i);
    [DllImport("user32.dll")] static extern bool MoveWindow(IntPtr h, int x, int y, int w, int hh, bool repaint);
    [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr h, int cmd);
    [DllImport("user32.dll")] static extern IntPtr SetFocus(IntPtr h);
    struct RECT { public int L, T, R, B; }
    [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr h, out RECT r);

    public MainForm()
    {
        Text = U.Name;
        try { Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { }
        BackColor = Navy;
        Rectangle wa = Screen.PrimaryScreen.WorkingArea;
        Size = new Size(Math.Min(1600, wa.Width * 9 / 10), Math.Min(960, wa.Height * 9 / 10));
        MinimumSize = new Size(960, 620); StartPosition = FormStartPosition.CenterScreen; WindowState = FormWindowState.Maximized;

        stage = new Panel(); stage.Dock = DockStyle.Fill; stage.BackColor = Navy;
        imp = new Panel(); imp.Dock = DockStyle.Fill; imp.BackColor = Color.White; imp.Visible = false;
        imp.Resize += delegate { FitImporter(); };
        wv = new Microsoft.Web.WebView2.WinForms.WebView2();
        wv.Dock = DockStyle.Fill; wv.DefaultBackgroundColor = Navy;
        Microsoft.Web.WebView2.WinForms.CoreWebView2CreationProperties cp = new Microsoft.Web.WebView2.WinForms.CoreWebView2CreationProperties();
        cp.UserDataFolder = Path.Combine(U.DataDir, "webview");
        wv.CreationProperties = cp;
        stage.Controls.Add(wv); stage.Controls.Add(imp);

        bar = new Panel(); bar.Dock = DockStyle.Top; bar.Height = 46; bar.BackColor = Color.FromArgb(8, 16, 30);
        lblTitle = new Label(); lblTitle.Text = U.Name; lblTitle.ForeColor = Color.White; lblTitle.Font = new Font("Segoe UI", 12f, FontStyle.Bold); lblTitle.AutoSize = true; lblTitle.Location = new Point(16, 11);
        lblUser = new Label(); lblUser.ForeColor = Color.FromArgb(170, 190, 216); lblUser.AutoSize = true; lblUser.Font = new Font("Segoe UI", 9.5f);
        btnApps = Btn("←  Home", Navy2, 90); btnOut = Btn("Sign out", Navy2, 84); btnAbout = Btn("About", Navy2, 70); btnMove = Btn("Move database ...", Navy2, 130);
        btnApps.Click += delegate { ShowShell(); };
        btnOut.Click += delegate { SignOut(); };
        btnAbout.Click += delegate { About(); };
        btnUpd = Btn("Update ready", Blue, 110); btnUpd.Visible = false; btnUpd.Click += delegate { RestartToUpdate(); };
        ContextMenuStrip mm = new ContextMenuStrip(); mm.Font = new Font("Segoe UI", 9.5f);
        mm.Items.Add("Hand over to another PC ...", null, delegate { MoveDb(); });
        mm.Items.Add("Move the database files to another drive on this PC ...", null, delegate { MoveFiles(); });
        btnMove.Click += delegate { mm.Show(btnMove, new Point(0, btnMove.Height)); };
        bar.Controls.AddRange(new Control[] { lblTitle, lblUser, btnUpd, btnMove, btnApps, btnOut, btnAbout });
        bar.Resize += delegate { LayoutBar(); };
        Controls.Add(stage); Controls.Add(bar);
        SetChrome();

        // the importer asks for a restart by leaving with code 3 (look / connection change)
        watch = new System.Windows.Forms.Timer(); watch.Interval = 800;
        watch.Tick += delegate
        {
            RECT wr;      // the Importer sets its own 1280x800 (off-screen) just after it is docked: fit it again whenever its size or place is off
            if (current == "importer" && impWnd != IntPtr.Zero && GetWindowRect(impWnd, out wr) && (wr.R - wr.L != imp.ClientSize.Width || wr.B - wr.T != imp.ClientSize.Height || wr.L != imp.PointToScreen(Point.Empty).X || wr.T != imp.PointToScreen(Point.Empty).Y)) FitImporter();
            if (impProc == null || !impProc.HasExited) return;
            bool again = impProc.ExitCode == 3;
            impProc = null; impWnd = IntPtr.Zero;
            if (current == "importer") { if (again) Open("importer"); else ShowShell(); }
        };
        watch.Start();
        Shown += delegate { InitWeb(); Notices(); Report.Start(r => Ui(delegate { rep = r; Notices(); })); Updater.Background(() => Ui(UpdateReady)); };
        FormClosing += delegate { KillAll(); };
    }

    Button Btn(string text, Color c, int w)
    {
        Button b = new Button(); b.Text = text; b.Width = w; b.Height = 30; b.FlatStyle = FlatStyle.Flat; b.FlatAppearance.BorderSize = 0;
        b.BackColor = c; b.ForeColor = Color.White; b.Font = new Font("Segoe UI", 9.5f); b.Cursor = Cursors.Hand;
        b.FlatAppearance.MouseOverBackColor = Blue; b.TabStop = false;
        return b;
    }

    void LayoutBar()
    {
        int x = bar.ClientSize.Width - 12;
        foreach (Button b in new Button[] { btnAbout, btnOut, btnMove, btnApps, btnUpd }) { if (!b.Visible) continue; x -= b.Width; b.Location = new Point(x, 8); x -= 8; }
        lblUser.Location = new Point(Math.Max(220, x - lblUser.Width - 8), 14);
    }

    void SetChrome()
    {
        btnApps.Visible = current.Length > 0 && Acct.In; btnOut.Visible = Acct.In; btnMove.Visible = Acct.In && Acct.Role == "Admin" && current.Length == 0;
        lblUser.Text = Acct.In ? Acct.Display + "  (" + Acct.Role + ")" : "";
        lblTitle.Text = U.Name + (current == "monitor" ? "   ›   Site Monitor" : current == "importer" ? "   ›   Importer" : "");
        btnApps.Visible = current.Length > 0 && Acct.In;
        LayoutBar();
    }

    void InitWeb()
    {
        Microsoft.Web.WebView2.Core.CoreWebView2Environment.SetLoaderDllFolderPath(U.BinDir);
        wv.CoreWebView2InitializationCompleted += delegate (object s, Microsoft.Web.WebView2.Core.CoreWebView2InitializationCompletedEventArgs e)
        {
            if (!e.IsSuccess) { MessageBox.Show(this, "The Edge WebView2 runtime of Windows could not start:\n" + e.InitializationException.Message, U.Name); return; }
            Microsoft.Web.WebView2.Core.CoreWebView2Settings st = wv.CoreWebView2.Settings;
            st.AreDevToolsEnabled = false; st.IsStatusBarEnabled = false; st.AreBrowserAcceleratorKeysEnabled = false;
            wv.CoreWebView2.NewWindowRequested += delegate (object s2, Microsoft.Web.WebView2.Core.CoreWebView2NewWindowRequestedEventArgs e2) { e2.Handled = true; };
            wv.CoreWebView2.WebMessageReceived += delegate (object s3, Microsoft.Web.WebView2.Core.CoreWebView2WebMessageReceivedEventArgs e3)
            {
                if (current.Length == 0) Handle(e3.TryGetWebMessageAsString());      // only our own page may talk to the window
            };
            ShowShell();
        };
        wv.EnsureCoreWebView2Async(null);
    }

    void ShowShell()
    {
        current = ""; SetChrome();
        imp.Visible = false; wv.Visible = true;
        string html = Encoding.UTF8.GetString(U.Raw("shell.html"));
        byte[] logo = U.Raw("soleh_logo.png");
        wv.CoreWebView2.NavigateToString(html.Replace("%%LOGO%%", logo == null ? "" : "data:image/png;base64," + Convert.ToBase64String(logo)).Replace("%%VER%%", U.VerText));
    }

    void Js(string type, string body)
    {
        if (IsDisposed) return;
        string js = "hostMsg({\"t\":" + Json.Str(type) + (body.Length > 0 ? "," + body : "") + "})";
        BeginInvoke((Action)delegate { try { wv.CoreWebView2.ExecuteScriptAsync(js); } catch { } });
    }

    void Bg(Action a, string failType)
    {
        working++;
        ThreadPool.QueueUserWorkItem(delegate { try { a(); } catch (Exception e) { Js(failType, "\"msg\":" + Json.Str(e.Message)); } Ui(delegate { working--; Notices(); }); });
    }

    void Ui(Action a) { try { BeginInvoke(a); } catch { } }      // the window may have closed meanwhile

    /* ---------------- the developer's notices (Report.cs) and the update that waits ---------------- */
    Reply rep; int working; bool later; string cover = ""; Panel cov; Button covUpd, covGo; Label covText;

    /* looked at after every reply and every step of the home page. Nothing covers the Importer (a load may be running), the Site Monitor (text may be half typed) or a database that is being moved or restored */
    void Notices()
    {
        if (IsDisposed) return;
        bool home = current.Length == 0 && working == 0 && btnMove.Enabled && CanFocus;      // CanFocus is false while a dialog is open
        if (Report.Blocked) { if (cover.Length > 0 || home) Cover("block", "This device has been blocked by the developer.\n\nDevice " + Report.Device.Substring(0, 8)); return; }
        if (rep != null && rep.Required && !later && (cover == "update" || home && impProc == null)) { if (cover != "update") Cover("update", ("PMS MANAGER must be updated.\n\n" + rep.Message).Trim()); return; }
        if (cover.Length > 0) Cover("", "");
        if (rep == null || !home || !Acct.In) return;
        foreach (Note n in rep.Notes) if (Report.FirstTime(n)) MessageBox.Show(this, n.Body, n.Title.Length > 0 ? n.Title : U.Name);
    }

    /* a full screen over the window; kind "" takes it away */
    void Cover(string kind, string text)
    {
        if (cov == null)
        {
            cov = new Panel(); cov.Dock = DockStyle.Fill; cov.BackColor = Navy; cov.Padding = new Padding(40);
            covText = new Label(); covText.UseMnemonic = false; covText.Dock = DockStyle.Fill; covText.TextAlign = ContentAlignment.MiddleCenter; covText.ForeColor = Color.White; covText.Font = new Font("Segoe UI", 14f);
            covUpd = Btn("Update now", Blue, 180); covUpd.Dock = DockStyle.Bottom; covUpd.TabStop = true; covUpd.Click += delegate { ForcedUpdate(); };
            covGo = Btn("Continue for now", Navy2, 180); covGo.Dock = DockStyle.Bottom; covGo.TabStop = true; covGo.Click += delegate { later = true; Notices(); };
            cov.Controls.Add(covText); cov.Controls.Add(covUpd); cov.Controls.Add(covGo); Controls.Add(cov);
        }
        cover = kind; covText.Text = text; covUpd.Visible = kind == "update"; covUpd.Enabled = true; covGo.Visible = false;
        cov.Visible = kind.Length > 0; bar.Visible = stage.Visible = kind.Length == 0;
        LayoutBar();      // buttons that changed while the bar was hidden
    }

    void ForcedUpdate()
    {
        covUpd.Enabled = false; covGo.Visible = true; covText.Text = "Downloading the update ...";      // nobody is locked out because GitHub is slow or cannot be reached
        ThreadPool.QueueUserWorkItem(delegate
        {
            string err = null;
            try { if (!Updater.Download(true)) err = "No newer version was found on GitHub."; } catch (Exception e) { err = e.Message; }
            Ui(delegate
            {
                if (cover != "update") { if (err == null) UpdateReady(); return; }      // the person went on working
                if (err == null) try { Updater.Install(); Close(); return; } catch (Exception e) { err = e.Message; }
                covText.Text = "The update did not work: " + err; covUpd.Enabled = true;
            });
        });
    }

    void UpdateReady() { btnUpd.Visible = true; LayoutBar(); }

    /* closing now would stop a database move half way */
    bool DbBusy()
    {
        if (working == 0 && btnMove.Enabled) return false;
        MessageBox.Show(this, "The database is being moved, exported or restored. Update when that is done.", U.Name); return true;
    }

    void RestartToUpdate()
    {
        if (DbBusy()) return;
        string msg = rep != null && rep.Message.Length > 0 ? rep.Message + "\n\n" : "";
        if (MessageBox.Show(this, msg + "PMS MANAGER " + Updater.Staged + " is downloaded. It goes in the next time the app starts.\n\nRestart now? A load that is running in the Importer would be stopped.",
                            U.Name, MessageBoxButtons.YesNo, MessageBoxIcon.Information, MessageBoxDefaultButton.Button2) != DialogResult.Yes) return;
        try { Updater.Install(); Close(); }
        catch (Exception e) { btnUpd.Visible = false; LayoutBar(); MessageBox.Show(this, "The update did not work: " + e.Message + "\n\nYou can go on with this version.", U.Name); }
    }

    void Feedback(Form owner)
    {
        using (Form f = new Form())
        {
            f.Text = "Send feedback"; f.StartPosition = FormStartPosition.CenterParent; f.ClientSize = new Size(460, 300); f.FormBorderStyle = FormBorderStyle.FixedDialog; f.MaximizeBox = f.MinimizeBox = false; f.Font = new Font("Segoe UI", 10f);
            Label l1 = new Label(); l1.Text = "Your message to the developer"; l1.AutoSize = true; l1.Location = new Point(14, 12);
            TextBox t = new TextBox(); t.Multiline = true; t.AcceptsReturn = true; t.ScrollBars = ScrollBars.Vertical; t.MaxLength = 4000; t.SetBounds(14, 36, 432, 150);
            Label l2 = new Label(); l2.Text = "How to reach you (optional)"; l2.AutoSize = true; l2.Location = new Point(14, 196);
            TextBox c = new TextBox(); c.MaxLength = 200; c.SetBounds(14, 220, 432, 26);
            Button ok = new Button(); ok.Text = "Send"; ok.DialogResult = DialogResult.OK; ok.AutoSize = true; ok.Location = new Point(286, 258); ok.Enabled = false;
            Button no = new Button(); no.Text = "Cancel"; no.DialogResult = DialogResult.Cancel; no.AutoSize = true; no.Location = new Point(371, 258);
            t.TextChanged += delegate { ok.Enabled = t.Text.Trim().Length > 0; };
            f.Controls.AddRange(new Control[] { l1, t, l2, c, ok, no }); f.CancelButton = no;
            if (f.ShowDialog(owner) != DialogResult.OK) return;
            string text = t.Text.Trim(), contact = c.Text.Trim();
            ThreadPool.QueueUserWorkItem(delegate
            {
                string msg; try { msg = Report.Feedback(text, contact) ? "Sent. Thank you." : "Will be sent when you're online."; } catch (Exception e) { msg = "The feedback could not be sent: " + e.Message; }
                Ui(delegate { MessageBox.Show(this, msg, U.Name); });
            });
        }
    }

    /* what the person sees first: no server / no database / no account yet / sign-in */
    void Start()
    {
        if (Acct.In) { Home(); return; }
        string st = Db.Find();
        if (st == "nodb")      // first start on this server: make the empty database, then the first-account screen
        {
            Js("setup", "\"state\":\"creating\",\"server\":" + Json.Str(Db.Server));
            if (Db.CreateEmpty()) st = Db.Find();
        }
        if (st != "ok") { Js("setup", "\"state\":" + Json.Str(st) + ",\"server\":" + Json.Str(Db.Server)); return; }
        if (!Acct.Any()) { Js("first", ""); return; }
        string[] rem = Acct.RememberLoad();
        Js("login", "\"u\":" + Json.Str(rem == null ? "" : rem[0]) + ",\"p\":" + Json.Str(rem == null ? "" : rem[1]) + ",\"auto\":" + (rem != null ? "true" : "false") + ",\"server\":" + Json.Str(Db.Server));
    }

    void Home() { BeginInvoke((Action)SetChrome); Js("home", "\"name\":" + Json.Str(Acct.Display)); }

    void Handle(string m)
    {
        string[] a = (m ?? "").Split('\x01');
        switch (a[0])
        {
            case "init": case "retry": Bg(Start, "fail"); break;
            case "login": Bg(delegate { DoLogin(a[1], a[2], a[3] == "1"); }, "fail"); break;
            case "first": Bg(delegate { Acct.CreateFirst(a[1], a[2]); DoLogin(a[1].Trim(), a[2], false); }, "fail"); break;
            case "restore": Restore(); break;
            case "open": Open(a[1]); break;
        }
    }

    void DoLogin(string u, string p, bool remember)
    {
        string err = Acct.Login(u, p);
        if (err != null) { Acct.RememberClear(); Js("fail", "\"msg\":" + Json.Str(err)); return; }
        if (remember) Acct.RememberSave(u, p); else Acct.RememberClear();
        Home();
    }

    void Restore()
    {
        using (FolderBrowserDialog d = new FolderBrowserDialog())
        {
            d.Description = "The folder with PPC_Soleh.bak and PPC_Soleh_Docs.bak";
            string def = Path.Combine(U.AppDir, "database");
            if (Directory.Exists(def)) d.SelectedPath = def;
            if (d.ShowDialog(this) != DialogResult.OK) { Js("fail", "\"msg\":\"\""); return; }
            string folder = d.SelectedPath;
            Bg(delegate { Db.Restore(folder); Start(); }, "fail");
        }
    }

    void MoveDb()
    {
        using (FolderBrowserDialog d = new FolderBrowserDialog())
        {
            d.Description = "Where to put the hand-over folder (app + database). On the other PC: copy it, start PMS MANAGER.exe, choose 'Restore database'.";
            if (d.ShowDialog(this) != DialogResult.OK) return;
            string where = d.SelectedPath;
            if (Directory.Exists(Path.Combine(where, U.Name)) && MessageBox.Show(this, "A 'PMS MANAGER' folder is already there. Replace its app files and database backup?", U.Name, MessageBoxButtons.YesNo) != DialogResult.Yes) return;
            btnMove.Enabled = false; btnMove.Text = "Exporting ...";
            ThreadPool.QueueUserWorkItem(delegate
            {
                string msg;
                try { msg = "Ready to hand over:\n" + Db.Package(where) + "\n\nIt holds the whole database, including the user accounts and their passwords (stored as hashes). This PC keeps its own copy."; }
                catch (Exception e) { msg = "The export failed:\n" + e.Message; }
                BeginInvoke((Action)delegate { btnMove.Enabled = true; btnMove.Text = "Move database ..."; MessageBox.Show(this, msg, U.Name); });
            });
        }
    }

    void MoveFiles()
    {
        using (FolderBrowserDialog d = new FolderBrowserDialog())
        {
            d.Description = @"Folder for the database files, on a drive with free space (for example a new folder on a drive with free space). It must be on the SQL Server PC.";
            if (d.ShowDialog(this) != DialogResult.OK) return;
            string where = d.SelectedPath;
            if (MessageBox.Show(this, "Move all PMS MANAGER databases (" + string.Join(", ", Db.Bases) + ") into\n" + where + "\n\nThe Importer and Site Monitor close, and nobody can use the database until it is done (minutes for a big database). A full backup is made first; if anything fails the database goes back to where it was.\n\nMove now?",
                U.Name, MessageBoxButtons.YesNo, MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2) != DialogResult.Yes) return;
            KillAll(); ShowShell();
            btnMove.Enabled = false; lblUser.Text = "Moving the database ..."; LayoutBar();
            ThreadPool.QueueUserWorkItem(delegate
            {
                string msg;
                try { msg = "Done:\n" + Db.MoveFiles(where, t => BeginInvoke((Action)delegate { lblUser.Text = t; LayoutBar(); })); }
                catch (Exception e) { msg = "The move stopped:\n" + e.Message; }
                BeginInvoke((Action)delegate { btnMove.Enabled = true; SetChrome(); MessageBox.Show(this, msg, U.Name); });
            });
        }
    }

    void Open(string key)
    {
        if (!Acct.In || Array.IndexOf(Acct.Apps.Split(','), key) < 0) { Js("fail", "\"msg\":\"This account may not open this app.\""); return; }
        Bg(delegate
        {
            if (key == "monitor")
            {
                if (mon == null || mon.P.HasExited) mon = Apps.StartMonitor();
                if (!mon.SignedIn) { Apps.SignIn(mon); mon.SignedIn = true; }
                BeginInvoke((Action)delegate { current = key; SetChrome(); imp.Visible = false; wv.Visible = true; wv.CoreWebView2.Navigate("http://127.0.0.1:" + mon.Port + "/?k=" + mon.Token); });
                return;
            }
            Process p = impProc; IntPtr h = impWnd; bool fresh = p == null || p.HasExited;
            if (fresh) p = Apps.StartImporter(out h);
            BeginInvoke((Action)delegate
            {
                impProc = p; impWnd = h;
                if (fresh)
                {
                    int st = GetWindowLong(h, -16);
                    SetWindowLong(h, -16, (st & ~0x00C00000 & ~0x00040000 & ~0x00010000 & ~0x00020000 & 0x7FFFFFFF) | 0x40000000 | 0x10000000);      // child, no caption / frame
                    SetParent(h, imp.Handle);
                }
                current = key; SetChrome(); wv.Visible = false; imp.Visible = true; FitImporter(); ShowWindow(h, 5); SetFocus(h);
            });
        }, "fail");
    }

    void FitImporter() { if (impWnd != IntPtr.Zero && imp.Visible) MoveWindow(impWnd, 0, 0, imp.ClientSize.Width, imp.ClientSize.Height, true); }

    void SignOut() { Acct.Clear(); Acct.RememberClear(); KillAll(); ShowShell(); }

    void KillAll()
    {
        if (mon != null) Apps.Kill(mon.P);
        int pid = 0; try { if (impProc != null) pid = impProc.Id; } catch { }
        Apps.Kill(impProc);
        if (pid != 0)      // the killed Importer cannot free its shared load lock itself (app_tools.me() = USERNAME@COMPUTERNAME#pid)
            try { Db.Q("IF OBJECT_ID('etl.AppLock') IS NOT NULL UPDATE etl.AppLock SET Holder = NULL, What = NULL WHERE Name = 'load' AND Holder = @h",
                       Db.P("h", Environment.GetEnvironmentVariable("USERNAME") + "@" + Environment.GetEnvironmentVariable("COMPUTERNAME") + "#" + pid)); } catch { }
        mon = null; impProc = null; impWnd = IntPtr.Zero;
    }

    void About()
    {
        Form f = new Form(); f.Text = "About"; f.StartPosition = FormStartPosition.CenterParent; f.Size = new Size(620, 580); f.FormBorderStyle = FormBorderStyle.FixedDialog; f.MaximizeBox = false; f.MinimizeBox = false;
        f.BackColor = Color.White; f.Font = new Font("Segoe UI", 10f);
        TabControl tc = new TabControl(); tc.Dock = DockStyle.Fill;
        TabPage t1 = new TabPage("About"), t2 = new TabPage("Last 10 changes");
        t1.BackColor = Color.White; t2.BackColor = Color.White;
        byte[] lg = U.Raw("soleh_logo.png");
        if (lg != null) { PictureBox pb = new PictureBox(); pb.Image = Image.FromStream(new MemoryStream(lg)); pb.SizeMode = PictureBoxSizeMode.Zoom; pb.Size = new Size(204, 82); pb.Location = new Point(18, 12); t1.Controls.Add(pb); }
        Label l = new Label(); l.UseMnemonic = false; l.AutoSize = false; l.Location = new Point(18, 120); l.Size = new Size(560, 330);      // UseMnemonic: show the "&" of the ODCC line
        l.Text = U.Name + "  -  " + U.Company + "\n\nDeveloper: " + U.Developer + "\n" + U.Odcc + "\n" + U.DevEmail + "     " + U.DevPhone +
                 "\n\nApp version " + U.VerText + "      Update checker version " + Updater.CheckerVersion + " (GitHub releases, downloaded in the background)\n\nThe Importer loads the daily and weekly files into this company's own database; Site Monitor shows them: progress, plot map, charts, documents and daily reports." + (Report.On ? "\n\n" + Report.Privacy : "");
        t1.Controls.Add(l);
        Button up = new Button(); up.Text = "Check for updates"; up.AutoSize = true; up.Location = new Point(18, 460);
        up.Click += delegate { if (DbBusy()) return; f.Cursor = Cursors.WaitCursor; bool restart = Updater.Check(); f.Cursor = Cursors.Default; if (restart) { f.Close(); Close(); } };
        t1.Controls.Add(up);
        if (Report.On) { Button fb = new Button(); fb.Text = "Send feedback"; fb.AutoSize = true; fb.Location = new Point(190, 460); fb.Click += delegate { Feedback(f); }; t1.Controls.Add(fb); }
        Button ok = new Button(); ok.Text = "OK"; ok.AutoSize = true; ok.Location = new Point(500, 460); ok.DialogResult = DialogResult.OK;
        t1.Controls.Add(ok); f.AcceptButton = ok; f.CancelButton = ok;      // Enter and Esc close it
        TextBox tb = new TextBox(); tb.Multiline = true; tb.ReadOnly = true; tb.ScrollBars = ScrollBars.Vertical; tb.Dock = DockStyle.Fill; tb.BorderStyle = BorderStyle.None; tb.BackColor = Color.White;
        tb.Text = string.Join("\r\n\r\n", U.Changes);
        t2.Controls.Add(tb);
        tc.TabPages.Add(t1); tc.TabPages.Add(t2); f.Controls.Add(tc);
        f.ShowDialog(this);
    }
}
