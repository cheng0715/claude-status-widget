<#
  Claude Status Widget（非官方）安裝程式
  用法（在解壓縮後的資料夾裡）：
    powershell -ExecutionPolicy Bypass -File .\install.ps1
    powershell -ExecutionPolicy Bypass -File .\install.ps1 -NoAutoStart   # 不要開機自動啟動
    powershell -ExecutionPolicy Bypass -File .\install.ps1 -NoLaunch      # 裝好先不要啟動
  不需要系統管理員權限。所有東西只裝在目前使用者帳號底下。
#>
param(
    [switch]$NoAutoStart,
    [switch]$NoLaunch,
    [string]$Dest = (Join-Path $env:LOCALAPPDATA 'ClaudeStatusWidget')
)
$ErrorActionPreference = 'Stop'
$RunKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
$RunName = 'ClaudeStatusWidget'
$Src = Join-Path $PSScriptRoot 'src'

function Say($msg, $color = 'Gray') { Write-Host $msg -ForegroundColor $color }

if (-not (Test-Path (Join-Path $Src 'claude_status_widget.py'))) {
    throw "找不到 src\claude_status_widget.py。請先把下載的 ZIP 解壓縮，再在那個資料夾裡執行 install.ps1。"
}

# 1. 找 Python（先試 py 啟動器，再試 python；略過 Microsoft Store 的空殼 python）
$py = $null
foreach ($cand in @(@('py', '-3'), @('python'))) {
    if (-not (Get-Command $cand[0] -ErrorAction SilentlyContinue)) { continue }
    $extra = @($cand | Select-Object -Skip 1)
    try {
        $out = & $cand[0] @extra -c "import sys, tkinter; print(sys.executable); print('%d.%d' % sys.version_info[:2])" 2>$null
    } catch { continue }
    if ($LASTEXITCODE -eq 0 -and @($out).Count -ge 2) { $py = @($out)[0].Trim(); $ver = @($out)[1].Trim(); break }
}
if (-not $py) {
    throw "找不到可用的 Python（需要 3.10 以上，並包含 tkinter）。請到 https://www.python.org/downloads/windows/ 安裝，安裝時勾選『Add python.exe to PATH』，然後重新執行。"
}
if ([version]$ver -lt [version]'3.10') { throw "Python 版本是 $ver，需要 3.10 以上。" }
Say "使用 Python $ver：$py"

$pyw = Join-Path (Split-Path $py) 'pythonw.exe'
if (-not (Test-Path $pyw)) {
    Say "找不到 pythonw.exe，改用 python.exe（啟動時會多一個主控台視窗）。" Yellow
    $pyw = $py
}

# 2. 安裝 Pillow（只裝到目前使用者）
Say "安裝相依套件 Pillow…"
$pipArgs = @('-m', 'pip', 'install', '--disable-pip-version-check', '-q', '-r', (Join-Path $PSScriptRoot 'requirements.txt'))
if (-not $env:VIRTUAL_ENV) { $pipArgs += '--user' }
& $py @pipArgs
if ($LASTEXITCODE -ne 0) { throw "pip 安裝 Pillow 失敗，請檢查網路後重試。" }

# 3. 關掉正在執行的舊版（只關這個安裝位置的）
$target = Join-Path $Dest 'claude_status_widget.py'
Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" |
    Where-Object { $_.CommandLine -and $_.CommandLine -like "*$target*" } |
    ForEach-Object { Say "關閉執行中的舊版（PID $($_.ProcessId)）"; Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Sleep -Milliseconds 500

# 4. 複製程式（保留原本的 widget_config.json 與 widget.log）
New-Item -ItemType Directory -Force $Dest | Out-Null
Copy-Item (Join-Path $Src '*.py') $Dest -Force
Remove-Item (Join-Path $Dest '__pycache__') -Recurse -Force -ErrorAction SilentlyContinue
Say "已安裝到 $Dest"

# 5. 開機自動啟動
$cmd = "`"$pyw`" `"$target`""
if ($NoAutoStart) {
    Remove-ItemProperty -Path $RunKey -Name $RunName -ErrorAction SilentlyContinue
    Say "未設定開機自動啟動。"
} else {
    Set-ItemProperty -Path $RunKey -Name $RunName -Value $cmd
    Say "已設定登入 Windows 時自動啟動。"
}

# 6. 啟動
if (-not $NoLaunch) {
    Start-Process -FilePath $pyw -ArgumentList "`"$target`"" -WorkingDirectory $Dest
    Say "小視窗已啟動，請看螢幕右下角。" Green
}
Say "完成！" Green
