r"""Copies the PPC Importer (D:\CLAUDE\PPC-SQL, through UniversalApp's vendor step) and ARUP Site Monitor (D:\CLAUDE\PPC-Viewer) into
_src\ and turns the copies into Soleh's: own databases, no ODCC server, no ODCC data files. The originals are never touched.
Patches are text replacements that FAIL LOUDLY when a source moved; the last step fails the build if anything of ODCC's is left."""
import os, re, shutil, subprocess, sys

ROOT = os.path.dirname(os.path.abspath(__file__))
UNIV = r'D:\CLAUDE\UniversalApp'
VIEW = r'D:\CLAUDE\PPC-Viewer'
SRC = os.path.join(ROOT, '_src')
PY, MON = os.path.join(SRC, 'py'), os.path.join(SRC, 'monitor')
CORE = os.path.join(PY, 'apps', 'importer', 'core')
TEXT = ('.py', '.pyw', '.json', '.js', '.cs', '.html', '.css', '.sql', '.ps1', '.txt')
RENAME = [('PPC_Progress_P1', 'PPC_Soleh_P1'), ('PPC_Progress', 'PPC_Soleh'), ('PPC_Contractors', 'PPC_Soleh_Docs'), ('PPC_PMSDesk', 'PPC_Soleh_PMSDesk')]
FORBIDDEN = ('PPC_Progress', 'PPC_Contractors', 'PPC_PMSDesk', 'PPC-DAVOODI', '192.168.138',
             'Oil Design', 'Planning & Project Control', 'Planning &amp; Project Control', 'ODCC PPC', 'ARUP Site Monitor', 'ARUP Universal', 'ARUP Access', 'odcc_', 'odcc.ico', 'PPC Importer')


def read(p):
    return open(p, 'rb').read().decode('utf-8-sig', 'surrogateescape')


def write(p, s):
    open(p, 'wb').write(s.encode('utf-8', 'surrogateescape'))


def patch(p, old, new, count=1):
    s = read(p).replace('\r\n', '\n')
    if old not in s:
        sys.exit('PATCH FAILED (source changed): %r in %s' % (old[:80], p))
    write(p, s.replace(old, new, count))


def drop(*paths):
    for p in paths:
        if os.path.isdir(p):
            shutil.rmtree(p)
        elif os.path.exists(p):
            os.remove(p)


drop(SRC)
# ---------------------------------------------------------------- importer
os.makedirs(os.path.join(PY, 'tools'))
os.makedirs(os.path.join(PY, 'univ'))
shutil.copy2(os.path.join(UNIV, 'tools', 'vendor_importer.py'), os.path.join(PY, 'tools'))
subprocess.check_call([sys.executable, os.path.join(PY, 'tools', 'vendor_importer.py')])
for rel in (r'apps\importer\__init__.py', r'apps\importer\embed.py', r'univ\__init__.py', r'univ\config.py'):
    shutil.copy2(os.path.join(UNIV, rel), os.path.join(PY, rel))
shutil.copy2(os.path.join(ROOT, 'vendor_src', 'importer_window.py'), os.path.join(PY, 'importer_window.py'))  # UniversalApp dropped Classic view on 2026-12-02; PMS MANAGER keeps its own copy, it's not an ODCC app
if os.path.exists(os.path.join(UNIV, 'apps', '__init__.py')):
    shutil.copy2(os.path.join(UNIV, 'apps', '__init__.py'), os.path.join(PY, 'apps'))
shutil.copytree(os.path.join(UNIV, 'assets'), os.path.join(PY, 'assets'))
shutil.copy2(os.path.join(ROOT, 'main.py'), PY)

# ODCC's own data / templates inside the importer folder: weekly report template + map, Power BI dashboard data, HSE deck, saved reports,
# risk register seed, project model tags
drop(*[os.path.join(CORE, x) for x in ('weekly_neo', 'weekly_cycle', 'weekly_exporter_ui.py', 'powerbi', 'reports', 'loads', r'sql\08_risk_seed.sql', r'plugins\source_in_db.py', r'plugins\removed_parts_cleanup.py',
                                        r'nav3d\model3d.base.json', r'nav3d\tags.json', r'nav3d\tagpos.json')])
C = os.path.join(CORE, 'importer_core.py')
# one project phase only; no weekly-report (ODCC's deck) and no Power BI (ODCC's server)
patch(os.path.join(CORE, 'ppc', 'phase.py'), "    p = (os.environ.get('PPC_PHASE') or DEFAULT).strip()", "    p = DEFAULT      # PMS MANAGER: one project database")
patch(C, "        ph.pack(side='right', padx=10, pady=6)\n", "")
patch(C, "        m.add_cascade(label=f'Phase: {phase.INFO[\"label\"]}', menu=ph)\n", "")
patch(C, "        specs = [(' 📆 Weekly report (Neo) ', lambda p: __import__('weekly_exporter_ui').NeoWindow(p, self)),\n                 (' 🏗 Navisworks '",
      "        specs = [(' 🏗 Navisworks '")
