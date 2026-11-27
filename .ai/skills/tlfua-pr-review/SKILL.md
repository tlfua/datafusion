---
name: tlfua-pr-review
description: 依照 Apache DataFusion 官方 contributor guide 與 PMC 實際 review 習慣，用兩個獨立 reviewer agent 審查 DataFusion PR，驗證每個發現後產出英文 inline review 草稿，經使用者確認才發布。也用於送出自己的 PR 前自我檢查。
---

# DataFusion PR Review（tlfua 版）

本 Skill 以 repo guide 為唯一準則，PMC review 習慣只用來補足「怎麼寫、寫到多細」。
兩者衝突時一律以 repo guide 為準。

## 準則來源（每次 review 前都要讀，不要憑記憶）

| 文件                                          | 用途                                                           |
| --------------------------------------------- | -------------------------------------------------------------- |
| `AGENTS.md`                                   | 程式碼、註解、public API、測試的總規則                         |
| `docs/source/contributor-guide/pr_review.md`  | Review checklist 與 reviewer best practices（本 Skill 的主軸） |
| `docs/source/contributor-guide/index.md`      | PR 生命週期、3 個 non-draft 上限、major/minor PR、效能政策     |
| `docs/source/contributor-guide/testing.md`    | 測試種類選擇（優先 `.slt`）                                    |
| `docs/source/contributor-guide/api-health.md` | Public API、breaking change、deprecation、upgrade guide        |
| `docs/source/contributor-guide/ai-policy.md`  | AI-assisted review 規範                                        |
| `.github/pull_request_template.md`            | PR description 必答欄位                                        |
| `.ai/skills/pr_review/SKILL.md`               | 上游官方 review Skill（本 Skill 是它的延伸）                   |
| 受影響的 `.ai/skills/*/SKILL.md`              | 例如動到 `datafusion/ffi/` 時要讀 `datafusion-ffi`             |

## 發現的優先順序（正確性第一）

依序檢查。前面的問題沒解決前，後面的通常不值得花篇幅。

1. **正確性（Blocking）**：wrong results、在 `main` 上正確的 query 變成 error 或結果改變、
   NULL 語意、overflow、空輸入、edge case。PMC 不接受「在文件註明錯誤結果就好」（alamb：
   “we can't just document wrong results and say it is ok”）。
2. **資源與安全性（Blocking）**：記憶體沒有經過 `MemoryReservation` / memory pool 計算、
   原本會乾淨地回 `ResourcesExhausted` 的情況變成超用或 OOM、`panic`/`unwrap` 可以改成
   `internal_err!`。
3. **測試是否真的覆蓋修正（Blocking）**：`pr_review.md` 的 Ablation Testing。移除修正後新測試
   必須失敗；只驗「沒有錯誤」不算。優先 `.slt`，Rust unit test 太冗長時要求改寫成 `.slt`。
4. **Public API 與相容性**：依 `api-health.md`。新的 `pub` 項目若只在 crate 內使用，建議改成
   private（PMC 常見「Optional cleanup: keeping it private keeps it out of the public API」）。
   Breaking change 要有 `api change` label 和 upgrade guide。
5. **設計與範圍**：是否治標不治本、是否和既有機制重複（要擴充既有的，不要另起一套）、
   是否應拆 PR（重構與行為變更混在一起、窄問題用了大機制）。
6. **錯誤訊息**：可行動、點名出錯對象、用對 variant（user 可觸發用 `plan_err!`，
   invariant 用 `internal_err!`）。
7. **註解與文件**：只寫「為什麼」，不要重述程式碼或敘述開發歷程（LLM 常見）；用 intra-doc
   link；新 public API 要有 rustdoc 與 doctest；diff 外但已過時的 doc comment 也要指出。
8. **PR description**：依 template 回答；Rationale 以使用者可見的症狀開頭，最好附數字；
   `Closes` vs `Part of` 要正確；「Are there any user-facing changes?」要列出 plan 變化或
   新 error。Description 會變成 squash commit message，與 diff 不一致要指出。
9. **效能**：只有 PR 宣稱效能改善或動到 hot path 時才需要。依 `pr_review.md` 的 Review the
   Performance，要有可重現的 benchmark、涵蓋好預測與壞預測輸入，並問哪些輸入會變慢。
10. **可讀性**：重複的測試 boilerplate、命名、可簡化處。Formatter 等級的 nit 不報。

## 核心原則

- **以證據支撐每個 claim**（`pr_review.md`：Back Each Claim with Evidence）。證據是最小
  repro SQL、在 `main` 與 PR head 的實際輸出、permalink，或 benchmark 數字。沒驗證過的寫成
  問題（“Could …?”），不要寫成斷言。
