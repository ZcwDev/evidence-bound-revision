# reading-f4bca185 奖金包

> **GitHub 公开链接**：https://github.com/ZcwDev/evidence-bound-revision/tree/45cb30616117884d2044f54e6f4d5832a858736d/prize-packs/reading-f4bca185（匿名 200，提交 45cb306，含 2026-12-08 晚全部修复）

对应赛题：文献数据提取与标准化 `challenge-f4bca185`，release `r8-candidate`，官方最高 75.67。12 月已用 4 次，**只剩 1 次**。

## 包里有什么

```text
skills/                   r8 提交内容（SKILL.md、normalize.py、reading_audit.py、scorecard）
input/                    sample_input、rules、result、JMIR 摘录来源
output/                   cleaned.json + result.json
trace.clean.jsonl         真实 agent 跑四条命令与引文篡改路径，39 事件
skillpkg/                 提交用技能目录（skills/sourced-measurement-normalization/）
run-record.json           命令、耗时、哈希、失败路径、未提交声明
ROADSHOW.md               3 分钟路演脚本与问答备料
```

## 复跑

```bash
cd prize-packs/reading-f4bca185
python3 -I skills/normalize.py input/sample_input.json output/cleaned.json \
  --rules input/sample_rules.json
python3 -I skills/scripts/reading_audit.py verify-citations --result input/sample_result.json \
  --sources-dir input/sources
python3 -I skills/scripts/reading_audit.py check-conflicts --claims input/sample_result.json
python3 -I skills/scripts/reading_audit.py verify-result --result input/sample_result.json
```

## 已验证

- 四条 0.07–0.08 秒，0 错。
- 3 条输入：2 条归一（66.7% → 0.667、41.2% → 0.412），1 条 `NR` 进 issues。
- 3 条引文、2 条 claim 全部核过；12 类引文缺陷计数全 0。
- result `partial`，两条理由：`non_empty_issues(1)` 与 `uncertainty[0]:declared_missing_value`。
- 失败路径：引文改两个字符，退出 1，报 `fabricated_quote`。
- 真实轨迹 39 事件；dry-run 退出 0，bundle 277,632 字节（`9ef1c9d2…`），2 个 expected outputs。

## 边界

- 示例来源是技能包自带的 JMIR 摘录。
- audit 结果在 trace 里，未单独落盘。
- 该题 12 月只剩 1 次，建议只用于路演。

## 实用性说明（2026-12-08 按官方作品模板整理）

**解决什么问题**：Deep scientific literature reading, structured multi-level synthesis, and exact decimal measurement cleaning with locator-grounded citations, cross-paper contradiction resolution, and contract-friendly deterministic audi

**怎么运行**（无模型、无网络，三条命令内）：
```sh
sh demo/run_demo.sh
```
本机结果：一键通过：示例被接受、篡改被拒绝；单次 0.055–0.183 秒。

**示例与失败路径**：`demo/run_demo.sh` 先让技能自带的校验器接受公开示例，再对一份故意改坏的副本做校验，必须拒绝。

**真实使用情况（如实）**：包内示例为合成公开样例；尚未收集课题组真实用户反馈。平台正式评测在隐藏案例上由 Agent 实际运行。

**边界**：见 `SKILL.md`「Boundaries」与 `SUBMISSION.md` 3.3。

**运行记录**：`run-record.json` → `practical_use_demo`（命令、退出码、耗时）；技能文件哈希在升级前后一致（`skill_files_untouched: true`），本次只增加了演示与说明文件。
**真实科研场景适配（2026-12-09，单调改进）**：文本输入增加编码兜底（UTF-8 优先、失败才试 GB18030/CP1252/Latin-1），中文机构导出的 GB18030 文件不再崩溃或读成乱码；对原本能处理的输入输出逐字节不变，回归：演示退出码与打补丁前一致。
**真实材料 Agent 实跑（2026-12-09，SciX run `77eca2f2`，scix/dspro-high）**：输入为HIV 风险机器预测论文（PMC9815547）。抽取 14 条带行号与逐字引文的数据记录；因随包 rules.json 只覆盖 sensitivity/recall/precision/f1 而诚实不换算（status=partial）——暴露随包规则过窄的真实场景缺口。证据与产物：`actual-use/scix-run-77eca2f2.json`。

**真实材料 Agent 实跑 + 多领域规则（2026-12-09，SciX run `b5d336c4`）**：同一篇 HIV-ML 论文使用 `references/rules_multidomain.json` 后 13 条记录标准化 11 条（此前 0 条），2 条因无精确值/无规则诚实拒绝；三项审计通过；随包样例输出与改动前逐字节一致。证据：`actual-use/scix-run-b5d336c4.json`。
