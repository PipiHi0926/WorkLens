# 在公司電腦建置 WorkLens

有兩種做法，程式功能相同。

| | A. 捷徑 | B. exe |
|---|---|---|
| 指令 | `python build.py --shortcut` | `python build.py` |
| 需要 PyInstaller | 不用 | 要 |
| 被防毒攔截的機會 | 較低，執行的是公司既有的 Python | 較高，沒有簽章的新 exe 常被誤判 |
| 給其他電腦使用 | 每台都要有 Python，各自執行一次 | 複製 exe 即可 |

建議先用 A 確認功能，需要發給多台電腦時再請 IT 協助 B。

## 開始之前

- 64 位元 Python 3.10 以上
- 傳統版 Outlook，已登入公司信箱。新版 Outlook 沒有提供程式寄信的介面
- WebView2 執行階段。Windows 11 已內建，Windows 10 通常隨 Edge 或 Office 安裝
- IT 同意安裝這類監測工具，並同意帶入原始碼。請走公司核准的管道，例如內部 Git

## 步驟

### 1. 放好原始碼

放到短路徑，例如 `C:\WorkLens`。路徑太深會超過 Windows 的長度限制。

- 有 Git：`git clone <儲存庫網址> C:\WorkLens`
- 沒有 Git：在儲存庫網頁按 Code > Download ZIP，再解壓縮

在該資料夾開啟命令提示字元，以下指令都在這裡執行。

### 2. 確認 Python

```
python --version
python -c "import struct; print(struct.calcsize('P') * 8)"
```

第二行應該顯示 64。若找不到 `python`，改用 `py`，或輸入 python.exe 的完整路徑。

### 3. 確認公司拿得到套件

```
python build.py --check --shortcut
```

要做 exe 就拿掉 `--shortcut`。這一步只查詢，不會安裝套件。pip 會沿用公司已設定的內部套件庫。
其他取得方式：

| 情況 | 加上 |
|---|---|
| 需要指定內部套件庫 | `--index https://內部網址/simple` |
| IT 提供 .whl 檔案 | `--wheels D:\wheels` |
| 套件已安裝在目前的 Python | `--current-env` |

直接需要的套件：

| 套件 | 最低版本 | 用途 |
|---|---|---|
| pywin32 | 306 | 操作 Outlook 寄信 |
| pywebview | 6.0 | 顯示介面（會一併安裝 pythonnet 等套件） |
| comtypes | 1.4.1 | 讀取瀏覽器網址 |
| pystray | 0.19.4 | 通知區域圖示 |
| pillow | 10.3 | 應用程式圖示 |
| pyinstaller | 6.6 | 只有製作 exe 才需要，請用較新的版本 |

缺少的套件請向 IT 申請加入內部套件庫。

### 4. 建置

```
python build.py --shortcut
```

或

```
python build.py
```

第 3 步加過的選項，這裡也要加。腳本會建立獨立環境、安裝套件、執行測試，然後在桌面建立捷徑，或產生 `dist\WorkLens.exe`。
exe 需要幾分鐘。

### 5. 測試寄信

1. 開啟 Outlook 與 WorkLens，兩者都不要用系統管理員身分執行。
2. 到「報表寄送」，收件人先填自己，按「立即寄送」。
3. 確認收到信，再開啟「自動寄送」。

紀錄顯示「已交由 Outlook 寄給」代表信已交給 Outlook。如果沒收到，請先看 Outlook 的寄件匣。

## 常見問題

| 狀況 | 處理 |
|---|---|
| 錯誤 225，或 exe 產生後消失 | 防毒軟體攔截。改用 `--shortcut`，或請 IT 檢查後簽章、加入允許清單。請勿自行關閉防毒 |
| 找不到傳統版 Outlook | 在新版 Outlook 右上角關閉「新版 Outlook」 |
| Outlook 跳出「程式正嘗試代表您傳送電子郵件」 | 公司的 Outlook 安全性設定。按允許可寄出這一次，自動寄送需要 IT 調整政策 |
| 無法連接 Outlook | 確認 Outlook 已開啟，且兩者都不是以系統管理員身分執行 |
| 視窗空白或打不開 | 請 IT 安裝 WebView2 Runtime |
| 執行檔被公司政策封鎖 | 請 IT 核准。這是公司的管制，不要繞過 |

## 更新版本

結束 WorkLens，執行 `git pull` 或用新的檔案覆蓋原始碼，再執行一次第 4 步。使用紀錄在 `%LOCALAPPDATA%\WorkLens`，不受影響。