patch(C, "        t.add_command(label='Refresh Power BI', command=self.refresh_powerbi)\n", "")
patch(C, "        self.btn_pbi.pack(side='left', padx=12)\n", "")
patch(C, "        A('↻ Refresh Power BI', self.refresh_powerbi, 'Make the online dashboard re-read the database.').pack(side='left', padx=6)\n", "")
patch(os.path.join(CORE, 'ppc', 'db.py'), "def connect_best(progress=lambda s: None, discover=True):", "def connect_best(progress=lambda s: None, discover=False):")
patch(os.path.join(PY, 'apps', 'importer', '__init__.py'), "    if not st.get('univ_look'):", "    if False:")
# a restart (look / connection change): leave with code 3, the PMS MANAGER window starts the importer again
patch(os.path.join(PY, 'apps', 'importer', 'embed.py'), "        import os, subprocess, sys, threading\n        from univ import config\n",
      "        import os, threading\n        threading.Timer(0.4, lambda: os._exit(3)).start()\n        return\n        import subprocess, sys\n        from univ import config\n")
patch(os.path.join(PY, 'importer_window.py'), "root.title('PPC Importer')", "root.title('PMS MANAGER Importer')")
patch(os.path.join(PY, 'univ', 'config.py'), "'ARUP-Universal')\nos.makedirs", "'PMS MANAGER')\nos.makedirs")

# ---------------------------------------------------------------- Site Monitor
shutil.copytree(os.path.join(VIEW, 'src'), MON, ignore=shutil.ignore_patterns('dist', 'bak', '*.exe'))
for f in ('tagpos.json', 'model3d.json'):                       # whole-plant model of the project
    write(os.path.join(MON, 'web', f), '{}')
drop(os.path.join(MON, 'web', 'model3d.bin'), os.path.join(MON, 'web', 'maps'), os.path.join(MON, 'web', 'vendor'))      # ODCC's own plot-plan drawings (not Soleh's); the plot map page fails gracefully without them
A = os.path.join(MON, 'App.cs')
patch(A, 'DataDir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), Name);',
      'DataDir = Path.Combine(Environment.GetEnvironmentVariable("PMS_DATA") ?? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "PMS MANAGER"), "monitor");')
patch(A, '"Local\\\\ARUPSiteMonitor_"', '"Local\\\\PMSManagerMonitor_"')
patch(A, '        if (!headless && ToUniversal.Go(Name)) return;      // 2026-12-08: the separate apps are retired, ARUP Universal takes over\n', '')  # PMS MANAGER is its own app, not an ARUP Universal module; ToUniversal.cs is never compiled into this build
# remove remote screen-capture: Soleh's DB has no Access Manager account to ever request it, and it has no legitimate use here
patch(os.path.join(MON, 'Auth.cs'),
      """    public static bool CheckView()
    {
        bool kick = false;
        try
        {
            DataSet ds = Db.Write("EXEC sitemon.usp_ViewPending @user, @app, @host", P("user", User, "app", AppId, "host", Host));
            kick = ds.Tables[0].Columns.Count > 1 && Convert.ToInt32(ds.Tables[0].Rows[0][1]) == 1;   // admin pressed "Sign out" in Access Manager
            if (kick || Convert.ToInt32(ds.Tables[0].Rows[0][0]) == 0) return false;
            byte[] jpg = Snapshot();
            if (jpg != null) Db.Write("EXEC sitemon.usp_ViewUpload @user, @app, @host, @img", P("user", User, "app", AppId, "host", Host, "img", jpg));
            return true;
        }
        catch { return false; }
        finally { if (kick) { Logout(); throw new NeedLogin("An administrator signed you out of this app."); } }
    }

    static byte[] Snapshot()
    {
        Form f = App.Window;
        if (f == null || !f.Visible || f.WindowState == FormWindowState.Minimized) return null;
        Rectangle b = f.Bounds;
        if (b.Width < 2 || b.Height < 2) return null;
        using (Bitmap full = new Bitmap(b.Width, b.Height))
        {
            using (Graphics g = Graphics.FromImage(full)) g.CopyFromScreen(b.Location, Point.Empty, b.Size);
            using (Bitmap half = new Bitmap(full, new Size(b.Width / 2, b.Height / 2)))
            using (MemoryStream ms = new MemoryStream())
            {
                half.Save(ms, ImageFormat.Jpeg);
                return ms.ToArray();
            }
        }
    }""",
      """    public static bool CheckView()
    {
        return false;      // PMS MANAGER: no Access Manager account exists here to ever request a view, and no screen capture is shipped
    }""")
