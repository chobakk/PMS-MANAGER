using System;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using System.Collections.Generic;
using Autodesk.Navisworks.Api;
using Autodesk.Navisworks.Api.Plugins;
using ComApi = Autodesk.Navisworks.Api.Interop.ComApi;
using ComBridge = Autodesk.Navisworks.Api.ComApi.ComApiBridge;
using System.Runtime.InteropServices;

namespace NwdTools
{
    [ComVisible(true)]
    public class TriCb : ComApi.InwSimplePrimitivesCB
    {
        public double[] M = new double[16];
        public List<float> T = new List<float>();
        public void Line(ComApi.InwSimpleVertex a, ComApi.InwSimpleVertex b) { }
        public void Point(ComApi.InwSimpleVertex a) { }
        public void SnapPoint(ComApi.InwSimpleVertex a) { }
        void Add(ComApi.InwSimpleVertex v)
        {
            Array c = (Array)(object)v.coord;
            double x = Convert.ToDouble(c.GetValue(1)), y = Convert.ToDouble(c.GetValue(2)), z = Convert.ToDouble(c.GetValue(3));
            T.Add((float)(x * M[0] + y * M[4] + z * M[8] + M[12]));
            T.Add((float)(x * M[1] + y * M[5] + z * M[9] + M[13]));
            T.Add((float)(x * M[2] + y * M[6] + z * M[10] + M[14]));
        }
        public void Triangle(ComApi.InwSimpleVertex a, ComApi.InwSimpleVertex b, ComApi.InwSimpleVertex c) { Add(a); Add(b); Add(c); }
    }

    // Exports tag-like model items (name + bounding box) to a tab-separated file.
    // parameters: [0] output file, [1] mode "explore" (summary only) or "full"
    [Plugin("NwdExport", "ARUP", DisplayName = "NwdExport")]
    public class NwdExport : AddInPlugin
    {
        static readonly Regex TagRx = new Regex(@"[A-Za-z]{1,4}\s*-\s*\d{4}", RegexOptions.Compiled);

        static readonly Regex PipeRx = new Regex(@"^/[A-Z0-9]{2,5}-\d{2}-\d{3}-", RegexOptions.Compiled);
        static string Clean(string s) { return (s ?? "").Replace("\t", " ").Replace("\r", " ").Replace("\n", " "); }

        static void Tree(ModelItem it, int d, StreamWriter lg)
        {
            if (d > 4) return; int c = 0; foreach (ModelItem k in it.Children) c++;
            lg.WriteLine(new string(' ', d * 2) + it.DisplayName + " [" + it.ClassDisplayName + "] children=" + c);
            if (c > 40) { int i = 0; foreach (ModelItem k in it.Children) { if (i++ >= 8) break; Tree(k, d + 1, lg); } return; }
            foreach (ModelItem k in it.Children) Tree(k, d + 1, lg);
        }

        static readonly Regex TagRx2 = new Regex(@"^/(?:FO-|FOUN-)?([A-Z]{1,4})-(\d{4})([A-Z0-9]{0,3})\.?$", RegexOptions.Compiled);
        static readonly Regex PipeRx2 = new Regex(@"^/[A-Z0-9]{2,5}-(\d{2})-\d{3}-", RegexOptions.Compiled);
        static readonly string[] Units = { "52", "53", "66", "68", "86", "91", "92" };      // only used by the old bounding-box mode
        static HashSet<string> Only = null;     // optional 3rd argument of mesh / meshextra: "52,53,CIVIL_SITE" = only these units
        static bool Skip(string u) { return Only != null && !Only.Contains(u ?? ""); }
        static readonly Regex UnitParen = new Regex(@"\((\d{2})(?:-\d+)?\)", RegexOptions.Compiled);
        static string UnitOf(string disc) { Match m = UnitParen.Match(disc ?? ""); if (m.Success) return m.Groups[1].Value; string t = (disc ?? "").TrimStart('/'); int i = t.IndexOf('-'); if (i >= 0) t = t.Substring(i + 1); i = t.IndexOf('('); if (i >= 0) t = t.Substring(0, i); return Regex.Replace(t, "[^A-Za-z0-9]+", "_").Trim('_'); }

