# review-16d4414d 奖金包

> **GitHub 公开链接**：https://github.com/ZcwDev/evidence-bound-revision/tree/45cb30616117884d2044f54e6f4d5832a858736d/prize-packs/review-16d4414d（匿名 200，提交 45cb306，含 2026-12-08 晚全部修复）

> 12 月 8 日 CR 后的冻结包见 [首批提交复核](../../SUBMIT_BATCH_20261208.md)。下文的 dry-run 数据描述历史本地演示包。

对应赛题：学术审查 `challenge-16d4414d`，release `r4-candidate`，官方最高 87.67，Law-8 盲评 48.8/50（+3.8）。12 月已用 2 次，剩 3 次。

## 包里有什么

```text
skills/                   r4 提交内容（SKILL.md、logic_review_audit.py、rubric_and_taxonomy.md）
input/                    示例手稿、argument_map、result、statistical_checks
output/                   交付 result.json + 四份审计 JSON
trace.clean.jsonl         真实 agent 跑四项审计与引文篡改路径，63 事件，trace validate 通过
skillpkg/                 提交用技能目录（skills/logic-argument-review/）
run-record.json           命令、耗时、哈希、失败路径、未提交声明
ROADSHOW.md               3 分钟路演脚本与问答备料
```

## 复跑

```bash
cd prize-packs/review-16d4414d
python3 -I skills/scripts/logic_review_audit.py inventory --root input --strict --output output/inventory.json
python3 -I skills/scripts/logic_review_audit.py verify-stats --checks input/statistical-checks.json --strict --output output/stats.json
python3 -I skills/scripts/logic_review_audit.py verify-review --review input/argument_map.json \
  --manuscript input/manuscript.txt --strict --output output/review-audit.json
python3 -I skills/scripts/logic_review_audit.py verify-result --result input/result.json \
  --manuscript input/manuscript.txt --root input --strict --output output/result-audit.json
```

## 已验证

- 四条命令 0.08–0.10 秒，`--strict` 全退出 0。
- argument_map 5 条 finding：1 fatal、2 major、1 minor、1 suggestion；交付 result 只列 3 条 major 及以上。
- 样本量守恒 180 = 52 + 76 + 52；引文、行号、五类缺陷都能对上。
- 失败路径：把 F-01 的 `proves` 改成 `shows`，退出 1，报 `fabricated_or_mismatched_quote`。
- 真实轨迹 63 事件；`submit --dry-run` 退出 0，bundle 338,404 字节（`d82d0240…`），5 个 expected outputs。

## 边界

- 输入是技能包自带的合成手稿（`is_example: true`），演示审稿逻辑，不是真实投稿。
- 领域判断仍要人；技能保证引文可核、统计可复算、结论与证据对齐。
- 没有提交，等授权。

## 实用性说明（2026-12-08 按官方作品模板整理）

**解决什么问题**：Audit scientific manuscripts for logical fallacies, causal overclaims, broken argument chains, cross-section contradictions, quantitative statistical inconsistencies, and unsupported claims with verbatim quotes, fine-gra

**怎么运行**（无模型、无网络，三条命令内）：
```sh
sh demo/run_demo.sh
```
本机结果：一键通过：示例被接受、篡改被拒绝；单次 0.055–0.181 秒。

**示例与失败路径**：`demo/run_demo.sh` 先让技能自带的校验器接受公开示例，再对一份故意改坏的副本做校验，必须拒绝。

**真实使用情况（如实）**：包内示例为合成公开样例；尚未收集课题组真实用户反馈。平台正式评测在隐藏案例上由 Agent 实际运行。

**边界**：见 `SKILL.md`「Boundaries」与 `SUBMISSION.md` 3.3。

**运行记录**：`run-record.json` → `practical_use_demo`（命令、退出码、耗时）；技能文件哈希在升级前后一致（`skill_files_untouched: true`），本次只增加了演示与说明文件。
**真实科研场景适配（2026-12-09，单调改进）**：文本输入增加编码兜底（UTF-8 优先、失败才试 GB18030/CP1252/Latin-1），中文机构导出的 GB18030 文件不再崩溃或读成乱码；对原本能处理的输入输出逐字节不变，回归：演示退出码与打补丁前一致。
**真实材料 Agent 实跑（2026-12-09，SciX run `44c2484d`，scix/dspro-high）**：输入为FFR 血运重建综述（PMC9689124）。6 条 finding（1 major / 3 minor / 2 suggestion），四条审计 strict 通过；因参考文献列表已删除而如实不判 citation_support（status=partial）。证据与产物：`actual-use/scix-run-44c2484d.json`。
