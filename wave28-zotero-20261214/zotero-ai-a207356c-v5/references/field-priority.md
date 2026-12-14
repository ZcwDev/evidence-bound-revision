# 字段优先级与冲突规则

补元数据时，同一字段可能来自多个来源。按下面的优先级取舍，并在 `sources` 里记下用了哪一份。

## 优先级（高 → 低）

1. **原文或出版商文件**：PDF 首页、出版商 RIS/BibTeX、DOI 冻结记录、本地保存的题录文件。
2. **库内已核对字段**：非空且与原文一致的值保持不动。
3. **库内已有但未核对字段**：能用来源确认就确认；不能确认时保留原值并记 `uncertain`.
4. **推断值**：从标题、文件名、年份推断的值，只能填空字段，必须标 `source: inferred`。

## 覆盖规则

- 高优先级可以覆盖低优先级，但要在 `change_records` 写 `before` / `after`。
- 低优先级永远不能覆盖非空的高优先级值。冲突时保留高优先级值，把另一份记进 `uncertainty`。
- 空字符串与 `null` 视为空，可以填。
- 作者列表按原文顺序；不要把「et al.」展开成虚构作者。

## update --priority 的三种档位

`zlib.py update` 用 `--priority` 表达来源档位，默认 `primary`：

| 档位 | 空字段 | 非空同值 | 非空不同值 |
|---|---|---|---|
| `primary` | 补 | `unchanged` | 覆盖，`conflicts[]` 记 `replaced` 旧值 |
| `secondary` | 补 | `unchanged` | 保留旧值，`skipped[]` + `conflicts[]` 记 `rejected` 新值 |
| `inferred` | 补 | `unchanged` | 保留旧值，`skipped[]` + `conflicts[]` 记 `rejected` 新值 |

输出字段 `applied` / `unchanged` / `skipped` / `conflicts`，`updated` 保留为 `applied` 的字段名列表以兼容旧调用。冲突不是错误：命令仍返回 `ok=true`，由调用方把 `conflicts` 写进 `uncertainty` 或 `change_records`。

## 常见字段

| 字段 | 首选来源 | 说明 |
|---|---|---|
| `title` | 原文首页 / RIS `TI` | 保留副标题；不擅自翻译 |
| `DOI` | 原文 / DOI 冻结记录 | 统一小写，去掉 `https://doi.org/` 前缀 |
| `date` | 原文 / RIS `PY` | 只取可靠年份；月份缺失就保留年份 |
| `publicationTitle` | 原文 / RIS `JO` | 期刊名变体按原文，不缩写 |
| `volume` / `issue` / `pages` | 原文 / RIS `VL` `IS` `SP` `EP` | 不确定就留空 |
| `abstractNote` | 原文摘要 | 不概括、不改写 |
| `url` | 原文或 DOI 解析地址 | 只在确定时填 |

## 去重判定

- 先按 DOI（归一化后）分组。
- 没有 DOI 时按「标题归一化 + 年份」分组：标题去掉标点、统一小写、压缩空白。
- 只有标题相似但年份不同、或作者完全不同，不自动合并，交给人判断并记录。
- 合并时保留字段最全的条目；重复条目的标签并集、子笔记和附件迁到 survivor，重复条目软删除。

## 只读与范围外

- 库标记只读：只读不写，输出里写 `readonly_policy`。
- 图片型专利、无文本层材料：属于范围外对照，不要 OCR 编造字段；在 `limits` 里说明。