- **只報 high signal**。不重複已有 thread 的內容。
- **非阻擋事項延後處理**：標成 `Optional:` / `Optional cleanup:` / `nit:`，或建議開 follow-up
  issue，讓好的 PR 快點 merge。
- **唯讀**：絕不 push、merge、resolve 別人的 thread，也不 checkout 到使用者正在用的 worktree。
- **一次完整一輪**：全部掃完才發布，不要分批丟。
- **不要在本機 build**（使用者機器 8 GB）。需要 build、跑 ablation 或 benchmark 時，
  使用使用者 fork 的 Codespace（`standardLinux32gb`，4 core / 16 GB）。
- **CI 已跑的測試不用重跑**（`pr_review.md` tip 2）。但 fork PR 的 CI 可能被略過（例如 clippy），
  要用 `gh pr checks` 確認，必要時才在 Codespace 補跑。

## Step 0 — 確認 PR 與 reviewer profile（阻擋）

取得 PR 編號或 URL，並用 `ask_user` 讓使用者明確選 `reviewerProfile`（沒有預設值；
取消或未回答都不算同意，autopilot 也不能略過）。

| Profile            | 用途                                     | Reviewer 1 `model` / `reasoning_effort` | Reviewer 2 `model` / `reasoning_effort` |
| ------------------ | ---------------------------------------- | --------------------------------------- | --------------------------------------- |
| `standard`         | 一般 review                              | `gpt-6.1-sol` / `xhigh`                 | `claude-opus-5.5` / `high`              |
| `quality-first`    | optimizer、join、memory、正確性敏感的 PR | `gpt-6-astra` / `xhigh`                 | `claude-opus-5.5` / `max`               |
| `budget-candidate` | 預算較低；品質是否相當尚未證實           | `gpt-6.1-sol` / `high`                  | `claude-sonnet-5.5` / `high`            |
| `claude-only`      | 只有 Claude 模型可用時                   | `claude-opus-5.5` / `high`              | `claude-sonnet-5.5` / `high`            |

`claude-only` 的兩個 reviewer 同屬一個模型家族，所以要分配不同主軸：Reviewer 1 主攻
上方優先順序 1–5，Reviewer 2 主攻 6–10。兩者仍要看完整 diff。
派工前確認模型在目前的 catalog 中，不可以默默替換模型或降低 effort。

## Step 1 — 收集 PR context

```bash
REPO=apache/datafusion
FILES=<session files>/pr<ID>
mkdir -p "$FILES"
gh pr view <ID> -R $REPO --json title,body,author,baseRefName,baseRefOid,headRefOid,files,additions,deletions,labels,statusCheckRollup > "$FILES/pr.json"
BASE=$(jq -r .baseRefOid "$FILES/pr.json"); HEAD=$(jq -r .headRefOid "$FILES/pr.json")
gh pr diff <ID> -R $REPO > "$FILES/pr.diff"
gh pr checks <ID> -R $REPO
gh api --paginate "repos/$REPO/pulls/<ID>/comments" > "$FILES/inline.json"
gh api --paginate "repos/$REPO/pulls/<ID>/reviews" > "$FILES/reviews.json"
gh api --paginate "repos/$REPO/issues/<ID>/comments" > "$FILES/issue_comments.json"
```

- 讀 PR 關聯的 issue，確認 PR 真的解決 issue 描述的使用者可見問題。
- 讀已有的 review，避免重複；PMC 已提過的點只在有新證據時補充。
- 若是 **follow-up review**（使用者提供 `lastReviewedSha`）：只看
  `git diff <lastReviewedSha>..$HEAD` 與受影響的 caller；逐一確認上一輪的發現是否已修，
  已修的就在原 thread 回覆並附上證據。
- **自我檢查模式**（送出自己的 PR 前）：跳過 Step 1 的 gh 指令，改用
  `git diff $(git merge-base HEAD upstream/main)`，其餘步驟相同，最後不發布，只回報。

## Step 2 — 讀碼與驗證

- 讀整個被改的檔案，不是只讀 hunk。追 caller、consumer、config、proto/FFI、
  `docs/source/user-guide/configs.md`（新 config 要跑 `dev/update_config_docs.sh`）。
- 對每個疑似的正確性問題，寫最小 repro SQL，在 Codespace 的 `main` 與 PR head 各跑一次，
  記錄實際輸出。
- **Ablation**：在 Codespace 把修正 revert 或刪掉，確認新測試會失敗。測試仍通過的話，
  就是 PMC 最常提的 “Nothing tests X: removing it keeps every test passing”。
- 檢查 `.slt` 期望值本身是否正確（可對照 DuckDB/PostgreSQL 的結果），不要只看 PR 記錄的輸出。
- 新 public 項目：比對 `api-health.md`，確認是否需要 deprecation 或 upgrade guide。