        // one line per geometry primitive: kind \t name \t minx miny minz maxx maxy maxz
        // kind 0 = equipment, 1 = foundation, 2 = other tagged item (structure ...), 3 = pipe
        int Geom(Document doc, string outp)
        {
            string log = outp + ".log"; long n = 0, tagGroups = 0, pipeGroups = 0, prims = 0;
            using (var lg = new StreamWriter(log, false, Encoding.UTF8))
            using (var sw = new StreamWriter(outp, false, Encoding.UTF8))
            {
                foreach (ModelItem it in doc.Models.RootItemDescendantsAndSelf)
                {
                    n++;
                    if (n % 400000 == 0) { lg.WriteLine("scanned " + n + " tagGroups " + tagGroups + " pipes " + pipeGroups + " prims " + prims + " " + DateTime.Now.ToString("HH:mm:ss")); lg.Flush(); }
                    string name = it.DisplayName;
                    if (string.IsNullOrEmpty(name) || name[0] != '/') continue;
                    int kind; Match m = TagRx2.Match(name);
                    if (m.Success)
                    {
                        if (Array.IndexOf(Units, m.Groups[2].Value.Substring(0, 2)) < 0) continue;
                        string path = ""; try { var a = it.Parent; int d = 0; while (a != null && d < 5) { path += a.DisplayName + "/"; a = a.Parent; d++; } } catch { }
                        kind = path.Contains("EQUI") ? 0 : (path.Contains("FUNDATION") || path.Contains("FOUN") ? 1 : 2);
                        tagGroups++;
                    }
                    else if (PipeRx2.IsMatch(name)) { kind = 3; pipeGroups++; }
                    else continue;
                    string nm = Clean(name);
                    foreach (ModelItem g in it.DescendantsAndSelf)
                    {
                        if (!g.HasGeometry) continue;
                        BoundingBox3D b = g.BoundingBox();
                        sw.WriteLine(kind + "\t" + nm + "\t" + b.Min.X.ToString("0.###") + "\t" + b.Min.Y.ToString("0.###") + "\t" + b.Min.Z.ToString("0.###") + "\t" + b.Max.X.ToString("0.###") + "\t" + b.Max.Y.ToString("0.###") + "\t" + b.Max.Z.ToString("0.###"));
                        prims++;
                    }
                }
                lg.WriteLine("DONE scanned " + n + " tagGroups " + tagGroups + " pipes " + pipeGroups + " prims " + prims);
            }
            return 0;
        }



        // vertex clustering: vertices closer than `cell` become one; degenerate triangles disappear
        static void Simplify(List<float> T, double cell, List<float> V, List<int> I)
        {
            var map = new Dictionary<long, int>(); int nt = T.Count / 9;
            for (int t = 0; t < nt; t++)
            {
                int a = 0, b = 0, c = 0;
                for (int k = 0; k < 3; k++)
                {
                    float x = T[t * 9 + k * 3], y = T[t * 9 + k * 3 + 1], z = T[t * 9 + k * 3 + 2];
                    long key = ((long)(Math.Floor(x / cell) + 1048576) << 42) | ((long)(Math.Floor(y / cell) + 1048576) << 21) | (long)(Math.Floor(z / cell) + 1048576);
                    int id; if (!map.TryGetValue(key, out id)) { id = V.Count / 3; map[key] = id; V.Add(x); V.Add(y); V.Add(z); }
                    if (k == 0) a = id; else if (k == 1) b = id; else c = id;
                }
                if (a != b && b != c && a != c) { I.Add(a); I.Add(b); I.Add(c); }
            }
        }
        static double[] Div = { 1e9, 1e9, 1e9, 1e9 }, MinC = { 0.01, 0.01, 0.01, 0.01 }, MaxC = { 0.01, 0.01, 0.01, 0.01 };
        static bool Policy(int kind, List<float> all, List<float> V, List<int> I)
        {
            float[] mn = { 1e30f, 1e30f, 1e30f }, mx = { -1e30f, -1e30f, -1e30f };
            for (int i = 0; i < all.Count; i += 3) for (int k = 0; k < 3; k++) { mn[k] = Math.Min(mn[k], all[i + k]); mx[k] = Math.Max(mx[k], all[i + k]); }
            double[] e = { mx[0] - mn[0], mx[1] - mn[1], mx[2] - mn[2] }; Array.Sort(e);
            if (e[2] < 0.0) return false;                                // specks
            double cell = Math.Min(MaxC[kind], Math.Max(MinC[kind], e[0] / Div[kind]));
            Simplify(all, cell, V, I); return I.Count > 0;
        }

