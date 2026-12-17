# Stop the Agentrator hub and NATS started by start.ps1 (the connector stops with Ctrl+C).
Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match "agentrator-hub|agentrator_hub" } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
Get-Process nats-server -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "*\.tools\*" } | Stop-Process -Force
Write-Host "Stopped hub and NATS."
