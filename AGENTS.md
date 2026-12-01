# Repo 規範

單層結構：`skills/<name>/`，內含 `SKILL.md`、選配 `references/`、`agents/openai.yaml`（Codex）。

## 同步規則（動到 skill 時逐條檢查）

1. README 的 skills 表、`.claude-plugin/plugin.json` 的 `skills` 陣列，以及 `.claude-plugin/marketplace.json` 的 description 與 keywords，三處同步更新；`.codex-plugin/plugin.json` 的 description 與 keywords 也須相同。validate 不檢查 description 內容，漏了不會報錯。
2. 每個 skill 都要有 `agents/openai.yaml`。user-invoked 的 skill：`SKILL.md` 設 `disable-model-invocation: true`，`openai.yaml` 設 `policy.allow_implicit_invocation: false`，兩者同進退。
3. 以 HEAD 的版本為基準，同一批未 commit 的變更只 bump `plugin.json` 的 `version` 一次；後續修正與擴充沿用該版本，`.codex-plugin/plugin.json` 的 version 保持一致。跑 `claude plugin validate . --strict`。
4. 重跑 `scripts/link-skills.sh`。

## 硬規則

- 個人資訊（本機路徑、私人專案細節、ID、金鑰）不進 repo。個人專屬 skills 放 `~/.claude/skills`，不放這裡。commit 前檢查：`git diff --cached | grep -nE '/Users/|/home/'` 須無結果。
- 文檔零廢話：直述句，砍填充語與空泛形容。

## 出處

grill 的決策追蹤，以及 retro、prototype-logic，吸收 mattpocock/skills@4588b32；保留逐題 UI、本地暫存檔案與既有授權規則。review 以 mattpocock/skills@f3fc563 的 code-review 為底（Spec／Standards 分軸、smell baseline、先驗 ref），加 Correctness 軸並改審含未 commit 的工作區；另吸收 obra/superpowers@8ca22db 的 requesting／receiving-code-review（fresh-context brief、Set aside 清單、動手前先驗證）、Anthropic claude-plugins-official 的 code-review（false positive 排除）與 shadcn/improve 的 vet（親自開檔驗證）。implement 不自審：作者寫的 brief 會把 reviewer 帶向作者自己的解讀，review 在另一個 session 跑；可由模型呼叫，作者 session 的限制寫在 skill 內文。deliver 是本 repo 原創，上游無對應：原 session 依序讀各步驟的 SKILL.md 執行，review 以外的子步驟維持 user-invoked；自動化不放寬作者不自審，review 仍在另一個 session 跑，to-docs 回原 session。Jev 的 skill 決策開啟時，grill、to-tickets、review、to-docs 的去留交給 Jev，to-spec 與 implement 固定；deliver 的呼叫即使用者對這些步驟的選定，Jev 只決定跑哪些。

skills 取自 mattpocock/skills 改造：grilling／grill-me／grill-with-docs／domain-modeling 併成 grill，to-spec 與 to-tickets 在 repo 有 GitHub 遠端時使用 issues，否則寫入本地 `.scratch/<feature-slug>/`；使用者指定的目的地優先。shadcn/improve 的計畫紀律融入 to-spec／to-tickets／implement：spec 與 ticket 自足（執行者零對話脈絡）、驗收用可跑的指令、STOP 條件、drift check（戳記 commit）。to-docs 是本 repo 原創，上游無對應：GitHub spec/ticket issues 保留工作歷程，本地 `.scratch/` 可清理，長期文檔只留詞彙記錄與決策記錄（預設 CONTEXT.md 與 docs/adr/，repo 有既有文檔系統就沿用；測試也長期留，但歸 tdd 與測試套件），to-docs 管這兩份文檔的沉澱與修剪，判準取自 improve 的 recon 觀點（ADR 記過的取捨在稽核時算 by-design，不算 finding）。授權見 `LICENSES/`。diagnosing-bugs 另吸收 mattpocock/skills@efce423 的 secret redaction。writing-great-skills 以 mattpocock/skills@697d4ce 為底，只把 GLOSSARY.md 移進 `references/` 並改兩處連結，另吸收 writing-for-agents@f054def 的環境 cache 判準。另吸收 mattpocock/skills@fe3b143 的七項：tdd 的 seam 註記、diagnosing-bugs 驗證強制出紅的改動、決策變更時寫新 ADR 並刪舊（取代 Status 欄）、詞彙定義內標示術語關聯、handoff 的暫存路徑解析、subagent 以 fresh context 啟動、to-tickets 的 sub-issue。另取五項做法、自行改寫：obra/superpowers@22f0b46 的 systematic-debugging（第三次修復失敗即停、改問設計）、addyosmani/agent-skills@e997ac5（錯誤輸出視為資料、口號式回答追問具體結果、以 git 歷史判斷記錄是否過時）、DietrichGebert/ponytail@ebd8654 的 ponytail-review（報告列出 Not checked）。文檔記錄的 pointer 規則（專案指示檔以一行寫明記錄位置與閱讀時機）取自 mattpocock/skills@fe3b143 的 writing-for-agents 與 setup-matt-pocock-skills 的做法，自行改寫。不追蹤上游；要吸收上游更新時手動 diff（一般 skills 搬入版本：mattpocock/skills@ed37663，上次比對到 fe3b143；shadcn/improve@03369ee）。
