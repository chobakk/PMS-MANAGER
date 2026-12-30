// SigClean - turns a photo / scan of a signature into a transparent PNG: paper removed (also uneven light), specks removed,
// cut to the ink, at most 900 x 360. Used by the PMS MANAGER Importer (tools\sigclean.ps1) and by PMS Desk when it stamps the PDF
// (PMS-Desk\src\SigClean.cs is a copy of this file: keep both the same).
using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.IO;
using System.Runtime.InteropServices;

public static class SigClean
{
    public static byte[] Clean(byte[] file)
    {
        using (MemoryStream ms = new MemoryStream(file))
        using (Image src = Image.FromStream(ms))
        {
            foreach (int id in src.PropertyIdList)      // a phone photo stored sideways
                if (id == 0x112)
                {
                    int o = src.GetPropertyItem(id).Value[0];
                    if (o == 3) src.RotateFlip(RotateFlipType.Rotate180FlipNone);
                    else if (o == 6) src.RotateFlip(RotateFlipType.Rotate90FlipNone);
                    else if (o == 8) src.RotateFlip(RotateFlipType.Rotate270FlipNone);
                }
            double k = Math.Min(1.0, 1600.0 / Math.Max(src.Width, src.Height));
            int w = Math.Max(1, (int)(src.Width * k)), h = Math.Max(1, (int)(src.Height * k));
            using (Bitmap bmp = new Bitmap(w, h, PixelFormat.Format32bppArgb))
            {
                using (Graphics g = Graphics.FromImage(bmp))
                {
                    g.Clear(Color.White);      // an already transparent picture sits on white paper
                    g.InterpolationMode = InterpolationMode.HighQualityBicubic; g.PixelOffsetMode = PixelOffsetMode.HighQuality;
                    g.DrawImage(src, 0, 0, w, h);
                }
                return Cut(bmp);
            }
        }
    }

