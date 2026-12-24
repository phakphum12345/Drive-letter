$env:PHPRC = $PSScriptRoot
if (-not (Get-NetTCPConnection -LocalPort 8010 -State Listen -ErrorAction SilentlyContinue)) {
  Start-Process 'php' -ArgumentList 'artisan','serve','--host=127.0.0.1','--port=8010' -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $PSScriptRoot 'laravel.log') -RedirectStandardError (Join-Path $PSScriptRoot 'laravel.err.log')
}
