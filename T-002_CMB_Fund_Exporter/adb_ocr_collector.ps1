[CmdletBinding()]
param(
    [string]$StartDate = "",
    [string]$EndDate = "",
    [string]$OutJsonl = "",
    [string]$Serial = "",
    [int]$MaxRecords = 0,
    [int]$MaxSeekPages = 60,
    [int]$MaxScanPages = 400,
    [switch]$PullToRefresh,
    [switch]$PreflightOnly,
    [switch]$SelfTestOcr
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Globalization.Language, Windows.Globalization, ContentType = WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Media.Ocr.OcrResult, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.SoftwareBitmap, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Storage.Streams.InMemoryRandomAccessStream, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Storage.Streams.DataWriter, Windows.Foundation, ContentType = WindowsRuntime]

$script:AsTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]

function Await-WinRT($WinRtTask, [Type]$ResultType) {
    $netTask = $script:AsTaskGeneric.MakeGenericMethod($ResultType).Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    return $netTask.Result
}

$script:OcrEngine = $null
function Get-OcrEngine {
    if ($null -eq $script:OcrEngine) {
        $lang = New-Object Windows.Globalization.Language("zh-Hans-CN")
        $script:OcrEngine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
        if ($null -eq $script:OcrEngine) {
            $script:OcrEngine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
        }
        if ($null -eq $script:OcrEngine) {
            throw "Failed to initialize Windows.Media.Ocr.OcrEngine (zh-Hans-CN)"
        }
    }
    return $script:OcrEngine
}

function Normalize-OcrText([string]$Text) {
    if ([string]::IsNullOrEmpty($Text)) { return "" }
    $t = $Text.Trim()
    # Strip thousand separators first (e.g. 1,000.00 -> 1000.00)
    $t = [regex]::Replace($t, '(?<=\d)[,，](?=\d{3}(?:\D|$))', '')
    # Normalize date hyphens BEFORE decimal dot normalization (2026·12·08 / 2026一12一08 -> 2026-12-08)
    $t = [regex]::Replace($t, '(202\d)[一·•．。,/\-—–](\d{2})[一·•．。,/\-—–](\d{2})', '$1-$2-$3')
    # Normalize decimal dots between digits (1·1573 / 5·00 -> 1.1573 / 5.00)
    $t = [regex]::Replace($t, '(?<=\d)[·•．。,](?=\d)', '.')
    # Normalize double dash placeholder (e.g. 一一 -> --)
    $t = [regex]::Replace($t, '[一\-—–]{2,}', '--')
    return $t
}

function Normalize-ProductName([string]$Text) {
    if ([string]::IsNullOrEmpty($Text)) { return "" }
    $s = $Text.Trim()
    $s = $s.Replace("Å*", "联")
    $s = $s.Replace("IOO", "100")
    $s = $s.Replace("（QD围人民币", "(QDII)人民币").Replace("（QD人民币", "(QDII)人民币").Replace("（QDII人民币", "(QDII)人民币")
    $s = $s.Replace("QD丨I", "QDII").Replace("QD丨l", "QDII").Replace("QD围", "QDII")
    $s = $s.Replace("QDA", "QDII A").Replace("QD日C", "QDII C").Replace("QD日A", "QDII A")
    $s = $s.Replace("(QDII)c", "(QDII)C").Replace("（QDII）c", "（QDII）C").Replace("人民币c", "人民币C")
    $s = $s.Replace("厶匕口", "混合")
    $s = $s.TrimEnd(">", "〉", "》").Trim()
    return $s
}

function Invoke-OcrFromBytes([byte[]]$PngBytes) {
    $engine = Get-OcrEngine
    $ras = New-Object Windows.Storage.Streams.InMemoryRandomAccessStream
    $bitmap = $null
    try {
        $dw = New-Object Windows.Storage.Streams.DataWriter($ras)
        $dw.WriteBytes($PngBytes)
        $null = Await-WinRT ($dw.StoreAsync()) ([uint32])
        $null = Await-WinRT ($dw.FlushAsync()) ([bool])
        $null = $dw.DetachStream()
        $dw.Dispose()
        $ras.Seek(0)
        $decoder = Await-WinRT ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($ras)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $bitmap = Await-WinRT ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
        $res = Await-WinRT ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
    } finally {
        if ($null -ne $bitmap) { $bitmap.Dispose() }
        if ($null -ne $ras) { $ras.Dispose() }
    }

    $lines = @()
    foreach ($line in $res.Lines) {
        $words = @($line.Words)
        if ($words.Count -eq 0) { continue }
        $x0 = [double]::MaxValue
        $y0 = [double]::MaxValue
        $x1 = [double]::MinValue
        $y1 = [double]::MinValue
        $sb = New-Object System.Text.StringBuilder
        foreach ($w in $words) {
            $r = $w.BoundingRect
            if ($r.X -lt $x0) { $x0 = $r.X }
            if ($r.Y -lt $y0) { $y0 = $r.Y }
            if (($r.X + $r.Width) -gt $x1) { $x1 = $r.X + $r.Width }
            if (($r.Y + $r.Height) -gt $y1) { $y1 = $r.Y + $r.Height }
            $null = $sb.Append($w.Text)
        }
        $txt = Normalize-OcrText $sb.ToString()
        $lines += [pscustomobject]@{
            x0   = [int][Math]::Round($x0)
            y0   = [int][Math]::Round($y0)
            x1   = [int][Math]::Round($x1)
            y1   = [int][Math]::Round($y1)
            yc   = [int][Math]::Round(($y0 + $y1) / 2.0)
            text = $txt
        }
    }
    return ,$lines
}

