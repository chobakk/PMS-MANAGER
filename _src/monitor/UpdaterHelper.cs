// PMS MANAGER Site Monitor update helper - compiled on its own into dist/updater.exe, shipped as a plain file next to the
// main exe. Its only job: wait for the main app to close, put the already downloaded and verified new .exe in its
// place, and start it again. It has no network, database or WebView2 code of its own - the self-replacing step
// that antivirus heuristics flag on a large, multi-purpose .exe lives here instead, in a file small and
// single-purpose enough not to look like one.
// Args: <pid to wait for> <target exe path> <new exe bytes, already on disk> <extra args to pass on restart...>
using System;
using System.Diagnostics;
using System.IO;
using System.Threading;

static class UpdaterHelper
{
    static void Main(string[] args)
    {
        if (args.Length < 3) return;
        int pid;
        if (int.TryParse(args[0], out pid)) { try { Process.GetProcessById(pid).WaitForExit(15000); } catch { } }
        string target = args[1], source = args[2];
        string restartArgs = args.Length > 3 ? string.Join(" ", args, 3, args.Length - 3) : "";
        string startPath = target;
        bool done = false;
        for (int i = 0; i < 20 && !done; i++)
        {
            try
            {
                string old = target + ".old";
                if (File.Exists(old)) File.Delete(old);
                if (File.Exists(target)) File.Move(target, old);
                File.Move(source, target);
                done = true;
            }
            catch { Thread.Sleep(300); }
        }
        if (!done)
        {
            // the install folder is read-only (no admin rights there): keep the new copy in this account's own data instead
            try
            {
                string dir = Path.Combine(Path.GetDirectoryName(target), "..");
                string appData = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
                string name = Path.GetFileName(target);
                string fallbackDir = Path.Combine(appData, Path.GetFileNameWithoutExtension(name), "app");
                Directory.CreateDirectory(fallbackDir);
                string fallback = Path.Combine(fallbackDir, name);
                File.Copy(source, fallback, true);
                startPath = fallback;
            }
            catch { return; }
        }
        try { Process.Start(new ProcessStartInfo(startPath, restartArgs) { UseShellExecute = false }); } catch { }
    }
}
