# Soleh Iran logo (navy, from their daily report header: src.xlsb xl/media/image10.jpeg) -> PMS-Manager\host assets
Add-Type -AssemblyName System.Drawing
$H = $PSScriptRoot
$src = [Drawing.Image]::FromFile("$H\soleh_source.jpeg")

function Cut($rect, $w, $h, $path) {
    $b = New-Object Drawing.Bitmap $w, $h
    $g = [Drawing.Graphics]::FromImage($b); $g.Clear([Drawing.Color]::White); $g.InterpolationMode = 'HighQualityBicubic'
    $k = [Math]::Min($w / $rect.Width, $h / $rect.Height); $dw = [int]($rect.Width * $k); $dh = [int]($rect.Height * $k)
    $g.DrawImage($src, (New-Object Drawing.Rectangle ([int](($w - $dw) / 2)), ([int](($h - $dh) / 2)), $dw, $dh), $rect, 'Pixel'); $g.Dispose()
    if ($path) { $b.Save($path, [Drawing.Imaging.ImageFormat]::Png) }
    $b
}
$full = New-Object Drawing.Rectangle 12, 8, 204, 82      # whole logo without the registration-number line under it (rows 98+)
$mark = New-Object Drawing.Rectangle 18, 11, 194, 63     # the mark only, for the icon
(Cut $full 204 82 "$H\soleh_logo.png").Dispose()                 # sign-in, About, Site Monitor header
(Cut $full 126 51 "$H\soleh_header.png").Dispose()                # Importer header
(Cut $full 200 80 "$H\soleh_about.png").Dispose()                # Importer About

# App icon: the mark in white on a navy rounded square (the bare wide mark on white shrinks to a faint line at 16-32 px)
$navy = [Drawing.Color]::FromArgb(26, 30, 59)
$white = New-Object Drawing.Bitmap $mark.Width, $mark.Height      # the mark as a white silhouette, alpha = how dark the logo pixel is
$sb = New-Object Drawing.Bitmap $src
for ($y = 0; $y -lt $mark.Height; $y++) { for ($x = 0; $x -lt $mark.Width; $x++) {
    $c = $sb.GetPixel($mark.X + $x, $mark.Y + $y); $d = 255 - ($c.R * 0.3 + $c.G * 0.59 + $c.B * 0.11)
    $a = [int][Math]::Max(0, [Math]::Min(255, ($d - 40) * 255 / 140)); $white.SetPixel($x, $y, [Drawing.Color]::FromArgb($a, 255, 255, 255)) } }
$sb.Dispose()
function Tile($n) {
    $b = New-Object Drawing.Bitmap $n, $n, ([Drawing.Imaging.PixelFormat]::Format32bppArgb)
    $g = [Drawing.Graphics]::FromImage($b); $g.SmoothingMode = 'AntiAlias'; $g.InterpolationMode = 'HighQualityBicubic'; $g.Clear([Drawing.Color]::Transparent)
    $r = [Math]::Max(2, $n * 0.2); $p = New-Object Drawing.Drawing2D.GraphicsPath; $e = $n - 1
    $p.AddArc(0, 0, $r * 2, $r * 2, 180, 90); $p.AddArc($e - $r * 2, 0, $r * 2, $r * 2, 270, 90)
    $p.AddArc($e - $r * 2, $e - $r * 2, $r * 2, $r * 2, 0, 90); $p.AddArc(0, $e - $r * 2, $r * 2, $r * 2, 90, 90); $p.CloseFigure()
    $g.FillPath((New-Object Drawing.SolidBrush $navy), $p)
    $mw = $n * 0.84; $mh = $mw * $mark.Height / $mark.Width * 1.35      # a little taller than the original so it reads at small sizes
    $offs = if ($n -le 48) { @(-0.5, 0, 0.5) } else { @(0) }      # small sizes: draw the strokes a little bolder
    foreach ($o in $offs) { $g.DrawImage($white, (New-Object Drawing.RectangleF (($n - $mw) / 2), (($n - $mh) / 2 + $o), $mw, $mh)) }
    $g.Dispose(); $b
}
function Dib($b) {      # classic 32-bit icon frame (BITMAPINFOHEADER + bottom-up BGRA + empty AND mask) for the small sizes
    $n = $b.Width; $ms = New-Object IO.MemoryStream; $w = New-Object IO.BinaryWriter $ms
    $w.Write([uint32]40); $w.Write([int32]$n); $w.Write([int32]($n * 2)); $w.Write([uint16]1); $w.Write([uint16]32); $w.Write([uint32]0)
    $w.Write([uint32]0); $w.Write([int32]0); $w.Write([int32]0); $w.Write([uint32]0); $w.Write([uint32]0)
    for ($y = $n - 1; $y -ge 0; $y--) { for ($x = 0; $x -lt $n; $x++) { $c = $b.GetPixel($x, $y); $w.Write([byte]$c.B); $w.Write([byte]$c.G); $w.Write([byte]$c.R); $w.Write([byte]$c.A) } }
    $w.Write((New-Object byte[] ([int]([Math]::Ceiling($n / 32.0) * 4 * $n)))); $ms.ToArray()
}
$frames = foreach ($n in 16, 20, 24, 32, 40, 48, 64, 256) {
    $b = Tile $n
    if ($n -eq 256) { $ms = New-Object IO.MemoryStream; $b.Save($ms, [Drawing.Imaging.ImageFormat]::Png); $bytes = $ms.ToArray() } else { $bytes = Dib $b }
    if ($n -eq 256) { $b.Save("$H\soleh_app_icon.png", [Drawing.Imaging.ImageFormat]::Png) }
    $b.Dispose(); , @($n, $bytes) }
$out = New-Object IO.MemoryStream; $w = New-Object IO.BinaryWriter $out
$w.Write([uint16]0); $w.Write([uint16]1); $w.Write([uint16]$frames.Count)
$off = 6 + 16 * $frames.Count
foreach ($f in $frames) { $n = $f[0] % 256; $w.Write([byte]$n); $w.Write([byte]$n); $w.Write([byte]0); $w.Write([byte]0); $w.Write([uint16]1); $w.Write([uint16]32); $w.Write([uint32]$f[1].Length); $w.Write([uint32]$off); $off += $f[1].Length }
foreach ($f in $frames) { $w.Write([byte[]]$f[1]) }
[IO.File]::WriteAllBytes("$H\soleh.ico", $out.ToArray())
foreach ($n in 16, 24, 32, 48) { $b = Tile $n; $b.Save("$H\soleh_icon_$n.png", [Drawing.Imaging.ImageFormat]::Png); $b.Dispose() }   # Importer window icons
(Cut $mark 256 256 "$H\soleh_icon.png").Dispose()               # square mark: Site Monitor header badge
$src.Dispose(); 'ok'