function Invoke-SelfTestOcr {
    Add-Type -AssemblyName System.Drawing
    $bmp = New-Object System.Drawing.Bitmap(1080, 900)
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    try {
        $g.Clear([System.Drawing.Color]::White)
        $g.TextRenderingHint = [System.Drawing.Text.TextRenderingHint]::AntiAlias
        $fTitle = New-Object System.Drawing.Font("Microsoft YaHei", 22, [System.Drawing.FontStyle]::Bold)
        $fBody = New-Object System.Drawing.Font("Microsoft YaHei", 18, [System.Drawing.FontStyle]::Regular)
        $brDark = New-Object System.Drawing.SolidBrush([System.Drawing.Color]::FromArgb(30, 30, 30))
        $brGray = New-Object System.Drawing.SolidBrush([System.Drawing.Color]::FromArgb(110, 110, 110))
        $g.DrawString("基金交易详情", $fTitle, $brDark, 420, 40)
        $rows = @(
            @("状态", "成功"),
            @("币种", "人民币"),
            @("净值", "1.2345"),
            @("确认份额", "80.92"),
            @("确认费用", "0.12"),
            @("确认日期", "2026-12-07"),
            @("交易产品", "测试沪深300指数增强A"),
            @("委托类型", "定时定额投资"),
            @("交易日期", "2026-12-04"),
            @("合同号", "9900000000000000000001")
        )
        $y = 140
        foreach ($r in $rows) {
            $g.DrawString($r[0], $fBody, $brGray, 50, $y)
            $g.DrawString($r[1], $fBody, $brDark, 560, $y)
            $y += 68
        }
        $ms = New-Object System.IO.MemoryStream
        $bmp.Save($ms, [System.Drawing.Imaging.ImageFormat]::Png)
        $pngBytes = $ms.ToArray()
        $ms.Dispose()
    } finally {
        $g.Dispose()
        $bmp.Dispose()
    }

    # Warm up engine once, then time second call
    $null = Invoke-OcrFromBytes $pngBytes
    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    $lines = Invoke-OcrFromBytes $pngBytes
    $sw.Stop()
    $joined = ($lines | ForEach-Object { $_.text }) -join "`n"
    $checks = @(
        "基金交易详情",
        "1.2345",
        "2026-12-07",
        "9900000000000000000001"
    )
    $missing = @()
    foreach ($c in $checks) {
        if ($joined -notmatch [regex]::Escape($c)) { $missing += $c }
    }
    $out = [pscustomobject]@{
        ok         = ($missing.Count -eq 0)
        ocr_ms     = $sw.ElapsedMilliseconds
        line_count = $lines.Count
        missing    = $missing
    }
    Write-Output ($out | ConvertTo-Json -Compress)
    if ($missing.Count -gt 0) { exit 1 }
    exit 0
}

if ($SelfTestOcr) {
    Invoke-SelfTestOcr
}

function Find-AdbPath {
    if ($env:ADB_PATH -and (Test-Path $env:ADB_PATH)) { return $env:ADB_PATH }
    $cmd = Get-Command adb -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $candidates = @(
        "$env:LOCALAPPDATA\Android\Sdk\platform-tools\adb.exe",
        "C:\platform-tools\adb.exe",
        "$env:USERPROFILE\scoop\apps\adb\current\platform-tools\adb.exe",
        "$env:USERPROFILE\Downloads\platform-tools\adb.exe",
        "D:\Tools\WechatMiniProgramSDK\微信web开发者工具\bin\adb-win\adb.exe"
    )
    foreach ($c in $candidates) {
        if (Test-Path $c) { return $c }
    }
    throw "adb.exe not found in PATH or standard locations"
}

$script:AdbPath = Find-AdbPath
if (-not $Serial) {
    $devOut = & $script:AdbPath devices
    foreach ($dLine in $devOut) {
        if ($dLine -match '^(\S+)\s+device$') {
            $Serial = $matches[1]
            break
        }
    }
}
$script:Serial = $Serial

function Invoke-Adb([string[]]$AdbArgs) {
    if (-not $script:Serial) { throw "No online ADB device" }
    $out = & $script:AdbPath -s $script:Serial @AdbArgs
    if ($LASTEXITCODE -ne 0) {
        throw "adb $($AdbArgs -join ' ') failed with exit code $LASTEXITCODE"
    }
    return $out
}

function Get-DeviceState {
    if (-not $script:Serial) {
        return [pscustomobject]@{ status = "no_device"; serial = ""; focus = ""; keyguard = $true; wakefulness = "Unknown" }
    }
    $win = ((Invoke-Adb @("shell", "dumpsys window | grep -E 'mCurrentFocus|isStatusBarKeyguard|showing='")) -join "`n")
    $pwr = ((Invoke-Adb @("shell", "dumpsys power | grep -E 'mWakefulness='")) -join "`n")
    $focus = ""
    if ($win -match 'mCurrentFocus=Window\{[^\}]*\s([^\s\}]+)\}') { $focus = $matches[1] }
    $wake = ""
    if ($pwr -match 'mWakefulness=(\w+)') { $wake = $matches[1] }
    if ($wake -eq "Asleep" -or $wake -eq "Dozing") {
        $null = Invoke-Adb @("shell", "input", "keyevent", "224")
        Start-Sleep -Milliseconds 350
        $win = ((Invoke-Adb @("shell", "dumpsys window | grep -E 'mCurrentFocus|isStatusBarKeyguard|showing='")) -join "`n")
        $pwr = ((Invoke-Adb @("shell", "dumpsys power | grep -E 'mWakefulness='")) -join "`n")
        if ($win -match 'mCurrentFocus=Window\{[^\}]*\s([^\s\}]+)\}') { $focus = $matches[1] }
        if ($pwr -match 'mWakefulness=(\w+)') { $wake = $matches[1] }
    }
    $locked = ($win -match 'showing=true') -or ($win -match 'isStatusBarKeyguard=true') -or ($focus -match 'NotificationShade|Keyguard|Bouncer')
    $status = "ready"
    if ($locked) {
        $status = "locked"
    } elseif ($focus -notmatch '^cmb\.pb') {
        $status = "not_in_cmb"
    }
    return [pscustomobject]@{
        status      = $status
        serial      = $script:Serial
        focus       = $focus
        keyguard    = $locked
        wakefulness = $wake
    }
}

