# library-666fefb0 奖金包

> **GitHub 公开链接**：https://github.com/ZcwDev/evidence-bound-revision/tree/45cb30616117884d2044f54e6f4d5832a858736d/prize-packs/library-666fefb0（匿名 200，提交 45cb306，含 2026-12-08 晚全部修复）

对应赛题：文献与资料自动分类 `challenge-666fefb0`，release `r5-candidate`，官方最高 68。12 月已用 2 次（68、?），剩 3 次。

## 包里有什么

```text
skills/                   r5 提交内容（SKILL.md、classify_audit.py、scorecard）
input/                    语料 5 文件、taxonomy、assignments、result
output/                   inventory、classification、result-audit + result.json
trace.clean.jsonl         真实 agent 跑三条命令与证据篡改路径，44 事件
skillpkg/                 提交用技能目录（skills/literature-auto-classify/）
run-record.json           命令、耗时、哈希、失败路径、未提交声明
ROADSHOW.md               3 分钟路演脚本与问答备料
```

## 复跑

```bash
cd prize-packs/library-666fefb0
python3 -I skills/scripts/classify_audit.py inventory --root input/corpus \
  --output output/inventory.json --strict
python3 -I skills/scripts/classify_audit.py verify-classification --taxonomy input/taxonomy.json \
  --assignments input/assignments.json --root input/corpus --min-confidence 0.7 \
  --output output/classification.json --strict
python3 -I skills/scripts/classify_audit.py verify-result --result input/result.json \
  --root input/corpus --output output/result-audit.json --strict
```

## 已验证

- 三条 0.09–0.10 秒，0 错。
- 盘点 5 文件、1 组精确重复（398 字节同 SHA）、1 个版本族（raman，2 个不同 hash）。
- 分类 5/5 分配、1 个 `needs_review`、0 错。
- result 门禁 `partial`，2 个 partial 触发项。
- 失败路径：证据逐字引文改两个字符，退出 1，报 `unverified_evidence_quote`。
- 真实轨迹 44 事件；dry-run 退出 0，bundle 396,252 字节（`35d54caa…`），4 个 expected outputs。

## 边界

- 示例语料是技能包自带的合成材料（synthetic-demo-002）。
- 不做单篇精读或文献发现。
- 没有提交，等授权。

## 实用性说明（2026-12-08 按官方作品模板整理）

**解决什么问题**：Content-grounded scientific literature and research-artifact auto-classification with hierarchical taxonomy, controlled multi-label tags, confidence calibration, interdisciplinary disambiguation, SHA-256 deduplication, v

**怎么运行**（无模型、无网络，三条命令内）：
```sh
sh demo/run_demo.sh
```
本机结果：一键通过：示例被接受、篡改被拒绝；单次 0.063–0.202 秒。

**示例与失败路径**：`demo/run_demo.sh` 先让技能自带的校验器接受公开示例，再对一份故意改坏的副本做校验，必须拒绝。

**真实使用情况（如实）**：包内示例为合成公开样例；尚未收集课题组真实用户反馈。平台正式评测在隐藏案例上由 Agent 实际运行。

**边界**：见 `SKILL.md`「Boundaries」与 `SUBMISSION.md` 3.3。

**运行记录**：`run-record.json` → `practical_use_demo`（命令、退出码、耗时）；技能文件哈希在升级前后一致（`skill_files_untouched: true`），本次只增加了演示与说明文件。
**真实科研场景适配（2026-12-09，单调改进）**：文本输入增加编码兜底（UTF-8 优先、失败才试 GB18030/CP1252/Latin-1），中文机构导出的 GB18030 文件不再崩溃或读成乱码；对原本能处理的输入输出逐字节不变，回归：演示退出码与打补丁前一致。
**真实材料 Agent 实跑（2026-12-09，SciX run `5dd11ada`，scix/dspro-high）**：输入为两篇真实 OA 论文 + 一条实验记录。按 taxonomy 分类；识别出文件名启发式的"版本族"是误报并拒绝合并；verify-result strict 通过。证据与产物：`actual-use/scix-run-5dd11ada.json`。