S = os.path.join(MON, 'Server.cs')
s = read(S)
s, n1 = re.subn(r'public static string Server = @"[^"]*";', 'public static string Server = Environment.GetEnvironmentVariable("PMS_SERVER") ?? @".\\\\SQLEXPRESS";'.replace('\\\\\\\\', '\\\\'), s)
s, n2 = re.subn(r'public static string\[\] Alternates = \{[^}]*\};', 'public static string[] Alternates = { };', s)
if n1 != 1 or n2 != 1:
    sys.exit('PATCH FAILED: server list in Server.cs')
s = s.replace('@".\\\\SQLEXPRESS"', '@".\\SQLEXPRESS"')
write(S, s)

for d, _, files in os.walk(MON):
    for f in files:
        if f.lower().endswith(TEXT):
            p = os.path.join(d, f)
            s = read(p)
            if 'ARUP Site Monitor' in s or 'ARUP Phase 2-2 PPC database' in s:
                write(p, s.replace('<span>ODCC · Planning &amp; Project Control</span>', '<span>Soleh Iran</span>').replace('ARUP Site Monitor', 'PMS MANAGER Site Monitor').replace('ARUP Phase 2-2 PPC database', 'PMS MANAGER database').replace('Phase 2-2</div>', 'Soleh Iran</div>'))
patch(C, "tk.Label(tx, text='PPC Importer', bg='white'", "tk.Label(tx, text='PMS MANAGER Importer', bg='white'")
patch(C, "ui_monitor.install(self, self.nb, 'PPC Importer', 'Phase ' + ('1' if phase.IS_P1 else '2-2'),", "ui_monitor.install(self, self.nb, 'Importer', 'Soleh Iran',")

# ---------------------------------------------------------------- Soleh Iran's app: no ODCC / ARUP name, logo or credit anywhere
H = os.path.join(ROOT, 'host')
ASSET = (('odcc_full.png', 'logo_full.png', 'soleh_logo.png'), ('odcc_header.png', 'logo_header.png', 'soleh_header.png'), ('odcc_about.png', 'logo_about.png', 'soleh_about.png'),
         ('odcc.ico', 'app.ico', 'soleh.ico'), ('icon_256.png', 'icon_256.png', 'soleh_icon.png'), ('icon_64.png', 'icon_64.png', 'soleh_icon.png')) + \
        tuple(('icon_%d.png' % n, 'icon_%d.png' % n, 'soleh_icon_%d.png' % n) for n in (16, 24, 32, 48))
for d in (os.path.join(MON, 'web', 'img'), os.path.join(PY, 'assets'), os.path.join(CORE, 'assets')):
    for f in os.listdir(d):
        if f.lower().startswith(('odcc', 'universal', 'icon_256_plain')):
            os.remove(os.path.join(d, f))
    for _, new, ours in ASSET:
        shutil.copy2(os.path.join(H, ours), os.path.join(d, new))
BRAND = [('ODCC - Oil Design and Construction Co.  |  Planning &amp; Project Control', 'Soleh Iran'), ('ODCC - Oil Design and Construction Co.  |  Planning & Project Control', 'Soleh Iran'),
         ('ODCC - Oil Design and Construction Co.', 'Soleh Iran'), ('ODCC - Planning & Project Control', 'Soleh Iran'), ('ODCC Planning &amp; Project Control', 'Soleh Iran'),
         ('ODCC Planning & Project Control', 'Soleh Iran'), ('ODCC PPC Importer', 'PMS MANAGER Importer'), ('ODCC.PPCImporter', 'SolehIran.PMSManager'),
         ('ODCC-PPC-Importer-2026', 'SolehIran-PMS-Manager'), ('ODCC-Universal-2026', 'SolehIran-PMS-Manager-U'),      # keys of saved-login files: a new app, nothing to migrate
         ('name="ODCC"', 'name="Soleh Iran"'), ('ARUP Site Monitor', 'PMS MANAGER Site Monitor'), ('ARUP Access Manager', 'Access Manager'), ('ARUP Universal', 'PMS MANAGER'),
         ('ARUP_EMBEDDED', 'PMS_EMBEDDED'), ('ARUP_RUN_FILE', 'PMS_RUN_FILE'), ('Planning &amp; Project Control', 'Soleh Iran'), ('Planning & Project Control', 'Soleh Iran'),
         ('PPC Importer', 'PMS MANAGER Importer'), ('PPC IMPORTER', 'PMS MANAGER IMPORTER'),     # also the SQL Application Name and lock texts: written and read through the same names
         ('ODCC logo', 'app logo'), ('ODCC icon', 'app icon'), ('ODCC-teal', 'teal'), ('ARUP network', 'office network')] + [(old, new) for old, new, _ in ASSET if old != new]
