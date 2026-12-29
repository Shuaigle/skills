# Repo 規範

單層結構：`skills/<name>/`，內含 `SKILL.md`、選配 `references/`、`agents/openai.yaml`（Codex）。

## 同步規則

`python3 scripts/lint.py` 檢查：README 的 skills 表、兩個 `plugin.json` 與 `marketplace.json` 的 description、keywords、skills、version 一致；每個 skill 都有 `agents/openai.yaml`，且與 `SKILL.md` 的 user-invoked 設定同進退；連結與標題有效；沒有個人路徑；改了 `skills/` 或 `hooks/` 就要 bump version。新增能機械判斷的規則時，加進 lint 或 hook，不寫進文檔。

每個 clone 設定一次，之後 commit 會自動檢查即將提交的內容，並跑 `claude plugin validate --strict`（需 Git 2.54）：

```bash
git config hook.lint.event pre-commit && git config hook.lint.command 'python3 scripts/lint.py --staged'
```

lint 查不到的：

1. 行為改變時，description 的內容要跟著改。
2. 同一批未 commit 的變更只 bump 一次 version。
3. 重跑 `scripts/link-skills.sh`。

## 硬規則

- 個人資訊（本機路徑、私人專案細節、ID、金鑰）不進 repo。個人專屬 skills 放 `~/.claude/skills`，不放這裡。lint 只抓得到路徑，其他要自己看。
- 文檔零廢話：直述句，砍填充語與空泛形容。

## 出處

改動 skill 的行為、或吸收與比對上游更新前，讀 [PROVENANCE.md](PROVENANCE.md)：各 skill 的來源 commit 與刻意保留的設計決定。吸收後在那裡記下來源 commit。
