# Start the demo server with login enforced and show the address for phones.
# Run from the project root:   .\scripts\start_demo.ps1
# Prefers the Wi-Fi address; if it prints nothing useful, run `ipconfig` yourself.

$busy = Get-NetTCPConnection -LocalPort 8082 -State Listen -ErrorAction SilentlyContinue
if ($busy) {
    Write-Host "Port 8082 is already in use. Stop the old server first (Ctrl+C in its terminal)." -ForegroundColor Red
    exit 1
}

$ip = Get-NetIPAddress -AddressFamily IPv4 |
    Where-Object { $_.InterfaceAlias -match 'Wi-?Fi|Wireless|WLAN' -and $_.IPAddress -notlike '169.254.*' } |
    Select-Object -First 1 -ExpandProperty IPAddress

$env:REQUIRE_AUTH = "1"            # only logged-in users may say hello
$env:CHAT_DB = "demo.sqlite3"      # delete this file for a clean demo database
$env:LOG_MESSAGES = "1"            # print each stored body: shows the server only sees ciphertext in encrypted chats

Write-Host ""
Write-Host "Laptop : http://localhost:8082/"
if ($ip) { Write-Host "Phone  : http://${ip}:8082/    (same Wi-Fi / hotspot)" }
else     { Write-Host "Phone  : http://<your-ip>:8082/   (find it with ipconfig)" }
Write-Host "Auth   : REQUIRE_AUTH=1, database: demo.sqlite3, message log: on (MSG lines)"
Write-Host ""

python -m uvicorn server.main:app --host 0.0.0.0 --port 8082
