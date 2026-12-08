# search-0467f5db 奖金包

> **GitHub 公开链接**：https://github.com/ZcwDev/evidence-bound-revision/tree/45cb30616117884d2044f54e6f4d5832a858736d/prize-packs/search-0467f5db（匿名 200，提交 45cb306，含 2026-12-08 晚全部修复）

> 12 月 8 日 CR 后的冻结包见 [首批提交复核](../../SUBMIT_BATCH_20261208.md)。下文的 dry-run 数据描述历史本地演示包。

对应赛题：专利与技术文献检索 `challenge-0467f5db`，release `r11-candidate`，官方最高 79。12 月已用 2 次（79、?），剩 3 次。

## 包里有什么

```text
skills/                   r11 提交内容（SKILL.md、search_audit.py、coverage.py、batch_identity.py）
input/                    记录、覆盖率、批次、计划、结果五份样例
output/                   dedup/coverage/batch/verify-coverage/verify-result + result.json
trace.clean.jsonl         真实 agent 跑五条命令与状态篡改路径，56 事件
skillpkg/                 提交用技能目录（skills/reference-set-coverage/）
run-record.json           命令、耗时、哈希、失败路径、未提交声明
ROADSHOW.md               3 分钟路演脚本与问答备料
```

## 复跑

```bash
cd prize-packs/search-0467f5db
python3 -I skills/scripts/search_audit.py dedup-records --records input/sample_records.json --output output/dedup.json
python3 skills/coverage.py input/sample_coverage_input.json output/coverage.json --strict
python3 skills/batch_identity.py input/sample_batch_input.json output/batch.json --strict
python3 -I skills/scripts/search_audit.py verify-coverage --plan input/sample_plan.json \
  --results input/sample_results.json --strict > output/verify-coverage.json
python3 -I skills/scripts/search_audit.py verify-result --result input/sample_result.json \
  --strict > output/verify-result.json
```

## 已验证

- 五条命令 0.03–0.10 秒，全退出 0。
- 3 条记录→2 条唯一、1 条重复；3 个元数据冲突各自带 canonical 值与 tie-break。
- PRISMA 3→1→2→0→2；来源分级 Green 1 / Yellow 1 / Red 0。
- 覆盖率：基线 1/2、补检 1/2、合并 2/2。
- 失败路径：`status` 从 partial 改成 complete，退出 1，报 `partial_status_required`。
- 真实轨迹 56 事件；dry-run 退出 0，bundle 434,702 字节（`12e44321…`），6 个 expected outputs。

## 边界

- 示例记录是合成数据，用于演示对账逻辑。
- 只审已抓回记录与查询日志，不代替数据库检索。
- 没有提交，等授权。

## 实用性说明（2026-12-08 按官方作品模板整理）

**解决什么问题**：Audit scientific literature retrieval coverage, cross-identifier deduplication, PRISMA screening flow, omission attribution with verbatim evidence, source tiering, targeted supplemental search gains, and final result int

**怎么运行**（无模型、无网络，三条命令内）：
```sh
sh demo/run_demo.sh
```
本机结果：一键通过：示例被接受、篡改被拒绝；单次 0.048–0.164 秒。

**示例与失败路径**：`demo/run_demo.sh` 先让技能自带的校验器接受公开示例，再对一份故意改坏的副本做校验，必须拒绝。

**真实使用情况（如实）**：包内示例为合成公开样例；尚未收集课题组真实用户反馈。平台正式评测在隐藏案例上由 Agent 实际运行。

**边界**：见 `SKILL.md`「Boundaries」与 `SUBMISSION.md` 3.3。

**运行记录**：`run-record.json` → `practical_use_demo`（命令、退出码、耗时）；技能文件哈希在升级前后一致（`skill_files_untouched: true`），本次只增加了演示与说明文件。
**真实科研场景适配（2026-12-09，单调改进）**：文本输入增加编码兜底（UTF-8 优先、失败才试 GB18030/CP1252/Latin-1），中文机构导出的 GB18030 文件不再崩溃或读成乱码；对原本能处理的输入输出逐字节不变，回归：演示退出码与打补丁前一致。