        // triangles (world coordinates) of the geometry below the tag / pipe groups.
        // explore: statistics only (first 300 primitives per kind); full: binary stream to outp
        int Mesh(Document doc, string outp, bool explore)
        {
            string log = outp + ".log"; long n = 0;
            var cnt = new long[4]; var tri = new long[4]; var frg = new long[4]; var raw = new long[4];
            using (var lg = new StreamWriter(log, false, Encoding.UTF8))
            using (var bw = explore ? null : new BinaryWriter(File.Create(outp)))
            {
                long prims = 0;
                foreach (ModelItem it in doc.Models.RootItemDescendantsAndSelf)
                {
                    n++;
                    if (n % 400000 == 0) { lg.WriteLine("scanned " + n + " prims " + prims + " " + DateTime.Now.ToString("HH:mm:ss")); lg.Flush(); }
                    string name = it.DisplayName;
                    if (string.IsNullOrEmpty(name) || name[0] != '/') continue;
                    int kind; Match m = TagRx2.Match(name);
                    if (m.Success)
                    {
                        if (Skip(m.Groups[2].Value.Substring(0, 2))) continue;
                        string path = ""; try { var a = it.Parent; int d = 0; while (a != null && d < 5) { path += a.DisplayName + "/"; a = a.Parent; d++; } } catch { }
                        kind = path.Contains("EQUI") ? 0 : (path.Contains("FUNDATION") || path.Contains("FOUN") ? 1 : 2);
                    }
                    else if (PipeRx2.IsMatch(name) && !Skip(PipeRx2.Match(name).Groups[1].Value)) kind = 3; else continue;
                    if (explore && cnt[kind] >= 300) { if (cnt[0] >= 300 && cnt[1] >= 300 && cnt[2] >= 300 && cnt[3] >= 300) break; continue; }
                    string nm = Clean(name);
                    foreach (ModelItem g in it.DescendantsAndSelf)
                    {
                        if (!g.HasGeometry) continue;
                        if (explore && cnt[kind] >= 300) break;
                        cnt[kind]++; prims++;
                        var col = new ModelItemCollection(); col.Add(g);
                        ComApi.InwOpSelection sel = ComBridge.ToInwOpSelection(col);
                        long t0 = 0; var all = new List<float>();
                        foreach (ComApi.InwOaPath3 pth in sel.Paths())
                        {
                            foreach (ComApi.InwOaFragment3 fr in pth.Fragments())
                            {
                                var cb = new TriCb();
                                Array mx = (Array)(object)((ComApi.InwLTransform3f3)(object)fr.GetLocalToWorldMatrix()).Matrix;
                                for (int i = 0; i < 16; i++) cb.M[i] = Convert.ToDouble(mx.GetValue(i + 1));
                                fr.GenerateSimplePrimitives(ComApi.nwEVertexProperty.eNORMAL, cb);
                                all.AddRange(cb.T); frg[kind]++;
                            }
                        }
                        var V = new List<float>(); var I = new List<int>(); bool keep = all.Count > 0 && Policy(kind, all, V, I); long nt0 = all.Count / 9; long nt = keep ? I.Count / 3 : 0; tri[kind] += nt; raw[kind] += nt0;
                        if (explore && cnt[kind] <= 2) { BoundingBox3D bb = g.BoundingBox(); float mnx = 1e30f, mxx = -1e30f; for (int i = 0; i < all.Count; i += 3) { mnx = Math.Min(mnx, all[i]); mxx = Math.Max(mxx, all[i]); } lg.WriteLine("check kind " + kind + " " + nm + " bboxX " + bb.Min.X + ".." + bb.Max.X + " triX " + mnx + ".." + mxx + " tris " + nt); }
                        if (!explore && keep)
                        {
                            bw.Write((byte)kind); byte[] nb = Encoding.UTF8.GetBytes(nm); bw.Write((ushort)nb.Length); bw.Write(nb); bw.Write(V.Count / 3); bw.Write(I.Count);
                            foreach (float f in V) bw.Write(f);
                            foreach (int ix in I) bw.Write(ix);
                        }
                    }
                }
                for (int k = 0; k < 4; k++) lg.WriteLine("kind " + k + " prims " + cnt[k] + " fragments " + frg[k] + " raw triangles " + raw[k] + " kept " + tri[k] + (cnt[k] > 0 ? " avg " + (tri[k] / (double)cnt[k]).ToString("0.0") : ""));
                lg.WriteLine("DONE scanned " + n + " prims " + prims);
            }
            return 0;
        }