    static byte[] Cut(Bitmap bmp)
    {
        int w = bmp.Width, h = bmp.Height;
        Rectangle all = new Rectangle(0, 0, w, h);
        byte[] px = new byte[w * h * 4];      // B G R A
        BitmapData d = bmp.LockBits(all, ImageLockMode.ReadOnly, PixelFormat.Format32bppArgb);
        Marshal.Copy(d.Scan0, px, 0, px.Length);
        bmp.UnlockBits(d);
        int[] lum = new int[w * h];
        for (int i = 0; i < lum.Length; i++) lum[i] = (px[i * 4 + 2] * 299 + px[i * 4 + 1] * 587 + px[i * 4] * 114) / 1000;

        // the paper: the bright side (85th percentile) of every 48 px block, smoothed between the block centres
        const int B = 48;
        int bx = (w + B - 1) / B, by = (h + B - 1) / B;
        double[] paper = new double[bx * by];
        for (int j = 0; j < by; j++)
            for (int i = 0; i < bx; i++)
            {
                int[] hist = new int[256]; int n = 0;
                for (int y = j * B; y < Math.Min(h, (j + 1) * B); y++)
                    for (int x = i * B; x < Math.Min(w, (i + 1) * B); x++) { hist[lum[y * w + x]]++; n++; }
                int v = 255, seen = 0;
                while (v > 0 && (seen += hist[v]) < n * 0.15) v--;
                paper[j * bx + i] = v;
            }
        // a block filled by a thick stroke must not count as paper
        double[] sorted = (double[])paper.Clone(); Array.Sort(sorted);
        double usual = sorted[sorted.Length / 2];
        for (int i = 0; i < paper.Length; i++) paper[i] = Math.Max(paper[i], usual - 60);

        byte[] a = new byte[w * h];
        for (int y = 0; y < h; y++)
        {
            double fy = Math.Max(0, Math.Min(by - 1, (y - B / 2.0) / B)); int y0 = (int)fy, y1 = Math.Min(by - 1, y0 + 1); fy -= y0;
            for (int x = 0; x < w; x++)
            {
                double fx = Math.Max(0, Math.Min(bx - 1, (x - B / 2.0) / B)); int x0 = (int)fx, x1 = Math.Min(bx - 1, x0 + 1); fx -= x0;
                double bg = (paper[y0 * bx + x0] * (1 - fx) + paper[y0 * bx + x1] * fx) * (1 - fy) + (paper[y1 * bx + x0] * (1 - fx) + paper[y1 * bx + x1] * fx) * fy;
                int i = y * w + x;
                double dark = bg - lum[i];
                // coloured ink (light blue) is also told apart by its colour
                int max = Math.Max(px[i * 4], Math.Max(px[i * 4 + 1], px[i * 4 + 2])), min = Math.Min(px[i * 4], Math.Min(px[i * 4 + 1], px[i * 4 + 2]));
                if (max - min > 40) dark = Math.Max(dark, (max - min) * 0.8);
                a[i] = (byte)Math.Max(0, Math.Min(255, (dark - 22) * 255 / 55));
            }
        }

        // specks: connected groups of fewer than 8 pixels; and scan dirt: small groups on the edge of the page
        List<int[]> groups = new List<int[]>();
        int biggest = 0, edge = Math.Max(3, Math.Min(w, h) / 50);
        bool[] done = new bool[w * h];
        List<int> group = new List<int>();
        int ink = 0, left = w, top = h, right = -1, bottom = -1;
        for (int s = 0; s < a.Length; s++)
        {
            if (done[s] || a[s] < 60) continue;
            group.Clear(); group.Add(s); done[s] = true;
            for (int q = 0; q < group.Count; q++)
            {
                int x = group[q] % w, y = group[q] / w;
                for (int yy = Math.Max(0, y - 1); yy <= Math.Min(h - 1, y + 1); yy++)
                    for (int xx = Math.Max(0, x - 1); xx <= Math.Min(w - 1, x + 1); xx++)
                    { int t = yy * w + xx; if (!done[t] && a[t] >= 60) { done[t] = true; group.Add(t); } }
            }
            if (group.Count < 8) { foreach (int t in group) a[t] = 0; continue; }
            groups.Add(group.ToArray()); biggest = Math.Max(biggest, group.Count);
        }
        foreach (int[] g in groups)
        {
            if (g.Length < biggest / 10 && Array.Exists(g, t => t % w < edge || t % w >= w - edge || t / w < edge || t / w >= h - edge))
            { foreach (int t in g) a[t] = 0; continue; }
            ink += g.Length;
            foreach (int t in g) { left = Math.Min(left, t % w); right = Math.Max(right, t % w); top = Math.Min(top, t / w); bottom = Math.Max(bottom, t / w); }
        }
        if (ink < 40) throw new Exception("No signature was found in the picture (too faint, or empty).");
        if (ink > w * h * 0.45) throw new Exception("Most of the picture is dark: use a picture of the signature on white paper.");
        left = Math.Max(0, left - 4); top = Math.Max(0, top - 4); right = Math.Min(w - 1, right + 4); bottom = Math.Min(h - 1, bottom + 4);

        for (int i = 0; i < a.Length; i++)
        {
            for (int c = 0; c < 3; c++) px[i * 4 + c] = (byte)(px[i * 4 + c] * 3 / 4);      // darker ink, easy to see on paper
            px[i * 4 + 3] = a[i];
        }
        using (Bitmap full = new Bitmap(w, h, PixelFormat.Format32bppArgb))
        {
            d = full.LockBits(all, ImageLockMode.WriteOnly, PixelFormat.Format32bppArgb);
            Marshal.Copy(px, 0, d.Scan0, px.Length);
            full.UnlockBits(d);
            int cw = right - left + 1, ch = bottom - top + 1;
            double k = Math.Min(1.0, Math.Min(900.0 / cw, 360.0 / ch));
            using (Bitmap cut = new Bitmap(Math.Max(1, (int)(cw * k)), Math.Max(1, (int)(ch * k)), PixelFormat.Format32bppArgb))
            {
                using (Graphics g = Graphics.FromImage(cut))
                {
                    g.InterpolationMode = InterpolationMode.HighQualityBicubic; g.PixelOffsetMode = PixelOffsetMode.HighQuality;
                    g.DrawImage(full, new Rectangle(0, 0, cut.Width, cut.Height), left, top, cw, ch, GraphicsUnit.Pixel);
                }
                using (MemoryStream o = new MemoryStream()) { cut.Save(o, ImageFormat.Png); return o.ToArray(); }
            }
        }
    }
}