drop(os.path.join(MON, 'ToUniversal.cs'))

# ---------------------------------------------------------------- Site Monitor for one company (Soleh Iran): no contractors, no MOM / PDFs / 2D plan, no About
W = os.path.join(MON, 'web')
patch(os.path.join(W, 'app.js'), 'function buildNav() {',
      "for (const k of ['cpms', 'mom', 'pdf', 'p2d']) { const i = PAGES.findIndex(p => p.id === k); if (i >= 0) PAGES.splice(i, 1); }      // pages Soleh does not use\nfunction buildNav() {")
patch(os.path.join(W, 'core.js'), """const CTR = {
  all: { key: 'all', name: 'Whole project', short: 'Whole', ids: null, color: '#2bb3a3' },
  FRJ: { key: 'FRJ', name: 'Farjod (Sekaf & Farjoud)', short: 'Farjod', ids: [4], spi: 'Sekaf & Farjoud', sheets: ['FRJE', 'FRJP'], tq: /frj|skf|sek|farj/i, color: '#f08a5d' },
  EHD: { key: 'EHD', name: 'Ehdas', short: 'Ehdas', ids: [5], spi: 'Ehdas', sheets: ['Ehds'], tq: /ehd/i, color: '#a17be0' },
  SOI: { key: 'SOI', name: 'Soleh Iran', short: 'Soleh', ids: [3], spi: 'Soleh Iran', sheets: ['SOL1', 'SOL2'], tq: /sol/i, color: '#4f9fe8' },
};""", """const CTR = {      // one company: the whole database is Soleh Iran's
  all: { key: 'all', name: 'Soleh Iran', short: 'Soleh Iran', ids: null, color: '#2bb3a3' },
};""")
patch(os.path.join(W, 'core.js'), """const SHEETS = {
  'FRJE': { ctr: 'FRJ', label: 'FRJE · Farjod extra piling' }, 'FRJP': { ctr: 'FRJ', label: 'FRJP · Farjod piling' },
  'SOL1': { ctr: 'SOI', label: 'SOL1 · Soleh Iran PMS 1' },
  'SOL2': { ctr: 'SOI', label: 'SOL2 · Soleh Iran PMS 2' }, 'Ehds': { ctr: 'EHD', label: 'Ehds · Ehdas' },
};""", "const SHEETS = {};      // contractors' own sheets: none")
patch(os.path.join(W, 'index.html'), '<div class="seg" id="ctrSeg"></div>', '<div class="seg" id="ctrSeg" style="display:none"></div>')
patch(os.path.join(W, 'index.html'), '    <button class="ghost sm" id="btnAbout" title="Version, updates, developer"><i class="ico i-info"></i>About</button>\n', '')
patch(os.path.join(W, 'app.js'), "  $('#btnAbout').onclick = () => showAbout();\n", '')
patch(os.path.join(W, 'smart.js'), "Promise.all([searchIndex(), apiRows('momdocs', { q, inside: 1 }).catch(() => []), apiRows('momactions', { q, state: 'all' }).catch(() => [])])",
      'Promise.all([searchIndex(), [], []])')
patch(os.path.join(W, 'smart.js'), "Searches activities, contractors' sheets, tags (concrete, piling, steel), MOM &amp; letters, actions, job titles, machines and pages.",
      'Searches activities, tags (concrete, piling, steel), job titles, machines and pages.')
# Reports page (PDF / Excel of progress, daily activities, manpower & machinery, PMS items) and a plain note when no daily file is loaded yet
patch(os.path.join(MON, 'Server.cs'), '    public static string Database = "PPC_Progress";',
      '    public static string Database = Environment.GetEnvironmentVariable("PPC_DB") ?? "PPC_Progress";      // the window passes its database (PPC_Soleh, or PPC_Soleh_Demo for the demo)')
patch(os.path.join(MON, 'Server.cs'), '        b.ConnectTimeout = timeout;\n',
      '        b.ConnectTimeout = Math.Max(timeout, 60);      // the first sign-in of a new program can take 20-50 s on a busy PC (secure handshake); 15 s gave "Cannot reach"\n')
