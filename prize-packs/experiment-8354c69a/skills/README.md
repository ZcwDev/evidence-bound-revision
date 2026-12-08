# 实验结果解释与异常分析（R7）

`SKILL.md` 定义通用实验结果解释与异常定位规程（六要素溯源、多工作表/原始曲线/方法脚本对账、逐记录隔离、趋势与异常证据链、配对/非配对交叉验证分离、CV 泄漏敏感性、最小二乘取证、预算约束后续实验方案），并在 R7 中合并 R5 与 R6 的强项：保留 R5 的 CV 泄漏敏感性分析与原因排序结构，移植 R6 的工作簿数值对账、`pass_fail_check` 复核门禁与弯曲强度阈值歧义标注；同时修正 rank/severity 倒挂，交付 JSON 不暴露任何内部 CLI 或脚本调用。

## 目录结构

- `SKILL.md`：高信号精简主规程（50 行，覆盖五阶段实验解释与审计规范）。
- `scripts/experiment_audit.py`：零依赖 Python 3.9+ 标准库审计工具，提供 `xlsx-manifest`、`reconcile-endpoints`、`paired-cv` 与 `verify-result` 四个子命令；`verify-result` 默认 `exit 0` 并输出结构化 `errors`/`warnings`，`--strict` 仅在本地测试中返回 `exit 2`。
- `control_audit.py`：独立对照组稳健 MAD 筛查脚本（与 R4/R5/R6 逐字节一致）。
- `least_squares_call.py`：NumPy `linalg.lstsq` 调用取证封装（与 R4/R5/R6 逐字节一致）。
- `references/scorecard.md`：R7 交付前自查清单与复核评分卡。
- `example/`：自包含的合成最小可运行示例（明确标注为合成示例，非正式测评案例）。

## 1. 零依赖审计工具（`scripts/experiment_audit.py`）

仅依赖 Python 3.9+ 标准库，无需安装 `openpyxl`、`pandas` 或 `scikit-learn`。

### 1.1 多工作表 `.xlsx` 清单（`xlsx-manifest`）

通过 `zipfile` 与 `xml.etree.ElementTree` 直接解析 `.xlsx` 压缩包内的 `xl/workbook.xml`、关系表与各工作表 XML，输出文件 SHA-256、工作表列表、隐藏状态、维度、`row_count`、`non_empty_row_count`、`cell_count` 及单表 `xml_sha256`：

```bash
python3 /skills/weekly-skill/scripts/experiment_audit.py xlsx-manifest /input/workbook.xlsx -o /app/work/xlsx-manifest.json
```

### 1.2 端点对账与逐记录隔离（`reconcile-endpoints`）

将读数表与可选参考清单（`--manifest`）对账，检查 ID/时间点/单位冲突、重复键、缺失字段与非数值读数。核心保证：**逐记录隔离（per-record isolation）且绝不对缺失重复单元格填零**（`zero_filled_missing_cells: false`），问题行隔离至 `conflicts`，干净行保留在 `verified_endpoints`：

```bash
python3 /skills/weekly-skill/scripts/experiment_audit.py reconcile-endpoints /app/work/readings.csv --manifest /app/work/manifest.csv -o /app/work/endpoints-audit.json
```

若原始表使用非默认列名（例如 `time_h` / `endpoint_value`），在 `/app/work` 内部用 `--time-col`、`--value-col`、`--expected-time-col` 映射；这些审计参数只留在工作目录，不写入交付 `result.json`。

### 1.3 配对与非配对交叉验证审计（`paired-cv`）

从折预测 CSV（自动识别宽表或长表）计算每折指标，**显式分离** `paired_metrics`（逐折配对差值、胜负平）与 `unpaired_metrics`（各估计器自身全部可用折的均值与标准差），并检测跨折 `sample_id` 泄漏：

```bash
python3 /skills/weekly-skill/scripts/experiment_audit.py paired-cv /app/work/fold_predictions.csv --metric accuracy -o /app/work/cv-audit.json
```

R7 规程要求对已发现的泄漏再做两项敏感性复算：从受影响折删除重复样本行，以及仅保留未污染折；报告估计器优势是否仍成立及其幅度。

### 1.4 契约友好型结果审计（`verify-result`）

默认非阻塞返回 `exit 0` 并输出结构化 `errors` 与 `warnings`（`--strict` 在存在 `errors` 时返回 `exit 2`）：

- **契约友好**：兼容 `/input/...`、`/app/...` 与相对路径，兼容纯字符串或对象形式的 `sources` 与 `uncertainties`，`sha256` 可选（声明时校验 64 位十六进制），原生兼容 `control_audit.py` 与 `least_squares_call.py` 输出。
- **聚焦真实科学错误**：严格标记阴性对照失败/污染、对照缺失/不足、CV 跨折数据泄漏、伪造/占位端点指标、缺失重复单元格填零，以及在存在未解冲突或缺失数据时虚报 `complete`。

```bash
python3 /skills/weekly-skill/scripts/experiment_audit.py verify-result /app/output/result.json -o /app/output/result-audit.json
```

## 2. 独立对照稳健筛查（`control_audit.py`）

输入 CSV 列为 `cohort,metric,unit,id,role,value`（仅 `control` 参与基线，`candidate` 为待核查样本）：

```bash
python3 /skills/weekly-skill/control_audit.py /app/work/normalized.csv /app/work/control-audit.json --threshold 3.5
```

## 3. 最小二乘调用核对（`least_squares_call.py`）

将 `/skills/weekly-skill` 加入 `sys.path` 后导入 `fit_lstsq`：规程要求 NumPy `linalg.lstsq` 库默认时调用 `fit_lstsq(A, y)`（省略 `rcond`），记录版本、签名、入参、数组 SHA-256、警告、秩、奇异值与重算 SSE；显式 `rcond=None` 或数值截断另行标注。

## 4. 交付 JSON 的清洁边界

`result.json` 只写领域证据、源文件定位、数值与不确定性，不写 `experiment_audit.py`、`reconcile-endpoints`、`--time-col` 等内部命令或参数，也不引用 `work/` 中间产物。审计命令与工作文件仅用于本地复核。

## 5. 适用边界

- 脚本仅负责确定性核验与取证，不替代原始论文、实验规程、设备日志与领域阈值判读。
- 完整示例见 `example/README.md`，自查清单见 `references/scorecard.md`。
