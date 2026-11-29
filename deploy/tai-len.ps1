# Tai Delta Force Market len may chu Oracle Cloud (Ubuntu 24.04) roi cai dat.
# Chay qua tai-len.bat:  tai-len.bat <IP may chu> <file khoa SSH .key> [-GhiDeDuLieu]
#   - Lan dau: chep ca du lieu (market.db) tu may nay len.
#   - Lan sau (cap nhat code): giu du lieu tren may chu, tru khi them -GhiDeDuLieu.
param(
  [Parameter(Mandatory = $true)][string]$Ip,
  [Parameter(Mandatory = $true)][string]$Key,
  [string]$User = "ubuntu",
  [string]$Domain = "",
  [switch]$GhiDeDuLieu
)
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$app = Split-Path -Parent $here
if (-not $Domain) { $Domain = ($Ip -replace '\.', '-') + ".sslip.io" }

if (-not (Get-Command ssh -ErrorAction SilentlyContinue)) {
  throw "Thieu ssh. Bat OpenSSH Client: Settings > System > Optional features > Add > OpenSSH Client"
}
if (-not (Test-Path $Key)) { throw "Khong thay file khoa SSH: $Key" }
# OpenSSH tren Windows tu choi khoa neu nguoi khac doc duoc file
icacls $Key /inheritance:r | Out-Null
icacls $Key /grant:r "$($env:USERNAME):(R)" | Out-Null

$sec = Read-Host "Mat khau dang nhap app (Enter = giu mat khau cu tren may chu)" -AsSecureString
$bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec)
$pw = [Runtime.InteropServices.Marshal]::PtrToStringAuto($bstr)
[Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)

Write-Host "== Gom file app"
$stage = Join-Path $env:TEMP "dfmarket-upload"
if (Test-Path $stage) { Remove-Item -Recurse -Force $stage }
New-Item -ItemType Directory -Force (Join-Path $stage "deploy") | Out-Null
foreach ($f in "app.py", "analysis.py", "dfloadout.py", "recipes_web.py", "ocr_parse.py", "index.html") {
  Copy-Item (Join-Path $app $f) $stage
}
Copy-Item -Recurse (Join-Path $app "data") $stage
if (Test-Path (Join-Path $app "samples")) { Copy-Item -Recurse (Join-Path $app "samples") $stage }
Copy-Item (Join-Path $here "cai-dat-may-chu.sh") (Join-Path $stage "deploy")

$db = Join-Path $app "market.db"
if (Test-Path $db) {
  Write-Host "== Chup ban sao du lieu (app dang mo cung khong sao)"
  py -c "import sqlite3,sys; s=sqlite3.connect(sys.argv[1]); d=sqlite3.connect(sys.argv[2]); s.backup(d); d.close()" $db (Join-Path $stage "market.db")
  if ($LASTEXITCODE -ne 0) { throw "Khong chup duoc ban sao du lieu" }
}

$opts = @("-i", $Key, "-o", "StrictHostKeyChecking=accept-new")
$target = "$User@$Ip"
Write-Host "== Tai len $target (lan dau co the hoi 'yes' de tin may chu)"
ssh @opts $target "rm -rf ~/dfmarket-upload"
if ($LASTEXITCODE -ne 0) { throw "Khong ket noi duoc may chu (kiem tra IP, file khoa, cong 22)" }
scp @opts -r $stage "${target}:~/dfmarket-upload"
if ($LASTEXITCODE -ne 0) { throw "Tai len that bai" }

Write-Host "== Cai dat tren may chu (lan dau mat vai phut)"
$mode = ""
if ($GhiDeDuLieu) { $mode = "ghi-de-du-lieu" }
$OutputEncoding = New-Object System.Text.UTF8Encoding $false   # mat khau co dau van gui dung
$pw | ssh @opts $target "sudo bash ~/dfmarket-upload/deploy/cai-dat-may-chu.sh $Domain $mode"
$code = $LASTEXITCODE
Remove-Item -Recurse -Force $stage
if ($code -ne 0) { throw "Cai dat chua xong - xem thong bao loi o tren" }
Write-Host ""
Write-Host "Mo tren dien thoai / may tinh: https://$Domain"