function Get-ScreenPngBytes {
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $script:AdbPath
    $psi.Arguments = "-s $($script:Serial) exec-out screencap -p"
    $psi.UseShellExecute = $false
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.CreateNoWindow = $true
    $proc = [System.Diagnostics.Process]::Start($psi)
    $ms = New-Object System.IO.MemoryStream
    try {
        $proc.StandardOutput.BaseStream.CopyTo($ms)
        $proc.WaitForExit()
        if ($proc.ExitCode -ne 0) {
            $err = $proc.StandardError.ReadToEnd()
            throw "screencap failed (exit=$($proc.ExitCode)): $err"
        }
        $bytes = $ms.ToArray()
        if ($bytes.Length -lt 1000) {
            throw "screencap returned unexpectedly small buffer ($($bytes.Length) bytes)"
        }
        return ,$bytes
    } finally {
        $ms.Dispose()
        $proc.Dispose()
    }
}

function Capture-Screen {
    $png = Get-ScreenPngBytes
    $lines = Invoke-OcrFromBytes $png
    return [pscustomobject]@{
        png   = $png
        lines = $lines
    }
}

function Get-PageTitle($lines) {
    $headerLines = @($lines | Where-Object { $_.yc -ge 120 -and $_.yc -le 245 -and $_.x0 -ge 200 -and $_.x1 -le 880 } | Sort-Object x0)
    $joined = (($headerLines | ForEach-Object { $_.text }) -join "")
    if ($joined -match '历史交易详情') { return "LOADING_SKELETON" }
    if ($joined -match '基金交易详情|交易详情') { return "基金交易详情" }
    if ($joined -match '历史交易') { return "历史交易" }
    if (($lines | Where-Object { $_.text -match '委托类型|合同号' }).Count -gt 0) { return "基金交易详情" }
    if (($lines | Where-Object { $_.text -match '尾号.*近一年|全部基金' }).Count -gt 0) { return "历史交易" }
    if ($joined) { return $joined }
    return "UNKNOWN"
}

function Get-ListCards($lines) {
    $kept = @($lines | Where-Object { $_.y0 -ge 535 -and $_.y1 -le 2238 } | Sort-Object y0, x0)
    $dateLines = @($kept | Where-Object { $_.text -match '^202\d-\d{2}-\d{2}$' -and $_.x0 -lt 450 } | Sort-Object yc)
    $cards = @()
    $prevBottom = 535
    $prefixRe = '^(定投|红利|分红|购买|买入|申购|认购|赎回|卖出|转换|定投撤单|撤单|强增|强减)(.+)$'
    foreach ($dl in $dateLines) {
        $topBound = $prevBottom
        $botBound = $dl.y1 + 18
        $band = @($kept | Where-Object { $_.yc -ge $topBound -and $_.yc -le $botBound } | Sort-Object y0, x0)
        $amt = ""
        $listStatus = ""
        $titleParts = @()
        $firstY0 = $dl.y0
        $hasLeftStart = $false

        foreach ($l in $band) {
            if ($l -eq $dl) { continue }
            if ($l.x0 -gt 480 -and [Math]::Abs($l.yc - $dl.yc) -le 35) {
                $listStatus += $l.text
                continue
            }
            if ([Math]::Abs($l.yc - $dl.yc) -le 28) { continue }
            if ($l.x0 -gt 650 -and $l.text -match '^[+-]?\d+(?:\.\d+)?(?:元|份)$') {
                $amt = $l.text
                continue
            }
            if ($l.text -match '^(.*?)([+-]?\d+\.\d{2}(?:元|份))$' -and $l.x1 -gt 800) {
                $leftPart = $matches[1].Trim()
                $amt = $matches[2]
                if ($leftPart) {
                    $titleParts += $leftPart
                    if ($l.x0 -lt 120) {
                        if (-not $hasLeftStart) { $firstY0 = $l.y0 }
                        $hasLeftStart = $true
                    }
                }
            } elseif ($l.x0 -lt 710) {
                if ($l.x0 -lt 120 -and -not $hasLeftStart) {
                    $firstY0 = $l.y0
                    $hasLeftStart = $true
                }
                $titleParts += $l.text
            }
        }

        $rawTitle = Normalize-ProductName ($titleParts -join "")
        $listStatus = $listStatus.Trim()
        if ($hasLeftStart -and $amt -and $rawTitle -match $prefixRe) {
            $yc = [int](($firstY0 + $dl.y1) / 2)
            if ($yc -ge 590 -and $yc -le 2170) {
                $normTitle = Normalize-ProductName $matches[2]
                $cards += [pscustomobject]@{
                    date        = $dl.text
                    raw_title   = $rawTitle
                    badge       = $matches[1]
                    norm_title  = $normTitle
                    amount      = $amt
                    list_status = $listStatus
                    yc          = $yc
                    sig         = "$($dl.text)|$rawTitle|$amt|$listStatus"
                    processed   = $false
                }
            }
        }
        $prevBottom = $dl.y1 + 18
    }
    return ,$cards
}

if ($PreflightOnly) {
    $dev = Get-DeviceState
    $title = ""
    $cardCount = 0
    $dates = @()
    if ($dev.status -eq "ready") {
        $snap = Capture-Screen
        $title = Get-PageTitle $snap.lines
        if ($title -eq "历史交易") {
            $cards = Get-ListCards $snap.lines
            $cardCount = $cards.Count
            $dates = @($cards | ForEach-Object { $_.date } | Select-Object -Unique)
        }
    }
    $res = [pscustomobject]@{
        status      = $dev.status
        serial      = $dev.serial
        focus       = $dev.focus
        keyguard    = $dev.keyguard
        wakefulness = $dev.wakefulness
        page_title  = $title
        card_count  = $cardCount
        dates       = $dates
    }
    Write-Output ($res | ConvertTo-Json -Compress)
    exit 0
}

