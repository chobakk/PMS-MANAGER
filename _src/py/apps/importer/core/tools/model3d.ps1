<#
model3d.ps1 - store the full-detail 3D model files (one .bin per unit, made by an6.py) in the PPC database (sitemon.Model3D + sitemon.Blob).
The Site Monitor downloads a unit's file from there on first use and keeps a checked copy in its data folder.
  model3d.ps1 upload -From <folder> -Server <sql>       store / replace every *.bin in the folder
  model3d.ps1 upload -From <folder> -Replace           the same, then remove every 3D file NOT in the folder (a new map replaces the old one)
  model3d.ps1 clear                                     delete the whole 3D map (every unit file, overview and tag list)
  model3d.ps1 list
#>
param([Parameter(Position = 0)][string]$Command = 'list', [string]$From = '',
      [Parameter(Mandatory)][string]$Server, [string]$Database = 'PPC_Soleh', [switch]$Replace)
$ErrorActionPreference = 'Stop'
$c = New-Object System.Data.SqlClient.SqlConnection "Server=$Server;Database=$Database;Integrated Security=True;Encrypt=False;Connect Timeout=15;Application Name=model3d.ps1"
$c.Open()
function Cmd($sql, $p = @{}) { $m = $c.CreateCommand(); $m.CommandText = $sql; $m.CommandTimeout = 1800; foreach ($k in $p.Keys) { [void]$m.Parameters.AddWithValue("@$k", $p[$k]) }; $m }
[void](Cmd "IF SCHEMA_ID('sitemon') IS NULL EXEC('CREATE SCHEMA sitemon')").ExecuteNonQuery()
[void](Cmd "IF OBJECT_ID('sitemon.Blob') IS NULL CREATE TABLE sitemon.Blob (Sha256 char(64) NOT NULL PRIMARY KEY, Size int NOT NULL, Content varbinary(max) NOT NULL)").ExecuteNonQuery()
[void](Cmd "IF OBJECT_ID('sitemon.Model3D') IS NULL CREATE TABLE sitemon.Model3D (Name nvarchar(60) NOT NULL PRIMARY KEY, Sha256 char(64) NOT NULL REFERENCES sitemon.Blob(Sha256), Size int NOT NULL, UpdatedAt datetime2(0) NOT NULL DEFAULT SYSDATETIME(), UpdatedBy nvarchar(128) NOT NULL DEFAULT SUSER_SNAME())").ExecuteNonQuery()
$replaced = @()        # contents this upload replaced: removed below when nothing uses them any more
if ($Command -eq 'upload') {
    foreach ($f in Get-ChildItem $From | Where-Object { $_.Extension -in ".bin", ".json" }) {
        $b = [IO.File]::ReadAllBytes($f.FullName)
        $h = ([BitConverter]::ToString([Security.Cryptography.SHA256]::Create().ComputeHash($b))).Replace('-', '')
        [void](Cmd "IF NOT EXISTS (SELECT 1 FROM sitemon.Blob WHERE Sha256 = @h) INSERT sitemon.Blob (Sha256, Size, Content) VALUES (@h, @n, COMPRESS(@b))" @{ h = $h; n = $b.Length; b = $b }).ExecuteNonQuery()
        $was = (Cmd "SELECT Sha256 FROM sitemon.Model3D WHERE Name = @nm" @{ nm = $f.Name }).ExecuteScalar()
        if ($was -and $was -ne $h) { $replaced += $was }
        [void](Cmd "MERGE sitemon.Model3D AS t USING (SELECT @nm AS Name) s ON t.Name = s.Name WHEN MATCHED THEN UPDATE SET Sha256 = @h, Size = @n, UpdatedAt = SYSDATETIME(), UpdatedBy = SUSER_SNAME() WHEN NOT MATCHED THEN INSERT (Name, Sha256, Size) VALUES (@nm, @h, @n);" @{ nm = $f.Name; h = $h; n = $b.Length }).ExecuteNonQuery()
        '{0}  {1:N1} MB  {2}' -f $f.Name, ($b.Length / 1MB), $h.Substring(0, 12)
    }
}
# remove the 3D files not named in @keep ('|' list; '' = all) and their stored contents (+ @old: contents replaced by this upload)
# when nothing else (another 3D file, a release) uses them
function Remove3D($keep, $old = '') {
    # keep contents an app release still uses; only the release tables this database has (Soleh's may have none)
    $guard = ''
    foreach ($r in @(@('Release', 'ExeSha256'), @('ReleaseFile', 'Sha256'), @('AppReleaseFile', 'Sha256'))) {
        if ((Cmd "SELECT OBJECT_ID('sitemon.$($r[0])')").ExecuteScalar() -isnot [DBNull]) { $guard += " AND NOT EXISTS (SELECT 1 FROM sitemon.$($r[0]) x WHERE x.$($r[1]) = b.Sha256)" }
    }
    $sql = "SET NOCOUNT ON; DECLARE @gone TABLE (Sha256 char(64)); " +
           "DELETE FROM sitemon.Model3D OUTPUT deleted.Sha256 INTO @gone WHERE Name NOT IN (SELECT value FROM STRING_SPLIT(@keep, '|')); " +
           "INSERT @gone SELECT value FROM STRING_SPLIT(@old, '|') WHERE value <> ''; " +
           "DELETE b FROM sitemon.Blob b WHERE b.Sha256 IN (SELECT Sha256 FROM @gone) AND NOT EXISTS (SELECT 1 FROM sitemon.Model3D x WHERE x.Sha256 = b.Sha256) " +
           $guard + "; SELECT COUNT(*) FROM @gone WHERE Sha256 NOT IN (SELECT value FROM STRING_SPLIT(@old, '|'))"
    $n = (Cmd $sql @{ keep = $keep; old = $old }).ExecuteScalar()
    "removed $n 3D file(s) from the database"
}
if ($Command -eq 'upload' -and $Replace) { Remove3D ((Get-ChildItem $From | Where-Object { $_.Extension -in ".bin", ".json" } | ForEach-Object Name) -join '|') ($replaced -join '|') }
if ($Command -eq 'clear') { Remove3D '' }
$da = New-Object System.Data.SqlClient.SqlDataAdapter (Cmd "SELECT m.Name, m.Size, m.UpdatedAt, DATALENGTH(b.Content) AS Stored FROM sitemon.Model3D m JOIN sitemon.Blob b ON b.Sha256 = m.Sha256 ORDER BY m.Name")
$t = New-Object System.Data.DataTable; [void]$da.Fill($t); $t | Format-Table -AutoSize
$c.Close()
