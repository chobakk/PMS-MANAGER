<#
store_pdfs.ps1 - copies the contractors' daily-report PDFs from the share into the database, so the PMS MANAGER Site Monitor can show
the hard copy of any day without the share (table PPC_Soleh_Docs.doc.FileBlob; the index of the files is doc.Files).
  -Since yyyy-MM-dd   only PDFs of this day or newer (default: 90 days back; 'all' = everything, can be many GB)
  -Server             SQL Server (default .\DATABASE_POWERBI or PPC_SERVER)
Prints one progress line per file. A PDF already stored with the same size is skipped. Windows login only.
#>
param([string]$Since = '', [string]$Server = $(if ($env:PPC_SERVER) { $env:PPC_SERVER } else { '.\DATABASE_POWERBI' }), [string]$Folder = '')
$ErrorActionPreference = 'Stop'
if ($Since -eq '') { $Since = (Get-Date).AddDays(-90).ToString('yyyy-MM-dd') }
$cs = "Server=$Server;Database=PPC_Soleh_Docs;Integrated Security=True;Encrypt=False;Connect Timeout=20;Application Name=PMS MANAGER Importer (PDF store)"
$c = New-Object System.Data.SqlClient.SqlConnection $cs
$c.Open()
function Q($sql) { $k = $c.CreateCommand(); $k.CommandText = $sql; $k.CommandTimeout = 300; $t = New-Object System.Data.DataTable; $t.Load($k.ExecuteReader()); return , $t }
$where = "f.Missing = 0 AND f.Ext = '.pdf' AND f.Category IN ('ContractorDaily','ContractorOther')"
if ($Since -ne 'all') { $where += " AND f.DocDate >= '$Since'" }
if ($Folder -ne '') { $where += " AND f.Path LIKE '" + $Folder.Replace("'", "''").Replace('[', '[[]') + "%'" }
$t = Q "SELECT f.FileID, f.Path, f.SizeKB, b.Size AS Stored FROM doc.Files f LEFT JOIN doc.FileBlob b ON b.FileID = f.FileID WHERE $where ORDER BY f.DocDate DESC"
Write-Host ("PDFs to look at: {0} (since {1})" -f $t.Rows.Count, $Since)
$done = 0; $skip = 0; $miss = 0; $fail = 0; $i = 0
foreach ($r in $t.Rows) {
    $i++
    $p = [string]$r.Path
    if (-not (Test-Path -LiteralPath $p)) { $miss++; continue }
    $len = (Get-Item -LiteralPath $p).Length
    if (-not ($r.Stored -is [DBNull]) -and [int64]$r.Stored -eq $len) { $skip++; continue }
    try {
        $bytes = [IO.File]::ReadAllBytes($p)
        $k = $c.CreateCommand(); $k.CommandTimeout = 300
        $k.CommandText = "MERGE doc.FileBlob AS t USING (SELECT @id AS FileID) s ON t.FileID = s.FileID WHEN MATCHED THEN UPDATE SET Size = @n, Content = @c, StoredAt = SYSDATETIME(), StoredBy = SUSER_SNAME() WHEN NOT MATCHED THEN INSERT (FileID, Size, Content) VALUES (@id, @n, @c);"
        [void]$k.Parameters.AddWithValue('@id', [int]$r.FileID)
        [void]$k.Parameters.AddWithValue('@n', [int]$bytes.Length)
        $pc = $k.Parameters.Add('@c', [Data.SqlDbType]::VarBinary, -1); $pc.Value = $bytes
        [void]$k.ExecuteNonQuery()
        $done++
        if ($done % 20 -eq 0 -or $done -le 3) { Write-Host ("stored {0} ({1} of {2}): {3}" -f $done, $i, $t.Rows.Count, (Split-Path $p -Leaf)) }
    } catch { $fail++; Write-Host ("failed: {0}: {1}" -f (Split-Path $p -Leaf), $_.Exception.Message.Split("`n")[0]) }
}
$c.Close()
Write-Host ("PDFs stored: {0} new, {1} already there, {2} not reachable on the share, {3} failed" -f $done, $skip, $miss, $fail)
