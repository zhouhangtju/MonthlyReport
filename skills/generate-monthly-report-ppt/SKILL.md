---
name: generate-monthly-report-ppt
description: 从质量评估 MySQL 指标结果及已计算的手工指标 JSON 生成月报 PPTX，支持完整月报、单章节输出、模板或图片背景及审计检查。用户提到企宽存量及开通量、生成月报PPT、互联网专线产品开通情况、业务发展情况、专线自动情况、终端回收情况或业务支撑情况演示稿时使用；不用于重新计算指标或手工重画幻灯片。
---

# 从数据库生成月报 PPT

只调用 `reporting/` 中的既有脚本，从已落库的成功指标结果及已计算的手工 JSON 生成 PPTX。不要绕过数据库重新计算指标，也不要直接修改生成后的幻灯片来掩盖数据缺失。

## 脚本与模板职责

- 主入口：`reporting/build_internet_line_ppt.py`。校验参数和输入、读取数据库、生成审计文件、调用 Node 绘图并执行 PPTX 后处理。
- 数据映射：`reporting/database_results.py`。只读连接 MySQL，从 `metric_run` 和 `各模块 result_* 结果表（通过 storage/metric_results.py 读取）` 选择成功批次，整理业务发展、自动率、终端回收、撤退单率、重复投诉率和新装报障率数据。
- 绘图脚本：`reporting/create_internet_line_ppt.js`。由主入口调用，不要单独运行；使用 PptxGenJS 创建 16:9、微软雅黑主题的 31 页完整月报。专线自动情况包含互联网、MPLS-VPN、传输、视频监控MV四类，每类开通/移机/拆除各1页，共12页，另加2页停复机自动率。
- 辅助导出：`reporting/export_complaint_results.py`。只在需要核对已选中的投诉类指标结果时运行，不是生成 PPT 的必需步骤。
- 默认底板：`reporting/templates/通用模板.pptx`。`--background-mode ppt` 时由主入口应用其母版、版式和主题。
- 图片底板：`reporting/templates/template_background_image1.jpeg`。仅在 `--background-mode image` 时使用，此模式不能同时传 `--template`。
- 终端回收模板：`reporting/templates/终端回收页模版.pptx`。主入口存在该文件时会用其内容替换完整稿第 27～28 页并更新图表缓存和文本。
- `reporting/templates/撤退单模版.pptx` 当前没有被主入口引用；不要假设修改它会改变生成结果。

## 企宽业务页（第7～8页）

- 固定插在第6页传输专线之后。第7页展示存量、当月开通量和同比，第8页展示截至报告月的近12个完整自然月企宽开通趋势。第9页为点金行动，第10页为企宽业务激活即沉默；完整稿现在31页，终端回收模板替换位置为第27～28页。
- 页面标题为“业务存量及发展量-企宽业务”，沿用用户参考页的上下两段摘要、左侧全省数量图、右侧11地市同比图。图表是可编辑原生图表，负增长必须显示在零线以下。
- 数据适配：`reporting/qikuan_business.py`；绘图：`reporting/qikuan_business_slide.js`，由主脚本调用。不要另建计算技能来承载PPT绘图。
- 存量从 `--manual-metrics-dir` 中读取目标月唯一 `metric_set=qikuan_stock` JSON，或用 `--qikuan-stock-json` 指定。该指标只能手工提供，不在线采集。
- 开通量默认读取 `qikuan_opening_metrics` 的最新成功自然月批次，包含月度量、同期量、累计量、累计同期量、两个同比及截至报告月的近12个月趋势。趋势月份必须连续，例如2026-09读取2025-10至2026-09；页面显示12个月合计和月均。可用 `--qikuan-opening-json` 读取该计算模块已导出的结果，月份必须一致。不从原始数据重新计算。
- 新页缺失值保留 null 并显示“待补充”，不得走其他旧页的填0规则。同比/环比为0显示持平，基数缺失或为0不显示上升0%。缺失清单及来源保存在审计文件中。
- 只有存量本期而没有历史基数时，保留本期柱并标明历史待补充；不要复用参考截图的7月数字。

