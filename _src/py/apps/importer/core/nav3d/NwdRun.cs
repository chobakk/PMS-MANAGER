using System;
using System.IO;
using System.Reflection;
using Autodesk.Navisworks.Api.Automation;

static class NwdRun
{
    static readonly string NavDir = System.IO.Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), @"Autodesk\Navisworks Manage 2026");
    static int Main(string[] a)
    {
        // usage: NwdRun <nwd> <plugin.dll> <out.tsv> <explore|full>
        AppDomain.CurrentDomain.AssemblyResolve += (s, e) =>
        {
            string f = Path.Combine(NavDir, new AssemblyName(e.Name).Name + ".dll");
            return File.Exists(f) ? Assembly.LoadFrom(f) : null;
        };
        return Go(a);
    }
    static int Go(string[] a)
    {
        NavisworksApplication app = null;
        try
        {
            app = new NavisworksApplication();
            app.Visible = false;
            app.DisableProgress();
            app.AddPluginAssembly(a[1]);
            Console.WriteLine("opening " + a[0] + " " + DateTime.Now);
            app.OpenFile(a[0]);
            Console.WriteLine("opened " + DateTime.Now);
            string[] pa = new string[a.Length - 2]; Array.Copy(a, 2, pa, 0, pa.Length);
            int r = app.ExecuteAddInPlugin("NwdExport.ARUP", pa);
            Console.WriteLine("plugin returned " + r + " " + DateTime.Now);
            return 0;
        }
        catch (Exception e) { Console.WriteLine("ERROR " + e); return 1; }
        finally { if (app != null) { try { app.Dispose(); } catch { } } }
    }
}