if (-not $StartDate -or -not $EndDate) {
    throw "Required parameters: -StartDate and -EndDate (format yyyy-MM-dd) when not running -PreflightOnly or -SelfTestOcr"
}
if (-not $OutJsonl) {
    $cacheDir = Join-Path $PSScriptRoot ".cache"
    if (-not (Test-Path $cacheDir)) { New-Item -ItemType Directory -Path $cacheDir | Out-Null }
    $OutJsonl = Join-Path $cacheDir "records_${StartDate}_${EndDate}.jsonl"
} else {
    $parentDir = Split-Path -Parent $OutJsonl
    if ($parentDir -and -not (Test-Path $parentDir)) { New-Item -ItemType Directory -Path $parentDir | Out-Null }
}

function Pair-Field($lblMap, $valList, [string[]]$CandidateNames) {
    foreach ($name in $CandidateNames) {
        if ($lblMap.ContainsKey($name)) {
            $lbl = $lblMap[$name]
            $cands = @($valList | Where-Object { [Math]::Abs($_.yc - $lbl.yc) -le 36 } | Sort-Object x0)
            if ($cands.Count -gt 0) {
                return (($cands | ForEach-Object { $_.text }) -join "").Trim()
            }
        }
    }
    return ""
}

function Build-LabelMap($lines, [int]$minY) {
    $map = @{}
    foreach ($l in ($lines | Where-Object { $_.x0 -lt 285 -and $_.y0 -ge $minY } | Sort-Object y0)) {
        $k = $l.text.Trim().TrimEnd(":", "：")
        if ($k -and -not $map.ContainsKey($k)) {
            $map[$k] = $l
        }
    }
    return $map
}

function Normalize-DateField([string]$Text) {
    if ([string]::IsNullOrEmpty($Text)) { return "" }
    $t = $Text.Trim()
    if ($t -match '(202\d-\d{2}-\d{2})') { return $matches[1] }
    if ($t -match '^(202\d)[一·•．。,/\-—–\.]?(0[1-9]|1[0-2])[一·•．。,/\-—–\.]?([0-3]\d)$') {
        return "$($matches[1])-$($matches[2])-$($matches[3])"
    }
    if ($t -match '^(202\d)[一·•．。,/\-—–\.]?(0[1-9]|1[0-2])[一·•．。,/\-—–\.]?([1-9])$') {
        return "$($matches[1])-$($matches[2])-0$($matches[3])"
    }
    if ($t -match '^(202\d)[一·•．。,/\-—–\.]?([1-9])[一·•．。,/\-—–\.]([0-3]\d)$') {
        return "$($matches[1])-0$($matches[2])-$($matches[3])"
    }
    if ($t -match '^(202\d)[一·•．。,/\-—–\.]?([1-9])([123]\d)$') {
        return "$($matches[1])-0$($matches[2])-$($matches[3])"
    }
    if ($t -match '^(202\d)[一·•．。,/\-—–\.]?([1-9])[一·•．。,/\-—–\.]?([1-9])$') {
        return "$($matches[1])-0$($matches[2])-0$($matches[3])"
    }
    return $t
}

