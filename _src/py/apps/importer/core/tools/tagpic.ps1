# tagpic.ps1 -List <utf-8 file, one "input<TAB>photo.jpg<TAB>thumb.jpg" per line> : every site picture shrunk to a 1600 px JPEG + a 240 px
# thumbnail, turned upright from the camera's EXIF (same as ARUP Universal's EngTagPics.cs). Answers one line per input: "OK<TAB>input" or
# "ERR<TAB>input<TAB>reason". Used by tag_pics.py.
param([Parameter(Mandatory = $true)][string]$List)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false
Add-Type -ReferencedAssemblies System.Drawing -TypeDefinition @'
using System; using System.Drawing; using System.Drawing.Imaging; using System.IO;
public static class TagPic
{
    public static void Shrink(string src, string photo, string thumb)
    {
        Image im;
        try { im = Image.FromStream(new MemoryStream(File.ReadAllBytes(src))); }
        catch { throw new Exception("This file is not a picture (JPG, PNG, BMP, GIF or TIFF)."); }
        using (im) { Upright(im); File.WriteAllBytes(photo, Jpeg(im, 1600, 82)); File.WriteAllBytes(thumb, Jpeg(im, 240, 75)); }
    }
    // phone cameras save sideways pixels + an EXIF turn (tag 0x0112): apply it
    static void Upright(Image im)
    {
        if (Array.IndexOf(im.PropertyIdList, 0x0112) < 0) return;
        RotateFlipType[] t = { RotateFlipType.RotateNoneFlipNone, RotateFlipType.RotateNoneFlipNone, RotateFlipType.RotateNoneFlipX, RotateFlipType.Rotate180FlipNone,
                               RotateFlipType.Rotate180FlipX, RotateFlipType.Rotate90FlipX, RotateFlipType.Rotate90FlipNone, RotateFlipType.Rotate270FlipX, RotateFlipType.Rotate270FlipNone };
        int o = im.GetPropertyItem(0x0112).Value[0];
        if (o > 1 && o < t.Length) im.RotateFlip(t[o]);
    }
    static byte[] Jpeg(Image im, int max, long quality)
    {
        double f = Math.Min(1.0, (double)max / Math.Max(im.Width, im.Height));
        int w = Math.Max(1, (int)Math.Round(im.Width * f)), h = Math.Max(1, (int)Math.Round(im.Height * f));
        using (Bitmap b = new Bitmap(w, h))
        {
            using (Graphics g = Graphics.FromImage(b)) { g.Clear(Color.White); g.InterpolationMode = System.Drawing.Drawing2D.InterpolationMode.HighQualityBicubic; g.DrawImage(im, 0, 0, w, h); }
            ImageCodecInfo jpg = Array.Find(ImageCodecInfo.GetImageEncoders(), x => x.MimeType == "image/jpeg");
            EncoderParameters ep = new EncoderParameters(1); ep.Param[0] = new EncoderParameter(System.Drawing.Imaging.Encoder.Quality, quality);
            using (MemoryStream ms = new MemoryStream()) { b.Save(ms, jpg, ep); return ms.ToArray(); }
        }
    }
}
'@

foreach ($line in Get-Content -LiteralPath $List -Encoding UTF8) {
    if (-not $line) { continue }
    $in, $photo, $thumb = $line.Split("`t")
    try {
        if ((Get-Item -LiteralPath $in).Length -gt 30MB) { throw 'A picture must be under 30 MB.' }
        [TagPic]::Shrink($in, $photo, $thumb); "OK`t$in"
    }
    catch { $e = $_.Exception; while ($e.InnerException) { $e = $e.InnerException }; "ERR`t$in`t$($e.Message)" }
}
