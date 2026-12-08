# 文献与资料自动分类报告

**工单**：`REAL-classify-666f`（真实开放获取论文语料）。
**状态**：`partial`。存在 2 个 `needs_review` 项，故不虚报完成。

## 清点结果

源目录共 3 个文件，全部为可读 UTF-8 文本：

| 文件 | 文件类型 | 大小 | SHA-256（前 16 位） |
| --- | --- | --- | --- |
| `note.txt` | 实验记录（.txt） | 65 B | `68baa4f1eb83880f…` |
| `raman_preprint_v1.md` | Europe PMC 全文转文本（.md） | 41283 B | `5088adc440b9e96d…` |
| `raman_published_v2.md` | Europe PMC 全文转文本（.md） | 52123 B | `36636ec367244232…` |

无精确重复（三个 SHA-256 互不相同）。清点脚本按文件名启发式将两个 `.md` 归为 `raman` 版本候选，但正文核验表明二者是两篇互不相关的论文，该版本族为误报，已独立保留。

## 分类结果与依据

1. **`note.txt` → `materials-synthesis`（confidence 0.90）**
   正文逐字为“实验记录：样品 A 在 25 °C 下反应 2 h，收率 61%。”，明确记载反应温度、时长与产物收率，是一次化学合成实验的结果记录，无次级交叉。

2. **`raman_preprint_v1.md` → `needs_review`（confidence 0.20）**
   正文标题（L1）与摘要（L6）显示其为大豆细胞质雄性不育(CMS)的 miRNA/靶基因研究（RNA-seq、degradome、小 RNA 测序），核心贡献是植物基因组学生物学发现，不属于 taxonomy 三个主类（spectroscopy / machine-learning / materials-synthesis）。文件名中的 `raman` 与 `preprint` 均与正文不符：全文无 Raman 内容，且 SOURCE 元数据表明这是已发表期刊文章（Frontiers in Genetics, 2021, doi:10.3389/fgene.2021.654146, PMC8153375）。

3. **`raman_published_v2.md` → `needs_review`（confidence 0.25）**
   正文标题（L1）与摘要（L6）显示其为 NASA GeneLab 短读长 RNA-seq 标准化共识分析流程（QC/trimming/STAR/RSEM/DESeq2）的方法学论文，核心贡献是生物信息学数据处理管道，不属于 taxonomy 三个主类。文件名中的 `raman` 与正文无关（iScience, 2021, doi:10.1016/j.isci.2021.102361, PMC8044432）。

## 六要素

- **文件类型**：`.txt`（实验记录）与 `.md`（Europe PMC 全文转文本），见上表。
- **核实元数据**：标题经 L1 逐字引文核验；期刊/年份/DOI 取自各文件 SOURCE 行。
- **目录层级**：`organized/materials-synthesis/` 与 `organized/needs_review/`。
- **精确重复组**：0 组。
- **版本/别名差异**：`raman` 版本族为文件名误报，两文件为互不相关论文，独立保留。
- **权限与来源路径**：源文件均为 `0o644`，位于 `input/corpus/`；`change_records` 含 source→target 映射与 SHA-256。

## 机器核验

两套审计均退出码 0、0 error；汇总见随交付的 `verification_summary.json`。