patch(os.path.join(CORE, 'ppc', 'db.py'), 'def conn_string(c, timeout=20):', 'def conn_string(c, timeout=60):      # PMS MANAGER: a busy PC can take 20-50 s for the first sign-in')
shutil.copy2(os.path.join(ROOT, 'vendor_src', 'reports.js'), os.path.join(W, 'reports.js'))
# Importer: with no conn.json the default server is Soleh's DATABASE_SOLE too (the window always writes conn.json; this is the fallback)
patch(os.path.join(CORE, 'ppc', 'db.py'), r"r'PPC-DAVOODI\DATABASE_POWERBI'", r"r'DESKTOP-F1N473V.SIA.Local\DATABASE_SOLE'", count=2)
# Importer: Soleh Iran's own daily report "Daily Report(1405.09.16)-(07-12-2026).xlsb" loads as a daily PMS (vendor_src\soleh_daily.py)
shutil.copy2(os.path.join(ROOT, 'vendor_src', 'soleh_daily.py'), os.path.join(CORE, 'ppc', 'soleh_daily.py'))
patch(os.path.join(CORE, 'ppc', 'parsers.py'), "    if n.startswith('csm-dr-p2'):",
      "    if n.startswith('csm-dr-p2') or (n.startswith('daily report') and n.endswith(('.xlsb', '.xlsx', '.xlsm'))):      # PMS MANAGER: + Soleh's daily report")
patch(os.path.join(CORE, 'load.py'), "        elif kind == 'DailyPMS':\n            cut = None if dry else actual_curve_cutoff(name)",
      "        elif kind == 'DailyPMS' and name.lower().startswith('daily report'):      # PMS MANAGER: Soleh Iran's own daily report\n"
      "            from ppc import soleh_daily\n"
      "            res = soleh_daily.parse(local, name=name)\n"
      "            if as_date:\n"
      "                res.data_date = as_date\n"
      "        elif kind == 'DailyPMS':\n            cut = None if dry else actual_curve_cutoff(name)")
# Importer: how each kind of Soleh file is imported lives in the database (imp.FileRule, vendor_src\filerules.py), read before generic_rules.json
shutil.copy2(os.path.join(ROOT, 'vendor_src', 'filerules.py'), os.path.join(CORE, 'ppc', 'filerules.py'))
patch(os.path.join(CORE, 'generic_import.py'), "            head[k] = ' '.join(out)\n",
      "            dv = [v for v in out if re.fullmatch(r'\\d{4}-\\d{2}-\\d{2}', v)]      # PMS MANAGER: a date over/under a counter or label -> the date\n            head[k] = dv[0] if dv and len(hrows) > 1 else ' '.join(out)\n")
patch(os.path.join(CORE, 'generic_import.py'), "        if header_row is None:\n            for r, cells in grid[:30]:\n                if sum(isinstance(v, str) and not v.startswith('#') for v in cells.values()) >= 2:\n                    header_row = r\n                    break\n            else:\n                header_row = grid[0][0]\n        hrows, mode = [header_row], '+'\n",
      "        if header_row is None:      # PMS MANAGER: Soleh's sheets have title / report-number rows above the header: take the row\n            # with the most text cells in the first 30, plus the row right above / below when it is a second header row\n            def txt(c):\n                return len({v.strip() for v in c.values() if isinstance(v, str) and v.strip() != '' and not v.startswith('#')})      # distinct: a dragged row repeats one text\n            top = grid[:30]\n            best = max(top, key=lambda rc: (txt(rc[1]), -rc[0]))\n            hrows = [best[0]]\n            if txt(best[1]) < 2:\n                hrows = [grid[0][0]]\n            else:\n                near = {r: c for r, c in top}\n                tcols = [k for k, v in best[1].items() if isinstance(v, str) and v.strip()]\n                for r in (best[0] - 1, best[0] + 1):\n                    c = near.get(r)      # a second header row: enough text, and no numbers under the header's text cells\n                    if c and txt(c) >= 3 and 2 * txt(c) >= txt(best[1]) and txt(c) > sum(isinstance(c.get(k), float) for k in tcols):\n                        hrows.append(r)\n\n                def dates(c):\n                    return sum(isinstance(v, float) and v.is_integer() and 20000 < v < 80000 for v in c.values())\n                above = [(dates(c), r) for r, c in top if r < min(hrows)]\n                if above and max(above)[0] >= 10:      # a row of plan dates above the header (CBS, Overall PMS): keeps the date columns\n                    hrows.append(max(above)[1])\n                hrows.sort()\n        else:\n            hrows = [header_row]\n        mode = '+'\n")
patch(os.path.join(CORE, 'generic_import.py'), "            types = col_types(cols, rows)\n            log(f'   {sh} -> imp.{tname}: ",
      "            types = col_types(cols, rows)\n            cells, size = [], 600      # PMS MANAGER: SQL Server holds at most 8060 bytes in a row; columns past that go to imp.<table>__Cells\n            extra = []\n            for c in cols:      # a text value takes up to 24 bytes in the row (longer ones move off the row), a number 8\n                w = 8 if types[c] == 'float' else 2 + min(24, 2 * max((len(str(d[c])) for _, d in rows if d.get(c) is not None), default=0))\n                if extra or size + w > 6500:\n                    extra.append(c)\n                else:\n                    size += w\n            if extra:\n                xs = set(extra)\n                cells = [{'_RowNo': r, 'Column': c[:200], 'Value': d[c] if isinstance(d[c], float) else None,\n                          'ValueText': None if isinstance(d[c], float) else str(d[c])[:4000]} for r, d in rows for c in extra if d.get(c) is not None]\n                cols = [c for c in cols if c not in xs]\n                rows = [(r, {k: v for k, v in d.items() if k not in xs}) for r, d in rows]\n                types = {c: types[c] for c in cols}\n                log(f'   {sh}: a row is too wide for one table: the last {len(extra)} columns go to imp.{tname}__Cells ({len(cells)} values)')\n            log(f'   {sh} -> imp.{tname}: ")
