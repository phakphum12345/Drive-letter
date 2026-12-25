Set-Location $PSScriptRoot
$env:ADAPTER_TOKEN = (Get-Content "$PSScriptRoot\.adapter_token" -Raw).Trim()
$env:ADAPTER_HOST = '127.0.0.1'
$env:ADAPTER_PORT = '8788'
$env:ADAPTER_MODEL = 'scb10x/typhoon2.5-qwen3-4b'

$used = Get-NetTCPConnection -LocalPort 8788 -State Listen -ErrorAction SilentlyContinue
if ($used) {
    Write-Host 'adapter already running on port 8788'
    exit 0
}

$p = Start-Process python -ArgumentList 'adapter.py' -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $PSScriptRoot 'adapter.log') -RedirectStandardError (Join-Path $PSScriptRoot 'adapter.err.log') -PassThru
$p.Id | Set-Content (Join-Path $PSScriptRoot 'adapter.pid')
Write-Host "adapter started in background, pid $($p.Id)"
Write-Host 'log: adapter.log'

