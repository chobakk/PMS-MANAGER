# PMS MANAGER

Windows app for following the progress of a construction project. It has two parts in one window: an **Importer** that loads Excel progress files into SQL Server, and a **Site Monitor** that shows the results.

## Install and update
- Download `PMS.MANAGER.exe` from the [latest release](../../releases/latest) and run it. It needs a SQL Server it can sign in to with Windows login.
- Every time the app opens it asks GitHub for the latest release and downloads a newer one next to itself in the background (offline or blocked = it just works on). The file is checked against the release's SHA-256 and its own version number, and goes in by itself at the next start, or at once with "Update ready" in the top bar (`host/Update.cs`). If the new version does not run on the PC, the old one is put back. The PC must reach api.github.com, github.com and *.githubusercontent.com, and the exe's folder must be writable.

## What the app tells its developer
Off until `Report.Url` in `host/Report.cs` has an address. With an address: this app tells its developer the device's name, a device code, the app version and when the app was last used. If the app crashes, it sends a technical error report (error type and stack, never the message text). Feedback goes only when a person writes it in About. Project data, user names and file names are not sent. The developer can also show a notice, ask for an update, or block a device.

## Database
- Two databases: one for progress data, one for documents.
- At every start the app tries its default server first (`Db.DefaultServer` in `host/Host.cs`; the Importer's fallback is in `ppc/db.py`), then the server remembered from last time (`%LOCALAPPDATA%\PMS MANAGER\server.txt`), then the usual local instances.
- Every Windows user needs a login on that SQL Server.

### Move the database
In the app (administrator, home screen), "Move database ..." writes a folder with the app and both `.bak` files. On the new PC install SQL Server 2025 Express (instance `SQLEXPRESS`; older versions cannot restore), copy the folder, start the exe and choose "Restore database". An existing database is never replaced. Accounts travel inside the database.

## Build and release
- Every push to `main` runs `.github/workflows/build.yml` on Windows: `build.ps1` builds `_src`, and the exe is published as release `v1.2.<run number>` with the commit subjects as its notes. Put `[skip ci]` in the commit message when only documents change, or every user is offered an update.
- Local builds are version 1.1.0 and never update themselves.
- The empty starter databases (`db\template\*.bak`) stay off GitHub, because this repository is public.
- Self-test: `"PMS MANAGER.exe" --selftest <report> <folder>` (`PMS_DATA` sets the data folder).

## Files
| Path | What it is |
|---|---|
| `_src/` | Source of the Site Monitor and the Importer; edit it directly |
| `host/` | Window, sign-in, database restore and export, updates, reports to the developer, self-test |
| `db/` | Script that creates the databases |
| `tools/` | Helper scripts |
| `build.ps1` | Builds the exe |

## Left out on purpose
Project data, saved logins, drawings and the 3D plant model are not part of this repository.
