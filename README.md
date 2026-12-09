# PMS MANAGER (Soleh Iran) - 1.0.0, 2026-12-02

Importer + Site Monitor in one window, on its own databases `PPC_Soleh` / `PPC_Soleh_Docs` (this PC: .\DATABASE_POWERBI).

## State
**On the Desktop, self-tested, not sent to Soleh.** Symantec quarantined the first rebuild (Heur.AdvML.D, 09:38/09:40). The plot-plan
PDFs and pdf.js were never for Soleh anyway (see "Left out"); dropping them shrank `PMS Monitor.exe` from 9.4 MB to 0.9 MB, and the next
three rebuilds, including the Desktop copy, were not touched by Symantec. That is not a proven fix - a large bundle of embedded
resources is one plausible trigger among several (also: brand-new, never-seen binaries get the heaviest ML scrutiny; see
`Symantec-request.md`). The IT/certificate request is still worth sending, especially before Soleh's own PC sees this file.

## Database server
The default is Soleh's SQL Server **`DESKTOP-F1N473V.SIA.Local\DATABASE_SOLE`** (`Db.DefaultServer` in host\Host.cs; also the Importer's
fallback in ppc\db.py through vendor.py). The app tries it first, every start, then the server remembered from last time
(`%LOCALAPPDATA%\PMS MANAGER\server.txt`), the same server by address `172.17.85.61,1433`, then the local instances `.\DATABASE_SOLE`, `.\SQLEXPRESS`, `.`, `.\DATABASE_POWERBI`. Windows login only: on another PC the Windows user needs
a login on DATABASE_SOLE. From the ARUP site the SIA network blocks 172.17.85.61 (network IT must allow TCP 1433 / UDP 1434).

## Build and updates (GitHub)
- Every push to `main` runs `.github/workflows/build.yml` on Windows: `build.ps1 -NoVendor` builds the committed `_src`, and the exe is
  published as release `v1.1.<run number>`.
- The app asks GitHub for the latest release when it starts (8 s limit; offline or blocked = it just opens). If the release is newer it asks,
  downloads the exe next to itself, swaps the files and restarts (`host\Update.cs`). The PC needs to reach github.com and
  objects.githubusercontent.com, and the exe's folder must be writable.
- Local builds (`build.ps1` without `-NoVendor`) first refresh `_src` from UniversalApp / PPC-Viewer with `vendor.py`, are version 1.1.0
  and never update themselves. Commit the refreshed `_src` so GitHub builds the same code.
- Soleh's own daily report (`Daily Report(1405.09.16)-(07-12-2026).xlsb`) loads as a daily PMS: `vendor_src\soleh_daily.py`.

## Files
`build.ps1` (runs `vendor.py`, builds), `host\` (window, sign-in, database restore/export, self-test), `db\make_soleh_db.sql`.

## Reused
- Site Monitor: PPC-Viewer\src, copied and patched at build time.
- Importer: PPC-SQL, through UniversalApp's vendor step, embed frame and window launcher; PyInstaller from UniversalApp\.venv.
- Window and sign-in hash: forked from UniversalApp\host. Schema: DBCC CLONEDATABASE (no data) of PPC_Progress / PPC_Contractors.

## Left out on purpose
All ODCC data (only calendar, phase/unit/discipline/trade/machine lists, contractors ODCC + Soleh); server names and saved logins;
3D plant model and tag positions; weekly report (Neo) deck; Power BI; risk register seed; Phase 1; auto-update; user management
(one account, created at first start).
Also dropped (2026-12-02, after the first Symantec quarantine): the unit plot-plan PDFs and the pdf.js viewer (Site Monitor web\maps,
web\vendor) - they were ODCC's drawings, not Soleh's, and the Plot Map page fails gracefully (an error message) without them.

## Move the database
In the app (administrator, home screen): "Move database ..." writes a folder with the app and both .bak files. On Soleh's PC install
SQL Server 2025 Express (instance SQLEXPRESS; older versions cannot restore), copy the folder, start the exe, "Restore database".
An existing database is never replaced. Accounts travel inside the database.

## Checked
- Self-test on the first build: account rules, both apps start, Site Monitor and window sessions only on PPC_Soleh, hand-over folder written.
- Backup + restore of both databases under test names (T-SQL, same statements as the app).
- Vendor step fails if an ODCC database / server name or saved login is left in any source file.

## Not checked
The window on screen (docked Importer, Site Monitor pages, restore screen); the app's own restore button; whether Soleh's own PC
(different Symantec policy, no reputation history at all for this exe) also lets it through; any Soleh file (none received yet);
a PC without Python / with SQL Express.
Self-test: `D:\CLAUDE\_tmp\pmsm\app\PMS MANAGER.exe --selftest <report> <folder>` (set PMS_DATA to a folder on D:).
