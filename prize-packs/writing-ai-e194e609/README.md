# writing-ai-e194e609 奖金包

> **RSI 结论（来自 Antigravity/ZCode 台账）**：R4/R5/R6 独立盲审仅 +1.5~+2，冻结（ledger 第 2 节）；本题剩 2 次。不建议提交：本地多轮 RSI 已证伪增益，且额度不足以试错；本包只为保证该题有奖金包与合规材料。

对应赛题：`1. 题目介绍` `ai-e194e609`，release `r7-candidate`。本包由 `checks/excellent-work-readiness-20261208/audit/pack_from_release.py` 从 release 候选物化，未提交、未调用模型。

## 包里有什么

```text
skills/        r7-candidate 的提交内容（SKILL.md、scripts/、references/）
skillpkg/      同一内容的技能目录镜像
run-record.json  脚本清单、测试结果、release 级 result.json 审计结果、GitHub 链接核验
SUBMISSION.md  官方路演模板（好任务 / 好作品 / 好效果）
ROADSHOW.md    3 分钟口播稿
```

## 已核验

- `SKILL.md` description 单行；资源上限（≤50 文本文件、≤500 KB/文件）见 run-record。
- 单测：包内无 tests/
- release 级 `verify-result`（非 strict）：；`--strict` 会因样例刻意声明的「补充材料不可得」而退出 2，这是诚实边界路径的预期行为

- **缺 `GITHUB_URL.txt`**（题面附加 5 分；需推送公开仓后补入）

## 未核验 / 边界

- 没有在 Harbor 布局下端到端实跑（审计型技能依赖 Agent 产出 `result.json`，本地无模型）。
- 题面评分维度：见 task.md。
- 没有提交。
