param(
  [string]$DataDir = "$env:USERPROFILE\ResearchOSData",
  [string]$BackupDir = "$env:USERPROFILE\ResearchOSBackups"
)

$ErrorActionPreference = "Stop"
$Python = Get-Command python -ErrorAction SilentlyContinue
if (-not $Python) { throw "Python 3 is required for verified Research OS backups." }
if (-not (Test-Path -LiteralPath $DataDir -PathType Container)) {
  throw "Research OS data directory not found: $DataDir"
}
$resolvedData = (Resolve-Path -LiteralPath $DataDir).Path
$resolvedBackup = [IO.Path]::GetFullPath($BackupDir)
if ($resolvedBackup.Equals($resolvedData, [StringComparison]::OrdinalIgnoreCase) -or
    $resolvedBackup.StartsWith($resolvedData.TrimEnd('\') + '\', [StringComparison]::OrdinalIgnoreCase)) {
  throw "Backup directory must be outside the source data directory."
}
New-Item -ItemType Directory -Force -Path $resolvedBackup | Out-Null
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$archive = Join-Path $resolvedBackup "research-os-$stamp.zip"
$script = Join-Path $PSScriptRoot "..\tools\research_os_api\durable_backup.py"
python $script backup --source $resolvedData --archive $archive
if ($LASTEXITCODE -ne 0) { throw "Verified backup failed (exit $LASTEXITCODE)." }
python $script verify --archive $archive
if ($LASTEXITCODE -ne 0) { throw "Backup verification failed (exit $LASTEXITCODE)." }
Write-Host "Research OS verified backup completed: $archive"
