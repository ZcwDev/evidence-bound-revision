# 作品提交｜张成威-library-literature-auto-classify

> 按官方「作品提交模板」填写，由脚本从包内事实生成（`audit/write_submissions.py`，2026-12-08）。AttemptID：12 月赛未提交本版本。

## 作品介绍

- 作品名称：literature-auto-classify
- 一句话介绍：Content-grounded scientific literature and research-artifact auto-classification with hierarchical taxonomy, controlled multi-label tags, confidence calibration, interdisciplinary disambiguation, SHA-256 deduplication, v
- 所属领域：library `666fefb0`
- 作者：张成威（Playground `zcw`）
- 作品版本：r5-candidate
- 作品链接：待补 GITHUB_URL.txt

# 第一部分｜Must Have

## 一、好任务

### 1.1 解决什么问题？

见题面 task.md。

### 1.2 具体任务是什么？

平台在隐藏案例上运行本 Skill：输入 `/input/case.json` 与材料，输出符合案例 `output_contract` 的 `result.json` 与可编辑交付物。调用入口：

```sh
python3 /skills/weekly-skill/scripts/classify_audit.py inventory
python3 /skills/weekly-skill/scripts/classify_audit.py verification-summary
python3 /skills/weekly-skill/scripts/classify_audit.py verify-classification
python3 /skills/weekly-skill/scripts/classify_audit.py verify-result
```

预期结果与判断标准即题面评分维度：见 task.md。

## 二、好作品

### 2.1 实际做出了什么？

`SKILL.md`（literature-auto-classify）与 `scripts/`：classify_audit.py。运行要求以 SKILL.md 为准（Python 3.9+ 标准库优先）。

### 2.2 有什么好方法？

见 `SKILL.md` 正文。共同原则：Agent 先读真实输入；确定性脚本复核 `result.json` 的契约字段、来源哈希与诚实状态；不合格即报错，不静默放行。

## 三、好效果

### 3.1 效果怎么样？

- 本地实测记录（`run-record.json`）：{"seconds": {"inventory": 0.1, "classification": 0.09, "result": 0.09}, "files": 5, "duplicate_groups": 1, "version_candidates": 1, "assigned": 5, "needs_review": 1, "errors": 0}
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
**真实材料 Agent 实跑（2026-12-09，SciX run `5dd11ada`，scix/dspro-high）**：输入为两篇真实 OA 论文 + 一条实验记录。按 taxonomy 分类；识别出文件名启发式的"版本族"是误报并拒绝合并；verify-result strict 通过。证据与产物：`actual-use/scix-run-5dd11ada.json`。
