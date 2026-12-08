# search-challenge-2dd1f64c 奖金包

> **GitHub 公开链接**：https://github.com/ZcwDev/evidence-bound-revision/tree/45cb30616117884d2044f54e6f4d5832a858736d/prize-packs/search-2dd1f64c（匿名 200，提交 45cb306，含 2026-12-08 晚全部修复）

对应赛题：`文献筛选与智能排序：科研检索：找到文献，也保留筛选依据` `challenge-2dd1f64c`，release `r3-candidate`。本包由 `checks/excellent-work-readiness-20261208/audit/pack_from_release.py` 从 release 候选物化，未提交、未调用模型。

## 包里有什么

```text
skills/        r3-candidate 的提交内容（SKILL.md、scripts/、references/）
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

## 实用性说明（2026-12-08 按官方作品模板整理）

**解决什么问题**：PICO-traceable literature screening, deduplication/conflict arbitration, study-design-calibrated multi-criteria ranking with LOCO rank-reversal diagnosis, and native-contract-first Harbor packaging.

**怎么运行**（无模型、无网络，三条命令内）：
```sh
sh demo/run_demo.sh
```
本机结果：冒烟：包内无公开示例结果，只验证入口可加载；单次 0.067–0.067 秒。

**示例与失败路径**：`demo/run_demo.sh` 先让技能自带的校验器接受公开示例，再对一份故意改坏的副本做校验，必须拒绝。注意：当前校验器对示例的三种篡改都未拒绝，说明这道题的自检只查契约字段、不查内容一致性——这是已知的实用性缺口。

**真实使用情况（如实）**：包内示例为合成公开样例；尚未收集课题组真实用户反馈。平台正式评测在隐藏案例上由 Agent 实际运行。

**边界**：见 `SKILL.md`「Boundaries」与 `SUBMISSION.md` 3.3。

**运行记录**：`run-record.json` → `practical_use_demo`（命令、退出码、耗时）；技能文件哈希在升级前后一致（`skill_files_untouched: true`），本次只增加了演示与说明文件。
**真实科研场景适配（2026-12-09，单调改进）**：文本输入增加编码兜底（UTF-8 优先、失败才试 GB18030/CP1252/Latin-1），中文机构导出的 GB18030 文件不再崩溃或读成乱码；对原本能处理的输入输出逐字节不变，回归：演示退出码与打补丁前一致。
**真实材料 Agent 实跑（2026-12-09，SciX run `ac32cbc0`，scix/dspro-high）**：输入为12 条真实 ML 预测题录。纳入 9 / 排除 1 / 待全文 2，12/12 守恒；三门禁 strict 通过。证据与产物：`actual-use/scix-run-ac32cbc0.json`。