function Parse-DetailRecord($ocrTop, $ocrBot, $card) {
    $labelsTop = Build-LabelMap $ocrTop 500
    $valsTop = @($ocrTop | Where-Object { $_.x0 -gt 320 -and $_.y0 -ge 500 } | Sort-Object y0, x0)
    $labelsBot = Build-LabelMap $ocrBot 235
    $valsBot = @($ocrBot | Where-Object { $_.x0 -gt 320 -and $_.y0 -ge 235 } | Sort-Object y0, x0)

    $status = Pair-Field $labelsTop $valsTop @("状态", "交易状态")
    if (-not $status) { $status = Pair-Field $labelsBot $valsBot @("状态", "交易状态") }
    if ($status) {
        if ($status -match '成功') { $status = "成功" }
        elseif ($status -match '失败') { $status = "失败" }
        elseif ($status -match '撤') { $status = "已撤单" }
    } elseif ($card.list_status -match '失败') {
        $status = "失败"
    } elseif ($card.list_status -match '撤') {
        $status = "已撤单"
    } elseif ($card.list_status -match '成功') {
        $status = "成功"
    }

    $currency = Pair-Field $labelsBot $valsBot @("币种")
    if (-not $currency) { $currency = Pair-Field $labelsTop $valsTop @("币种") }
    if (-not $currency) { $currency = "人民币" }

    $nav = Pair-Field $labelsBot $valsBot @("净值", "确认净值", "单位净值")
    if (-not $nav) { $nav = Pair-Field $labelsTop $valsTop @("净值", "确认净值", "单位净值") }
    if ($nav -and $nav -notmatch '^\d+(?:\.\d+)?$') {
        if ($nav -match '(\d+\.\d+)') { $nav = $matches[1] }
    }

    $shares = Pair-Field $labelsBot $valsBot @("确认份额", "赎回份额", "转出份额", "转入份额")
    if (-not $shares) { $shares = Pair-Field $labelsTop $valsTop @("确认份额", "赎回份额", "转出份额", "转入份额") }
    if (-not $shares -or $shares -eq "--") {
        if ($status -eq "失败" -or $status -eq "已撤单" -or $wtype -match '红利|分红|分红方式') { $shares = "0.00" }
    }
    if ($shares -match '(\d+\.\d+)') { $shares = $matches[1] }

    $fee = Pair-Field $labelsBot $valsBot @("确认费用", "手续费", "交易费用")
    if (-not $fee) { $fee = Pair-Field $labelsTop $valsTop @("确认费用", "手续费", "交易费用") }
    if (-not $fee -or $fee -eq "--") {
        $fee = "0.00"
    } elseif ($fee -match '(\d+\.\d+)') {
        $fee = $matches[1]
    }

    $confirmDate = Pair-Field $labelsBot $valsBot @("确认日期")
    if (-not $confirmDate) { $confirmDate = Pair-Field $labelsTop $valsTop @("确认日期") }
    $confirmDate = Normalize-DateField $confirmDate

    $wtype = Pair-Field $labelsBot $valsBot @("委托类型", "业务类型", "交易类型")
    if (-not $wtype) { $wtype = Pair-Field $labelsTop $valsTop @("委托类型", "业务类型", "交易类型") }
    if (-not $wtype -and $card.badge -match '红利|分红') { $wtype = "红利" }

    $tradeDate = Pair-Field $labelsBot $valsBot @("交易日期", "委托日期", "申请日期")
    if (-not $tradeDate) { $tradeDate = Pair-Field $labelsTop $valsTop @("交易日期", "委托日期", "申请日期") }
    $tradeDate = Normalize-DateField $tradeDate
    if (-not $tradeDate -and $wtype -match '红利|分红') {
        $tradeDate = "--"
    }

    $contractRaw = Pair-Field $labelsBot $valsBot @("合同号", "申请编号")
    if (-not $contractRaw) { $contractRaw = Pair-Field $labelsTop $valsTop @("合同号", "申请编号") }
    $contract = [regex]::Replace($contractRaw, '\D', '')
    if (-not $contract -and $wtype -match '红利|分红') { $contract = "" }

    # Extract multi-line 交易产品 between 交易产品.y0-25 and 委托类型.y0-25
    $productBot = ""
    if ($labelsBot.ContainsKey("交易产品") -and $labelsBot.ContainsKey("委托类型")) {
        $yStart = $labelsBot["交易产品"].y0 - 25
        $yEnd = $labelsBot["委托类型"].y0 - 25
        $parts = @($valsBot | Where-Object { $_.yc -ge $yStart -and $_.yc -le $yEnd -and $_.text.Trim() -ne ">" } | Sort-Object y0, x0)
        if ($parts.Count -gt 0) {
            $productBot = Normalize-ProductName (($parts | ForEach-Object { $_.text }) -join "")
        }
    }
    if (-not $productBot) {
        $productBot = Normalize-ProductName (Pair-Field $labelsBot $valsBot @("交易产品"))
    }

    $headerParts = @($ocrTop | Where-Object { $_.y0 -ge 285 -and $_.y0 -le 450 -and $_.x0 -gt 320 } | Sort-Object y0, x0)
    $productTop = Normalize-ProductName (($headerParts | ForEach-Object { $_.text }) -join "")

    $product = $productBot
    if (-not $product -or $product -match '[?？□围丨]' -or ($productTop -and $productTop.Length -ge $product.Length -and $card.norm_title -and $productTop.StartsWith($card.norm_title.Substring(0, [Math]::Min(4, $card.norm_title.Length))))) {
        if ($productTop -and $productTop -notmatch '[?？□围丨]' -and ($product -match '[?？□围丨]' -or -not $product)) {
            $product = $productTop
        }
    }
    if ($card.norm_title -and $product -and $card.norm_title -eq ($product + "A")) {
        $product = $card.norm_title
    }

    # Validate 4 invariants
    $errList = @()
    if ($confirmDate -notmatch '^202\d-\d{2}-\d{2}$') {
        $errList += "bad_confirm_date='$confirmDate'"
    } elseif ($confirmDate -ne $card.date) {
        $errList += "confirm_date_mismatch('$confirmDate'!='$($card.date)')"
    }
    if (-not $product) { $errList += "empty_product" }
    if (-not $wtype) { $errList += "empty_wtype" }
    $isDiv = ($wtype -match '红利|分红')
    if (-not $isDiv -and $contract -notmatch '^\d{22}$') {
        $errList += "bad_contract='$contract'"
    }

    $mathDiff = $null
    if ($card.amount -match '^([+-]?\d+(?:\.\d+)?)(元|份)$') {
        $listNum = [double]$matches[1]
        $listUnit = $matches[2]
        if ($status -eq "成功") {
            if ($listUnit -eq "元" -and -not $isDiv -and $wtype -notmatch '分红方式') {
                try {
                    $navF = [double]$nav; $shF = [double]$shares; $feeF = [double]$fee
                    # Allow both forward purchase (nav*shares + fee ≈ amt) and redemption (nav*shares - fee ≈ amt)
                    $diffBuy = [Math]::Abs($navF * $shF + $feeF - $listNum)
                    $diffRed = [Math]::Abs($navF * $shF - $feeF - $listNum)
                    $minDiff = [Math]::Min($diffBuy, $diffRed)
                    $tol = [Math]::Max(0.08, $listNum * 0.001)
                    $mathDiff = [Math]::Round($minDiff, 4)
                    if ($minDiff -gt $tol) {
                        $errList += "math_mismatch_yuan(diff=$mathDiff,amt=$listNum)"
                    }
                } catch {
                    $errList += "non_numeric_math(nav=$nav,shares=$shares,fee=$fee)"
                }
            } elseif ($listUnit -eq "份") {
                try {
                    $shF = [double]$shares
                    $diffSh = [Math]::Abs($shF - $listNum)
                    $mathDiff = [Math]::Round($diffSh, 4)
                    if ($diffSh -gt 0.05) {
                        $errList += "math_mismatch_shares(diff=$mathDiff,list=$listNum,got=$shF)"
                    }
                } catch {
                    $errList += "non_numeric_shares($shares)"
                }
            }
        } elseif ($status -eq "失败" -or $status -eq "已撤单") {
            try {
                if ([double]$shares -ne 0.0) { $errList += "failed_nonzero_shares($shares)" }
            } catch {
                $errList += "bad_failed_shares($shares)"
            }
        }
    }

    $verified = ($errList.Count -eq 0)
    return [pscustomobject]@{
        "交易状态"    = $status
        "币种"      = $currency
        "净值"      = $nav
        "确认份额"    = $shares
        "确认费用"    = $fee
        "确认日期"    = $confirmDate
        "交易产品"    = $product
        "委托类型"    = $wtype
        "交易日期"    = $tradeDate
        "合同号"     = $contract
        "list_title"  = $card.raw_title
        "list_amount" = $card.amount
        "list_status" = $card.list_status
        "header_prod" = $productTop
        "math_diff"   = $mathDiff
        "verified"    = $verified
        "error"       = ($errList -join "; ")
    }
}