        // second pass: everything the tag pass cannot name - structural steel, civil, electrical, instruments, supports and equipment whose
        // Navisworks name is not a plain tag (e.g. /H-5301/2/3, E-6816__01, GENPRI_..._of_ZONE_/E-5309.ifc). Same record format as Mesh.
        //   tag found in the name of the item or one of its parents -> that tag (FO- = foundation)
        //   otherwise -> "STR:<unit>:<name of the structure group>"
        static readonly Regex DiscRx = new Regex(@"^/([A-Za-z]{2,8})", RegexOptions.Compiled);
        static readonly Regex LooseTag = new Regex(@"(?<![A-Za-z0-9])(FO-|FOUN-)?([A-Z]{1,4})-(\d{4})([A-Z0-9]{0,3})(?![0-9])", RegexOptions.Compiled);
        int MeshExtra(Document doc, string outp)
        {
            string log = outp + ".log"; long n = 0, prims = 0, rawT = 0, keptT = 0, skippedTagged = 0;
            using (var lg = new StreamWriter(log, false, Encoding.UTF8))
            using (var bw = new BinaryWriter(File.Create(outp)))
            {
                foreach (ModelItem D in doc.Models[0].RootItem.Children)
                {
                    Match dm = DiscRx.Match(D.DisplayName ?? ""); if (!dm.Success) continue;
                    string disc = dm.Groups[1].Value.ToUpperInvariant(), unitD = UnitOf(D.DisplayName); long before = prims;
                    if (Skip(unitD)) continue;
                    foreach (ModelItem it in D.DescendantsAndSelf)
                    {
                        n++;
                        if (n % 100000 == 0) { lg.WriteLine("scanned " + n + " prims " + prims + " " + DateTime.Now.ToString("HH:mm:ss")); lg.Flush(); }
                        if (!it.HasGeometry) continue;
                        var chain = new List<string>(); bool tagged = false;
                        try { var a = it; int d = 0; while (a != null && !object.ReferenceEquals(a, D) && !a.Equals(D) && d < 30) { string an = a.DisplayName ?? ""; chain.Add(an); Match sm = TagRx2.Match(an); if ((sm.Success || PipeRx2.IsMatch(an)) && !(sm.Success && Skip(sm.Groups[2].Value.Substring(0, 2)))) { tagged = true; break; } a = a.Parent; d++; } } catch { }
                        if (tagged) { skippedTagged++; continue; }          // already in the tag pass
                        string nm = null; int kind = 2;
                        foreach (string an in chain)
                        {
                            Match lm = LooseTag.Match(an);
                            if (lm.Success)
                            { bool fo = lm.Groups[1].Value.Length > 0; nm = "/" + (fo ? "FO-" : "") + lm.Groups[2].Value + "-" + lm.Groups[3].Value + lm.Groups[4].Value; kind = fo ? 1 : ((disc == "EQUI" || disc == "INST") ? 0 : 2); break; }
                        }
                        if (nm == null) { string owner = chain.Count > 0 ? chain[chain.Count - 1] : (it.DisplayName ?? ""); nm = "STR:" + unitD + ":" + Clean(owner.TrimStart('/')); kind = 2; }
                        var col = new ModelItemCollection(); col.Add(it);
                        ComApi.InwOpSelection sel = ComBridge.ToInwOpSelection(col);
                        var all = new List<float>();
                        foreach (ComApi.InwOaPath3 pth in sel.Paths())
                            foreach (ComApi.InwOaFragment3 fr in pth.Fragments())
                            {
                                var cb = new TriCb();
                                Array mx = (Array)(object)((ComApi.InwLTransform3f3)(object)fr.GetLocalToWorldMatrix()).Matrix;
                                for (int i = 0; i < 16; i++) cb.M[i] = Convert.ToDouble(mx.GetValue(i + 1));
                                fr.GenerateSimplePrimitives(ComApi.nwEVertexProperty.eNORMAL, cb);
                                all.AddRange(cb.T);
                            }
                        prims++;
                        var V = new List<float>(); var I = new List<int>(); bool keep = all.Count > 0 && Policy(kind, all, V, I); rawT += all.Count / 9; keptT += keep ? I.Count / 3 : 0;
                        if (keep)
                        {
                            bw.Write((byte)kind); byte[] nb = Encoding.UTF8.GetBytes(nm); bw.Write((ushort)nb.Length); bw.Write(nb); bw.Write(V.Count / 3); bw.Write(I.Count);
                            foreach (float f in V) bw.Write(f);
                            foreach (int ix in I) bw.Write(ix);
                        }
                    }
                    lg.WriteLine("group " + D.DisplayName + " prims " + (prims - before)); lg.Flush();
                }
                lg.WriteLine("raw triangles " + rawT + " kept " + keptT + " already-tagged-skipped " + skippedTagged);
                lg.WriteLine("DONE scanned " + n + " prims " + prims);
            }
            return 0;
        }

