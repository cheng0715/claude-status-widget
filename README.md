# Claude Status Widget（非官方）

一個常駐在 Windows 桌面角落的像素風小視窗，即時顯示你的 Claude Code session 現在是「工作中」、「等你回覆」、「背景執行中」、「完成」還是「出錯」，不用一直切回去看。

> **非官方專案**：這是社群自製的小工具，與 Anthropic 沒有任何關係，也未經 Anthropic 認可或贊助。「Claude」是 Anthropic 的商標，這裡只用來說明本工具搭配的軟體。

![五種狀態](docs/states.gif)

| 工作中 | 等你回覆 | 背景執行中 | 全部完成 | 出錯／可能卡住 |
|---|---|---|---|---|

## 功能

- **桌面小圖案**：依目前最需要注意的 session 切換場景與動畫，右上角數字是正在工作的 session 數。
- **狀態膠囊**：小圖案下方列出每個 session 的名稱與狀態，點一下就能跳到那張卡片。
- **展開面板**（點小圖案或按 `Ctrl+Alt+C`）：每個 session 一張卡片，包含
  - 要你決定的問題、目前進度、選項按鈕（點了會把答案複製到剪貼簿並叫出 Claude，讓你自己貼上送出）
  - 這一輪改了哪些檔案、有幾個指令失敗、上下文用量條
  - 開資料夾 / VS Code / Claude 的快速按鈕
  - 「⋯」選單：釘選到最上、移到最下面、隱藏
- **今日分頁**：今天完成了幾項工作、總工作時間、輸出 token 數，依 session 分組列出。
- **提醒**：Windows 系統通知、提示音（可關）、勿擾模式、全螢幕（遊戲／影片／簡報）時自動隱藏。
- 右鍵小圖案可以調整大小、更新頻率、膠囊樣式等設定；直接拖曳可以移動位置。

## 隱私

- **完全在你的電腦上執行，不連網、不上傳任何資料。**
- 只「讀取」Claude Code 存在本機的檔案：`~/.claude/sessions/*.json` 和 `~/.claude/projects/*/*.jsonl`，從不修改它們。
- 你的設定（位置、釘選清單等）存在安裝資料夾裡的 `widget_config.json`，執行記錄存在 `widget.log`，兩者都只留在你的電腦上。

## 需求

- Windows 10 / 11
- [Python](https://www.python.org/downloads/windows/) 3.10 以上（安裝時請勾選 *Add python.exe to PATH*；已在 3.12 測試）
- 已經在使用 Claude Code（CLI 或 Claude 桌面 app 的 Code 分頁），且 `~/.claude` 底下有 session 紀錄

## 安裝

1. 在本頁點 **Code → Download ZIP**，解壓縮（或 `git clone`）。
2. 在解壓縮後的資料夾裡，按兩下 **`install.bat`**。

安裝程式會：

- 把程式複製到 `%LOCALAPPDATA%\ClaudeStatusWidget\`
- 用 pip 安裝 Pillow（只裝到你自己的使用者帳號）
- 設定登入 Windows 時自動啟動（寫入 `HKCU\...\Run`，不需要系統管理員權限）
- 立刻啟動小視窗

不想開機自動啟動的話，改用 PowerShell 執行：

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1 -NoAutoStart
```

更新版本時重新下載、再執行一次 `install.bat` 即可，你的設定會保留。

## 解除安裝

按兩下 **`uninstall.bat`**：會關掉小視窗、移除開機自動啟動、刪除安裝資料夾。
想保留設定檔的話：

```powershell
powershell -ExecutionPolicy Bypass -File .\uninstall.ps1 -KeepSettings
```

## 常見問題

**小視窗不見了／沒有自動啟動？** 手動啟動：

```powershell
Start-Process "pythonw" "`"$env:LOCALAPPDATA\ClaudeStatusWidget\claude_status_widget.py`""
```

**出錯了怎麼回報？** 開 Issue 時可以附上 `%LOCALAPPDATA%\ClaudeStatusWidget\widget.log` 的最後幾行。
⚠ 請不要貼 `--dump` 的輸出，它包含你的對話內容、專案路徑和 session 標題。

**為什麼有時候狀態不準？** 這個工具讀的是 Claude Code 的內部紀錄檔格式，官方並沒有公開保證格式不變；Claude Code 改版後可能需要更新本工具。

## 開發

```powershell
python src\claude_status_widget.py            # 直接執行（會開出主控台視窗）
python src\claude_status_widget.py --dump     # 印出目前讀到的 session 資料（含個人內容，勿公開貼出）
python src\claude_status_widget.py --test-toast
python src\cw_art.py preview.png              # 產生所有狀態的像素圖預覽
```

| 檔案 | 內容 |
|---|---|
| `src/claude_status_widget.py` | 進入點、單一執行個體、記錄檔 |
| `src/cw_data.py` | 讀取並分析 session 紀錄 |
| `src/cw_stats.py` | 今日統計 |
| `src/cw_system.py` | Windows 通知、全螢幕偵測、全域快捷鍵 |
| `src/cw_ui.py` | 小圖案、膠囊、面板（tkinter） |
| `src/cw_art.py` | 像素場景（Pillow 繪製） |

## English (short)

An **unofficial** Windows desktop widget that shows whether your Claude Code sessions are working, waiting for you, running in the background, done, or failing, as an animated pixel-art scene. It runs entirely locally, only *reads* `~/.claude`, and sends nothing over the network. Install: download the ZIP, run `install.bat` (requires Python 3.10+). The UI is in Traditional Chinese. Not affiliated with or endorsed by Anthropic.

## 授權

[MIT](LICENSE)
