// Trang chỉ xem trên web + cất dữ liệu (đã mã hoá) trên GitHub. Mật khẩu lấy từ biến môi trường DFMARKET_PASSWORD.
//
//   node deploy/web-tinh.mjs trang <thư mục JSON từ static_export.py> <thư mục trang>
//       dựng trang tĩnh: index.html (bản chỉ xem) + d/*.bin (số liệu nén gzip, mã hoá AES-256-GCM) + version.json
//   node deploy/web-tinh.mjs khoa market.db market.db.enc     mã hoá file dữ liệu (để cất trên GitHub)
//   node deploy/web-tinh.mjs giai market.db.enc market.db     giải mã
//   node deploy/web-tinh.mjs giai-lenh <thư mục .bin> <thư mục .json>
//       giải mã các thao tác "Lệnh của tôi" trang web gửi lên GitHub (khoá của trang; thử cả DFMARKET_PASSWORD_CU)
//
// Khoá = PBKDF2-SHA256(mật khẩu, salt, ITER). Trang dùng salt cố định trong deploy/static-salt.txt (không cần giữ bí mật)
// để trình duyệt nhớ khoá được qua các lần dựng lại; file dữ liệu dùng salt ngẫu nhiên mỗi lần, ghi ở đầu file.
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import zlib from "node:zlib";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ITER = 310000;
const MAGIC = Buffer.from("DFM1");

function password() {
  const pw = (process.env.DFMARKET_PASSWORD || "").replace(/\r?\n$/, "");
  if (!pw) throw new Error("Thiếu mật khẩu: đặt biến môi trường DFMARKET_PASSWORD");
  return pw;
}
const deriveKey = (pw, salt) => crypto.pbkdf2Sync(pw, salt, ITER, 32, "sha256");

function seal(key, data) {  // 12 byte IV + bản mã + 16 byte tag (đúng thứ tự WebCrypto AES-GCM cần)
  const iv = crypto.randomBytes(12);
  const c = crypto.createCipheriv("aes-256-gcm", key, iv);
  return Buffer.concat([iv, c.update(data), c.final(), c.getAuthTag()]);
}
function open(key, buf) {
  const d = crypto.createDecipheriv("aes-256-gcm", key, buf.subarray(0, 12));
  d.setAuthTag(buf.subarray(buf.length - 16));
  return Buffer.concat([d.update(buf.subarray(12, buf.length - 16)), d.final()]);
}

function siteSalt() {
  const file = path.join(HERE, "static-salt.txt");
  if (!fs.existsSync(file)) fs.writeFileSync(file, crypto.randomBytes(16).toString("base64") + "\n");
  return fs.readFileSync(file, "utf8").trim();
}

function buildSite(dataDir, outDir) {
  const salt = siteSalt();
  const key = deriveKey(password(), Buffer.from(salt, "base64"));
  const main = JSON.parse(fs.readFileSync(path.join(dataDir, "main.json"), "utf8"));
  const build = `${Date.now().toString(36)}${crypto.randomBytes(3).toString("hex")}`;
  fs.rmSync(outDir, { recursive: true, force: true });
  fs.mkdirSync(path.join(outDir, "d"), { recursive: true });
  let files = 0, bytes = 0;
  for (const name of fs.readdirSync(dataDir)) {
    if (!name.endsWith(".json")) continue;
    const enc = seal(key, zlib.gzipSync(fs.readFileSync(path.join(dataDir, name)), { level: 9 }));
    fs.writeFileSync(path.join(outDir, "d", name.replace(/\.json$/, ".bin")), enc);
    files++; bytes += enc.length;
  }
  const cfg = JSON.stringify({ salt, iter: ITER, build });
  let html = fs.readFileSync(path.join(HERE, "..", "index.html"), "utf8");
  if (!html.includes("</head>")) throw new Error("index.html thiếu </head>");
  html = html.replace("</head>", `<meta name="robots" content="noindex, nofollow">\n<script>window.DF_STATIC = ${cfg};</script>\n</head>`);
  fs.writeFileSync(path.join(outDir, "index.html"), html);
  fs.writeFileSync(path.join(outDir, "version.json"), JSON.stringify({ build, exported_at: main.exported_at }));
  fs.writeFileSync(path.join(outDir, "robots.txt"), "User-agent: *\nDisallow: /\n");
  console.log(`Đã dựng trang chỉ xem: ${files} file số liệu (${(bytes / 1048576).toFixed(1)} MB), số liệu lúc ${main.exported_at}`);
}

function lockFile(src, dst) {
  const salt = crypto.randomBytes(16);
  const enc = seal(deriveKey(password(), salt), zlib.gzipSync(fs.readFileSync(src), { level: 6 }));
  fs.writeFileSync(dst, Buffer.concat([MAGIC, salt, enc]));
  console.log(`Đã mã hoá ${src} -> ${dst} (${(fs.statSync(dst).size / 1048576).toFixed(1)} MB)`);
}

function unlockFile(src, dst) {
  const buf = fs.readFileSync(src);
  if (!buf.subarray(0, 4).equals(MAGIC)) throw new Error(`${src} không phải file dữ liệu đã mã hoá`);
  let plain;
  try {
    plain = open(deriveKey(password(), buf.subarray(4, 20)), buf.subarray(20));
  } catch {
    throw new Error("Sai mật khẩu (hoặc file hỏng)");
  }
  const tmp = `${dst}.tmp`;
  fs.writeFileSync(tmp, zlib.gunzipSync(plain));
  fs.renameSync(tmp, dst);
  console.log(`Đã giải mã ${src} -> ${dst}`);
}

function unlockOps(inDir, outDir) {
  const salt = Buffer.from(siteSalt(), "base64");
  const keys = [deriveKey(password(), salt)];
  const old = (process.env.DFMARKET_PASSWORD_CU || "").replace(/\r?\n$/, "");
  if (old && old !== password()) keys.push(deriveKey(old, salt));  // thao tác gửi lúc còn dùng mật khẩu cũ
  fs.mkdirSync(outDir, { recursive: true });
  let ok = 0, bad = 0;
  for (const name of fs.readdirSync(inDir).sort()) {
    if (!name.endsWith(".bin")) continue;
    const buf = fs.readFileSync(path.join(inDir, name));
    let plain = null;
    for (const k of keys) {
      try { plain = open(k, buf); break; } catch { /* thử khoá sau */ }
    }
    if (!plain) { bad++; console.error(`Bỏ qua ${name}: không giải mã được`); continue; }
    if (plain[0] === 0x1f && plain[1] === 0x8b) plain = zlib.gunzipSync(plain);
    fs.writeFileSync(path.join(outDir, name.replace(/\.bin$/, ".json")), plain);
    ok++;
  }
  console.log(`Đã giải mã ${ok} thao tác lệnh từ web` + (bad ? `, ${bad} không giải mã được` : ""));
}

const [cmd, a, b] = process.argv.slice(2);
try {
  if (cmd === "trang" && a && b) buildSite(a, b);
  else if (cmd === "khoa" && a && b) lockFile(a, b);
  else if (cmd === "giai" && a && b) unlockFile(a, b);
  else if (cmd === "giai-lenh" && a && b) unlockOps(a, b);
  else {
    console.log("Cách dùng: node deploy/web-tinh.mjs trang <json> <trang> | khoa <db> <db.enc> | giai <db.enc> <db>");
    process.exit(2);
  }
} catch (e) {
  console.error(`LỖI: ${e.message}`);
  process.exit(1);
}