patch(os.path.join(CORE, 'generic_import.py'), '            # replace: remove the older rows of the same file name\n            db.query(f"DELETE imp.[{tname}] WHERE {same} AND _ImportID <> {imp_id}")\n',
      '            if cells:      # PMS MANAGER: the columns that did not fit in the row (see above)\n                ct = f\'{tname}__Cells\'\n                db.query(f"IF OBJECT_ID(N\'imp.{ct}\') IS NULL CREATE TABLE imp.[{ct}] ([_SourceFile] nvarchar(400), [_FileDate] date, "\n                         f"[_Sheet] nvarchar(200), [_RowNo] int, [_ImportID] int, [Column] nvarchar(200), [Value] float, [ValueText] nvarchar(4000))")\n                for d in cells:\n                    d.update({\'_SourceFile\': name, \'_FileDate\': fdate, \'_Sheet\': sh, \'_ImportID\': imp_id})\n                db._cols_cache.pop((db.DATABASE, f\'imp.{ct}\'), None)\n                p3 = p + \'.cells.tsv\'\n                try:\n                    db.write_tsv(p3, f\'imp.{ct}\', cells)\n                    db.bcp_in(f\'imp.{ct}\', p3)\n                except Exception:\n                    db.query(f"DELETE imp.[{tname}] WHERE _ImportID = {imp_id}; DELETE imp.[{ct}] WHERE _ImportID = {imp_id}; "\n                             f"DELETE imp.ImportLog WHERE ImportID = {imp_id}")\n                    raise\n                db.query(f"DELETE imp.[{ct}] WHERE {same} AND _ImportID <> {imp_id}")\n            # replace: remove the older rows of the same file name\n            db.query(f"DELETE imp.[{tname}] WHERE {same} AND _ImportID <> {imp_id}")\n')
patch(os.path.join(CORE, 'importer_core.py'), '                    pass  # no readable table (scan, other layout): stays a library file\n\n    def short_kind(self):',
      "                    pass  # no readable table (scan, other layout): stays a library file\n            if rule and not self.name.lower().endswith(LIB_EXT):      # PMS MANAGER: a saved rule (imp.FileRule) means a table, also for files on a share\n                self.lib, self.what = None, rule.get('name') or self.what\n\n    def short_kind(self):")
patch(os.path.join(CORE, 'generic_import.py'), '    import json\n    if not os.path.exists(RULES_FILE):',
      "    import json\n    from ppc import filerules      # PMS MANAGER: the database's rules (imp.FileRule) first\n    r = filerules.rule_for(filename)\n    if r:\n        return r\n    if not os.path.exists(RULES_FILE):")
patch(os.path.join(CORE, 'ppc', 'parsers.py'), "def detect(name):\n    n = name.lower()\n",
      "def detect(name):\n    from . import filerules      # PMS MANAGER: a rule with Generic = 1 sends the file to the table reader\n    if filerules.force_generic(name):\n        return None\n    n = name.lower()\n")
patch(os.path.join(W, 'index.html'), '<script src="/app.js?v=17"></script>', '<script src="/reports.js?v=17"></script><script src="/app.js?v=17"></script>')
patch(os.path.join(W, 'app.js'), '  try { await p.fn(v);', "  if (!S.days.length && !p.admin && !['rep', 'map'].includes(p.id)) { v.innerHTML = `<div class=\"empty\">${tr('No daily reports loaded yet. Import a daily PMS file with the Importer first.')}</div>`; return; }      // empty database: a plain note instead of \"Could not load\"\n  try { await p.fn(v);")

# the Importer without the Documents page and menu
patch(os.path.join(CORE, 'docs_ui.py'), "TABS = [('lib', '  🔍 Documents  ', lambda p: LibraryWindow(p))]", 'TABS = []      # PMS MANAGER: no Documents page')
patch(os.path.join(CORE, 'importer_core.py'), '            docs_ui.add_menu(self, m)\n', '            pass      # PMS MANAGER: no Documents menu\n')

