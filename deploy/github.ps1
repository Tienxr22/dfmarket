# Trang chi xem tren GitHub (xem HUONG-DAN-GITHUB.md). Goi qua cac file .bat cung thu muc:
#   github-code.bat <link kho>    dua code app len GitHub (lan dau, va moi khi app duoc sua)
#   github-day-du-lieu.bat         day du lieu may nha (lenh, cong thuc, yeu thich, gia) len web - ma hoa truoc khi gui
#   github-lay-du-lieu.bat         lay du lieu tu web ve may nha (gia GitHub da lay trong luc PC tat)
# File nay chi dung chu khong dau: Windows PowerShell 5.1 doc sai tieng Viet trong file .ps1 khong co BOM.
param(
  [Parameter(Mandatory = $true)][ValidateSet('code', 'day', 'lay')][string]$Viec,
  [string]$Kho = ''
)
$ErrorActionPreference = 'Continue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$App = Split-Path -Parent $PSScriptRoot
Set-Location $App

function Fail($msg) { Write-Host ''; Write-Host "LOI: $msg" -ForegroundColor Red; exit 1 }
function Need($cmd, $hint) { if (-not (Get-Command $cmd -ErrorAction SilentlyContinue)) { Fail "Khong tim thay '$cmd'. $hint" } }
function Run { & $args[0] $args[1..($args.Count - 1)]; if ($LASTEXITCODE -ne 0) { Fail "Lenh loi: $($args -join ' ')" } }

Need git 'Cai Git tu https://git-scm.com roi chay lai.'
Need node 'Cai Node.js tu https://nodejs.org roi chay lai.'
$py = (Get-Command py, python -ErrorAction SilentlyContinue | Select-Object -First 1).Source
if (-not $py) { Fail 'Khong tim thay Python (py).' }

function Get-Remote {
  $r = (& git -C $App remote get-url origin 2>$null)
  if (-not $r) { Fail 'Chua noi voi kho GitHub. Chay truoc: deploy\github-code.bat https://github.com/<ten-ban>/<ten-kho>' }
  return "$r".Trim()
}

function Read-Pw([bool]$Confirm) {
  Write-Host 'Mat khau: dung mat khau da luu o GitHub (Settings > Secrets > DFMARKET_PASSWORD). Go khong hien chu la binh thuong.'
  $s = Read-Host 'Mat khau' -AsSecureString
  $p = [Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR($s))
  if (-not $p) { Fail 'Chua nhap mat khau.' }
  if ($Confirm) {
    $s2 = Read-Host 'Go lai mat khau' -AsSecureString
    $p2 = [Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR($s2))
    if ($p -cne $p2) { Fail 'Hai lan go mat khau khac nhau.' }
  }
  return $p
}

function New-TempDir {
  $d = Join-Path $env:TEMP ("dfmarket-" + [Guid]::NewGuid().ToString('N').Substring(0, 8))
  New-Item -ItemType Directory $d | Out-Null
  return $d
}

# sao chep file du lieu an toan ca khi app dang chay (sqlite backup)
function Copy-Db($src, $dst) {
  & $py -X utf8 -c "import sqlite3,sys; s=sqlite3.connect(sys.argv[1]); d=sqlite3.connect(sys.argv[2]); s.backup(d); d.close(); s.close()" $src $dst
  if ($LASTEXITCODE -ne 0) { Fail "Khong sao chep duoc $src" }
}

if ($Viec -eq 'code') {
  if (-not (Test-Path (Join-Path $App '.git'))) { Run git -C $App init -q -b main }
  # ten/email rieng cho kho nay: khong lo email that cua ban trong kho cong khai
  Run git -C $App config user.name 'dfmarket'
  Run git -C $App config user.email 'dfmarket@localhost'
  if ($Kho) {
    $Kho = $Kho.Trim().TrimEnd('/')
    if ($Kho -notmatch '^https://github\.com/([^/]+)/([^/]+?)(\.git)?$') { Fail "Link kho phai dang https://github.com/<ten-ban>/<ten-kho> (dang la: $Kho)" }
    # ghi ten tai khoan vao link: may da dang nhap tai khoan GitHub khac thi git van hoi dung tai khoan chu kho
    $Kho = "https://$($Matches[1])@github.com/$($Matches[1])/$($Matches[2]).git"
    if (& git -C $App remote 2>$null | Select-String -SimpleMatch 'origin') { Run git -C $App remote set-url origin $Kho }
    else { Run git -C $App remote add origin $Kho }
  }
  $remote = Get-Remote
  Run git -C $App add -A
  & git -C $App diff --cached --quiet
  if ($LASTEXITCODE -ne 0) { Run git -C $App commit -q -m ("Cap nhat app " + (Get-Date -Format 'yyyy-MM-dd HH:mm')) }
  Write-Host "Dang day code len $remote (lan dau Windows se mo trang dang nhap GitHub)..."
  Run git -C $App push -u origin main
  Write-Host ''
  Write-Host 'Xong: code da len GitHub.' -ForegroundColor Green
  Write-Host 'Neu day la lan dau: chay tiep deploy\github-day-du-lieu.bat de dua du lieu len.'
  exit 0
}

