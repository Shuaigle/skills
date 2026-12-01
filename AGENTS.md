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

改動 skill 的行為、或吸收與比對上游更新前，讀 [PROVENANCE.md](PROVENANCE.md)：各 skill 的來源 commit 與刻意保留的設計決定。吸收後在那裡記下來源 commit。