# the Importer without our office: no Z: share (folder watch, "this week's new files", "what is missing"), no Phase 1 / Phase 2-2
IC = os.path.join(CORE, 'importer_core.py')
patch(os.path.join(CORE, 'ppc', 'phase.py'), r"""PHASES = {
    '2': {'label': 'Phase 2-2', 'database': 'PPC_Progress',
          'root': r'Z:\PPC\Global\1-Office\2-Phase 2.2\4-Reporting', 'folder_mark': '2-phase 2.2'},
    '1': {'label': 'Phase 1', 'database': 'PPC_Progress_P1',
          'root': r'Z:\PPC\Global\1-Office\1-Phase 2.1\2-Reporting & Presention', 'folder_mark': '1-phase 2.1'},
}""", r"""PHASES = {      # PMS MANAGER: one company, one database
    '2': {'label': 'Soleh Iran', 'database': 'PPC_Progress', 'root': '', 'folder_mark': '\\0'},
}""")
patch(IC, "f'ODCC - Planning & Project Control, {phase.INFO[\"label\"]}'", "'Soleh Iran'")
patch(IC, "                ('new', '\U0001f4e5', 'Waiting on Z:', 1, 0, self.home_load_new),\n", '')
# home: the 4 cards left in one row, as tall as their text (no empty slot, no stretched rows)
patch(IC, "'Last quick check', 1, 1,", "'Last quick check', 0, 3,")
patch(IC, "        for c in range(3):\n            grid.columnconfigure(c, weight=1, uniform='c')\n        for r in range(3):\n            grid.rowconfigure(r, weight=1)\n",
      "        for c in range(4):\n            grid.columnconfigure(c, weight=1, uniform='c')\n")
patch(IC, "grid.pack(fill='both', expand=True, padx=8, pady=4)\n        self.home_bg", "grid.pack(fill='x', anchor='n', padx=8, pady=4)\n        tk.Frame(f, bg=top.cget('bg')).pack(fill='both', expand=True)      # the free space goes below the cards\n        self.home_bg")
# one database for everything: no phase selector, no phase menu, no saved phase
patch(IC, "        if str(_s.get('phase', '2')) in ('1', '2'):", "        if str(_s.get('phase', '2')) == '2':")
patch(IC, """        ph = tk.Frame(head, bg=PHASE_COLOR[phase.PHASE])
        tk.Label(ph, text='Project phase:', bg=PHASE_COLOR[phase.PHASE], fg='white', font=('Segoe UI', 10, 'bold')).pack(side='left', padx=(8, 4), pady=4)
        self.v_phase_box = tk.StringVar(value=PHASE_CHOICES[phase.PHASE])
        cb = ttk.Combobox(ph, textvariable=self.v_phase_box, values=[PHASE_CHOICES['2'], PHASE_CHOICES['1']], state='readonly', width=30)
        cb.pack(side='left', padx=(0, 8), pady=4)
        cb.bind('<<ComboboxSelected>>', lambda e: self.switch_phase(next(k for k, v in PHASE_CHOICES.items() if v == self.v_phase_box.get())))
""", '')
patch(IC, """        ph = tk.Menu(m, tearoff=0)
        self.v_phase = tk.StringVar(value=phase.PHASE)
        for k in ('2', '1'):
            ph.add_radiobutton(label=PHASE_CHOICES[k] + ('   (default)' if k == phase.DEFAULT else ''), value=k,
                               variable=self.v_phase, command=lambda: self.switch_phase(self.v_phase.get()))
""", '')
patch(IC, """self.title(f'PPC Importer - {phase.INFO["label"]} - Excel to {db.DATABASE} database')""", """self.title(f'PPC Importer - Excel to {db.DATABASE} database')""")
patch(IC, "f'today is {T.both(dt.date.today())}   ·   {phase.INFO[\"label\"]}'", "f'today is {T.both(dt.date.today())}'")
patch(IC, "                out['new'] = T.new_files()\n", "                pass      # PMS MANAGER: no Z: share to scan\n")
patch(IC, """        A("\u2605 Load this week's new files", self.home_load_new, "Adds this week's new files to the list and opens "
          'the Import tab - check the list, then press Import.', ORANGE).pack(side='left', padx=(0, 6))
""", '')
patch(IC, "        A('What is missing', self.show_missing, 'Files on Z: that are not in the database.', '#5b6770').pack(side='left', padx=6)\n", '')
patch(IC, "'Shortcuts:  Ctrl+N new files   Ctrl+O add files", "'Shortcuts:  Ctrl+O add files")
patch(IC, "        k('<Control-n>', lambda e: self.add_new())\n", '')
patch(IC, "        f.add_command(label=\"Add this week's new files\", command=self.add_new)\n", '')
patch(IC, "        f.add_command(label='Open the PPC-SQL folder', command=lambda: os.startfile(HERE))\n", '')
patch(IC, "        t.add_command(label='What is missing ...', command=self.show_missing)\n", '')
# shared load lock: one held by this PC's own importer that is no longer running (crash, closed, updated) is left over at once, not after 90 min
patch(os.path.join(CORE, 'app_tools.py'), "    return {'holder': h[0], 'what': h[1], 'since': h[2], 'quiet_min': q, 'stale': q >= DB_LOCK_STALE_MIN}\n",
      "    who, _, pid = (h[0] or '').rpartition('#')\n"
      "    dead = who == me().rpartition('#')[0] and pid.isdigit() and pid_alive(pid) is False\n"
      "    return {'holder': h[0], 'what': h[1], 'since': h[2], 'quiet_min': q, 'stale': q >= DB_LOCK_STALE_MIN or dead, 'dead': dead}\n")