if ($Viec -eq 'day') {
  $remote = Get-Remote
  $db = Join-Path $App 'market.db'
  if (-not (Test-Path $db)) { Fail "Khong thay $db" }
  $pw = Read-Pw $true
  $tmp = New-TempDir
  try {
    Copy-Db $db (Join-Path $tmp 'market.db')
    $env:DFMARKET_PASSWORD = $pw
    Run node (Join-Path $PSScriptRoot 'web-tinh.mjs') khoa (Join-Path $tmp 'market.db') (Join-Path $tmp 'market.db.enc')
    Remove-Item Env:DFMARKET_PASSWORD
    Remove-Item (Join-Path $tmp 'market.db')
    Run git -C $tmp init -q -b tu-may-nha
    Run git -C $tmp add market.db.enc
    Run git -C $tmp -c user.name=dfmarket -c user.email=dfmarket@localhost commit -q -m ("Du lieu tu may nha " + (Get-Date -Format 'yyyy-MM-dd HH:mm'))
    Write-Host 'Dang gui du lieu (da ma hoa) len GitHub...'
    Run git -C $tmp push -q --force $remote HEAD:refs/heads/tu-may-nha
  } finally {
    Remove-Item Env:DFMARKET_PASSWORD -ErrorAction SilentlyContinue
    Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
  }
  Write-Host ''
  Write-Host 'Xong: du lieu may nha da len GitHub.' -ForegroundColor Green
  Write-Host 'Trang web dung du lieu nay o lan cap nhat toi (moi gio, khoang phut 23).'
  Write-Host 'Muon ngay: tren GitHub vao tab Actions > Cap nhat gia > Run workflow.'
  exit 0
}

if ($Viec -eq 'lay') {
  $remote = Get-Remote
  if ($remote -notmatch 'github\.com[/:]([^/]+)/([^/]+?)(\.git)?$') { Fail "Khong hieu link kho: $remote" }
  $repo = "$($Matches[1])/$($Matches[2])"
  if (Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue) {
    Fail 'App dang chay. Tat cua so app (Ctrl+C) roi chay lai.'
  }
  try {
    $rel = Invoke-RestMethod "https://api.github.com/repos/$repo/releases/tags/du-lieu" -Headers @{ 'User-Agent' = 'dfmarket' }
  } catch { Fail "Chua co du lieu tren GitHub ($repo). Trang da chay lan nao chua?" }
  $asset = $rel.assets | Where-Object { $_.name -like 'market-*.db.enc' } | Sort-Object created_at | Select-Object -Last 1
  if (-not $asset) { Fail 'Ban phat hanh du-lieu khong co file du lieu.' }
  $pw = Read-Pw $false
  $tmp = New-TempDir
  try {
    Write-Host "Dang tai $($asset.name) ($([math]::Round($asset.size / 1MB, 1)) MB)..."
    Invoke-WebRequest $asset.browser_download_url -OutFile (Join-Path $tmp 'market.db.enc') -UseBasicParsing
    $env:DFMARKET_PASSWORD = $pw
    Run node (Join-Path $PSScriptRoot 'web-tinh.mjs') giai (Join-Path $tmp 'market.db.enc') (Join-Path $tmp 'market.db')
    Remove-Item Env:DFMARKET_PASSWORD
    $db = Join-Path $App 'market.db'
    New-Item -ItemType Directory (Join-Path $App 'backups') -Force | Out-Null
    if (Test-Path $db) {
      $bak = Join-Path $App ('backups\market-truoc-lay-ve-' + (Get-Date -Format 'yyyy-MM-dd_HHmm') + '.db')
      Copy-Db $db $bak
      Write-Host "Ban cu da sao luu: $bak"
    }
    Move-Item -Force (Join-Path $tmp 'market.db') $db
  } finally {
    Remove-Item Env:DFMARKET_PASSWORD -ErrorAction SilentlyContinue
    Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
  }
  Write-Host ''
  Write-Host 'Xong: may nha da co du lieu moi nhat tu GitHub.' -ForegroundColor Green
  exit 0
}
