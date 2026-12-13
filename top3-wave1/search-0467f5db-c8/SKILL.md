---
name: reference-set-coverage
description: Audit a frozen independent literature reference set against declared searches, verify cumulative coverage, and attribute each missed record with local evidence.
---

# 检索覆盖与遗漏审计

先读 `/input/case.json` 和 `/input/task.md`。对于声明了本地日志、快照和四件交付的工单，立即执行下方命令。执行后会保全原始范围规则、查询条件和未知计数，并在工作目录生成待填的参考表。此步骤只读任务和日志声明。

```sh
python3 /skills/weekly-skill/local_audit.py start
```

1. 依工单只读独立的范围原件和身份原件。PDF 用实际指定页和各作品首页。按原件顺序填写 `/app/work/references.tsv`。证据写作 `input 内相对路径#页/段/行或指针`。`authors` 可留空，填写时用英文分号连接原件首页的完整姓名，以便记录书目署名差异。工单要求明确排除项时，填一行 `disposition=excluded`，保留标题、范围出处和原因，留空 ID 和 DOI。同 DOI 的独立登记保留首个参考 ID，待核 DOI 留空并注明原因和原件位置。案例明示可用其他身份规则时，先完成工单规定的有据身份裁决。
2. 直接执行下方命令。程序读取已声明的 DataCite、Crossref、OpenAlex、JATS 原始文件，冻结表中证据，逐项计算查询、覆盖和归因。参考表外的原始记录保留在原始行计数。只在工单授权时追加 `--compare-snapshot FROM=TO`、`--compare-source SOURCE` 或 `--unavailable SOURCE:FIELD`。要求后续快照探针且同源已执行事件明确只使用一个后续快照时，直接复用该快照。
   ```sh
   python3 /skills/weekly-skill/local_audit.py finish
   ```
3. 核对 `/app/output` 四件及原文件定位。用实际原件补充范围排除说明，检查漏检行的导入状态、字段命中与年份条件。能通过单项探针恢复时，保留该探针的命中行。多项联合探针保留独立结果；更小改动缺观测时注明条件仍未完全裁清。按相同原始相对路径和行位置识别重取，再按已核实 DOI 比较跨行或跨库别名。完成后按工单从异目录复核回放与 `result.json`。
4. 输入格式不属于上述契约、原件需要结构化筛选或须裁决复杂身份时，按[结构化范围或通用审计](references/structured-workflows.md)选择对应入口。保留已落盘的诚实阶段结果；遇到读取失败时说明中断的位置和待查材料。覆盖仅限本工单实际观测。

阅读 [README.md](README.md) 的离线入口说明和示例。
