Set-Location $PSScriptRoot
$c = Get-NetTCPConnection -LocalPort 8788 -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
if ($c) {
    Write-Host "listening on port 8788, pid $($c.OwningProcess)"
} else {
    Write-Host 'not listening on port 8788'
}
curl.exe --max-time 5 http://127.0.0.1:8788/health -H "Authorization: Bearer $((Get-Content "$PSScriptRoot\.adapter_token" -Raw).Trim())"
Write-Host ''
if (Test-Path 'adapter.log') {
    Write-Host '--- adapter.log last 10 lines ---'
    Get-Content 'adapter.log' -Tail 10
}
if (Test-Path 'adapter.err.log') {
    $err = Get-Content 'adapter.err.log' -Tail 10
    if ($err) {
        Write-Host '--- adapter.err.log last 10 lines ---'
        $err
    }
}

