# 1. Message to IT

Subject: Symantec false positive - our own application "PMS MANAGER" (PC <pc name>)

Hello,
Symantec Endpoint Protection on <pc name> quarantined two programs that Planning & Project Control builds in-house:

| Time (2026-12-02) | Detection | File |
|---|---|---|
| 09:38:44 | Heur.AdvML.D | <build folder>\dist\PMS MANAGER\PMS MANAGER.exe |
| 09:40:45 | Heur.AdvML.D | <build folder>\dist\PMS MANAGER\bin\PMS Monitor.exe |

PMS MANAGER is a reporting tool for project progress: it imports Excel files into a local SQL Server database and shows
progress pages. It is compiled on this PC from our source, which we can show you. It listens only on 127.0.0.1, starts its own two helper
programs, and can back up and restore its own database. It connects to GitHub to download its own updates, and can send
its developer the PC's name, a device code, the app version, the time of use and error reports (no project data). It is signed only with our self-made certificate
(<certificate name>, thumbprint <thumbprint>).

Please:
1. Check the two quarantined files and, if you agree they are safe, restore them.
2. Add an exception for the folder <build folder>\dist (or for the files / our certificate, as your policy prefers).
3. Submit them to Broadcom as false positives.
4. Tell us whether the company can issue or buy a code-signing certificate for our in-house tools.

Thank you.

# 2. Broadcom false-positive form (https://symsubmit.symantec.com/false_positive)

- Product: Symantec Endpoint Protection. Detection: Heur.AdvML.D.
- File: the quarantined PMS MANAGER.exe / PMS Monitor.exe (IT can export them from quarantine; do not rebuild first, a rebuild is a new file).
- Description: In-house .NET Framework 4 desktop application of <department> (project progress reporting). Compiled
  locally from our own source, signed with a self-made certificate. No installer: a 127.0.0.1 web server for its own window, and a
  local SQL Server database. Outgoing HTTPS only: its updates from GitHub, and usage and error reports to its developer. Detected only by the machine-learning heuristic.
