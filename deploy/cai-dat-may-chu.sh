#!/usr/bin/env bash
# Cài Delta Force Market lên máy chủ Ubuntu 24.04 (Oracle Cloud Always Free).
# Không chạy tay: tai-len.bat trên Windows tải app lên rồi tự gọi script này.
#   sudo bash cai-dat-may-chu.sh <tên-miền> [ghi-de-du-lieu]
# Mật khẩu đăng nhập app đọc từ dòng đầu stdin (để trống = giữ mật khẩu cũ).
set -euo pipefail

DOMAIN="${1:?Thiếu tên miền, vd 1-2-3-4.sslip.io}"
OVERWRITE_DB="${2:-}"
UPLOAD="$(cd "$(dirname "$0")/.." && pwd)"   # thư mục vừa tải lên (~/dfmarket-upload)
APP=/opt/dfmarket
ENV_FILE=/etc/dfmarket.env

read -r PASSWORD || PASSWORD=""
PASSWORD="${PASSWORD%$'\r'}"   # PowerShell gửi kèm ký tự xuống dòng kiểu Windows
if [[ -z "$PASSWORD" && ! -f "$ENV_FILE" ]]; then
  echo "Lần cài đầu phải đặt mật khẩu đăng nhập app." >&2
  exit 1
fi

echo "== Giờ Việt Nam (app phân tích giá theo giờ trong ngày)"
timedatectl set-timezone Asia/Ho_Chi_Minh

echo "== Cài Python, Caddy (HTTPS miễn phí), tường lửa"
export DEBIAN_FRONTEND=noninteractive
# máy chủ mới tạo thường đang tự cập nhật: chờ tối đa 10 phút cho apt rảnh
APT="apt-get -o DPkg::Lock::Timeout=600"
$APT update -y -q
$APT install -y -q python3 caddy iptables-persistent curl >/dev/null

echo "== Mở cổng 80/443 trong tường lửa của máy (ảnh Ubuntu của Oracle chặn sẵn mọi cổng trừ SSH)"
for port in 80 443; do
  iptables -C INPUT -p tcp -m state --state NEW --dport "$port" -j ACCEPT 2>/dev/null \
    || iptables -I INPUT -p tcp -m state --state NEW --dport "$port" -j ACCEPT
done
netfilter-persistent save >/dev/null

echo "== Chép app vào $APP"
id dfmarket >/dev/null 2>&1 || useradd --system --home "$APP" --shell /usr/sbin/nologin dfmarket
mkdir -p "$APP"
for f in app.py analysis.py dfloadout.py recipes_web.py ocr_parse.py index.html; do
  install -m 644 "$UPLOAD/$f" "$APP/$f"
done
cp -r "$UPLOAD/data" "$APP/"
[[ -d "$UPLOAD/samples" ]] && cp -r "$UPLOAD/samples" "$APP/"
if [[ -f "$UPLOAD/market.db" ]] && { [[ ! -f "$APP/market.db" ]] || [[ "$OVERWRITE_DB" == "ghi-de-du-lieu" ]]; }; then
  systemctl stop dfmarket 2>/dev/null || true
  if [[ -f "$APP/market.db" ]]; then
    mkdir -p "$APP/backups"
    cp "$APP/market.db" "$APP/backups/market-truoc-khi-ghi-de-$(date +%F_%H%M).db"
  fi
  install -m 644 "$UPLOAD/market.db" "$APP/market.db"
  echo "   đã chép dữ liệu từ máy Windows"
else
  echo "   giữ dữ liệu đang có trên máy chủ"
fi
chown -R dfmarket:dfmarket "$APP"

if [[ -n "$PASSWORD" ]]; then
  umask 077
  printf 'DFMARKET_PASSWORD=%s\n' "$PASSWORD" > "$ENV_FILE"
  chmod 600 "$ENV_FILE"
fi

echo "== Dịch vụ chạy 24/7 (tự khởi động lại khi lỗi hoặc khi máy chủ khởi động)"
cat > /etc/systemd/system/dfmarket.service <<EOF
[Unit]
Description=Delta Force Market
After=network-online.target
Wants=network-online.target

[Service]
User=dfmarket
WorkingDirectory=$APP
EnvironmentFile=$ENV_FILE
ExecStart=/usr/bin/python3 $APP/app.py --no-browser --host 127.0.0.1 --port 8765 --db $APP/market.db
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

echo "== HTTPS: https://$DOMAIN -> app"
cat > /etc/caddy/Caddyfile <<EOF
$DOMAIN {
    encode gzip
    reverse_proxy 127.0.0.1:8765
}
EOF

systemctl daemon-reload
systemctl enable --now dfmarket >/dev/null
systemctl restart dfmarket
systemctl reload caddy || systemctl restart caddy

echo "== Thử kết nối tới nguồn dữ liệu"
for url in https://dfloadout.gg/cho-dau-gia https://www.yunmaku.com/crafting; do
  code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 20 "$url" || echo "lỗi")
  echo "   $url -> $code"
done

sleep 3
if systemctl is-active --quiet dfmarket; then
  echo
  echo "XONG. Mở https://$DOMAIN (trình duyệt hỏi mật khẩu: tên đăng nhập gõ gì cũng được)."
  echo "Lần đầu Caddy cần khoảng 1 phút để lấy chứng chỉ HTTPS."
else
  echo "App chưa chạy được, xem lỗi: sudo journalctl -u dfmarket -n 50" >&2
  exit 1
fi
