# Builds dist\PMS MANAGER.exe: ONE file carrying Site Monitor, the Importer (zip of its folder) and the WebView2 DLLs (see host\Host.cs Extract).
#   powershell -ExecutionPolicy Bypass -File build.ps1   (any PC or GitHub Actions; _src is the source since 2026-12-10, no vendor step; PMS_PY / PMS_WORK set in CI)
param([switch]$NoVendor)      # ignored (kept so older calls still work)
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$work = if ($env:PMS_WORK) { $env:PMS_WORK } else { 'D:\CLAUDE\_tmp' }
$env:TMP = $env:TEMP = $work
$py = if ($env:PMS_PY) { $env:PMS_PY } else { 'D:\CLAUDE\UniversalApp\.venv\Scripts\python.exe' }
$csc = 'C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe'
$out = "$work\pmsm_stage"      # the parts, before they go into the one exe
if (Test-Path $out) { Remove-Item $out -Recurse -Force }
New-Item -ItemType Directory -Force "$out\bin", "$root\dist" | Out-Null
if (Test-Path "$root\dist\PMS MANAGER") { Remove-Item "$root\dist\PMS MANAGER" -Recurse -Force }      # the old folder layout
$mon = "$root\_src\monitor"; $pys = "$root\_src\py"; $core = "$pys\apps\importer\core"
$lib = "$mon\lib"; $dlls = 'Microsoft.Web.WebView2.Core.dll', 'Microsoft.Web.WebView2.WinForms.dll', 'WebView2Loader.dll'
foreach ($d in $dlls) { Copy-Item "$lib\$d" "$out\bin" -Force }

# Site Monitor
Push-Location $mon
$res = @(); Get-ChildItem web -Recurse -File | Sort-Object FullName | ForEach-Object { $rel = $_.FullName.Substring((Get-Location).Path.Length + 1); $res += "-resource:$rel,$($rel.Replace('\','/'))" }
& $csc -nologo -optimize -target:winexe -platform:x64 "-out:$out\bin\PMS Monitor.exe" "-win32icon:$root\host\soleh.ico" -r:System.dll -r:System.Data.dll -r:System.Drawing.dll -r:System.Windows.Forms.dll -r:System.Security.dll -r:System.IO.Compression.dll -r:System.IO.Compression.FileSystem.dll -r:System.Xml.dll -r:lib/Microsoft.Web.WebView2.Core.dll -r:lib/Microsoft.Web.WebView2.WinForms.dll @res App.cs Server.cs Api.cs Auth.cs | Where-Object { $_ -notmatch 'warning' }
if ($LASTEXITCODE) { throw 'Site Monitor compile failed' }
Pop-Location

# Importer (python -> one exe)
$mods = @(Get-ChildItem $core -Filter *.py | ForEach-Object BaseName)
$a = '-m', 'PyInstaller', '--noconfirm', '--clean', '--onedir', '--windowed', '--name', 'PMS Importer', '--icon', "$root\host\soleh.ico",
     '--distpath', "$out\bin", '--workpath', "$work\pmsm_build", '--specpath', "$work\pmsm_build",
     '--paths', $pys, '--paths', $core, '--paths', "$pys\apps\importer", '--add-data', "$pys\assets;assets", '--add-data', "$core;apps/importer/core",
     '--collect-submodules', 'ppc'
foreach ($h in @('importer_window', 'apps.importer', 'embed', 'ppc', 'ppc.db', 'win32timezone') + $mods) { $a += '--hidden-import', $h }
$ErrorActionPreference = 'Continue'      # PyInstaller logs to stderr
& $py @a "$pys\main.py" 2>&1 | ForEach-Object { "$_" } | Out-File "$work\pmsm_pyinstaller.log"
$ErrorActionPreference = 'Stop'
if (-not (Test-Path "$out\bin\PMS Importer\PMS Importer.exe")) { throw "importer build failed, see $work\pmsm_pyinstaller.log" }

