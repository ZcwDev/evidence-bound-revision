# search-bace1c46 奖金包

> **GitHub 公开链接**：https://github.com/ZcwDev/evidence-bound-revision/tree/45cb30616117884d2044f54e6f4d5832a858736d/prize-packs/search-bace1c46（匿名 200，提交 45cb306，含 2026-12-08 晚全部修复）

对应赛题：文献研究质量评价 `challenge-bace1c46`，release `r3-candidate`，官方最高 79。12 月已用 2 次（79、72.33），剩 3 次。

## 包里有什么

```text
skills/                   r3 提交内容（SKILL.md、quality_audit.py、appraisal_frameworks.md）
input/                    case.json + 五篇论文（RCT/队列/诊断/系统综述/摘要）
output/                   audit.json、grade、五份 route、result.json
trace.clean.jsonl         真实 agent 跑 route/grade/audit 与结论篡改路径，34 事件
skillpkg/                 提交用技能目录（skills/literature-research-quality-appraisal/）
run-record.json           命令、耗时、哈希、失败路径、未提交声明
ROADSHOW.md               3 分钟路演脚本与问答备料
```

## 复跑

```bash
cd prize-packs/search-bace1c46
python3 -I skills/scripts/quality_audit.py route --design rct > output/route-rct.json
python3 -I skills/scripts/quality_audit.py grade --design rct --framework RoB2 \
  --downgrades 1 --upgrades 0 > output/grade-rct.json
python3 -I skills/scripts/quality_audit.py audit input/result.json --input-case input/case.json \
  --source-text input/paper_a_rct.md --source-text input/paper_b_cohort.md \
  --source-text input/paper_c_diagnostic.md --source-text input/paper_d_review.md \
  --source-text input/paper_e_abstract.md --strict > output/audit.json
```

## 已验证

- route 0.11 秒：RoB 2 + CONSORT，5 个必需域。
- grade：High 降 1 级 → Moderate。
- audit 0.12 秒：5 篇记录、5 个源文件映射、0 错 0 警告。
- 失败路径：A 篇 `overall_risk` 从 high 改 low，退出 1，报 `overall_aggregation_mismatch`。
- 真实轨迹 34 事件；dry-run 退出 0，bundle 353,430 字节（`2dadc7d3…`），8 个 expected outputs。

## 边界

- 五篇论文来自 holdout，用于演示逐篇隔离与框架路由，不是真实投稿。
- 只做方法学评价，不做翻译或文献发现。
- 没有提交，等授权。

## 实用性说明（2026-12-08 按官方作品模板整理）

**解决什么问题**：Evidence-anchored critical appraisal that routes each study to RoB 2, ROBINS-I, AMSTAR 2, QUADAS-2 dual RoB/applicability, or SYRCLE; enforces required domain coverage, per-paper source isolation, native output_contract 

**怎么运行**（无模型、无网络，三条命令内）：
```sh
sh demo/run_demo.sh
```
本机结果：一键通过：示例被接受、篡改被拒绝；单次 0.075–0.226 秒。

**示例与失败路径**：`demo/run_demo.sh` 先让技能自带的校验器接受公开示例，再对一份故意改坏的副本做校验，必须拒绝。

**真实使用情况（如实）**：包内示例为合成公开样例；尚未收集课题组真实用户反馈。平台正式评测在隐藏案例上由 Agent 实际运行。

**边界**：见 `SKILL.md`「Boundaries」与 `SUBMISSION.md` 3.3。

**运行记录**：`run-record.json` → `practical_use_demo`（命令、退出码、耗时）；技能文件哈希在升级前后一致（`skill_files_untouched: true`），本次只增加了演示与说明文件。
**真实科研场景适配（2026-12-09，单调改进）**：文本输入增加编码兜底（UTF-8 优先、失败才试 GB18030/CP1252/Latin-1），中文机构导出的 GB18030 文件不再崩溃或读成乱码；对原本能处理的输入输出逐字节不变，回归：演示退出码与打补丁前一致。
**真实材料 Agent 实跑（2026-12-09，SciX run `35847b2b`，scix/dspro-high）**：输入为10 条真实 Europe PMC 题录（FFR 主题）。9/10 路由到设计专属评价工具，1 条 unknown；仅题录无法评 GRADE → 诚实 grade=null、not_pooled。证据与产物：`actual-use/scix-run-35847b2b.json`。
