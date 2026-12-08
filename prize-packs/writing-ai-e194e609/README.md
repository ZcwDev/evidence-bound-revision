# writing-ai-e194e609 奖金包

> **GitHub 公开链接**：https://github.com/ZcwDev/evidence-bound-revision/tree/45cb30616117884d2044f54e6f4d5832a858736d/prize-packs/writing-ai-e194e609（匿名 200，提交 45cb306，含 2026-12-08 晚全部修复）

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

## 实用性说明（2026-12-08 按官方作品模板整理）

**解决什么问题**：Use when rewriting designated passages of a scientific or academic manuscript to eliminate AI writing traces while strictly preserving technical facts, numbers, citations, research status, hedging, and editing boundaries

**怎么运行**（无模型、无网络，三条命令内）：
```sh
sh demo/run_demo.sh
```
本机结果：一键通过：示例被接受、篡改被拒绝；单次 0.06–0.096 秒。

**示例与失败路径**：`demo/run_demo.sh` 先让技能自带的校验器接受公开示例，再对一份故意改坏的副本做校验，必须拒绝。

**真实使用情况（如实）**：包内示例为合成公开样例；尚未收集课题组真实用户反馈。平台正式评测在隐藏案例上由 Agent 实际运行。

**边界**：见 `SKILL.md`「Boundaries」与 `SUBMISSION.md` 3.3。

**运行记录**：`run-record.json` → `practical_use_demo`（命令、退出码、耗时）；技能文件哈希在升级前后一致（`skill_files_untouched: true`），本次只增加了演示与说明文件。
**真实科研场景适配（2026-12-09，单调改进）**：文本输入增加编码兜底（UTF-8 优先、失败才试 GB18030/CP1252/Latin-1），中文机构导出的 GB18030 文件不再崩溃或读成乱码；对原本能处理的输入输出逐字节不变，回归：演示退出码与打补丁前一致。
