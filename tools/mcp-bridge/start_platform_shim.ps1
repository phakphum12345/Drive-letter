if (-not (Get-NetTCPConnection -LocalPort 8795 -State Listen -ErrorAction SilentlyContinue)) {
  Start-Process python -ArgumentList 'C:\Users\phakp\mcp-bridge\platform_shim.py' -WindowStyle Hidden
}