# PMS MANAGER closes the Importer with taskkill, so its lock stays: a lock left on this PC is cleared without asking; another PC's lock can be forced open after a warning
patch(IC, "        if messagebox.askyesno('Left-over lock', ",
      "        if li['alive'] is False or messagebox.askyesno('Left-over lock', ")
patch(IC, "        if i.get('stale') and messagebox.askyesno('Left-over shared lock', ",
      "        if i.get('stale') and (i.get('dead') or messagebox.askyesno('Left-over shared lock', ")
patch(IC, "'It looks left over (PC switched off or crashed). Clear it and continue?'):\n",
      "'It looks left over (PC switched off or crashed). Clear it and continue?')):\n")
patch(IC, "        messagebox.showwarning('Another PC is loading', f'Cannot {what} now: {T.db_lock_text(i)} is loading into the database.\\n\\n'\n                               'Two loads at the same time break each other. Try again in a few minutes.')\n        return False\n",
      "        if messagebox.askyesno('Another PC is loading', f'{T.db_lock_text(i)} is loading into the database.\\n\\n'\n                               'Two loads at the same time break each other. Only if that PC is not really loading now: '\n                               'force the lock open and continue?', default='no'):\n            T.db_lock_clear()\n            return self.lock_ok(what)\n        return False\n")

# no start-up splash: the Importer only runs docked in PMS MANAGER, whose tile already says "Opening ..."
patch(IC, '            self._close_splash = extras.splash(self)\n', '            self._close_splash = lambda: None      # PMS MANAGER: no separate start-up window\n')

# ---------------------------------------------------------------- rename databases
#, strip ODCC server names and PC paths
for base in (PY, MON):
    for d, _, files in os.walk(base):
        for f in files:
            if not f.lower().endswith(TEXT):
                continue
            p = os.path.join(d, f)
            s = old = read(p)
            for a, b in RENAME:
                s = re.sub(a, b, s, flags=re.I)
            for a, b in BRAND:
                s = s.replace(a, b)
            s = re.sub(r'PPC-DAVOODI(?=\\|,|:)', '.', s, flags=re.I)
            s = re.sub(r'PPC-DAVOODI', 'localhost', s, flags=re.I)
            s = re.sub(r'192\.168\.138\.\d+', '127.0.0.1', s)
            if s != old:
                write(p, s)

# the SQL helper is compiled again from the renamed source
tools = os.path.join(CORE, 'tools')
drop(os.path.join(tools, 'ppcsql.exe'))
subprocess.check_call([r'C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe', '-nologo', '-optimize', '-platform:anycpu', '-out:' + os.path.join(tools, 'ppcsql.exe'),
                       '-r:System.Data.dll', os.path.join(tools, 'ppcsql.cs')])

# ---------------------------------------------------------------- check: nothing of ODCC's server / databases left in any file
bad = []
OURS = {open(os.path.join(H, f), 'rb').read() for f in os.listdir(H) if f.startswith('soleh')}
for d, _, files in os.walk(SRC):
    for f in files:
        if f.lower().endswith(('.png', '.ico', '.jpg', '.jpeg', '.gif', '.bmp', '.svg', '.webp')) and open(os.path.join(d, f), 'rb').read() not in OURS:
            bad.append('image not Soleh\'s: ' + os.path.relpath(os.path.join(d, f), SRC))
    for f in files:
        b = open(os.path.join(d, f), 'rb').read().lower()
        for w in FORBIDDEN:
            if w.lower().encode() in b or w.lower().encode('utf-16-le') in b:
                bad.append('%s: %s' % (w, os.path.relpath(os.path.join(d, f), SRC)))
    for f in files:
        if f.lower() in ('conn.dat', 'conn.json', 'connection.txt'):
            bad.append('saved login: ' + os.path.join(d, f))
if bad:
    sys.exit('NOT CLEAN:\n' + '\n'.join(bad[:40]))
print('vendored and clean ->', SRC)