function Load-Checkpoint([string]$Path) {
    $seenUnique = New-Object 'System.Collections.Generic.HashSet[string]'
    $countByCombo = @{}
    $existing = @()
    if (Test-Path $Path) {
        foreach ($line in [System.IO.File]::ReadAllLines($Path, [System.Text.Encoding]::UTF8)) {
            $t = $line.Trim()
            if (-not $t) { continue }
            $obj = $t | ConvertFrom-Json
            $existing += $obj
            if ($obj."合同号" -and $obj."合同号" -match '^\d{22}$') {
                $null = $seenUnique.Add($obj."合同号")
            } else {
                $divKey = "DIV|$($obj.'确认日期')|$($obj.'交易产品')|$($obj.'确认份额')|$($obj.'净值')"
                $null = $seenUnique.Add($divKey)
            }
            $comboKey = "$($obj.'确认日期')|$($obj.list_amount)|$($obj.list_status)|$($obj.'交易状态')"
            if (-not $countByCombo.ContainsKey($comboKey)) { $countByCombo[$comboKey] = 0 }
            $countByCombo[$comboKey] += 1
        }
    }
    return [pscustomobject]@{
        seen_unique = $seenUnique
        count_combo = $countByCombo
        records     = $existing
    }
}

function Append-Jsonl([string]$Path, $Record) {
    $json = $Record | ConvertTo-Json -Compress -Depth 4
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    $sw = New-Object System.IO.StreamWriter($Path, $true, $utf8NoBom)
    try {
        $sw.WriteLine($json)
    } finally {
        $sw.Dispose()
    }
}

function Ensure-OnHistoryList {
    for ($attempt = 0; $attempt -lt 5; $attempt++) {
        $snap = Capture-Screen
        $title = Get-PageTitle $snap.lines
        if ($title -eq "历史交易") { return $snap }
        if ($title -match '详情') {
            $null = Invoke-Adb @("shell", "input", "tap", "87", "186")
            Start-Sleep -Milliseconds 850
            continue
        }
        $dev = Get-DeviceState
        if ($dev.status -ne "ready") { throw "Device interrupted: $($dev.status) ($($dev.focus))" }
        Start-Sleep -Milliseconds 650
    }
    throw "Unable to reach 历史交易 page"
}

$swAll = [System.Diagnostics.Stopwatch]::StartNew()
$dev = Get-DeviceState
if ($dev.status -ne "ready") {
    throw "Phone not ready: status=$($dev.status) focus=$($dev.focus) keyguard=$($dev.keyguard)"
}

$ckpt = Load-Checkpoint $OutJsonl
$seenUnique = $ckpt.seen_unique
$cacheDir = Split-Path -Parent $OutJsonl
$existingCount = $ckpt.records.Count
Write-Output "[INIT] OutJsonl=$OutJsonl Existing=$existingCount Range=${StartDate}..${EndDate}"

$snap = Ensure-OnHistoryList
if ($PullToRefresh) {
    for ($u = 0; $u -lt 6; $u++) {
        $null = Invoke-Adb @("shell", "input", "swipe", "540", "720", "540", "1950", "350")
        Start-Sleep -Milliseconds 450
    }
    $null = Invoke-Adb @("shell", "input", "swipe", "540", "700", "540", "1500", "550")
    Start-Sleep -Milliseconds 1400
    $snap = Ensure-OnHistoryList
}

# Step A: Position cleanly just above EndDate boundary
$cards = Get-ListCards $snap.lines
$seekStep = 0
while ($seekStep -lt $MaxSeekPages) {
    if ($cards.Count -eq 0) {
        $seekStep++
        $null = Invoke-Adb @("shell", "input", "swipe", "540", "1750", "540", "850", "500")
        Start-Sleep -Milliseconds 700
        $snap = Ensure-OnHistoryList
        $cards = Get-ListCards $snap.lines
        continue
    }
    $dates = @($cards | ForEach-Object { $_.date })
    $minD = ($dates | Sort-Object | Select-Object -First 1)
    $maxD = ($dates | Sort-Object | Select-Object -Last 1)
    Write-Output "[SEEK $seekStep] cards=$($cards.Count) dates=$minD..$maxD"

    if ($minD -gt $EndDate) {
        # Still entirely newer than EndDate -> Fast-Seek DOWN
        $null = Invoke-Adb @("shell", "input", "swipe", "540", "1900", "540", "680", "360")
        Start-Sleep -Milliseconds 650
        $snap = Ensure-OnHistoryList
        $nextCards = Get-ListCards $snap.lines
        if (($nextCards | ForEach-Object { $_.sig }) -join ";" -eq (($cards | ForEach-Object { $_.sig }) -join ";")) {
            $seekLoaded = $false
            for ($lz = 1; $lz -le 3; $lz++) {
                Write-Output "[SEEK_LAZY $lz/3] Screen unchanged; pulling & waiting 1800ms for CMB lazy-load..."
                $null = Invoke-Adb @("shell", "input", "swipe", "540", "1750", "540", "1150", "800")
                Start-Sleep -Milliseconds 1800
                $snap = Ensure-OnHistoryList
                $nextCards = Get-ListCards $snap.lines
                if (($nextCards | ForEach-Object { $_.sig }) -join ";" -ne (($cards | ForEach-Object { $_.sig }) -join ";")) {
                    Write-Output "[SEEK_LAZY] Loaded new cards on try $lz"
                    $seekLoaded = $true
                    break
                }
            }
            if (-not $seekLoaded) {
                Write-Output "[SEEK] Reached bottom of list while looking for <= $EndDate (after 3 lazy retries)"
                break
            }
        }
        $cards = $nextCards
        $seekStep++
        continue
    }
    if ($maxD -le $EndDate) {
        # All visible cards are <= EndDate -> scroll UP gently until seeing a card > EndDate or hitting top
        $prevSigJoined = ($cards | ForEach-Object { $_.sig }) -join ";"
        $null = Invoke-Adb @("shell", "input", "swipe", "540", "800", "540", "1650", "620")
        Start-Sleep -Milliseconds 800
        $snap = Ensure-OnHistoryList
        $upCards = Get-ListCards $snap.lines
        $upSigJoined = ($upCards | ForEach-Object { $_.sig }) -join ";"
        $cards = $upCards
        if ($upSigJoined -eq $prevSigJoined) {
            Write-Output "[SEEK] At top of list (topmost card is $maxD)"
            break
        }
        $seekStep++
        continue
    }
    # Straddling boundary ($maxD > EndDate and $minD <= EndDate)
    break
}
if ($seekStep -gt 0) {
    Start-Sleep -Milliseconds 600
    $snap = Ensure-OnHistoryList
}

