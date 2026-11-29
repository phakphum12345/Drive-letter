param(
  [Parameter(Mandatory = $true)]
  [string]$Archive,
  [string]$DataDir = "$env:USERPROFILE\ResearchOSData",
  [switch]$Apply
)

$ErrorActionPreference = "Stop"
$Python = Get-Command python -ErrorAction SilentlyContinue
if (-not $Python) { throw "Python 3 is required for verified Research OS restore." }
if (-not (Test-Path -LiteralPath $Archive -PathType Leaf)) {
  throw "Backup archive not found: $Archive"
}
$script = Join-Path $PSScriptRoot "..\tools\research_os_api\durable_backup.py"
$args = @($script, "restore", "--archive", (Resolve-Path -LiteralPath $Archive).Path,
  "--destination", [IO.Path]::GetFullPath($DataDir))
if ($Apply) { $args += "--apply" }
& python @args
if ($LASTEXITCODE -ne 0) { throw "Restore blocked or failed (exit $LASTEXITCODE)." }
if (-not $Apply) {
  Write-Host "Dry-run only. Review the verified manifest, then rerun with -Apply to restore."
}