# the window, with everything inside
Add-Type -AssemblyName System.IO.Compression.FileSystem
[IO.Compression.ZipFile]::CreateFromDirectory("$out\bin\PMS Importer", "$out\PMS Importer.zip", 'Optimal', $false)
$r = @("-resource:$root\host\shell.html,shell.html", "-resource:$root\host\soleh_logo.png,soleh_logo.png", "-resource:$out\PMS Importer.zip,bin/PMS Importer.zip", "-resource:$out\bin\PMS Monitor.exe,bin/PMS Monitor.exe") +
     @($dlls | ForEach-Object { "-resource:$out\bin\$_,bin/$_" })
# empty starter databases (db\make_template.sql): never committed (public repo), so only builds made on a PC that has db\template carry them
foreach ($n in 'PPC_Soleh', 'PPC_Soleh_Docs') { if (Test-Path "$root\db\template\$n.bak") { $r += "-resource:$root\db\template\$n.bak,db/$n.bak" } }
# version + update source: 1.1.0 and no repo on this PC (never updates); the GitHub build sets PMS_VERSION=1.1.<run> and PMS_REPO=owner/name
$ver = if ($env:PMS_VERSION) { $env:PMS_VERSION } else { '1.1.0' }
$info = "$work\build_info.cs"
# About > Last 10 changes: the last 10 commit subjects (they are written for users); none when git is missing
$chg = @(); try { [Console]::OutputEncoding = [Text.Encoding]::UTF8; $chg = @(git -C $root -c i18n.logOutputEncoding=utf-8 log -10 --no-merges --date=short --format='%ad%x09%s' 2>$null) } catch { }
$chg = @($chg | Where-Object { $_ -match "`t" } | ForEach-Object { $d, $s = $_ -split "`t", 2; '"' + $d + '\r\n' + $s.Replace('\', '\\').Replace('"', '\"') + '"' })
Set-Content $info -Encoding UTF8 -Value @(
  "[assembly: System.Reflection.AssemblyVersion(`"$ver.0`")]", "[assembly: System.Reflection.AssemblyFileVersion(`"$ver.0`")]",
  "static class BuildInfo { public const string Repo = `"$($env:PMS_REPO)`"; public static readonly string[] Changes = { $($chg -join ', ') }; }")
$wargs = @("-win32icon:$root\host\soleh.ico", '-r:System.IO.Compression.dll', '-r:System.IO.Compression.FileSystem.dll') + $r
$exe = "$root\dist\PMS MANAGER.exe"
& $csc -nologo -optimize -target:winexe -platform:x64 "-out:$exe" @wargs -r:System.Web.Extensions.dll -r:System.dll -r:System.Data.dll -r:System.Drawing.dll -r:System.Windows.Forms.dll -r:System.Security.dll "-r:$lib\Microsoft.Web.WebView2.Core.dll" "-r:$lib\Microsoft.Web.WebView2.WinForms.dll" "$root\host\Host.cs" "$root\host\Window.cs" "$root\host\Update.cs" "$root\host\Report.cs" $info | Where-Object { $_ -notmatch 'warning' }
if ($LASTEXITCODE) { throw 'window compile failed' }
if (Test-Path D:\CLAUDE\PPC-Viewer\tools\sign.ps1) { try { powershell -NoProfile -ExecutionPolicy Bypass -File D:\CLAUDE\PPC-Viewer\tools\sign.ps1 -Exe $exe | Out-Null } catch { } }
# test copy (not shipped): same window code + --selftest
$t = "$work\pmsm\app"; if (Test-Path $t) { Remove-Item $t -Recurse -Force }; New-Item -ItemType Directory -Force $t | Out-Null
& $csc -nologo -define:SELFTEST -target:winexe -platform:x64 "-out:$t\PMS MANAGER.exe" @wargs -r:System.Web.Extensions.dll -r:System.Management.dll -r:System.dll -r:System.Data.dll -r:System.Drawing.dll -r:System.Windows.Forms.dll -r:System.Security.dll "-r:$lib\Microsoft.Web.WebView2.Core.dll" "-r:$lib\Microsoft.Web.WebView2.WinForms.dll" "$root\host\Host.cs" "$root\host\Window.cs" "$root\host\Update.cs" "$root\host\Report.cs" $info "$root\host\SelfTest.cs" | Where-Object { $_ -notmatch 'warning' }
if ($LASTEXITCODE) { throw 'test compile failed' }
'built {0}  {1:N1} MB' -f $exe, ((Get-Item $exe).Length / 1MB)