生成已接入数据库的单页：

```bash
python3 reporting/build_internet_line_ppt.py --month 2026-09 --section 企宽业务 --keep-json
```

数据库不可用或只检查版式时，可生成明确标注缺失项的离线预览（不连接数据库）：

```bash
python3 reporting/build_internet_line_ppt.py --month 2026-09 --offline-qikuan-preview --keep-json
```

离线预览可追加两个 JSON 路径参数以填入已计算结果。预览不是数据完整月报，缺失项未补齐时不能宣称成稿。

## 企宽业务激活即沉默页（第9页）

- 数据适配：`reporting/qikuan_activation_silence.py`；绘图：`reporting/qikuan_activation_silence_slide.js`。主入口从数据库读取报告月最新成功的 `qikuan_activation_silence` 批次及 `result_qikuan_activation_silence`，生成全省、地市、区县和网格排名。没有成功批次时页面明确提示指标尚未计算。
- 页面展示报告月指标；计算时分母取报告月 T-3 自然月的有数企宽装机清单，手工沉默清单按工单号与之匹配形成分子。网格按“地市＋市场网格”汇总，仅展示分母至少5单的前10网格。例如2026-10页面使用2026-07企宽工单作分母；计算流程见 `skills/calculate-qikuan-activation-silence/SKILL.md`。PPT入口只读取计算结果，不重新处理原始清单。

## 月份与输入

- `--month` 必须是 `YYYY-MM`。用户未显式指定月份时，从当前对话中的月报时间提取年月；对话中无法确定时先询问，不得使用系统当前月份猜测。
- `--database` 仅兼容旧命令；MySQL 连接信息写在 `storage/database.py`，该参数不能切换数据库。
- 当前主流程读取数据库及标准化手工结果 JSON，不读取 `reporting/data_sources/专线产品情况_*.xlsx`；代码中的 `DEFAULT_INPUT` 和 `default_input` 目前未参与生成。
- 数据库读取使用只读连接，生成月报不得改写源指标数据。

## 数据就绪要求

完整月报主要依赖以下成功指标批次：

- `orchestration_opening_metrics`：业务发展量、12个月趋势和四类专线开通/移机/拆机自动率。四类结果前缀为 `internet_`、`mpls_`、`transmission_`、`video_`，来自同一成功批次的 `result_orchestration_opening`。视频监控MV仅统计行业视频MV专线，不包含视频监控。
- 省级移机仅统计先筛选订单类型=变更且调整类型=移机的工单；新省级自动率按有效环节次数统计：空值及 `/` 不进分子、分母，不能用工单数×9/6解释整体分母。分母为0时保留null并显示不可统计；某环节无有效处理人与有处理人但自动数为0需要区分。计算和日志补齐规则见编排指标技能；绘图阶段不修改中间表或请求流程日志。地市自动率算法暂不迁移。
- `qikuan_opening_metrics`、企宽存量 JSON：业务发展页第7～8页的开通量、趋势和存量。
- `qikuan_activation_silence`：业务发展页第9页的激活即沉默占比及排名。
- `terminal_recovery`：终端回收城市、设备和业务维度。
- `dedicated_line_opening_withdrawal_rate`：开通撤退单率。
- `dedicated_line_repeat_complaint_rate`、`qianliyan_repeat_complaint_rate`：重复投诉率。
- `dedicated_line_install_fault_rate`、`qikuan_install_fault_rate`、`commercial_customer_install_fault_rate`：新装报障率。

选择规则：指标批次必须为`status=success`。`dedicated_line_opening_withdrawal_rate`使用上月26日至本月25日，例如2026年8月月报选择`2026-07-26`至`2026-08-25`；其余普通月度指标使用月初至月末。投诉和新装报障类支撑指标默认使用月报月及前两个月的三个自然月周期，例如2026年8月汇报PPT使用`2026-06-01`至`2026-08-31`；编排趋势结果允许较早的`period_start`，但必须包含目标月需要的月份维度。

