# reading-95061011 奖金包

> **GitHub 公开链接**：https://github.com/ZcwDev/evidence-bound-revision/tree/45cb30616117884d2044f54e6f4d5832a858736d/prize-packs/reading-95061011（匿名 200，提交 45cb306，含 2026-12-08 晚全部修复）

对应赛题：多文档对比与综合 `challenge-95061011`，release `r7-candidate`，官方最高 73。12 月已用 2 次（72.67 最高），剩 3 次。

## 包里有什么

```text
skills/                   r7 提交内容（SKILL.md、multidoc_audit.py、scorecard）
input/                    r7 holdout 交付的 result.json 与 synthesis_report.md
output/                   audit.json + result.json + synthesis_report.md
trace.clean.jsonl         真实 agent 跑 audit 与状态篡改路径，49 事件
skillpkg/                 提交用技能目录（skills/multidoc-comparison-synthesis/）
run-record.json           命令、耗时、哈希、失败路径、未提交声明
ROADSHOW.md               3 分钟路演脚本与问答备料
```

## 复跑

```bash
cd prize-packs/reading-95061011
python3 -I skills/scripts/multidoc_audit.py audit --result input/result.json --strict > output/audit.json
```

## 已验证

- audit 0.11 秒，退出 0，0 错。
- 3 篇文档、56 个 primary 单元格、6 个缺席格；1 个可比子集、10 个不可比项；`pooling_decision: not_pooled`。
- 缺席格分两类：整篇缺席定位与作者陈述锚点（如 `paper_a_zhang2023.md#L6`）。
- 失败路径：status 从 partial 改 complete，退出 1，报 `DISHONEST_COMPLETE_STATUS`。
- 真实轨迹 49 事件；dry-run 退出 0，bundle 562,419 字节（`ed441f7a…`），3 个 expected outputs。

## 边界

- 源文档未随包；审计做自洽与缺席一致性检查。
- 只做多文档对比与审计，不替代单篇精读。
- 没有提交，等授权。

## 实用性说明（2026-12-08 按官方作品模板整理）

**解决什么问题**：Compare and synthesize multiple scientific documents onto a unified common-field comparison matrix with exact source_document_id and single-hash paragraph_id grounding (path.md#L4), whole-document absence locators for no

**怎么运行**（无模型、无网络，三条命令内）：
```sh
sh demo/run_demo.sh
```
本机结果：一键通过：示例被接受、篡改被拒绝；单次 0.06–0.196 秒。

**示例与失败路径**：`demo/run_demo.sh` 先让技能自带的校验器接受公开示例，再对一份故意改坏的副本做校验，必须拒绝。

**真实使用情况（如实）**：包内示例为合成公开样例；尚未收集课题组真实用户反馈。平台正式评测在隐藏案例上由 Agent 实际运行。

**边界**：见 `SKILL.md`「Boundaries」与 `SUBMISSION.md` 3.3。

**运行记录**：`run-record.json` → `practical_use_demo`（命令、退出码、耗时）；技能文件哈希在升级前后一致（`skill_files_untouched: true`），本次只增加了演示与说明文件。
**真实科研场景适配（2026-12-09，单调改进）**：文本输入增加编码兜底（UTF-8 优先、失败才试 GB18030/CP1252/Latin-1），中文机构导出的 GB18030 文件不再崩溃或读成乱码；对原本能处理的输入输出逐字节不变，回归：演示退出码与打补丁前一致。
