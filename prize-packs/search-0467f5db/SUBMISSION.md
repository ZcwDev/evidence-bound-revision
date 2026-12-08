# 作品提交｜张成威-search-reference-set-coverage

> 按官方「作品提交模板」填写，由脚本从包内事实生成（`audit/write_submissions.py`，2026-12-08）。AttemptID：12 月赛未提交本版本。

## 作品介绍

- 作品名称：reference-set-coverage
- 一句话介绍：Audit scientific literature retrieval coverage, cross-identifier deduplication, PRISMA screening flow, omission attribution with verbatim evidence, source tiering, targeted supplemental search gains, and final result int
- 所属领域：search `0467f5db`
- 作者：张成威（Playground `zcw`）
- 作品版本：r11-candidate
- 作品链接：待补 GITHUB_URL.txt

# 第一部分｜Must Have

## 一、好任务

### 1.1 解决什么问题？

见题面 task.md。

### 1.2 具体任务是什么？

平台在隐藏案例上运行本 Skill：输入 `/input/case.json` 与材料，输出符合案例 `output_contract` 的 `result.json` 与可编辑交付物。调用入口：

```sh
python3 /skills/weekly-skill/scripts/search_audit.py dedup-records
python3 /skills/weekly-skill/scripts/search_audit.py verify-coverage
python3 /skills/weekly-skill/scripts/search_audit.py verify-result
```

预期结果与判断标准即题面评分维度：见 task.md。

## 二、好作品

### 2.1 实际做出了什么？

`SKILL.md`（reference-set-coverage）与 `scripts/`：search_audit.py。运行要求以 SKILL.md 为准（Python 3.9+ 标准库优先）。

### 2.2 有什么好方法？

见 `SKILL.md` 正文。共同原则：Agent 先读真实输入；确定性脚本复核 `result.json` 的契约字段、来源哈希与诚实状态；不合格即报错，不静默放行。

## 三、好效果

### 3.1 效果怎么样？

- 本地实测记录（`run-record.json`）：{"seconds": {"dedup": 0.09, "coverage": 0.05, "batch": 0.03, "verify_coverage": 0.1, "verify_result": 0.09}, "dedup": {"input": 3, "unique": 2, "duplicates_removed": 1, "metadata_conflicts": 3}, "coverage": {"baseline": "1/2", "supplement": "1/2", "combined": "2/2"}, "prisma": "3 -> 1 -> 2 -> 0 -> 2", "tiers": "Green 1 / Yellow 1 / Red 0", "errors": 0}
- **与不加 Skill 的对照**：未做。平台在隐藏案例上生成；本地无模型调用。

### 3.2 亮点是什么？

以 `SKILL.md` 所述方法与 `run-record.json` 的实测为准；本文件不额外声明未实测的收益。

### 3.3 遗憾是什么？

- 本包未在本地端到端用模型实跑（依赖 Agent 产出）；公开样例与失败路径以 `demo/` / `example/` 为准。
- GitHub 公开链接：缺失或未核验。

# 第二部分｜Nice to Have

## 四、行业研究与见贤思齐

见 `checks/excellent-work-readiness-20261208/feishu-reviews/12月赛57题-周赛点评对照.md` 中本题的周赛点评。

## 五、开发心得与失败尝试

见 release 目录下的迭代记录与 `RSI记录.md`。

## 六、真实用户反馈

暂无。