生成 PPT 前若需要补算业务支撑页指标，以下指标必须使用同一个三个月自然月周期，不能按月报当月单月计算：

- `dedicated_line_repeat_complaint_rate`
- `qianliyan_repeat_complaint_rate`
- `qikuan_repeat_complaint_rate`手工结果
- `combined_repeat_complaint_rate`合计结果 JSON；必须由上述三类重复投诉率结果按0.4、0.4、0.2权重生成
- `qikuan_install_fault_rate`
- `dedicated_line_install_fault_rate`
- `commercial_customer_install_fault_rate`

缺失、空值或非有限数会被程序填为 0，而不是让构建失败，并记录到审计文件。生成前后都要核对指标批次；不得仅凭 PPTX 文件存在就宣称数据完整。

如果缺少目标月的 `orchestration_opening_metrics`，或需要首次补齐其 12 个月趋势与同比基期，先使用编排取数和指标计算技能补齐成功批次。生成 PPT 本身不授权删除数据。

## 运行前检查

1. 在包含 `pyproject.toml`、`reporting` 和 `data` 的项目根目录执行。
2. 确认数据库、所选模板、`reporting/create_internet_line_ppt.js` 和终端回收模板存在。
3. 使用安装了项目 Python 依赖的 Python 3.10+；至少需要 `pandas` 和 `openpyxl`。
4. 确认 Node.js 可执行文件存在，并且主脚本解析到的 `NODE_MODULES` 中可加载 `pptxgenjs`。项目本地 `reporting/node_modules` 优先；否则使用脚本配置的运行时路径。缺失时报告依赖问题，不把 Node 错误误判为数据问题。
5. 可先运行 `python3 reporting/build_internet_line_ppt.py --help` 检查 Python 入口和参数解析。

## 生成命令

生成完整月报：

```bash
python3 reporting/build_internet_line_ppt.py \
  --month 2026-08
```

默认输出：

```text
outputs/monthly_report/互联网专线产品开通情况_2026年8月.pptx
outputs/monthly_report/互联网专线产品开通情况_2026年8月.audit.json
```

指定输出、模板或保留中间 JSON：

```bash
python3 reporting/build_internet_line_ppt.py \
  --month 2026-08 \
  --output outputs/monthly_report/互联网专线产品开通情况_2026年8月.pptx \
  --background-mode ppt \
  --template reporting/templates/通用模板.pptx \
  --keep-json
```

默认会删除与 PPT 同名的中间 `.json`；`.audit.json` 始终保留。

## 完整稿与章节稿

不传 `--section` 时生成 28 页完整稿。需要单独章节时只允许以下值：

| 章节 | 保留的原始页 | 结果页数 |
| --- | --- | --- |
| `业务发展情况` | 1、2、3、4、5、6、7、8、9 | 9 |
| `企宽业务` | 7、8 | 2 |
| `专线自动情况` | 1、2、11～24 | 16 |
| `终端回收情况` | 1、2、26、27 | 4 |
| `业务支撑情况` | 1、2、29、30 | 4 |

示例：

```bash
python3 reporting/build_internet_line_ppt.py \
  --month 2026-08 \
  --section 业务支撑情况 \
  --output outputs/monthly_report/业务支撑情况_2026年8月.pptx
```

章节模式仍会先构建完整数据模型和完整 PPT，再按原始页码裁剪；审计文件可能包含其他章节的已知占位缺失，判定时只关注所选章节使用的数据。

## 辅助结果导出

需要核对数据库实际选择的投诉指标批次和结果时：

```bash
python3 reporting/export_complaint_results.py \
  --month 2026-08 \
  --output-dir outputs/monthly_report/complaint_audit
```

不传 `--metric` 时导出千里眼和专线重复投诉率；可用 `--metric` 单独选择 `qianliyan_repeat_complaint_rate`、`dedicated_line_repeat_complaint_rate` 或 `commercial_customer_install_fault_rate`。该脚本只导出已存结果 JSON，不会重新计算指标。

