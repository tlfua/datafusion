---
name: tlfua-phone-remote
description: 讓 macOS 上的 Copilot CLI（1.0.117）session 可以從手機遙控。涵蓋 /remote on 失敗的根因、AHP catalog lock、一個 worktree 一個 hub、keep-alive、分辨訊息來自手機或電腦，以及斷線後的復原。使用者要求「手機遙控 sess」「/remote on 失敗」「開新 hub」時使用。
---

# 用手機遙控 Copilot CLI session（tlfua 版）

以下每一條都是在 CLI 1.0.117 實際踩過、以 log 與 CLI source 驗證過的結論。
版本不同時先重新驗證，不要憑記憶回答。

## 心智模型

- 手機遙控走 Mission Control → Web PubSub → 本機的 AHP（Agent Host Protocol）host。
- `/remote on` 不是獨立功能，它是把目前 session 發佈到 in-process 的 supervised AHP host。
  前提是 incoming connections 已開，而且已拿到 Mission Control 的 `environmentId`。
- 啟動時的舊 `startRemoteControl` / `transferRemoteControl` 跟 AHP 分享是兩回事，
  它不會讓 `/remote show` 顯示已分享。
- `/ahp` 顯示 "not attached to an AHP host" 只代表 session 本身跑在本機，跟分享無關。

## 單一 CLI：`/remote on`

1. `/environments` → Incoming connections → Accept remote connections 設為 On。
   這會在 `~/.copilot/settings.json` 寫入
   `ahpEnvironment: {computeId, acceptRemoteConnections: true}`，並向 Mission Control 註冊 environment。
2. 在要遙控的 session 裡執行 `/remote on`，再用 `/remote show` 確認。

錯誤訊息對照：

| 訊息 | 原因 |
|---|---|
| "This session is not available for remote control." | 只打了 `/remote`（= show），session 尚未分享 |
| "Incoming account connections are disabled..." | 第 1 步沒做 |
| "AHP session catalog is already in use by another host (pid: N)"（只在 log） | 見下一節 |
| "Remote access could not be enabled from saved settings..." | 自動啟動失敗；在 `/environments` 把 Accept remote connections 切 Off 再 On |

## 多個 CLI：catalog lock

- 每個 computeId 有一個 catalog（`~/.copilot/ahp/<computeId>/sessions/*.json`），同時只能被一個 process 鎖住。
- 所有一般 CLI 都共用 `settings.json` 裡的同一個預設 computeId。
  所以第二個 CLI 的 `/remote on` 會靜默失敗，只有 log 裡看得到 `host.start failed: ... already in use by another host`。
- 不要靠多開一般 CLI 再 `/remote on`。要多個可遙控 session，用下面的 hub。

## 一個 worktree 一個 hub（已驗證可行）

hub 是隱藏 flag 啟動的獨立 host，有自己的 computeId 和 catalog：

```bash
cd <worktree>
copilot --host-environment <name> \
  --host-compute-id "$(uuidgen | tr A-Z a-z)" \
  --host-ahp --host-ahp-listen 127.0.0.1:<port> \
  --host-allow-session-creation
```

- `<name>` 就是手機上看到的 environment 名稱，建議用 worktree 名。
- port 每個 hub 不同（例如 4322、4323…）。
- hub 必須 detached（outlive 目前的 agent），否則 agent 結束時 hub 跟著死。
- stdout 會印 `AHP 1.0 endpoint: ws://127.0.0.1:<port>/?tkn=...`。token 每次重啟都會變，不要把 token 存進 repo 或 memory。
- 新 session 的 cwd 是 hub 的 cwd（或 `--host-directory`）。remote AHP session 裡 `/cwd` 是 "Unknown command"。
  所以一個 worktree 一個 hub，不要共用一個放在上層目錄的 hub。
- `--host-allow-session-creation` 讓手機能在 hub 上開新 session；`/remote on` 的 in-process host 預設 `allow_creating_new_sessions:false`。

電腦端 client（需要互動式 tty）：

```bash
copilot --ahp "ws://127.0.0.1:<port>/?tkn=<token>" --ahp-authenticate github
```

- 少了 `--ahp-authenticate github` 會出 credential-sharing 錯誤。
- agent 沒有 tty，要用 osascript 開 Terminal 視窗：
  `osascript -e 'tell application "Terminal" to do script "<上面的指令>"'`。

限制：

- 已存在的一般 session 不能用 `--resume <id>` 搬進 hub，會得到 "no session ... on AHP host"：每個 hub 只認得自己 catalog 裡的 session。
- macOS 擋掉 System Events keystroke 和 TIOCSTI，agent 無法替使用者在 TUI 按 Enter 或打 slash command。
  在 VS Code integrated terminal 更不要嘗試注入，字元可能打進 editor。

## Keep-alive

Mac 睡眠會切斷 Web PubSub。每個 host process 都要一個：

```bash
caffeinate -dis -w <hub 或 CLI 的 pid>
```

- 綁 `-w <pid>`，host 結束時自動退出。
- `-s` 只在接 AC 電源時有效，蓋上螢幕仍可能斷線。

## 盤點與診斷

- 列出 hub：`ps -axo pid,command | grep 'copilot --host-'`。
- catalog 目錄會留下已死的 session，不能拿來算「可遙控數」。
- log：`~/.copilot/logs/process-<startMs>-<pid>[.N].log`，AHP host 另有 `...-<pid>-ahp.log`。
  關鍵字：`session registered and live`、`turn started` / `turn finished`、`client_id`、`host.start failed`。
- CLI source（查行為用）：`~/Library/Caches/copilot/pkg/darwin-arm64/<ver>/cli-main.js`，
  檔案是單行巨檔，用 Python 搜尋，不要用 `grep '.{1500}'`。
- composer log 的 `inputCodeUnits` 能推回指令長度：7 = `/remote`、10 = `/remote on`、13 = `/environments`。

### 分辨訊息來自手機還是電腦

- hub 的 `-ahp.log` 中 `turn started` 帶 `client_id`：
  `copilot-cli-*` = 電腦 client；UUID = 手機 / Mission Control。
- `/remote on` 的 in-process host 通常不帶 `client_id`，只能看 `.to-host` frame 的時間推測，
  而它約每 30 秒有心跳，所以要標「來源未確認」，不要猜。

## 斷線復原

症狀：`-ahp.log` 原本約每 30 秒有心跳，之後完全沒有新紀錄，手機送出訊息沒反應。

- `/remote on` 的 session：使用者在該 CLI 執行 `/remote off` 再 `/remote on`（agent 無法代按）。
- 等不及：在同一個 worktree 開新 hub（新 computeId、新 port），用 osascript 開 client 視窗，加 caffeinate。
  新舊 session 不衝突，但共用 worktree 與 `target/`，同時只讓一邊改檔或 build。

## 給 agent 的守則

- 不要用長時間阻塞的 `read_bash` / `sleep` 等待；使用者的訊息會排在後面，被認為沒回應。
- 監看用無狀態腳本 + 排程（持久 cursor 檔），不要靠背景 shell：turn 被中斷時背景 shell 會一起死。
- 回答遙控問題前先查當天 log 與 source，查到根因再講。
