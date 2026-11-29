# Đọc chữ trong ảnh bằng Windows OCR (có sẵn trong Windows 10/11, không cần cài thêm).
# Chỉ đọc file ảnh mà người dùng tự chụp; không đụng tới game.
# Dùng: powershell -NoProfile -ExecutionPolicy Bypass -File ocr.ps1 -Path anh.png -Out ketqua.json [-Lang vi]
param(
    [Parameter(Mandatory = $true)][string]$Path,
    [Parameter(Mandatory = $true)][string]$Out,
    [string]$Lang = "",
    [switch]$KeepImages
)
$ErrorActionPreference = "Stop"

Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType = WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Globalization, ContentType = WindowsRuntime]

# PowerShell 5.1 không có await: chuyển IAsyncOperation<T> thành Task<T> rồi chờ
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq "AsTask" -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
} | Select-Object -First 1
function Await($op, [Type]$type) {
    $task = $asTask.MakeGenericMethod($type).Invoke($null, @($op))
    $null = $task.Wait(-1)
    $task.Result
}

$langs = @([Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages)
if ($langs.Count -eq 0) { throw "Windows chưa cài ngôn ngữ OCR nào" }
$engine = $null
$wanted = @($Lang, "vi") | Where-Object { $_ }
foreach ($tag in $wanted) {
    $match = $langs | Where-Object { $_.LanguageTag -like "$tag*" } | Select-Object -First 1
    if ($match) { $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($match); break }
}
if (-not $engine) { $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages() }
if (-not $engine) { $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($langs[0]) }

# --- Xử lý ảnh trước khi OCR ---
# Giao diện game là chữ sáng trên nền tối, Windows OCR đọc kém kiểu này (hay bỏ sót giá).
# Nên: chuyển sang ảnh xám, đảo màu nếu nền tối (thành chữ đen nền trắng), phóng to chữ nhỏ.
Add-Type -AssemblyName System.Drawing
Add-Type -ReferencedAssemblies System.Drawing -TypeDefinition @"
using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Imaging;
using System.Runtime.InteropServices;
namespace DfOcr {
    public static class Marks {
        // Xoá các vùng mực nhỏ (dấu phẩy, dấu chấm, dấu thanh) trên ảnh chữ tối nền sáng.
        public static void EraseSmall(Bitmap bmp) {
            int w = bmp.Width, h = bmp.Height;
            Rectangle rect = new Rectangle(0, 0, w, h);
            BitmapData data = bmp.LockBits(rect, ImageLockMode.ReadWrite, PixelFormat.Format32bppArgb);
            int stride = data.Stride;
            byte[] px = new byte[stride * h];
            Marshal.Copy(data.Scan0, px, 0, px.Length);
            bool[] ink = new bool[w * h];
            for (int y = 0; y < h; y++)
                for (int x = 0; x < w; x++) {
                    int i = y * stride + x * 4;
                    ink[y * w + x] = (px[i] + px[i + 1] + px[i + 2]) < 3 * 140;
                }
            int[] label = new int[w * h];
            List<int[]> boxes = new List<int[]>();  // minX, minY, maxX, maxY, area
            Stack<int> stack = new Stack<int>();
            for (int start = 0; start < w * h; start++) {
                if (!ink[start] || label[start] != 0) continue;
                int id = boxes.Count + 1;
                int[] b = new int[] { int.MaxValue, int.MaxValue, -1, -1, 0 };
                label[start] = id; stack.Push(start);
                while (stack.Count > 0) {
                    int p = stack.Pop(); int px0 = p % w, py0 = p / w;
                    if (px0 < b[0]) b[0] = px0; if (py0 < b[1]) b[1] = py0;
                    if (px0 > b[2]) b[2] = px0; if (py0 > b[3]) b[3] = py0; b[4]++;
                    if (px0 > 0 && ink[p - 1] && label[p - 1] == 0) { label[p - 1] = id; stack.Push(p - 1); }
                    if (px0 < w - 1 && ink[p + 1] && label[p + 1] == 0) { label[p + 1] = id; stack.Push(p + 1); }
                    if (py0 > 0 && ink[p - w] && label[p - w] == 0) { label[p - w] = id; stack.Push(p - w); }
                    if (py0 < h - 1 && ink[p + w] && label[p + w] == 0) { label[p + w] = id; stack.Push(p + w); }
                }
                boxes.Add(b);
            }
            // chiều cao chữ điển hình = trung vị chiều cao các vùng đủ lớn
            List<int> heights = new List<int>();
            foreach (int[] b in boxes) if (b[4] >= 20) heights.Add(b[3] - b[1] + 1);
            if (heights.Count == 0) { bmp.UnlockBits(data); return; }
            heights.Sort();
            double limit = heights[heights.Count / 2] * 0.6;
            bool[] erase = new bool[boxes.Count + 1];
            for (int k = 0; k < boxes.Count; k++) {
                int[] b = boxes[k];
                erase[k + 1] = (b[3] - b[1] + 1) < limit && (b[2] - b[0] + 1) < limit;
            }
            for (int y = 0; y < h; y++)
                for (int x = 0; x < w; x++) {
                    int l = label[y * w + x];
                    if (l != 0 && erase[l]) {
                        int i = y * stride + x * 4;
                        px[i] = 255; px[i + 1] = 255; px[i + 2] = 255;
                    }
                }
            Marshal.Copy(px, 0, data.Scan0, px.Length);
            bmp.UnlockBits(data);
        }
    }
}
"@
$src = New-Object System.Drawing.Bitmap ((Resolve-Path $Path).Path)
$tmpBase = Join-Path ([System.IO.Path]::GetTempPath()) ("dfocr-" + [guid]::NewGuid().ToString("N"))
$prepared = "$tmpBase.png"
$preparedNumbers = "$tmpBase-so.png"
try {
    $w = $src.Width; $h = $src.Height

    # độ sáng trung bình, lấy mẫu trên ảnh thu nhỏ 40x40
    $thumb = New-Object System.Drawing.Bitmap $src, 40, 40
    $sum = 0.0
    for ($i = 0; $i -lt 40; $i++) { for ($j = 0; $j -lt 40; $j++) {
        $c = $thumb.GetPixel($i, $j); $sum += 0.299 * $c.R + 0.587 * $c.G + 0.114 * $c.B } }
    $thumb.Dispose()
    $dark = ($sum / 1600) -lt 128

    $maxDim = [Windows.Media.Ocr.OcrEngine]::MaxImageDimension
    $scale = [Math]::Min(3.0, [Math]::Max(1.0, 2400.0 / [Math]::Max($w, $h)))
    $scale = [Math]::Min($scale, ($maxDim - 1) / [Math]::Max($w, $h))
    $sw = [int][Math]::Floor($w * $scale); $sh = [int][Math]::Floor($h * $scale)

    $k = if ($dark) { -1.0 } else { 1.0 }
    $o = if ($dark) { 1.0 } else { 0.0 }
    $m = New-Object System.Drawing.Imaging.ColorMatrix
    foreach ($col in 0..2) {
        $m.Item(0, $col) = [single](0.299 * $k); $m.Item(1, $col) = [single](0.587 * $k)
        $m.Item(2, $col) = [single](0.114 * $k); $m.Item(4, $col) = [single]$o
    }
    $m.Item(3, 3) = 1; $m.Item(4, 4) = 1
    $attrs = New-Object System.Drawing.Imaging.ImageAttributes
    $attrs.SetColorMatrix($m)

    $dst = New-Object System.Drawing.Bitmap $sw, $sh
    $g = [System.Drawing.Graphics]::FromImage($dst)
    $g.Clear([System.Drawing.Color]::White)
    $g.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
    $g.DrawImage($src, (New-Object System.Drawing.Rectangle 0, 0, $sw, $sh), 0, 0, $w, $h,
        [System.Drawing.GraphicsUnit]::Pixel, $attrs)
    $g.Dispose()
    $dst.Save($prepared, [System.Drawing.Imaging.ImageFormat]::Png)

    # Windows OCR bỏ qua hẳn những số có dấu phẩy/chấm ngăn cách ("16,426,664" -> mất),
    # nhưng đọc tốt "16 426 664". Nên làm thêm một bản xoá các nét nhỏ (dấu phẩy, chấm) để đọc giá.
    [DfOcr.Marks]::EraseSmall($dst)
    $dst.Save($preparedNumbers, [System.Drawing.Imaging.ImageFormat]::Png)
    $dst.Dispose()
}
finally {
    $src.Dispose()
}

function Read-Text([string]$file) {
    $f = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($file)) ([Windows.Storage.StorageFile])
    $stream = Await ($f.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
    try {
        $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
        $result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
    }
    finally {
        $stream.Dispose()
    }
    # Toạ độ trả về theo ảnh gốc (chia lại cho hệ số phóng to)
    foreach ($line in $result.Lines) {
        $words = foreach ($word in $line.Words) {
            $r = $word.BoundingRect
            [ordered]@{
                text = $word.Text
                x = [Math]::Round($r.X / $scale, 1); y = [Math]::Round($r.Y / $scale, 1)
                w = [Math]::Round($r.Width / $scale, 1); h = [Math]::Round($r.Height / $scale, 1)
            }
        }
        [ordered]@{ text = $line.Text; words = @($words) }
    }
}

try {
    $lines = @(Read-Text $prepared)
    $numberLines = @(Read-Text $preparedNumbers)
}
finally {
    if ($KeepImages) {  # để gỡ lỗi: giữ lại 2 ảnh đã xử lý cạnh file kết quả
        Copy-Item -LiteralPath $prepared -Destination "$Out.chu.png"
        Copy-Item -LiteralPath $preparedNumbers -Destination "$Out.so.png"
    }
    Remove-Item -LiteralPath $prepared, $preparedNumbers -ErrorAction SilentlyContinue
}

$payload = [ordered]@{
    lang = $engine.RecognizerLanguage.LanguageTag
    available = @($langs | ForEach-Object { $_.LanguageTag })
    width = $w; height = $h
    lines = $lines
    number_lines = $numberLines
}
$json = ConvertTo-Json $payload -Depth 6 -Compress
[System.IO.File]::WriteAllText($Out, $json, (New-Object System.Text.UTF8Encoding $false))