## 构建后处理

主入口在 Node 生成后依次执行：应用通用模板母版、修正多系列地市图数据标签颜色、格式化撤退单率折线、格式化投诉与新装报障组合图、用专用模板替换终端回收第 27～28 页，最后按需裁剪章节。任一步失败都应视为整个 PPT 构建失败，不交付半成品。

## 验证

1. 命令退出为 0，PPTX 和 `.audit.json` 均存在；保留中间 JSON 时还应存在同名 `.json`。
2. PPTX 是可正常解压的 Office 文件，完整稿有 28 页；章节稿页数与上表一致。
3. 检查 `.audit.json` 的 `selected_batches`、`used_results` 和 `missing`：所需指标批次月份正确，所选章节不得有未解释的 `missing_result` 或 `null_or_nonfinite_value`。
4. `reason=no_corresponding_stored_result` 表示当前映射明确没有对应落库结果并以 0 占位；包括部分终端装维单位、撤退原因和重复投诉合计字段。必须向用户披露相关页面存在占位，不能把 0 表述为真实业务值。
5. 渲染 PPTX 进行视觉检查：母版和背景正确、标题月份正确、中文字体为微软雅黑、图表未溢出或遮挡、百分比和正负方向正确，第 27～28 页确实采用终端回收模板。
6. 若只生成章节稿，确认保留页顺序与原始页码一致，页脚数字保持原稿编号属于预期行为。

## 失败处理与边界

- 找不到数据库或模板：修正路径后重试，不创建空数据库或空模板。
- 找不到 Node 或 `pptxgenjs`：先解决运行时依赖；不要跳过 Node 绘图或提交空 PPTX。
- 找不到成功指标批次：先运行对应计算 skill，或向用户报告缺少的指标和周期；不要在 reporting 层从原始表临时重算。
- 审计出现未解释的数据缺失：停止交付并列出缺失项。只有用户明确接受占位值时才继续使用该稿。
- 不删除数据库、模板或既有输出，不覆盖用户指定文件之外的产物。

## Python 解释器

若 `python3` 不可用，改用 `python` 执行本技能中的 Python 命令（包括安装依赖命令）；先确认该命令对应 Python 3.10 及以上且已安装项目依赖。Windows 已提供的 `py -3.11` 示例可保留。

停复机新增2页只读取数据库已计算结果，不在绘图层计算原始工单。四环节为受理、资源查询、配置激活、报结；首页面为互联网和VPN，次页为传输；8月基准和环比暂空，不显示环比，图片脚注原文保留。省级终端模板替换27～28页，地市仍为独立12～13页。


## 售后投诉处理情况

业务支撑章节追加“售后投诉处理情况”页（完整月报第36页）。读取 `metric_run` 中目标自然月最新成功计算批次及对应 `result_after_sales_complaint` 结果口径，不在绘图时重算。先运行 `calculate-after-sales-complaint-metrics`。本页使用上二下三布局，展示各地市处理时长、各保障等级标准与实际时长、上月和本月地市万投比、全省近13个月万投比、投诉原因TOP5。摘要展示全省平均时长及极值、SLA达标情况、投诉量、万投比和投诉量前三地市。

历史月份按自然月优先读取正式成功批次的万投比，缺少时读取数据库中 after_sales_ratio_history 批次。首次迁移可执行 python tools/import_after_sales_history.py。缺失月份发出警告并留空。绘图只依赖 metric_run 和 result_after_sales_complaint。本期需使用 1.6.2 或以上版本算数，包含 sla_standard_hours。

单页导出：

```bash
python reporting/build_internet_line_ppt.py --month 2026-09 --section 售后投诉处理情况 --output outputs/monthly_report/售后投诉处理情况_2026-09.pptx
```

`--section 业务支撑情况` 同样包含此页。该页无结果时整份报告标记待计算，单页导出会提示先算数。
