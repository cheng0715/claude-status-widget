<#
  Claude Status Widget（非官方）解除安裝
    powershell -ExecutionPolicy Bypass -File .\uninstall.ps1
    powershell -ExecutionPolicy Bypass -File .\uninstall.ps1 -KeepSettings   # 保留 widget_config.json
#>
param(
    [switch]$KeepSettings,
    [string]$Dest = (Join-Path $env:LOCALAPPDATA 'ClaudeStatusWidget')
)
$ErrorActionPreference = 'Stop'
function Say($msg, $color = 'Gray') { Write-Host $msg -ForegroundColor $color }

# 1. 關掉執行中的小視窗
$target = Join-Path $Dest 'claude_status_widget.py'
Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" |
    Where-Object { $_.CommandLine -and $_.CommandLine -like "*$target*" } |
    ForEach-Object { Say "關閉小視窗（PID $($_.ProcessId)）"; Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Sleep -Milliseconds 500

# 2. 移除開機自動啟動
Remove-ItemProperty -Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run' -Name 'ClaudeStatusWidget' -ErrorAction SilentlyContinue
$startup = [Environment]::GetFolderPath('Startup')
Get-ChildItem $startup -Filter '*.lnk' -ErrorAction SilentlyContinue | ForEach-Object {
    $lnk = (New-Object -ComObject WScript.Shell).CreateShortcut($_.FullName)
    if ("$($lnk.TargetPath) $($lnk.Arguments)" -like "*$target*") { Remove-Item $_.FullName -Force; Say "已移除啟動捷徑 $($_.Name)" }
}
Say "已移除開機自動啟動。"

# 3. 刪除安裝資料夾
if (Test-Path $Dest) {
    if ($KeepSettings) {
        Get-ChildItem $Dest -Force | Where-Object { $_.Name -ne 'widget_config.json' } | Remove-Item -Recurse -Force
        Say "已刪除程式，保留設定檔 $Dest\widget_config.json"
    } else {
        Remove-Item $Dest -Recurse -Force
        Say "已刪除 $Dest"
    }
}
Say "解除安裝完成。" Green
