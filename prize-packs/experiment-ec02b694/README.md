# experiment-challenge-ec02b694 奖金包

对应赛题：`实验参数优化建议：实验方案设计：提出方案，也说明依据和风险` `challenge-ec02b694`，release `r2-candidate`。本包由 `checks/excellent-work-readiness-20261208/audit/pack_from_release.py` 从 release 候选物化，未提交、未调用模型。

## 包里有什么

```text
skills/        r2-candidate 的提交内容（SKILL.md、scripts/、references/）
skillpkg/      同一内容的技能目录镜像
run-record.json  脚本清单、测试结果、release 级 result.json 审计结果、GitHub 链接核验
SUBMISSION.md  官方路演模板（好任务 / 好作品 / 好效果）
ROADSHOW.md    3 分钟口播稿
```

## 已核验

- `SKILL.md` description 单行；资源上限（≤50 文本文件、≤500 KB/文件）见 run-record。
- 单测：包内无 tests/
- release 级 `verify-result --strict`：未核验
- **缺 `GITHUB_URL.txt`**（题面附加 5 分；需推送公开仓后补入）

## 未核验 / 边界

- 没有在 Harbor 布局下端到端实跑（审计型技能依赖 Agent 产出 `result.json`，本地无模型）。
- 题面评分维度：实际效果 40 分；使用增益 25 分；创新增益 15 分；可靠体验 10 分；生态贡献 10 分。
- 没有提交。