# Step B: Single-pass overlapping scan across [StartDate, EndDate]
$prevCards = @()
$collectedCount = 0
$newAppended = 0
$anomalyCount = 0
$consecFailed = 0
$doneScan = $false

# Map existing checkpoint records by card.date+amount+prod prefix so resumed runs skip already collected cards
$resumedMatchPool = @()
foreach ($er in $ckpt.records) {
    $resumedMatchPool += [pscustomobject]@{
        used       = $false
        date       = $er."确认日期"
        prod       = $er."交易产品"
        list_title = $er.list_title
        amount     = $er.list_amount
        status     = $er."交易状态"
    }
}

for ($page = 0; $page -lt $MaxScanPages; $page++) {
    if ($doneScan) { break }
    $cards = Get-ListCards $snap.lines
    if ($page -gt 0 -and $prevCards.Count -gt 0 -and $cards.Count -gt 0) {
        # Longest suffix of prevCards matching prefix of cards (with downward motion check)
        $maxK = [Math]::Min($prevCards.Count, $cards.Count)
        $overlapK = 0
        for ($k = $maxK; $k -ge 1; $k--) {
            $ok = $true
            for ($j = 0; $j -lt $k; $j++) {
                $pc = $prevCards[$prevCards.Count - $k + $j]
                $cc = $cards[$j]
                if ($pc.sig -ne $cc.sig -or $cc.yc -gt ($pc.yc + 85)) {
                    $ok = $false
                    break
                }
            }
            if ($ok) { $overlapK = $k; break }
        }
        if ($overlapK -gt 0) {
            for ($j = 0; $j -lt $overlapK; $j++) {
                $cards[$j].processed = $prevCards[$prevCards.Count - $overlapK + $j].processed
            }
        } else {
            # Check if we jumped across an unprinted gap while in range
            $firstD = $cards[0].date
            $lastPrevD = $prevCards[$prevCards.Count - 1].date
            if ($firstD -ge $StartDate -and $lastPrevD -le $EndDate -and (($cards | ForEach-Object { $_.sig }) -join ";") -ne (($prevCards | ForEach-Object { $_.sig }) -join ";")) {
                Write-Output "[WARN] Page $page zero overlap ($lastPrevD -> $firstD); backing up half step"
                $null = Invoke-Adb @("shell", "input", "swipe", "540", "1050", "540", "1550", "750")
                Start-Sleep -Milliseconds 850
                $snap = Ensure-OnHistoryList
                $cards = Get-ListCards $snap.lines
                $maxK2 = [Math]::Min($prevCards.Count, $cards.Count)
                for ($k = $maxK2; $k -ge 1; $k--) {
                    $ok = $true
                    for ($j = 0; $j -lt $k; $j++) {
                        if ($prevCards[$prevCards.Count - $k + $j].sig -ne $cards[$j].sig) { $ok = $false; break }
                    }
                    if ($ok) {
                        for ($j = 0; $j -lt $k; $j++) { $cards[$j].processed = $prevCards[$prevCards.Count - $k + $j].processed }
                        $overlapK = $k
                        break
                    }
                }
            }
        }
        Write-Output ("[PAGE {0}] cards={1} overlap={2}" -f $page, $cards.Count, $overlapK)
    } else {
        Write-Output ("[PAGE {0}] cards={1}" -f $page, $cards.Count)
    }

    foreach ($c in $cards) {
        if ($c.processed) { continue }
        if ($c.date -gt $EndDate) {
            $c.processed = $true
            continue
        }
        if ($c.date -lt $StartDate) {
            $c.processed = $true
            $doneScan = $true
            Write-Output "[STOP] Encountered date $($c.date) < StartDate $StartDate"
            break
        }

        # Check resume pool before tapping card if already saved in OutJsonl
        $resumedHit = $null
        $cNormCmp = $c.norm_title.Replace("（", "(").Replace("）", ")")
        foreach ($rp in $resumedMatchPool) {
            if ($rp.used) { continue }
            $rpProdCmp = ([string]$rp.prod).Replace("（", "(").Replace("）", ")")
            $titleMatch = ($rp.list_title -and $rp.list_title -eq $c.raw_title) -or ($rpProdCmp -eq $cNormCmp)
            if ($rp.date -eq $c.date -and $rp.amount -eq $c.amount -and $titleMatch) {
                $resumedHit = $rp
                break
            }
        }
        if ($null -ne $resumedHit) {
            $resumedHit.used = $true
            $c.processed = $true
            Write-Output "[SKIP_RESUME] $($c.date) $($c.norm_title) $($c.amount)"
            continue
        }

        # Enter detail page: tap once, wait cleanly if still loading (UNKNOWN), only re-tap if still on 历史交易
        $entered = $false
        $topSnap = $null
        $detTitle = ""
        $tapY = $c.yc
        $tapsDone = 0
        for ($waitTry = 0; $waitTry -lt 5; $waitTry++) {
            if ($waitTry -eq 0 -or ($detTitle -eq "历史交易" -and $tapsDone -lt 2)) {
                $null = Invoke-Adb @("shell", "input", "tap", "540", "$tapY")
                $tapsDone++
                Start-Sleep -Milliseconds 720
            } else {
                Start-Sleep -Milliseconds 650
            }
            $topSnap = Capture-Screen
            $detTitle = Get-PageTitle $topSnap.lines
            if ($detTitle -match '详情' -and $detTitle -ne 'LOADING_SKELETON') {
                $bodyReady = (@($topSnap.lines | Where-Object { $_.x0 -gt 320 -and $_.y0 -ge 300 -and $_.text -match '人民币|\d+\.\d+|202\d-\d{2}-\d{2}|成功|失败|撤单' }).Count -ge 3)
                if ($bodyReady -or $waitTry -ge 3) {
                    $entered = $true
                    break
                }
                Write-Output "[WAIT_BODY] Detail title visible, waiting for body paint (try=$waitTry)"
                continue
            }
            $devNow = Get-DeviceState
            if ($devNow.status -ne "ready") {
                throw "Phone interrupted during tap: $($devNow.status)"
            }
            if ($detTitle -eq "历史交易") {
                $fresh = Get-ListCards $topSnap.lines | Where-Object { $_.sig -eq $c.sig } | Select-Object -First 1
                if ($null -ne $fresh) { $tapY = $fresh.yc }
            }
            Write-Output "[RETRY_TAP] Expected detail page, got '$detTitle' (tapY=$tapY try=$waitTry)"
        }
        if (-not $entered) {
            if ($topSnap -and $topSnap.png) {
                [System.IO.File]::WriteAllBytes((Join-Path $cacheDir "nav_fail.png"), $topSnap.png)
            }
            throw "Failed to enter detail view for card $($c.sig) at y=$($c.yc)"
        }

        # Scroll detail view to bottom and capture bottom frame
        $null = Invoke-Adb @("shell", "input", "swipe", "540", "1850", "540", "600", "230")
        Start-Sleep -Milliseconds 380
        $botSnap = Capture-Screen

        $rec = Parse-DetailRecord $topSnap.lines $botSnap.lines $c

        # Deduplicate safeguard across page boundaries
        $ukey = if ($rec."合同号" -and $rec."合同号" -match '^\d{22}$') {
            $rec."合同号"
        } else {
            "DIV|$($rec.'确认日期')|$($rec.'交易产品')|$($rec.'确认份额')|$($rec.'净值')"
        }

        if (-not $rec.verified) {
            $anomalyCount++
            $consecFailed++
            $aTop = Join-Path $cacheDir ("anomaly_{0}_top.png" -f ($existingCount + $newAppended + 1))
            $aBot = Join-Path $cacheDir ("anomaly_{0}_bot.png" -f ($existingCount + $newAppended + 1))
            [System.IO.File]::WriteAllBytes($aTop, $topSnap.png)
            [System.IO.File]::WriteAllBytes($aBot, $botSnap.png)
            Write-Output ("[ANOMALY #{0}] {1} {2} err={3} saved={4}" -f ($existingCount + $newAppended + 1), $rec."确认日期", $rec."交易产品", $rec.error, $aBot)
            if ($consecFailed -ge 4) {
                throw "Aborting: $consecFailed consecutive detail validation failures"
            }
        } else {
            $consecFailed = 0
        }

        if (-not $seenUnique.Contains($ukey)) {
            $null = $seenUnique.Add($ukey)
            Append-Jsonl $OutJsonl $rec
            $newAppended++
            Write-Output ("[REC #{0}] {1} {2} | {3} | 净值={4} 份额={5} 费={6} | {7} | {8}" -f ($existingCount + $newAppended), $rec."确认日期", $rec."交易状态", $rec."交易产品", $rec."净值", $rec."确认份额", $rec."确认费用", $rec."委托类型", $rec."合同号")
        } else {
            Write-Output "[DUP_SKIP] $($rec.'确认日期') $($rec.'交易产品') $ukey"
        }

        # Return to list view and verify title
        $null = Invoke-Adb @("shell", "input", "tap", "87", "186")
        Start-Sleep -Milliseconds 480
        $snap = Ensure-OnHistoryList
        $c.processed = $true
        $collectedCount++

        if ($MaxRecords -gt 0 -and $newAppended -ge $MaxRecords) {
            Write-Output "[MAX_RECORDS] Reached MaxRecords=$MaxRecords, stopping cleanly."
            $doneScan = $true
            break
        }
    }

    if ($doneScan) { break }
    $prevCards = $cards
    $prevAllSigs = ($prevCards | ForEach-Object { $_.sig }) -join ";"

    # Overlapping 700px downward swipe
    $null = Invoke-Adb @("shell", "input", "swipe", "540", "1700", "540", "1000", "850")
    Start-Sleep -Milliseconds 650
    $snap = Ensure-OnHistoryList
    $nextCards = Get-ListCards $snap.lines
    $nextAllSigs = ($nextCards | ForEach-Object { $_.sig }) -join ";"
    if ($nextAllSigs -eq $prevAllSigs) {
        $loadedMore = $false
        for ($lzTry = 1; $lzTry -le 3; $lzTry++) {
            Write-Output "[LAZY_WAIT $lzTry/3] Screen unchanged at bottom; pulling & waiting 1800ms for CMB lazy-load..."
            $null = Invoke-Adb @("shell", "input", "swipe", "540", "1750", "540", "1150", "800")
            Start-Sleep -Milliseconds 1800
            $snap = Ensure-OnHistoryList
            $nextCards = Get-ListCards $snap.lines
            $nextAllSigs = ($nextCards | ForEach-Object { $_.sig }) -join ";"
            if ($nextAllSigs -ne $prevAllSigs) {
                Write-Output "[LAZY_LOAD] Loaded new cards on try $lzTry"
                $loadedMore = $true
                break
            }
        }
        if (-not $loadedMore) {
            Write-Output "[EOF] Scroll bottom reached after 3 lazy-load retries."
            [System.IO.File]::WriteAllBytes((Join-Path $cacheDir "eof_bottom.png"), $snap.png)
            break
        }
    }
}

$swAll.Stop()
Write-Output ("[DONE] new={0} total_file={1} anomalies={2} elapsed_sec={3:N1} out={4}" -f $newAppended, ($existingCount + $newAppended), $anomalyCount, $swAll.Elapsed.TotalSeconds, $OutJsonl)
