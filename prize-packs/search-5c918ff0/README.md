# search-5c918ff0 奖金包

> **GitHub 公开链接**：https://github.com/ZcwDev/evidence-bound-revision/tree/45cb30616117884d2044f54e6f4d5832a858736d/prize-packs/search-5c918ff0（匿名 200，提交 45cb306，含 2026-12-08 晚全部修复）

对应赛题：多数据库联合检索 `challenge-5c918ff0`，release `r3-candidate`，官方最高 78。12 月已用 2 次（75.33、?），剩 3 次。

## 包里有什么

```text
skills/                   r3 提交内容（SKILL.md、multidb_audit.py、db_syntax_and_mapping.md）
input/                    sample_queries、sample_raw_records、sample_result
output/                   audit-queries、dedup、merged、verify-result + result.json
trace.clean.jsonl         真实 agent 跑三条命令与 PRISMA 篡改路径，43 事件
skillpkg/                 提交用技能目录（skills/multi-database-federated-search/）
run-record.json           命令、耗时、哈希、失败路径、未提交声明
ROADSHOW.md               3 分钟路演脚本与问答备料
```

## 复跑

```bash
cd prize-packs/search-5c918ff0
python3 -I skills/scripts/multidb_audit.py audit-queries --queries input/sample_queries.json \
  --strict > output/audit-queries.json
python3 -I skills/scripts/multidb_audit.py dedup --input input/sample_raw_records.json \
  --output output/merged.json --cutoff 2025-12-31 --strict > output/dedup.json
python3 -I skills/scripts/multidb_audit.py verify-result --result input/sample_result.json \
  --queries input/sample_queries.json --strict > output/verify-result.json
```

## 已验证

- 三条 0.10–0.11 秒，全退出 0。
- 5 个库、5 条查询、7 个概念全部对齐，`missing_by_db` 为空。
- 5 条记录去重 2 条、剩 3 条，PRISMA `conserved: true`；IEEE 无权限记 `null`。
- 4 个字段冲突全部保留，1 条进模糊仲裁队列。
- 失败路径：`total_retrieved` 5→6，退出 1，报 `PRISMA_DB_SUM_MISMATCH` 与 `PRISMA_CONSERVATION_MISMATCH`。
- 真实轨迹 43 事件；dry-run 退出 0，bundle 362,900 字节（`ddeb7734…`），5 个 expected outputs。

## 边界

- 示例记录是合成数据；查询计划覆盖 5 库，原始记录里另出现 crossref/openalex，属样例设计。
- 只审查询式与已抓回记录，不代替数据库执行。
- 没有提交，等授权。

## 实用性说明（2026-12-08 按官方作品模板整理）

**解决什么问题**：Facet-by-facet 1:1 concept-parity cross-database query translation (PubMed, WoS, Scopus, IEEE Xplore, arXiv, Crossref, OpenAlex, Semantic Scholar, EuropePMC), recall-safe plural/wildcard discipline, canonical deduplicati

**怎么运行**（无模型、无网络，三条命令内）：
```sh
sh demo/run_demo.sh
```
本机结果：一键通过：示例被接受、篡改被拒绝；单次 0.056–0.203 秒。

**示例与失败路径**：`demo/run_demo.sh` 先让技能自带的校验器接受公开示例，再对一份故意改坏的副本做校验，必须拒绝。

**真实使用情况（如实）**：包内示例为合成公开样例；尚未收集课题组真实用户反馈。平台正式评测在隐藏案例上由 Agent 实际运行。

**边界**：见 `SKILL.md`「Boundaries」与 `SUBMISSION.md` 3.3。

**运行记录**：`run-record.json` → `practical_use_demo`（命令、退出码、耗时）；技能文件哈希在升级前后一致（`skill_files_untouched: true`），本次只增加了演示与说明文件。
**真实科研场景适配（2026-12-09，单调改进）**：文本输入增加编码兜底（UTF-8 优先、失败才试 GB18030/CP1252/Latin-1），中文机构导出的 GB18030 文件不再崩溃或读成乱码；对原本能处理的输入输出逐字节不变，回归：演示退出码与打补丁前一致。
**真实材料 Agent 实跑（2026-12-09，SciX run `14a0e5cd`，scix/dspro-high）**：输入为12 条真实锂电题录。单库快照如实声明 roster；0 重复，PRISMA 12−0=12；三审计 strict 通过。证据与产物：`actual-use/scix-run-14a0e5cd.json`。

**真实多库 Agent 实跑（2026-12-09，SciX run `9ad8643c`）**：输入为真实多库快照（Europe PMC 10 + Crossref 16 + arXiv 5；OpenAlex 429 / Scopus 403 如实记 null）。31→25：6 对跨库重复按 DOI 精确合并，12 条元数据冲突（期刊缩写 vs 全称、作者缩写 vs 全名）保留在 conflicts，1 对标题相似但 DOI 不同的记录进入仲裁队列未合并；PRISMA 31−6=25 守恒；三审计 strict 通过，我方独立重跑 verify-result 通过。证据：`actual-use/scix-run-9ad8643c.json`。