        public override int Execute(params string[] p)
        {
            string outp = p.Length > 0 ? p[0] : System.IO.Path.Combine(System.IO.Path.GetTempPath(), @"nwd\items.tsv");
            if (p.Length > 2 && (p[1] == "mesh" || p[1] == "meshx" || p[1] == "meshextra")) Only = new HashSet<string>(p[2].Split(new[] { ',' }, StringSplitOptions.RemoveEmptyEntries), StringComparer.OrdinalIgnoreCase);
            if (p.Length > 1 && (p[1] == "mesh" || p[1] == "meshx")) return Mesh(Autodesk.Navisworks.Api.Application.ActiveDocument, outp, p[1] == "meshx");
            if (p.Length > 1 && p[1] == "meshextra") return MeshExtra(Autodesk.Navisworks.Api.Application.ActiveDocument, outp);
            if (p.Length > 1 && p[1] == "geom") return Geom(Autodesk.Navisworks.Api.Application.ActiveDocument, outp);
            if (p.Length >= 10) { for (int k = 0; k < 4; k++) { Div[k] = double.Parse(p[2 + k], System.Globalization.CultureInfo.InvariantCulture); MinC[k] = double.Parse(p[6 + k], System.Globalization.CultureInfo.InvariantCulture); } }
            bool explore = p.Length > 1 && p[1] == "explore"; bool full = p.Length > 1 && p[1] == "full";
            string log = outp + ".log";
            Document doc = Autodesk.Navisworks.Api.Application.ActiveDocument;
            using (var lg = new StreamWriter(log, false, Encoding.UTF8))
            using (var sw = new StreamWriter(outp, false, Encoding.UTF8))
            {
                lg.WriteLine("units=" + doc.Units + " models=" + doc.Models.Count);
                foreach (Model m in doc.Models) lg.WriteLine("model " + m.FileName + " root=" + m.RootItem.DisplayName);
                lg.Flush();
                if (!full) Tree(doc.Models[0].RootItem, 0, lg);
                lg.Flush();
                sw.WriteLine("name\tclass\tpath\tminx\tminy\tminz\tmaxx\tmaxy\tmaxz\thasgeom\tprops");
                long n = 0, hit = 0; int sampleProps = 0;
                foreach (ModelItem it in doc.Models.RootItemDescendantsAndSelf)
                {
                    n++;
                    if (n % 200000 == 0) { lg.WriteLine("scanned " + n + " hits " + hit + " " + DateTime.Now.ToString("HH:mm:ss")); lg.Flush(); }
                    string name = it.DisplayName;
                    if (string.IsNullOrEmpty(name)) continue;
                    if (full) { if (name[0] != '/' || PipeRx.IsMatch(name) || it.ClassDisplayName != "Group") continue; }
                    else if (!TagRx.IsMatch(name)) continue;
                    hit++;
                    if (explore && hit > 300) break;
                    BoundingBox3D bb = it.BoundingBox();
                    string path = "";
                    try { var a = it.Parent; int d = 0; while (a != null && d < 6) { path = Clean(a.DisplayName) + "/" + path; a = a.Parent; d++; } } catch { }
                    string props = "";
                    if (explore && sampleProps < 6)
                    {
                        sampleProps++;
                        var sb = new StringBuilder();
                        foreach (PropertyCategory pc in it.PropertyCategories)
                        {
                            sb.Append("[" + pc.DisplayName + "]");
                            foreach (DataProperty dp in pc.Properties)
                            {
                                string v = ""; try { v = dp.Value.ToDisplayString(); } catch { }
                                sb.Append(dp.DisplayName + "=" + v + ";");
                            }
                        }
                        props = Clean(sb.ToString());
                    }
                    sw.WriteLine(Clean(name) + "\t" + Clean(it.ClassDisplayName) + "\t" + path + "\t" +
                        bb.Min.X.ToString("R") + "\t" + bb.Min.Y.ToString("R") + "\t" + bb.Min.Z.ToString("R") + "\t" +
                        bb.Max.X.ToString("R") + "\t" + bb.Max.Y.ToString("R") + "\t" + bb.Max.Z.ToString("R") + "\t" +
                        (it.HasGeometry ? 1 : 0) + "\t" + props);
                }
                lg.WriteLine("DONE scanned " + n + " hits " + hit);
            }
            return 0;
        }
    }
}
