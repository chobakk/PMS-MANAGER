# sigclean.ps1 -List <utf-8 file, one "input<TAB>output.png" per line>  : makes every signature picture transparent (SigClean.cs).
# A .pdf input is first drawn as a picture (page 1, Windows' own PDF reader). Answers one line per input: "OK<TAB>input" or
# "ERR<TAB>input<TAB>reason". Used by sig_import.py.
param([Parameter(Mandatory = $true)][string]$List)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false
Add-Type -ReferencedAssemblies System.Drawing -TypeDefinition (Get-Content -LiteralPath (Join-Path $PSScriptRoot 'SigClean.cs') -Raw -Encoding UTF8)

function Wait-Op($op, [Type]$type) {      # WinRT IAsyncOperation -> result (PowerShell 5.1 cannot await)
    $m = [WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
        $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1
    $t = $m.MakeGenericMethod($type).Invoke($null, @($op)); $t.Wait(); $t.Result
}
function Get-PdfPicture([string]$path) {      # page 1 drawn 1600 px wide on white, as PNG bytes
    $null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
    $null = [Windows.Data.Pdf.PdfDocument, Windows.Data.Pdf, ContentType = WindowsRuntime]
    $null = [Windows.Storage.Streams.InMemoryRandomAccessStream, Windows.Storage.Streams, ContentType = WindowsRuntime]
    Add-Type -AssemblyName System.Runtime.WindowsRuntime
    $file = Wait-Op ([Windows.Storage.StorageFile]::GetFileFromPathAsync($path)) ([Windows.Storage.StorageFile])
    $doc = Wait-Op ([Windows.Data.Pdf.PdfDocument]::LoadFromFileAsync($file)) ([Windows.Data.Pdf.PdfDocument])
    if ($doc.PageCount -lt 1) { throw 'The PDF has no page.' }
    $page = $doc.GetPage(0)
    $opt = New-Object Windows.Data.Pdf.PdfPageRenderOptions
    $opt.DestinationWidth = 1600
    $s = New-Object Windows.Storage.Streams.InMemoryRandomAccessStream
    $act = [WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
        $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncAction' } | Select-Object -First 1
    $act.Invoke($null, @($page.RenderToStreamAsync($s, $opt))).Wait()
    $ms = New-Object IO.MemoryStream
    [System.IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($s.GetInputStreamAt(0)).CopyTo($ms)
    $page.Dispose(); $s.Dispose()
    $ms.ToArray()
}

foreach ($line in Get-Content -LiteralPath $List -Encoding UTF8) {
    if (-not $line) { continue }
    $in, $out = $line.Split("`t")
    try {
        $bytes = if ($in -match '\.pdf$') { Get-PdfPicture $in } else { [IO.File]::ReadAllBytes($in) }
        [IO.File]::WriteAllBytes($out, [SigClean]::Clean($bytes)); "OK`t$in"
    }
    catch { $e = $_.Exception; while ($e.InnerException) { $e = $e.InnerException }; "ERR`t$in`t$($e.Message)" }
}
