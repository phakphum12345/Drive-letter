Set-Location $PSScriptRoot
$pidFile = Join-Path $PSScriptRoot 'adapter.pid'
if (Test-Path $pidFile) {
    $id = [int](Get-Content $pidFile)
    Stop-Process -Id $id -Force -ErrorAction SilentlyContinue
    Remove-Item $pidFile -Force -ErrorAction SilentlyContinue
    Write-Host "adapter stopped, pid $id"
} else {
    $c = Get-NetTCPConnection -LocalPort 8787 -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($c) {
        Stop-Process -Id $c.OwningProcess -Force -ErrorAction SilentlyContinue
        Write-Host "adapter stopped by port, pid $($c.OwningProcess)"
    } else {
        Write-Host 'adapter is not running'
    }
}