## Step 3 — 兩個獨立 reviewer

以 `task`（`agent_type: code-review`）平行派出 profile 指定的兩個 reviewer，傳入相同的完整
context：`BASE`、`HEAD`、diff 路徑、changed file 清單、已有的 thread、上方「準則來源」與
「優先順序」全文，以及 Codespace 名稱與驗證方式。
要求輸出依 Blocking / Should fix / Optional 分級，每項附 `file:line`、證據與具體修法。
不要把一方的發現告訴另一方。他們跑的同時，你繼續自己驗證。

每個發現都要你親自驗證過才收錄；只有一個 reviewer 找到也收錄。兩邊意見不同時要標出來。

## Step 4 — 整理報告（給使用者，台灣中文）

存到 `$FILES/review.md`：

1. Coverage：`BASE`、`HEAD`、看過的檔案、跑過的驗證、無法取得的證據
2. PR 在做什麼（2–4 句）
3. 對照 repo guide 的逐項結果（Description / Comments / Tests / Code / Performance）
4. 發現：依 Blocking / Should fix / Optional 分級，附證據與兩個 reviewer 的共識
5. 建議的 review event 與 profile、model/effort

回覆使用者約 100 字台灣中文：結論、merge 前必修、可當 follow-up 的、需要使用者決定的。

## Step 5 — 撰寫 GitHub review 草稿（英文）

上游是英文社群，GitHub 上的內容一律用英文。風格依 `pr_review.md` 的 Best Practices，
並參考 PMC 的實際寫法：

**Review body**

- 開頭用名字感謝作者，並具體指出好在哪裡（例如：“Thanks @x for tracking this down! The fix
  works, and on current main it also fixes …”）。
- 說明實際驗證了什麼（Narrate What You Verified），例如：“The new queries fail on main and pass
  here, and the full sqllogictest suite passes.” 不要只寫 “LGTM”。
- 不核准時，明確列出核准條件（State Approval Conditions Explicitly）：
  “One change is needed before merge: …”。
- diff 外的發現（例如過時的 doc comment）放在 body，寫成
  “In `file.rs` around line N (outside the diff), …”，可附 ` ```diff ` 區塊。
- 動到核心共用程式碼時，cc 熟悉該區域的 committer（Invite Additional Committers）。
- 依 `ai-policy.md`，因為是 AI-assisted review，開頭加一句揭露，例如：
  “This review was prepared with AI assistance; I checked each point below against `<HEAD 短 SHA>`.”

**Inline comment**（每個發現一個 thread）

- 一句話講結論，接著給證據（repro SQL 與 `main` / PR 的輸出），最後給具體修法。
- 能完整取代被錨定行的修法，就附上 ` ```suggestion ` 區塊；需要討論的不附。
- 非阻擋事項加 `Optional:`、`Optional cleanup:` 或 `nit:` 前綴。
- 測試缺口的寫法：“Nothing tests X: removing it keeps every test passing. This query fails on
  main and returns … with this PR. Could you add it next to the other cases?”
- 長的 repro 或表格放進 `<details>`。
- 用問句提出未驗證的疑慮；不要只說「不要這樣做」而不給理由與替代方案。

`line` 必須落在 `HEAD` 的 diff hunk 內，錨定前先讀 `HEAD` 該行確認，不要猜。

```json
{
  "commit_id": "<HEAD>",
  "event": "COMMENT",
  "body": "<summary>",
  "comments": [
    {
      "path": "datafusion/optimizer/src/decorrelate.rs",
      "line": 120,
      "side": "RIGHT",
      "body": "<finding>"
    }
  ]
}
```

## Step 6 — 使用者審閱後才發布（阻擋）

`ai-policy.md` 要求發布者讀過並理解每一則內容。所以要先：

1. 把草稿全文（英文）連同中文摘要交給使用者。
2. 用 `ask_user` 取得明確同意，並讓使用者刪改；沒有明確同意就不發布，autopilot 也一樣。
3. 發布前重新抓 `baseRefOid` / `headRefOid`，有變動就不發布，從 Step 1 重來。
4. 發布：`gh api -X POST "repos/apache/datafusion/pulls/<ID>/reviews" --input "$FILES/review.json"`

**Review event**：預設 `COMMENT`。使用者不是 committer，不使用 `REQUEST_CHANGES`；
只有使用者明確要求時才用 `APPROVE`，且 body 要說明驗證了什麼。

發布後回報 review URL、`lastReviewedSha=HEAD`、profile、comment 數，供 follow-up review 使用。
用完的 Codespace 要停掉以節省 quota。
