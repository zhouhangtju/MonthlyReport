# -*- coding: utf-8 -*-
"""Content of the implementation plan (executed by build_plan_docx.py)."""

# ============================================================ 1 概述
h1("1　概述")

h2("1.1　背景")
p("政企 FDE 场景已建成 39 个技能，覆盖数据采集、指标计算、月报汇报三类工作。用户在自然语言使用这些技能时，"
  "经常因为专业术语表达不一致、相似指标较多、需求描述不明确等原因，导致技能匹配不准或参数缺失，"
  "进而影响指标计算的准确性和使用体验。")

p("当前技能选择的唯一信号，是每个 SKILL.md 里 description 的一段自由文本，没有结构化元数据、没有参数声明、"
  "没有示例问法，也没有任何选择日志。模型每次都要重新“阅读理解”这 39 段话，同一个问题换一种问法，"
  "命中结果就可能漂移。")

p("术语不一致并非假设风险，而是已经发生的事实。项目 README 第 41 行明确要求“统一使用新装报障率，不使用新装保障率”，"
  "但仓库中仍有 6 个 SKILL.md、8 处“保障率”出现在 description 的触发词位置；也就是说，"
  "目前是依靠把错词写进描述来扩大召回。这种做法有效但不可持续，且与规范用词相冲突。")

p("更严重的是后果不对称：技能命中错误后，系统会真实执行 Python 脚本并写入 MySQL 结果表。"
  "答错一句话可以纠正，算错一个月的指标则要重新取数、重算、重出报表，还可能已经进入了汇报材料。"
  "因此本方案把“误执行率”列为第一优先的验收指标。")

p("本方案把这条链路概括为“非结构化输入 → 半结构化业务要素 → 结构化执行参数 → 精准技能调用”的四阶段闭环："
  "先识别、再标准化、然后多路检索匹配、最后校验并澄清。四个阶段各有明确的输入输出契约，"
  "任一环节出问题都能定位到具体阶段，而不是笼统归因为“模型没理解”。")

h2("1.2　建设目标")
p("建设一套运行在用户问句与技能执行之间的检索服务，把“自然语言”稳定地转换为“技能 + 参数”，"
  "并在信息不足时主动澄清，最终沉淀三类可长期演进的交付物：专业术语库、业务指标实体库、精准匹配能力。")

table(
    "总体建设目标与量化口径",
    ["目标", "量化口径", "度量方式"],
    [
        ["命中准", "Recall@3 ≥ 95%，Top1 准确率 ≥ 85%", "200 条真实问法评测集"],
        ["参数对", "时间、地域、业务对象、维度四类槽位抽取准确率 ≥ 90%", "同上，逐槽位统计"],
        ["不乱跑", "误执行率 ≤ 1%", "执行了非期望技能的比例"],
        ["少打扰", "澄清率 ≤ 25%，澄清后一次命中率 ≥ 90%", "router_log 统计"],
        ["可追溯", "100% 的检索与执行可回溯到问句、候选、参数", "router_log 全量落库"],
    ],
    [2.4, 8.2, 5.4],
    center_cols=(0,),
)

p("三类交付物各自解决一类问题，边界清晰、可独立验收。任何一类缺失，整条链路都会在对应的位置断掉。")
table(
    "三类交付物与所解决的问题",
    ["交付物", "解决什么问题", "缺失时的典型表现", "对应章节"],
    [
        ["专业术语库", "业务语言表达不一致：保障率与报障率、撤退与撤单与退单、企宽与企业宽带",
         "同一指标被识别成两种说法，召回结果随问法漂移", "第 3 章"],
        ["业务指标实体库", "相似指标难以区分、指标与技能之间缺少显式关联",
         "命中了“看起来对、口径不同”的孪生技能", "第 4 章"],
        ["精准匹配能力", "多技能、多工具场景下的检索、参数映射与多轮澄清",
         "技能选对了但参数缺失，或反复追问仍不收敛", "第 5 章"],
    ],
    [2.8, 7.0, 4.6, 1.6],
    center_cols=(0, 3),
)

h2("1.3　建设范围")
table(
    "建设范围界定",
    ["范围", "内容"],
    [
        ["本期建设", "专业术语库、业务指标实体库（39 张技能卡）、检索与判定服务、澄清协议、评测集、MCP 工具封装"],
        ["本期建设", "与现有 MySQL、config/datasets.py、config/report_periods.py、storage/database.py 的复用对接"],
        ["本期不做", "模型训练与微调；用大模型直接生成指标结论；跨技能的自动编排（一次问句串多个技能）"],
        ["本期不做", "修改 39 个技能本身的脚本与 SKILL.md 正文；改动既有指标口径"],
        ["后续演进", "Elasticsearch 文档知识库、向量召回、重排模型、按租户/角色做技能权限过滤"],
    ],
    [3.0, 13.0],
    center_cols=(0,),
)

h2("1.4　设计原则")
bullet("确定性优先：能查表解决的，不让模型猜。术语归一、槽位填充、参数映射全部走词典与规则，"
       "模型只用于词典未覆盖的兜底与澄清话术。")
bullet("结构化优先：相似度只负责“召回”，业务约束负责“裁决”。业务对象、动作类型、维度层级必须是硬过滤条件，"
       "不能当作加权项。")
bullet("零侵入：不改动任何一个现有技能。检索层只读取 skills/ 与 metrics/，注册表是生成物，"
       "随时可以整体下线而不影响既有流程。")
bullet("可评测：先建评测集，再调参。没有跑分的阈值一律视为未定义。")
bullet("可回滚：检索层提供影子模式（只记录不执行），灰度期间不影响线上，出问题一个开关关掉。")

# ============================================================ 2 总体设计
h1("2　总体设计")

h2("2.1　总体架构")
p("整体分为四层：入口层接收用户自然语言；检索层完成识别、归一、召回、重排与判定；"
  "数据层提供术语、技能卡、结果与日志；执行层由现有 39 个技能承担。检索层不执行任何业务逻辑，"
  "只输出“该调哪个技能、带什么参数”。")
figure(IMG, "技能精准检索机制四阶段主链路", 16.0)
p("检索层内部按四个阶段组织：阶段①把非结构化文本拆成半结构化业务要素；阶段②借助术语库把它们映射为标准参数；"
  "阶段③用关键词、向量、原生技能检索三路召回并融合排序；阶段④做完整性校验，决定直接执行还是转人工澄清。")
p("图中橙色虚线是澄清回路：判定为 CLARIFY 时，服务返回结构化的缺口问题，用户补充后回到阶段①重新识别，"
  "已确认的槽位在整个会话内保留，不重复追问。")
p("数据层三个虚线框对应本期沉淀的三项资产：术语库（查表归一）、技能卡（结构化检索与参数声明）、"
  "结果与日志表（审计与评测）。三者都用现有 MySQL 承载，不引入新的存储组件。")

h2("2.2　四阶段主链路")
p("四个阶段是主链路，每个阶段都有明确的输入、输出和验收点。阶段之间以固定结构交接，"
  "前一个阶段的输出就是后一个阶段的输入，不依赖隐式的上下文传递。")
table(
    "四阶段主链路",
    ["阶段", "目标", "关键动作", "输出", "主要依赖"],
    [
        ["① 用户输入与初步识别", "把非结构化文本拆成半结构化业务要素",
         "分词、实体抽取、关键词识别（时间、地域、业务对象、指标）", "业务要素（槽位 + 原始片段）", "领域词典、地市表"],
        ["② 参数抽取与标准化", "把口语表达映射为受控参数",
         "术语归一、槽位填充、期间规则解析、维度选型", "结构化参数（可直接下发给技能）", "专业术语库、技能卡参数声明"],
        ["③ 混合检索与匹配", "在 39 个技能中筛出最可能的几个",
         "关键词检索、向量语义检索、原生技能检索 → RRF 融合 → 约束重排", "候选技能列表与分数", "业务指标实体库、运行时 skills_search"],
        ["④ 完整性校验与澄清", "决定直接执行还是先问清楚",
         "技能是否明确、参数是否完整、数据是否就绪；不满足则生成反问", "EXECUTE / CLARIFY / NO_MATCH", "数据就绪预检、会话槽位状态"],
    ],
    [3.4, 3.4, 4.6, 2.8, 2.8],
    center_cols=(0,),
)
p("四个阶段串起来就是一次完整的闭环：非结构化输入 → 半结构化业务要素 → 结构化执行参数 → 精准技能调用。"
  "任何一个阶段出问题，都能从 router_log 里定位到具体是哪一段的判断失败，而不是笼统地归因于模型。")

h2("2.3　半结构化业务要素")
p("阶段①与阶段②之间的交接对象是“业务要素”。它比原始文本规整，但还没有变成技能能直接用的参数，"
  "是整条链路上最容易被忽略、却最值得固定下来的一层。")
code('''{
  "raw": "帮我查一下杭州 10 月份的企宽新装报障率",
  "entities": [
    {"slot": "region",    "raw": "杭州",     "canonical": "杭州",        "level": "city"},
    {"slot": "time",      "raw": "10 月份",  "canonical": "2026-10",     "period_rule": null},
    {"slot": "business",  "raw": "企宽",     "canonical": "企业宽带",    "confidence": 0.98},
    {"slot": "indicator", "raw": "新装报障率", "canonical": "新装报障率", "confidence": 0.95},
    {"slot": "action",    "raw": "查一下",   "canonical": "calculate",   "confidence": 0.80}
  ],
  "unknown": [],
  "missing": []
}''', 8.4)
p("三个设计要点。其一，保留 raw 片段：审计时要能回答“这句话里的哪个词被识别成了企业宽带”，"
  "没有原文片段就无法复核。其二，只填能确定的：识别不出就留空并记录到 missing，交给阶段②或阶段④处理，不猜。"
  "其三，period_rule 此时故意留空：同一个“10 月”在不同技能下含义不同，必须等技能选定后再由技能卡补齐，"
  "详见 3.3 节。")

h2("2.4　阶段内的细分步骤")
p("四阶段是给业务看的，落地时每个阶段还要再拆成若干可以单独测试的步骤。下表是开发口径的细分，"
  "每一步对应一个函数或一个模块，便于单测和排障。")
table(
    "四阶段细分步骤",
    ["步骤", "阶段", "处理内容", "输出", "实现模块"],
    [
        ["① 分词与实体抽取", "①", "领域词典 + 通用词典分词，抽取时间、地域、业务对象", "候选实体片段", "extract.py"],
        ["② 关键词识别", "①", "识别指标词、报表号、维度词，标记未登录词", "关键词集合", "extract.py"],
        ["③ 业务要素组装", "①", "实体按槽位聚合，冲突择一，记录缺失与未识别片段", "业务要素对象", "slots.py"],
        ["④ 术语归一", "②", "最长匹配查术语表，简称、别名、错音转标准词", "标准词 + 槽位", "normalize.py"],
        ["⑤ 槽位填充", "②", "按槽位合并，同一槽位多值时按权重择优", "结构化槽位字典", "slots.py"],
        ["⑥ 参数标准化", "②", "期间规则解析、地域映射、维度选型、默认值补齐", "技能入参", "params.py"],
        ["⑦ 三路召回", "③", "关键词 BM25、向量 kNN、原生 skills_search 并行召回", "三组候选列表", "retrieve.py"],
        ["⑧ 融合与重排", "③", "RRF 融合三路名次，再按业务对象、动作、维度做硬过滤", "排序后的候选与分数", "rank.py"],
        ["⑨ 判定与澄清", "④", "阈值、分差、必填齐全度、数据就绪四项校验，生成三态结果", "EXECUTE / CLARIFY / NO_MATCH", "decide.py"],
    ],
    [3.0, 1.2, 5.0, 3.6, 3.2],
    center_cols=(1, 4),
)

h2("2.5　与现有技能的关系")
p("检索层对现有代码只读不写。技能执行仍是原有入口脚本 + SKILL.md 指令，检索层只负责“指路”，"
  "不承担任何取数、算数、出图的职责。这样做的代价是多维护一份技能卡，收益是上线风险趋近于零。")
table(
    "现有资产复用方式",
    ["现有资产", "复用方式", "改动量"],
    [
        ["skills/**/SKILL.md", "解析 front-matter 的 name/description，作为卡片初始语料", "不改"],
        ["skills/**/agents/openai.yaml", "取 display_name / short_description", "不改"],
        ["metrics/**/*.py", "AST 解析 argparse，自动生成参数 schema", "不改"],
        ["metrics/**/*.README.md", "提取口径摘要、验证要点", "不改"],
        ["config/datasets.py", "数据集编码与主键，用于卡片依赖声明", "不改"],
        ["config/report_periods.py", "期间规则实现，直接被参数映射调用", "不改"],
        ["storage/database.py", "has_successful_coverage 用于数据就绪预检", "不改"],
        ["result_* / metric_run", "执行结果与审计，检索日志与之通过 run_id 关联", "不改"],
    ],
    [5.0, 8.6, 2.4],
    center_cols=(2,),
)

h2("2.6　关键设计决策")
table(
    "关键设计决策与取舍",
    ["决策点", "本期选择", "理由", "放弃的方案"],
    [
        ["检索承载", "MySQL + 进程内 BM25", "39 张卡片全量打分 < 5 ms；无新增运维组件", "直接上 ES 集群"],
        ["向量召回", "预留接口，默认关闭", "description 已写满同义词，向量边际收益低", "首版即接 embedding"],
        ["模型使用", "仅兜底与话术生成", "主链路确定性可审计，延迟可控", "让模型直接选技能"],
        ["期间口径", "卡片声明 period_rule", "同一月份在不同指标下含义不同，必须按技能区分", "抽取阶段直接算日期"],
        ["卡片维护", "生成物 + CI 一致性校验", "避免与 SKILL.md 漂移成两套真相", "手工维护 YAML"],
        ["相似技能区分", "槽位硬过滤", "孪生技能分数极接近，加权压不住", "纯语义相似度"],
    ],
    [2.4, 3.6, 6.2, 3.8],
    center_cols=(0,),
)

# ============================================================ 3 术语库
h1("3　交付物一：专业术语库")

p("专业术语库服务于阶段②“参数抽取与标准化”。它的职责只有一个：把同一件事的多种说法收敛成一个受控词，"
  "让后续的检索和参数下发改用一个词说话。用户说“企宽”，系统内部统一记作“企业宽带”；"
  "用户说“保障率”，系统内部统一记作“报障率”——映射发生在这一层，下游全部受益。")

h2("3.1　术语分层与内容")
p("术语库不是一张同义词表，而是三层结构：标准词、别名、映射规则。三层缺一不可，"
  "因为“识别出说的是什么词”和“知道这个词应该填到哪个参数”是两件事。")
table(
    "术语三层结构",
    ["层级", "内容", "示例", "维护角色"],
    [
        ["L1 标准词", "受控词表，每个标准词唯一编码并绑定槽位", "报障率 / 撤退单率 / 企业宽带", "业务方确认"],
        ["L2 别名", "口语、简称、错音、历史叫法，多对一", "保障率→报障率；商宽→企业宽带", "运营维护"],
        ["L3 映射规则", "别名到标准词的槽位归属、权重、生效范围", "退单率 仅在 business=企宽 时成立", "研发配置"],
    ],
    [2.4, 5.6, 5.2, 2.8],
    center_cols=(0, 3),
)

h2("3.2　槽位定义")
p("槽位是检索与参数映射之间的共同语言。所有抽取结果最终都落到下面 7 个槽位上，"
  "技能卡也用同样的槽位声明自己的适用范围，两边才能对得上。")
table(
    "槽位定义",
    ["槽位", "语义", "取值示例", "抽取方式"],
    [
        ["action", "用户想做什么", "collect / calculate / report", "动词词表 + 规则"],
        ["business", "业务对象", "企业宽带 / 互联网专线 / 千里眼 / 商客 / 终端", "名词词典 + 最长匹配"],
        ["indicator", "指标名称", "新装报障率 / 撤退单率 / 重复投诉率 / 存量", "术语表"],
        ["region", "地域", "杭州 / 宁波 / 全省（11 地市）", "地名表 + 别名"],
        ["dimension", "维度层级", "province / city / county", "关键词（区县、地市、全省）"],
        ["time", "统计期间", "2026-08、近三个月、上半年", "时间表达式解析"],
        ["report_no", "报表编号", "47422 / 38598", "正则 \\d{5}"],
    ],
    [2.0, 3.0, 6.6, 4.4],
    center_cols=(0, 3),
)

h2("3.3　期间规则库")
p("这是本项目最容易被忽略、也最容易算错的一处。同一个“8 月”，在不同指标下对应三个不同的统计窗口，"
  "因为它们来自不同的业务口径。如果参数抽取阶段直接把“8 月”翻译成 8 月 1 日到 8 月 31 日，"
  "至少有两个指标会算错。")
table(
    "期间规则定义",
    ["规则编码", "定义", "适用技能", "现有实现"],
    [
        ["calendar_month", "自然月 1 日至月末", "编排开通量、产品分布、自动率", "metrics/opening/dedicated_line_metrics.py"],
        ["report_month_26_25", "上月 26 日至本月 25 日", "一体化专线开通撤退单率", "config/report_periods.integration_opening_period"],
        ["trailing_3_months", "月报月及前两个自然月", "企宽/专线/商客新装报障率（月报场景）", "各 SKILL.md 约定"],
        ["explicit_range", "用户显式给出的起止日期", "任意技能", "--start-date / --end-date"],
        ["previous_month", "上一个自然月", "手工存量、月报对比", "技能内部默认"],
    ],
    [3.4, 4.0, 5.0, 3.6],
    center_cols=(0,),
)
note("结论", "术语表只负责产出“月份 + 规则编码”，绝不产出具体日期；具体日期由技能卡声明的规则在执行前统一解析，"
            "这样口径变更只需要改一处配置，而不用改字典。")
p("以图中给出的例子为例：用户说“帮我出杭州 10 月的企宽新装报障率”。若按自然月解析，会得到 10-01 至 10-31，"
  "而该技能的正确口径是 08-01 至 10-31。这类错误的结果“看起来是对的”，比直接报错危险得多，"
  "因此期间规则必须是技能卡的必填字段。")

h2("3.4　数据结构")
table(
    "术语表字段",
    ["表", "字段", "类型", "说明"],
    [
        ["dict_term", "term_id", "BIGINT", "主键"],
        ["dict_term", "canonical", "VARCHAR(128)", "标准词，与 slot 联合唯一"],
        ["dict_term", "slot", "VARCHAR(32)", "归属槽位"],
        ["dict_term", "term_type", "VARCHAR(32)", "指标/业务对象/地域/时间/动作"],
        ["dict_term", "scope", "VARCHAR(64)", "生效范围，如 business=企宽"],
        ["dict_term", "period_rule", "VARCHAR(32)", "仅 time 类使用，见 3.3"],
        ["dict_term", "version / enabled", "VARCHAR / TINYINT", "版本号与启停开关"],
        ["dict_term_alias", "alias", "VARCHAR(128)", "别名，全局唯一，一别名只允许一个去向"],
        ["dict_term_alias", "weight / confidence", "DECIMAL", "权重与置信度，供冲突时择一"],
        ["dict_term_alias", "source", "VARCHAR(64)", "来源：手工 / LLM 候选 / 文档抽取"],
    ],
    [3.2, 3.6, 3.4, 5.8],
    center_cols=(0,),
)

h2("3.5　建设流程")
p("术语库的冷启动采用“机器提候选、人来定稿”的方式，避免两种典型失败：纯人工建库太慢，纯模型建库不可控。")
bullet("① 语料抽取（自动）：扫描 39 个 SKILL.md、metrics 下的 README、脚本 argparse 的 help 文本、"
       "历史月报，收集高频名词短语与指标名。")
bullet("② 候选生成（离线批处理）：用大模型为每个标准词生成 5～10 个别名候选，并标注疑似同音错字，"
       "输出 Excel 供评审，不直接入库。")
bullet("③ 业务评审：业务方逐行勾选“采纳/否决/合并”，重点确认易混淆词组（退单与撤退、保障与报障）。")
bullet("④ 入库打版：写入 dict_term / dict_term_alias，version 加 1，保留变更记录与责任人。")
bullet("⑤ 回归评测：用评测集跑一遍，观察术语覆盖率与误映射率，未达标不发布。")
note("红线", "大模型只能产出候选，不能直接写库。术语映射错一条，下游 39 个技能的命中都会跟着错，"
            "这个环节必须留人工签字的痕迹。")

h2("3.6　归一化算法")
p("归一化的核心要求是“宁可抽不出来，也不许抽错”。因此采用最长匹配优先，再做模糊兜底，最后才交给模型。")
code('''def normalize(text: str) -> tuple[list[Entity], list[str]]:
    """返回 (实体列表, 未识别片段)。"""
    entities, unknown, i = [], [], 0
    while i < len(text):
        hit = trie.longest_match(text, i)          # 最长匹配优先
        if hit:
            entities.append(to_slot(hit))          # 标准词 + 槽位 + 权重
            i += len(hit.term)
            continue
        i += 1

    for frag in collect_unmatched(text):           # 词典没覆盖的片段
        cand = fuzzy.best(frag, threshold=85)      # rapidfuzz 编辑距离
        if cand:
            entities.append(Entity(cand, confidence=0.7, source="fuzzy"))
        else:
            unknown.append(frag)                   # 交上层决定：澄清或忽略
    return entities, unknown''')
p("为什么必须最长匹配：用户说“企宽新装报障率”，若按词表顺序先命中“企宽”，business 被填成企业宽带、"
  "indicator 则落空，最终会召回采集类技能而不是算数类技能。最长匹配能保证整词优先于子串。")
p("未识别片段不直接丢弃，而是回传给判定环节。若未识别片段里含数字、地市或指标后缀，"
  "会触发一次澄清，而不是硬猜——这是把“不确定”显式化的关键。")

h2("3.7　质量规则")
bullet("一别名一去向：同一条别名不允许映射到两个标准词，入库时由唯一索引强制。")
bullet("同义词不跨业务对象：专线的“退单率”与企宽的“退单率”分子口径不同，必须用 scope 限定，不能合并。")
bullet("正文规范、别名为辅：SKILL.md 正文统一用规范词，错音词只进别名表，避免继续扩散。")
bullet("变更留痕：每次调整 version 加 1，并记录评审人；评测集跑分作为发布门禁。")
bullet("异体字与全半角统一：杭州/杭州市/杭、企宽/企寬、IP专线/IP 专线，在入库前做规范化。")

h2("3.8　验收标准")
table(
    "术语库验收标准",
    ["项", "标准", "验证方法"],
    [
        ["规模", "300～600 条标准词，800～1500 条别名", "表计数"],
        ["覆盖率", "评测集问句中的术语命中率 ≥ 95%", "逐句跑归一化，未命中人工判读"],
        ["准确率", "误映射率 ≤ 1%", "抽样 200 条人工核对"],
        ["一致性", "0 条别名多去向；0 条标准词重复", "唯一索引 + 校验脚本"],
        ["可解释", "每条别名可回溯来源文件与行号", "source 字段必填"],
    ],
    [2.2, 7.4, 6.4],
    center_cols=(0,),
)

# ============================================================ 4 实体库
h1("4　交付物二：业务指标实体库")

p("业务指标实体库服务于阶段③“混合检索与匹配”。它要建立两重关联：一是指标与它对应的技能之间的关联，"
  "二是技能与它所需参数、依赖数据之间的关联。只有这两重关联都显式存在，"
  "“相似指标分不开”和“参数不知道怎么传”这两个问题才会同时消失。")

h2("4.1　定位")
p("业务指标实体库不是指标定义文档，而是面向检索与调用的“技能卡”。一张卡要同时回答三个问题："
  "这个技能管什么、什么时候该找它、调用它需要给什么。因此卡片必须是结构化的、可校验的、可被程序读取的。")
p("有了卡片，检索就从“读一段话猜意图”变成“按字段做匹配”，这才是 39 个技能能被精准命中的前提。"
  "即使后面的检索服务不上线，卡片本身也能显著改善模型的选择行为。")

h2("4.2　卡片字段")
table(
    "技能卡字段定义",
    ["分组", "字段", "类型", "必填", "说明"],
    [
        ["身份", "skill_id", "string", "是", "与目录名一致，全局唯一"],
        ["身份", "display_name", "string", "是", "中文显示名，检索权重最高"],
        ["身份", "metric_code", "string", "否", "与 metric_run.metric_code 对齐"],
        ["身份", "action", "enum", "是", "collect / calculate / report"],
        ["语义", "domain", "string", "是", "专线开通与撤退、投诉质量、新装质量、终端与利旧、企宽经营、月报汇报"],
        ["语义", "business_object", "enum", "是", "企业宽带 / 互联网专线 / 千里眼 / 商客 / 终端 / 通用"],
        ["语义", "dimension_level", "array", "是", "province / city / county，可多值"],
        ["触发", "aliases", "array", "是", "常用叫法，含历史错词"],
        ["触发", "examples", "array", "是", "3～8 条真实问法，向量化只用这一段"],
        ["触发", "negative_examples", "array", "是", "1～3 条“不归我管”的反例"],
        ["依赖", "datasets", "array", "是", "数据集编码，取自 config/datasets.py"],
        ["依赖", "upstream_skills", "array", "否", "前置技能，如汇总类指标依赖三个分项"],
        ["参数", "params", "array", "是", "name / cli / type / required / default / period_rule"],
        ["输出", "result_tables", "array", "是", "写入的结果表"],
        ["口径", "caliber.summary", "string", "是", "一句话口径，用于检索与展示"],
        ["口径", "caliber.version", "string", "是", "与项目口径版本一致"],
        ["口径", "caliber.notes", "array", "否", "禁忌与易错点，如“不二次去重”"],
        ["执行", "entry_script", "string", "是", "入口脚本路径"],
        ["执行", "verification", "array", "否", "SKILL.md 中的验证要点"],
    ],
    [1.6, 3.0, 2.0, 1.4, 8.0],
    center_cols=(0, 2, 3),
)

h2("4.3　卡片示例")
p("以下是一张完整的技能卡，可直接作为模板使用。注意 params 里的 period_rule 与 negative_examples，"
  "这两处是孪生技能能否区分开的关键。")
code('''{
  "schema_version": "1.0",
  "skill_id": "calculate-qikuan-install-fault-rate",
  "display_name": "企宽新装报障率计算",
  "metric_code": "qikuan_install_fault_rate",
  "action": "calculate",
  "domain": "新装质量",
  "business_object": "企业宽带",
  "dimension_level": ["province", "city"],
  "aliases": ["企宽新装报障率", "企宽新装保障率", "企宽新装故障率", "新装后投诉率"],
  "examples": [
    "算一下 8 月企宽新装的报障率",
    "企业宽带新装之后又投诉的占比是多少",
    "杭州上季度企宽新装报障率"
  ],
  "negative_examples": ["专线新装报障率", "商客新装报障率", "企宽存量", "企宽开通量"],
  "datasets": ["youshu_install", "youshu_complaint"],
  "upstream_skills": [],
  "params": [
    {"name": "start_date", "cli": "--start-date", "type": "date", "required": true,
     "period_rule": "trailing_3_months", "default": null},
    {"name": "end_date", "cli": "--end-date", "type": "date", "required": true,
     "period_rule": "trailing_3_months", "default": null},
    {"name": "mode", "cli": "--mode", "type": "enum", "required": false,
     "enum": ["file", "database", "both"], "default": "both"}
  ],
  "result_tables": ["result_qikuan_install_fault"],
  "caliber": {
    "summary": "投诉派单时间严格晚于新装派单时间的新装工单数 / 新装工单数",
    "version": "v1",
    "notes": ["不按工单 ID 二次去重", "严格晚于，不得改为大于等于"]
  },
  "entry_script": "metrics/installation/qikuan_install_fault_rate.py",
  "verification": ["确认 youshu_install 与 youshu_complaint 已入库", "核对全省及地市分子分母"]
}''', 8.2)

h2("4.4　半自动生成流水线")
p("39 张卡片不可能全靠手写，也不应该靠手写。约 80% 的字段可以从现有代码与文档中机械提取，"
  "人工只需要补充语义、示例与反例。")
table(
    "卡片字段的生成来源",
    ["字段组", "数据来源", "提取方式", "自动化程度"],
    [
        ["身份", "目录名、SKILL.md front-matter", "字符串解析", "全自动"],
        ["参数", "脚本 argparse 定义", "AST 解析 add_argument", "全自动（约 80%）"],
        ["名称", "agents/openai.yaml", "YAML 解析", "全自动"],
        ["依赖", "脚本中的数据集常量、README", "正则 + 人工确认", "半自动"],
        ["口径", "metrics 下的 README", "标题分节提取 + 人工润色", "半自动"],
        ["语义", "技能名与描述", "规则推断 + 人工校对", "半自动"],
        ["示例/反例", "历史会话、业务方经验", "人工撰写", "人工"],
    ],
    [2.2, 5.6, 5.4, 2.8],
    center_cols=(0, 3),
)
p("生成器输出的卡片统一放在 config/skill_registry/ 下，一技能一文件，便于 code review 与 diff。"
  "卡片是生成物，任何手工修改都会在下次生成时被覆盖，因此语义补充应回写到生成器的输入源或一个单独的 override 文件。")

h2("4.5　39 卡分类矩阵")
p("按“业务域 × 动作”对 39 个技能分块，可以直观看出哪些格子技能密集、最容易混淆。"
  "表中数字为技能个数。")
table(
    "技能分布矩阵（业务域 × 动作）",
    ["业务域", "采集", "算数", "汇报", "合计", "混淆风险"],
    [
        ["专线开通与撤退", "4", "8", "0", "12", "高（撤退口径 4 种）"],
        ["投诉质量", "2", "4", "0", "6", "高（重复投诉 4 种）"],
        ["新装质量", "0", "3", "0", "3", "极高（三业务线同构）"],
        ["终端与利旧", "5", "5", "0", "10", "高（回收/利旧/库存）"],
        ["企宽经营", "3", "3", "0", "6", "中（新装/装机/报结）"],
        ["月报汇报", "0", "0", "2", "2", "中（省级/地市版）"],
        ["合计", "14", "23", "2", "39", "—"],
    ],
    [4.4, 2.0, 2.0, 2.0, 2.0, 3.6],
    center_cols=(1, 2, 3, 4),
)

h2("4.6　指标与技能的关联关系")
p("这是实体库最核心的一张关系表：业务指标、承载技能、结果表三者一一对应，并且标明先后顺序。"
  "有了它，用户说的是“指标名”也能反查到技能，用户说的是“报表名”也能反查到结果表。")
table(
    "指标—技能—结果表关联（节选）",
    ["业务指标", "metric_code", "承载技能", "结果表", "前置技能"],
    [
        ["企宽新装报障率", "qikuan_install_fault_rate", "calculate-qikuan-install-fault-rate", "result_qikuan_install_fault", "无"],
        ["专线新装报障率", "dedicated_line_install_fault_rate", "calculate-dedicated-line-install-fault-rate", "result_dedicated_line_install_fault", "无"],
        ["商客新装报障率", "commercial_customer_install_fault_rate", "calculate-commercial-customer-install-fault-rate", "result_commercial_install_fault", "企宽、专线两项"],
        ["专线开通撤退单率", "dedicated_line_opening_withdrawal_rate", "calculate-opening-withdrawal-rate", "result_opening_withdrawal", "无"],
        ["专线重复投诉率", "dedicated_line_repeat_complaint_rate", "calculate-dedicated-line-repeat-complaint-rate", "result_dedicated_line_repeat_complaint", "无"],
        ["合计重复投诉率", "—", "calculate-combined-repeat-complaint-rate", "—", "专线、企宽、千里眼三项"],
        ["终端回收率", "terminal_recovery", "calculate-terminal-recovery", "result_terminal_recovery", "无"],
    ],
    [4.0, 5.2, 6.0, 5.0, 3.4],
    center_cols=(0,),
    size=8,
    header_size=8.5,
    note_text="注：完整 39 行由 build_skill_registry 生成，此处仅列跨技能依赖较多、最容易算错顺序的几条。",
)
p("这张表还解决了执行顺序问题。汇总类指标（商客新装报障率、合计重复投诉率）依赖分项结果，"
  "如果分项没算就直接跑汇总，会得到基于旧数据的错误结果。关联表里显式声明 upstream_skills 之后，"
  "检索层可以在执行前检查前置结果是否存在，不存在就提示先跑分项，而不是让用户自己去猜顺序。")

h2("4.7　反例规范")
p("反例是本方案里最容易被跳过、但收益最高的一个字段。孪生技能的正例几乎一样，只有反例能给出边界。"
  "每张卡至少写 1 条，且必须与某个孪生技能互斥。")
table(
    "孪生技能组与必须声明的反例",
    ["孪生组", "涉及技能", "唯一区分维度", "必须写的反例"],
    [
        ["新装报障率", "企宽 / 专线 / 商客", "business_object、datasets", "另两条业务线的同名指标"],
        ["企宽清单采集", "派单口径新装 / 报表 47422 / 报表 38598", "report_no", "另两个报表口径"],
        ["撤退与退单", "专线撤退率 / 企宽退单率 / 企宽撤退合并 / 撤退原因", "numerator_rule", "其余三种分子口径"],
        ["重复投诉", "专线专网 / 千里眼 / 加权合计 / 企宽手工", "object、时间窗", "其余三种对象与窗口"],
        ["省级与地市版", "bycity 下 6 个 / 根目录同名", "dimension_level", "另一种维度层级"],
        ["终端", "回收 / 利旧 / 装机利旧 / 库存利旧 / 采集", "stage", "其他阶段"],
    ],
    [2.8, 5.4, 4.0, 3.8],
    center_cols=(0,),
)

h2("4.8　一致性与版本")
p("卡片与 SKILL.md 漂移是这类方案最常见的死法：半年后卡片说一套、文档说另一套，谁也不知道该信哪个。"
  "处理办法是把卡片定义为“编译产物”，并在 CI 里做一致性校验。")
code('''# 生成（开发机 / CI 均执行同一命令）
python tools/build_skill_registry.py --skills skills --out config/skill_registry

# 校验（CI 必过门禁）：生成结果与仓库内文件逐字节一致
python tools/build_skill_registry.py --check --skills skills --out config/skill_registry''')
p("校验不通过说明有人改了 SKILL.md 或 argparse 却没有重新生成卡片，CI 直接失败，从机制上杜绝两套真相。")

h2("4.9　验收标准")
table(
    "实体库验收标准",
    ["项", "标准", "验证方法"],
    [
        ["完整性", "39/39 张卡通过 JSON Schema 校验", "CI 校验脚本"],
        ["一致性", "生成物哈希与仓库一致，0 漂移", "build_skill_registry --check"],
        ["区分性", "6 组孪生技能的混淆问法 Top1 准确率 100%", "专项评测集"],
        ["可解释", "每张卡能回答“为什么不是那个技能”", "反例字段非空"],
        ["参数", "必填参数与脚本 argparse 完全一致", "AST 对比"],
    ],
    [2.2, 8.0, 5.8],
    center_cols=(0,),
)

# ============================================================ 5 检索与匹配
h1("5　交付物三：检索与匹配")

h2("5.1　三路召回总览")
p("阶段③的召回不是单路，而是三路并行：自建关键词检索、可选的向量语义检索，以及运行时原生的技能检索。"
  "三路各自给出候选与名次，再由 RRF 按名次融合。这样做的关键好处是不需要把 BM25 分数、余弦相似度、"
  "模型置信度换算到同一个量纲——它们本来就不可比，按名次融合才稳。")
table(
    "三路召回的能力与边界",
    ["召回路", "原理", "优势", "局限", "本期"],
    [
        ["关键词检索", "字段加权 BM25", "确定性高、可解释、零外部依赖", "同义词与口语覆盖不到就漏召回", "启用"],
        ["向量语义检索", "问法 embedding + 近邻", "能命中没提指标名的口语描述", "孪生技能易混，需模型服务", "预留"],
        ["原生技能检索", "运行时 skills_search（模型读 description 选择）", "零建设成本，覆盖面最广", "黑盒、不可解释、随描述漂移", "启用"],
    ],
    [3.0, 5.2, 4.2, 4.4, 1.2],
    center_cols=(0, 4),
)
p("三路的关系是互补而非替代。原生技能检索覆盖面广，但正是当前“命中不稳”的来源；关键词路确定性强，"
  "但依赖我们自己的词典建设。把两者放进同一套融合与约束框架里，才既能兜住长尾，又能在孪生技能上给出确定答案。")

h2("5.2　关键词召回")
p("关键词路是唯一必选的一路。39 张卡片文档极短，采用进程内 BM25 全量打分，无需倒排索引，"
  "单次查询成本可以忽略。分词在 jieba 精确模式基础上加载自定义词典，把标准词与全部别名作为词典项并提高权重，"
  "保证“新装报障率”不会被切碎。")
table(
    "字段加权方案",
    ["字段", "权重", "说明"],
    [
        ["display_name", "6.0", "中文名最直接，权重最高"],
        ["aliases", "4.0", "别名与历史叫法，覆盖口语"],
        ["examples", "2.0", "真实问法，最接近用户表达"],
        ["description", "1.0", "原始描述，召回兜底"],
        ["caliber.summary", "0.5", "口径描述，用于跨表述召回"],
        ["negative_examples", "-3.0", "命中反例则强降权"],
    ],
    [4.4, 2.6, 9.0],
    center_cols=(1,),
)
p("BM25 参数取 k1=1.2、b=0.75；对负例字段做减法而非过滤，保留“用户混着说”的场景。"
  "各路分数最后除以本路最大值归一化到 0～1，便于与向量路融合。")

h2("5.3　向量召回（可选）")
p("向量路本期默认关闭，但接口预留。真正值得向量化的是 examples（“问法 → 技能”），"
  "而不是技能描述本身：用户的口语分布与文档用词分布本来就不在同一空间，"
  "而现有 description 已经把同义词写满，等于作者已经替我们做了一轮人工扩召回。")
p("启用条件：examples 累计 200 条以上，且关键词路的 Recall@3 已无法通过补词典提升。"
  "模型建议 bge-m3 一类的多语向量，阈值起步取 0.62，按评测集标定。")

h2("5.4　原生技能检索（扩展路）")
p("原生技能检索指的是 agent 运行时自带的技能选择能力（图中 skills_search）。这部分能力不重造，"
  "检索层只做三件事：把原句与已识别的业务要素一起交给它、把它的返回规范化成统一的候选结构、给它一个独立的融合权重。")
code('''def native_recall(query: str, slots: dict, top_k: int = 10) -> list[Hit]:
    """把原生 skills_search 的返回规范化为统一候选。"""
    raw = runtime_skills_search(query=query, slots=slots, limit=top_k)
    hits = []
    for rank, item in enumerate(raw, start=1):
        card = registry.get(item["skill_id"])          # 必须能对上卡片
        if card is None:
            continue                                    # 对不上说明卡片缺了，记账而非丢
        hits.append(Hit(card=card, route="native", rank=rank))
    return hits''')
p("为什么放在第三路而不是唯一一路：它是黑盒，无法解释“为什么排第一”，也无法保证同一句话两次问得到同样结果；"
  "而且它完全依赖 description 的自由文本，恰恰是当前问题的来源。但它覆盖面比自建词典广，"
  "作为补召回很有价值，所以保留、但降权。")
table(
    "三路融合权重",
    ["召回路", "RRF 权重", "说明"],
    [
        ["关键词检索", "1.0", "确定性最高，作为主路"],
        ["原生技能检索", "0.8", "覆盖广但不可解释，降权"],
        ["向量语义检索", "0.7", "仅在启用后参与融合"],
        ["同一技能多路命中", "取最好名次", "不重复计分，避免被多路同时命中而虚高"],
    ],
    [4.2, 3.0, 8.8],
    center_cols=(0, 1),
)

h2("5.5　融合与约束重排")
p("融合只解决“排序”，不解决“区分”。区分必须靠硬约束：业务对象不匹配的技能，分数再高也要压下去。")
code('''S_rrf(d)   = Σ_r  1 / (60 + rank_r(d))                 # RRF，k 取 60
S_final(d) = S_rrf(d) × g_business × g_action × g_dim
            × g_dimension × g_data''')
table(
    "约束系数定义",
    ["约束", "匹配", "未知/未抽取", "冲突", "说明"],
    [
        ["g_business", "1.00", "0.55", "0.10", "企业宽带 vs 互联网专线属冲突"],
        ["g_action", "1.00", "0.80", "0.20", "要算数却召回取数技能，强降权"],
        ["g_dimension", "1.00", "0.70", "0.50", "要区县却只有省级版本"],
        ["g_data", "1.00", "1.00", "0.30", "依赖数据集近期无成功批次"],
    ],
    [2.6, 2.2, 3.2, 2.2, 5.8],
    center_cols=(1, 2, 3),
)
p("举例：用户问“专线新装报障率”，若三个新装报障率技能的文本分数是 0.93 / 0.90 / 0.89，"
  "纯相似度无法可靠区分；但一旦抽出 business=互联网专线，另外两条的 g_business 直接取 0.10，"
  "排序立刻分开。这就是“结构化约束优先于语义相似”的含义。")

h2("5.6　三态判定")
p("判定的目的是把“不确定”显式化，而不是强行给一个答案。四道门全部通过才允许执行。")
table(
    "三态判定规则",
    ["序号", "检查项", "不通过时的动作"],
    [
        ["G1", "候选为空", "NO_MATCH，说明能力边界并给出相近技能"],
        ["G2", "Top1 归一化分数 ≥ τ1（初始 0.42）", "CLARIFY，列出 Top3 让用户选"],
        ["G3", "Top1 与 Top2 分差 ≥ τ2（初始 0.18）", "CLARIFY，二选一提问"],
        ["G4", "必填参数齐全，或可由默认规则补齐", "CLARIFY，只问真正缺失且不可推断的参数"],
        ["G5", "依赖数据集在目标周期已有成功批次", "提示补数，或建议改用已有周期"],
        ["—", "全部通过", "EXECUTE，输出技能与参数"],
    ],
    [1.6, 8.4, 6.0],
    center_cols=(0,),
)
p("τ1 与 τ2 不靠拍脑袋。做法是先用评测集跑出全部问句的 Top1/Top2 分数分布，"
  "在网格上扫参，取（召回优先的）F1 最优点；上线后每季度用 router_log 的实际命中情况复核一次。")

h2("5.7　参数映射")
p("槽位到技能入参之间还需要一次映射，因为不同技能的入参形态不一样：有的收 --month，有的收 --start-date 与 --end-date，"
  "有的按维度拆成了 bycity 版本。映射表是确定性的，写死即可，不需要模型参与。")
table(
    "槽位到入参的映射",
    ["槽位", "目标入参", "转换规则"],
    [
        ["time + calendar_month", "--start-date / --end-date", "月初至月末"],
        ["time + report_month_26_25", "--month", "直接传 YYYY-MM，由脚本内部换算"],
        ["time + trailing_3_months", "--start-date / --end-date", "月报月前推两个月首日，至月末"],
        ["region", "--city", "地市名映射为标准名；全省则不下发"],
        ["dimension = county", "技能选型", "改调 bycity 版本，并追加区县映射表参数"],
        ["action", "技能选型", "collect / calculate / report 三类互斥"],
        ["未给出 mode", "--mode", "默认 both，与项目默认一致"],
    ],
    [4.4, 5.4, 6.2],
    center_cols=(0,),
)

h2("5.8　数据就绪预检")
p("技能命中但数据没取到，执行必然失败。把这一步前移到判定阶段，可以把“执行时报错”变成“提前提示补数”。"
  "项目里已经有现成实现，直接复用，不需要新写 SQL。")
code('''from storage.database import has_successful_coverage

def data_ready(card, period_start, period_end) -> bool:
    return all(
        has_successful_coverage(None, code, period_start, period_end)
        for code in card["datasets"]
    )''')
p("has_successful_coverage 查询 etl_run 中成功且无失败记录的批次，并排除已被数据保留策略清理的区间；"
  "_covered_by_intervals 还会把多次不连续的批次拼成完整区间。这正好符合“多批次拼接覆盖”的实际场景。")

h2("5.9　澄清协议")
p("澄清要克制。信息不足时一次性问清楚，比连续追问三轮更受欢迎；但问得太多同样招人烦。"
  "因此约定：每轮最多两个问题、优先选项化、已确认的槽位不再问。")
code('''{
  "decision": "CLARIFY",
  "skill": "calculate-qikuan-install-fault-rate",
  "confidence": 0.81,
  "missing": ["month"],
  "questions": [
    {
      "slot": "month",
      "type": "choice",
      "question": "要出哪个月的企宽新装报障率？",
      "options": ["2026-08", "2026-09", "2026-10"],
      "default": "2026-10"
    }
  ]
}''', 8.6)
table(
    "澄清策略",
    ["情形", "问法", "约束"],
    [
        ["缺月份", "选项化三选一，默认最近月报月", "不得开放式追问"],
        ["缺地市", "选项化：全省 / 11 地市", "全省为默认，可跳过"],
        ["两个技能同分", "二选一，附一句口径差异", "必须说明区别，不能只列名字"],
        ["参数不可推断", "只问缺的那一个", "每轮 ≤ 2 问"],
        ["能力外", "明确说明不支持，并给最接近的技能", "不得硬套一个技能"],
        ["连续 3 轮未收敛", "转为列出候选让用户直接点名技能", "避免死循环"],
    ],
    [3.0, 8.0, 5.0],
    center_cols=(0,),
)

h2("5.10　性能与容量")
table(
    "性能指标",
    ["指标", "目标", "说明"],
    [
        ["单次检索延迟（不含模型）", "P95 < 80 ms", "39 张卡全量打分 < 5 ms，其余为网络与解析"],
        ["并发", "≥ 50 QPS", "无状态，可直接多进程"],
        ["卡片内存占用", "< 10 MB", "39 张卡含示例全文"],
        ["日志写入", "全量落库", "异步批量，单条 < 2 KB"],
        ["可用性", "跟随 MySQL", "无独立中间件依赖"],
    ],
    [4.6, 5.0, 6.4],
    center_cols=(1,),
)

# ============================================================ 6 接口
h1("6　接口与集成")

h2("6.1　MCP 工具契约")
p("检索层以 MCP 工具形式暴露，对应图中“skills/mcp 工具混合检索与匹配”。三个工具职责单一，"
  "可以独立调用，也可以由一次 skill_search 串起来。")
table(
    "MCP 工具契约",
    ["工具", "入参", "出参", "典型调用方"],
    [
        ["skill_search", "query、slots?、top_k=5", "candidates、decision、questions", "agent 主流程"],
        ["term_normalize", "text", "entities、unknown_terms", "调试 / 排查"],
        ["skill_preflight", "skill_id、params", "period_resolved、data_ready、missing", "执行前二次校验"],
    ],
    [3.0, 4.4, 5.6, 3.0],
    center_cols=(0,),
)

h2("6.2　返回体示例")
code('''{
  "decision": "EXECUTE",
  "skill_id": "calculate-qikuan-install-fault-rate",
  "display_name": "企宽新装报障率计算",
  "confidence": 0.91,
  "slots": {"action": "calculate", "business": "企业宽带",
            "indicator": "新装报障率", "region": "杭州", "month": "2026-10"},
  "params": {"start_date": "2026-08-01", "end_date": "2026-10-31", "mode": "both"},
  "candidates": [
    {"skill_id": "calculate-qikuan-install-fault-rate", "score": 0.91},
    {"skill_id": "calculate-commercial-customer-install-fault-rate", "score": 0.38},
    {"skill_id": "calculate-dedicated-line-install-fault-rate", "score": 0.33}
  ],
  "questions": []
}''', 8.6)

h2("6.3　与执行层对接")
p("检索层只输出调用指令，真正执行仍由 agent 按 SKILL.md 完成。这样既能保证技能脚本是唯一执行入口，"
  "也避免检索层因为要“代为执行”而承担写库风险。")
code('''用户问句
   → skill_search(query)                  # 返回 EXECUTE + skill_id + params
   → agent 读取 skills/<skill_id>/SKILL.md
   → skill_preflight(skill_id, params)    # 执行前再确认一次数据就绪
   → 按 SKILL.md 的“执行”章节运行脚本
   → 结果写入 result_* 与 metric_run
   → router_log 记录最终执行结果，用于后续评测''')

h2("6.4　命令行接口")
p("除 MCP 外，同时提供命令行入口，方便研发与业务人员单独验证，不依赖 agent 环境。")
code('''python -m skill_router search "杭州十月企宽新装报障率" --top-k 5
python -m skill_router normalize "帮我看看商宽新装保障率"
python -m skill_router preflight calculate-qikuan-install-fault-rate \\
    --start-date 2026-08-01 --end-date 2026-10-31''')

h2("6.5　部署形态")
table(
    "部署方案",
    ["项", "方案", "说明"],
    [
        ["进程", "Python 单进程 + stdio MCP", "随 agent 拉起，无需常驻端口"],
        ["依赖", "项目虚拟环境 + 4 个第三方包", "见 8.3，均为纯 Python"],
        ["数据库", "复用现有 MySQL", "新增 7 张表，不改动既有表"],
        ["配置", "config/router.toml", "阈值、权重、开关集中管理"],
        ["灰度", "shadow 模式", "只记录不执行，跑一周再放开"],
    ],
    [2.6, 6.4, 7.0],
    center_cols=(0,),
)

# ============================================================ 7 数据模型
h1("7　数据模型")

h2("7.1　表清单")
table(
    "新增表清单",
    ["表名", "用途", "预估行数"],
    [
        ["dict_term", "术语标准词", "300～600"],
        ["dict_term_alias", "术语别名", "800～1500"],
        ["skill_card", "技能卡主体（含完整 JSON）", "39"],
        ["skill_card_param", "技能卡参数（便于检索与校验）", "100 左右"],
        ["skill_card_dataset", "技能卡依赖数据集", "60 左右"],
        ["router_log", "检索日志", "按调用量，保留 180 天"],
        ["eval_case", "评测集与历次跑分", "200 + 快照"],
    ],
    [4.2, 8.4, 3.4],
    center_cols=(0,),
)

h2("7.2　核心 DDL")
code('''CREATE TABLE dict_term (
  term_id      BIGINT PRIMARY KEY AUTO_INCREMENT,
  canonical    VARCHAR(128) NOT NULL COMMENT '标准词',
  slot         VARCHAR(32)  NOT NULL COMMENT 'indicator|business|region|time|dimension|action',
  term_type    VARCHAR(32)  NOT NULL COMMENT '指标/对象/地域/时间/动作',
  scope        VARCHAR(64)  DEFAULT NULL COMMENT '生效范围，如 business=企业宽带',
  period_rule  VARCHAR(32)  DEFAULT NULL COMMENT 'calendar_month|report_month_26_25|trailing_3_months',
  version      VARCHAR(32)  NOT NULL DEFAULT 'v1',
  enabled      TINYINT(1)   NOT NULL DEFAULT 1,
  created_at   DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY uk_canonical_slot (canonical, slot)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE dict_term_alias (
  alias_id   BIGINT PRIMARY KEY AUTO_INCREMENT,
  term_id    BIGINT       NOT NULL,
  alias      VARCHAR(128) NOT NULL,
  weight     DECIMAL(4,2) NOT NULL DEFAULT 1.00,
  source     VARCHAR(64)  DEFAULT NULL,
  confidence DECIMAL(4,2) DEFAULT NULL,
  UNIQUE KEY uk_alias (alias),
  KEY idx_term (term_id),
  CONSTRAINT fk_alias_term FOREIGN KEY (term_id) REFERENCES dict_term(term_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE skill_card (
  skill_id        VARCHAR(128) PRIMARY KEY,
  display_name    VARCHAR(128) NOT NULL,
  metric_code     VARCHAR(64)  DEFAULT NULL,
  action          VARCHAR(16)  NOT NULL,
  domain          VARCHAR(64)  NOT NULL,
  business_object VARCHAR(64)  NOT NULL,
  dimension_level VARCHAR(64)  NOT NULL DEFAULT 'province',
  negative_text   TEXT COMMENT '反例拼接文本，检索期降权用',
  card_json       JSON NOT NULL COMMENT '完整卡片',
  registry_hash   CHAR(64) NOT NULL COMMENT '生成物一致性校验',
  updated_at      DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE router_log (
  log_id        BIGINT PRIMARY KEY AUTO_INCREMENT,
  session_id    VARCHAR(64),
  user_query    TEXT NOT NULL,
  slots_json    JSON,
  candidates    JSON,
  decision      VARCHAR(16) NOT NULL,
  chosen_skill  VARCHAR(128),
  clarify_round TINYINT DEFAULT 0,
  final_skill   VARCHAR(128),
  final_params  JSON,
  executed      TINYINT(1) DEFAULT 0,
  metric_run_id BIGINT DEFAULT NULL COMMENT '执行后回填，与结果表关联',
  created_at    DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  KEY idx_session (session_id),
  KEY idx_created (created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;''', 8.0)

h2("7.3　索引与容量")
bullet("dict_term_alias.alias 建唯一索引，既是检索入口也是“一别名一去向”的强制手段。")
bullet("skill_card 全表仅 39 行，可整体加载进内存，不必为检索建索引。")
bullet("router_log 按 created_at 建索引，按月归档；单条日志控制在 2 KB 以内，避免用户原文里的长文本。")
bullet("评测快照单独存放，不写入 router_log，避免日志表被历史跑分污染。")

# ============================================================ 8 工程
h1("8　工程实施")

h2("8.1　代码结构")
p("新增一个独立包 skill_router，与 collector、metrics、storage 平级，互不依赖反向引用。")
code('''skill_router/
├── __init__.py
├── registry.py        # 技能卡加载、校验、内存索引
├── terms.py           # 术语表访问与缓存
├── extract.py         # 分词、实体识别、时间与地名字典
├── normalize.py       # 最长匹配归一化
├── slots.py           # 槽位聚合与冲突消解
├── params.py          # 槽位 → 入参、期间解析
├── retrieve.py        # BM25 / 预留向量接口
├── rank.py            # RRF 融合 + 约束重排
├── decide.py          # 三态判定 + 阈值
├── clarify.py         # 澄清问题生成
├── preflight.py       # 数据就绪（复用 storage.database）
├── cli.py             # 命令行入口
├── mcp_server.py      # MCP 工具封装
├── eval/              # 评测集与跑分
└── data/              # 种子词典（地市、动作、停用词）
config/skill_registry/ # 39 张技能卡（生成物）
sql/create_skill_router.sql
tools/build_skill_registry.py
tests/test_skill_router_*.py''', 8.4)

h2("8.2　模块与函数契约")
table(
    "核心模块契约",
    ["模块", "入口", "职责", "返回"],
    [
        ["registry", "load_cards(dir)", "读取并校验 39 张卡，建内存索引", "list[Card]"],
        ["normalize", "normalize(text)", "最长匹配 + 模糊兜底", "(entities, unknown)"],
        ["slots", "fill(entities)", "聚合槽位、消解冲突", "dict[slot, value]"],
        ["params", "resolve(card, slots)", "期间解析、入参映射、默认补齐", "(params, missing)"],
        ["retrieve", "search(query, slots, k)", "BM25 召回", "list[Hit]"],
        ["rank", "fuse(hits, slots)", "RRF 融合 + 约束重排", "list[Scored]"],
        ["decide", "judge(scored, params)", "G1～G5 判定", "Decision"],
        ["clarify", "build(decision)", "生成澄清问题", "list[Question]"],
        ["preflight", "check(card, params)", "数据就绪预检", "bool"],
    ],
    [2.2, 4.6, 6.4, 2.8],
    center_cols=(0,),
)

h2("8.3　依赖清单")
p("全部为纯 Python 包，不需要编译环境；ES 相关依赖仅在启用文档知识库时安装。")
table(
    "新增依赖",
    ["包", "版本", "用途", "是否必需"],
    [
        ["jieba", "0.42.1", "中文分词与自定义词典", "必需"],
        ["rank-bm25", "0.2.2", "BM25 打分", "必需"],
        ["rapidfuzz", "3.x", "编辑距离模糊匹配", "必需"],
        ["PyYAML", "6.x", "解析 agents/openai.yaml", "必需"],
        ["elasticsearch", "8.x", "文档知识库检索（后续）", "可选"],
    ],
    [3.2, 2.2, 7.0, 3.6],
    center_cols=(0, 1, 3),
)

h2("8.4　配置项")
table(
    "核心配置项（config/router.toml）",
    ["配置", "默认值", "说明"],
    [
        ["threshold.tau1", "0.42", "Top1 绝对分门槛"],
        ["threshold.tau2", "0.18", "Top1 与 Top2 分差门槛"],
        ["weight.fields", "见 5.2", "字段权重表"],
        ["constraint.g_business", "1.0 / 0.55 / 0.10", "匹配 / 未知 / 冲突"],
        ["clarify.max_questions", "2", "每轮提问上限"],
        ["clarify.max_rounds", "3", "超过则转候选直选"],
        ["retrieve.vector_enabled", "false", "向量路开关"],
        ["retrieve.shadow_mode", "true", "只记录不执行"],
    ],
    [5.4, 4.0, 6.6],
    center_cols=(0, 1),
)

h2("8.5　测试策略")
table(
    "测试分层",
    ["层次", "范围", "用例数", "门禁"],
    [
        ["单元测试", "归一化、槽位、期间解析、判定规则", "≥ 60", "CI 必过"],
        ["契约测试", "39 张卡 JSON Schema 与 argparse 一致性", "39", "CI 必过"],
        ["集成测试", "端到端 30 个真实问题", "30", "CI 必过"],
        ["回归评测", "200 条评测集跑分", "200", "发布前必过"],
        ["影子对比", "线上流量只记录，人工抽检", "1 周", "灰度准入"],
    ],
    [2.6, 7.4, 2.6, 3.4],
    center_cols=(0, 2),
)

# ============================================================ 9 实施计划
h1("9　实施计划")

h2("9.1　里程碑与工作量")
table(
    "里程碑",
    ["里程碑", "内容", "主要产出", "人日", "验收"],
    [
        ["M0", "技能盘点与注册表生成器", "build_skill_registry.py、39 卡骨架", "3", "生成结果可复现"],
        ["M1", "术语库与归一化器", "术语表、normalize.py、单测", "6", "术语命中率 ≥ 95%"],
        ["M2", "技能卡人工校对", "39 张卡补全语义、示例、反例", "5", "业务方签字"],
        ["M3", "检索、判定、澄清与 MCP", "retrieve/rank/decide/clarify/mcp_server", "8", "端到端跑通"],
        ["M4", "评测集与调参", "200 条问法、跑分报告", "5", "达到验收指标"],
        ["M5", "（可选）ES 与文档知识库", "索引、同步任务、融合排序", "6", "召回有提升"],
        ["合计", "主体 M0～M4", "—", "27", "—"],
    ],
    [1.8, 5.2, 5.6, 1.8, 3.0],
    center_cols=(0, 3),
)

h2("9.2　人员分工")
table(
    "角色与投入",
    ["角色", "职责", "投入"],
    [
        ["后端研发", "包实现、MCP 封装、测试与调参", "1 人全职"],
        ["业务/数据", "术语评审、卡片语义校对、评测集标注", "1 人半职"],
        ["平台运维", "数据库变更、部署与灰度", "0.2 人"],
    ],
    [3.4, 9.6, 3.0],
    center_cols=(2,),
)

h2("9.3　进度安排")
p("按两人并行、每周 5 个工作日安排，6 周交付（含 1 周缓冲）。")
table(
    "周次安排",
    ["周次", "研发", "业务/数据", "里程碑"],
    [
        ["W1", "M0 生成器 + 骨架；术语表结构", "术语候选评审（第一批）", "M0"],
        ["W2", "M1 归一化器 + 单测", "术语评审定稿；卡片语义校对", "M1 部分"],
        ["W3", "M2 卡片联调；检索骨架", "39 卡逐张确认；示例问法撰写", "M2"],
        ["W4", "M3 召回、重排、判定、澄清", "评测集标注 100 条", "M3 部分"],
        ["W5", "M3 MCP 封装；联调", "评测集补至 200 条；试跑", "M3"],
        ["W6", "M4 调参、影子模式、交付", "验收与签字", "M4"],
    ],
    [1.4, 6.6, 6.0, 2.0],
    center_cols=(0, 3),
)

h2("9.4　上线与回滚")
p("上线分三步：影子模式、灰度、全量。影子模式下检索结果只写 router_log 不执行，"
  "用一周真实流量验证命中情况，人工抽检 100 条，准确率达标后再放开执行。")
bullet("回滚开关：retrieve.shadow_mode 置回 true，或在 MCP 注册表里摘掉三个工具，即可完全下线。")
bullet("数据回滚：新增 7 张表与 39 行卡片，卸载时直接 drop，不影响任何既有表。")
bullet("口径回滚：期间规则与卡片字段均为配置，改回旧值无需改代码。")

# ============================================================ 10 评测
h1("10　评测与验收")

h2("10.1　评测集构造")
p("评测集是这个项目最贵的资产，必须来自真实对话，不能自己编。首批 200 条，构成如下。")
table(
    "评测集构成",
    ["类型", "条数", "目的"],
    [
        ["常规问法", "117", "39 个技能 × 3 条，覆盖主要业务线"],
        ["孪生混淆", "30", "6 组孪生技能 × 5 条，专测区分能力"],
        ["口语化 / 错词", "23", "保障率、商宽、重投率等别名表达"],
        ["参数缺失", "20", "只给指标不给时间/地域，测澄清"],
        ["能力外", "10", "系统不支持的问法，测 NO_MATCH"],
    ],
    [3.6, 2.6, 9.8],
    center_cols=(0, 1),
)

h2("10.2　指标定义")
table(
    "评测指标",
    ["指标", "定义", "目标"],
    [
        ["Recall@3", "正确技能出现在前 3 的比例", "≥ 95%"],
        ["Top1 准确率", "Top1 即为正确技能的比例", "≥ 85%"],
        ["槽位准确率", "四类槽位逐项比对正确的比例", "≥ 90%"],
        ["误执行率", "判为 EXECUTE 但技能错误的占比", "≤ 1%"],
        ["澄清率", "判为 CLARIFY 的占比", "≤ 25%"],
        ["澄清收敛率", "澄清后一轮内命中的比例", "≥ 90%"],
    ],
    [3.4, 9.2, 3.4],
    center_cols=(0, 2),
)

h2("10.3　跑分流程")
code('''# 1. 导入评测集
python -m skill_router.eval import --file eval/cases_200.xlsx

# 2. 跑分（输出混淆矩阵与逐条明细）
python -m skill_router.eval run --config config/router.toml --out eval/report

# 3. 参数网格搜索（仅调 τ1/τ2 与 g 系数）
python -m skill_router.eval tune --grid eval/grid.json''')
p("每次调整术语库、卡片或系数，都必须重跑一遍并留档。跑分结果附在发布说明里，作为“更准了”的证据，"
  "而不是凭感觉声称优化。")

h2("10.4　持续迭代")
bullet("每周用 router_log 抽样 20 条人工标注，错误样本进评测集，形成数据飞轮。")
bullet("每月复核一次 τ 值，避免业务用语漂移后阈值失准。")
bullet("每季度做一次孪生技能专项回归，业务口径调整时同步更新卡片与反例。")

# ============================================================ 11 风险
h1("11　风险与应对")
table(
    "风险清单",
    ["序号", "风险", "影响", "应对"],
    [
        ["R1", "卡片与 SKILL.md 漂移", "检索依据失真", "卡片设为生成物，CI 一致性校验"],
        ["R2", "期间口径被改错", "指标不可比且不易发现", "period_rule 单点配置 + 单测覆盖"],
        ["R3", "孪生技能误命中", "算错业务线", "槽位硬过滤 + 专项评测集"],
        ["R4", "过度澄清", "体验下降，用户改用人话直呼技能名", "每轮 ≤ 2 问、可选项化、3 轮转直选"],
        ["R5", "数据未就绪仍执行", "任务失败或算了空数据", "G5 预检复用 etl_run 覆盖判断"],
        ["R6", "术语评审拖期", "M2 整体后延", "先用自动候选上线，术语增量迭代"],
        ["R7", "无 ES 环境", "向量路无法启用", "默认关闭，关键词路已可满足指标"],
        ["R8", "影子期流量不足", "灰度结论不充分", "用评测集补足，延长影子期至两周"],
    ],
    [1.4, 3.8, 4.4, 6.4],
    center_cols=(0,),
)

# ============================================================ 12 待决策
h1("12　待决策事项")
p("以下事项需要业务或运维方确认后才能进入 M2/M3，建议在项目启动会上一次性拍定。")
table(
    "待决策事项",
    ["序号", "事项", "建议方案", "决策人"],
    [
        ["D1", "是否有可用 ES 环境与容器权限", "本期不用，接口预留", "平台运维"],
        ["D2", "是否有内网 embedding 服务", "本期不用", "平台运维"],
        ["D3", "“保障率”等历史用词是否统一治理", "术语库先兼容，文档逐步收敛", "业务方"],
        ["D4", "检索层是否允许调用大模型", "仅兜底与话术，主链路走规则", "业务 + 安全"],
        ["D5", "命中后是否直接执行（会写库）", "强制 preflight + 高风险二次确认", "业务方"],
        ["D6", "评价基线如何取", "以首批 200 条人工标注为基线", "业务方"],
    ],
    [1.4, 5.6, 6.4, 2.6],
    center_cols=(0, 3),
)

note("下一步", "建议先用 M0 的生成器把 39 张卡自动跑出来，用真实结果对齐一次预期，再决定是否进入 M1。"
            "这一步只需 3 人日，但能提前暴露绝大多数卡片字段设计问题。")

# ============================================================ 13 闭环
h1("13　闭环、价值与演进")
p("前面十二章讲的是怎么建。这一章用一次真实的调用把四个阶段串起来，说明三类交付物各自卡在什么位置、"
  "没有它会怎样，以及这套机制接下来往哪里长。")

h2("13.1　一次完整闭环")
p("用户说：“帮我查一下杭州 10 月份的企宽新装报障率。”这句话里已经有地域、时间、业务对象和指标，"
  "信息是完整的，所以四个阶段应当一次走通、不触发澄清。")
table(
    "一次完整调用在四个阶段上的实际产物",
    ["阶段", "本次输入", "本次实际结果", "交给下一步"],
    [
        ["① 初步识别", "杭州 10 月份 企宽 新装报障率",
         "业务要素：region=杭州(city)、time=2026-10、business=企宽、indicator=新装报障率、action=查",
         "业务要素对象"],
        ["② 参数标准化", "业务要素对象",
         "企业宽带、2026-10、杭州（city）；三个槽位全部标准化，无缺失",
         "结构化槽位 + 待定参数"],
        ["③ 混合检索", "标准词 + 原句",
         "三路召回 → RRF 融合 → 约束重排：企宽新装报障率 0.91、商客 0.38、专线 0.33",
         "Top1 技能与分差 0.53"],
        ["④ 校验与执行", "Top1 + 槽位",
         "期间规则 trailing_3_months → 2026-08-01 至 2026-10-31；两个源数据集已覆盖该区间；判定 EXECUTE",
         "调用指令 + 返回结果对象"],
    ],
    [2.6, 4.4, 7.4, 3.6],
    center_cols=(0,),
)
p("注意第④阶段的期间解析：如果按自然月算成 10-01 至 10-31，结果会“看起来对、实际错”。"
  "这也是为什么期间规则必须放在技能卡里声明，而不能在抽取阶段直接用日期替换月份。")

h2("13.2　三类交付物在闭环中的位置")
table(
    "交付物与闭环的对应关系",
    ["交付物", "支撑阶段", "没有它会怎样", "验收指标"],
    [
        ["专业术语库", "阶段②", "“企宽”“保障率”这类说法时对时错，召回随问法漂移", "术语覆盖率 ≥ 95%，误映射率 ≤ 1%"],
        ["业务指标实体库", "阶段③", "相似指标分不开，命中了口径不同的孪生技能", "孪生组 Top1 准确率 100%"],
        ["精准匹配能力", "阶段③④", "技能选对但参数缺，或反复追问仍不收敛", "误执行率 ≤ 1%，澄清率 ≤ 25%"],
    ],
    [3.2, 2.4, 7.4, 5.0],
    center_cols=(0, 1),
)

h2("13.3　能力演进路线")
p("这套机制不是一次建成，而是按“先确定、再语义、后编排”的顺序长。每一步都有明确的触发条件，"
  "不到条件就不做，避免为尚未出现的问题提前付费。")
table(
    "演进路线",
    ["阶段", "建设内容", "触发条件"],
    [
        ["一期（本期）", "术语库、实体库、关键词 + 原生双路召回、硬约束、澄清闭环", "立项即启动"],
        ["二期", "向量召回、examples 扩充、阈值季度复核", "examples 累计 ≥ 200 条"],
        ["三期", "Elasticsearch 文档知识库（口径文档、操作手册、历史问答）", "技能数 > 80，或需要检索长文本"],
        ["四期", "跨技能编排（一句话串多个技能、自动串联取数与算数）", "单技能 Top1 稳定 ≥ 90% 之后"],
    ],
    [3.0, 9.4, 5.6],
    center_cols=(0,),
)

h2("13.4　价值小结")
p("对 FDE：把“试错式提问”变成“一次说清就能算对”，减少来回确认和重算；"
  "对业务：同一个指标在全省范围内只有一种叫法、一种口径，月报之间才可比；"
  "对研发：新增技能只需要补一张结构化卡片，检索层不需要改代码。")
p("更长远的价值在于，术语库与实体库会随着使用不断变厚：每一次澄清、每一次纠正，都会变成一条新的别名、"
  "一条新的反例、一条新的示例问法。用得越多，命中越准，这套资产是复利的。")

# ============================================================ 附录
h1("附录 A　39 个技能清单", pb=True)

APPENDIX_A = [
    ("1", "calculate-commercial-customer-install-fault-rate", "算数", "新装质量", "企宽+专线结果表"),
    ("2", "calculate-opening-withdrawal-rate", "算数", "专线开通与撤退", "integration_opening"),
    ("3", "calculate-manual-qikuan-withdrawal-reasons", "算数(手工)", "专线开通与撤退", "上传 Excel"),
    ("4", "calculate-manual-qikuan-stock", "算数(手工)", "企宽经营", "上传 Excel"),
    ("5", "calculate-qianliyan-repeat-complaint-rate", "算数", "投诉质量", "eoms_complaint"),
    ("6", "calculate-orchestration-opening-metrics", "算数", "专线开通与撤退", "orch_opening"),
    ("7", "calculate-combined-repeat-complaint-rate", "算数", "投诉质量", "三份结果 JSON"),
    ("8", "calculate-manual-qikuan-repeat-complaint-rate", "算数(手工)", "投诉质量", "大音平台 Excel"),
    ("9", "bycity/generate-monthly-report-ppt-by-city", "汇报", "月报汇报", "结果表"),
    ("10", "calculate-manual-qikuan-withdrawal-rate", "算数(手工)", "专线开通与撤退", "上传 Excel"),
    ("11", "calculate-manual-withdrawal-reasons", "算数(手工)", "专线开通与撤退", "上传 Excel"),
    ("12", "collect-eoms-service-opening", "采集", "终端与利旧", "EOMS 服务类开通"),
    ("13", "calculate-terminal-installation-reuse", "算数", "终端与利旧", "一体化+EOMS 开通"),
    ("14", "calculate-qikuan-install-fault-rate", "算数", "新装质量", "youshu_install/complaint"),
    ("15", "collect-orchestration-install", "采集", "专线开通与撤退", "orch_install"),
    ("16", "generate-monthly-report-ppt", "汇报", "月报汇报", "结果表 + 手工 JSON"),
    ("17", "bycity/calculate-orchestration-opening-metrics-by-city", "算数", "专线开通与撤退", "orch_opening"),
    ("18", "calculate-terminal-reuse", "算数", "终端与利旧", "出库+库存中间表"),
    ("19", "calculate-terminal-recovery", "算数", "终端与利旧", "源快照"),
    ("20", "collect-eoms-complaints", "采集", "投诉质量", "eoms_complaint"),
    ("21", "collect-integration-terminal-materials", "采集", "终端与利旧", "一体化出入库"),
    ("22", "bycity/collect-orchestration-opening-by-city", "采集", "专线开通与撤退", "orch_opening"),
    ("23", "calculate-qikuan-opening", "算数", "企宽经营", "装机报结快照"),
    ("24", "calculate-dedicated-line-repeat-complaint-rate", "算数", "投诉质量", "eoms_complaint"),
    ("25", "calculate-terminal-inventory-reuse", "算数", "终端与利旧", "库存快照"),
    ("26", "calculate-qikuan-activation-silence", "算数", "企宽经营", "手工清单+装机清单"),
    ("27", "collect-integration-opening", "采集", "专线开通与撤退", "integration_opening"),
    ("28", "collect-integration-terminal-removal", "采集", "终端与利旧", "integration_removal_order"),
    ("29", "collect-integration-terminal-inventory", "采集", "终端与利旧", "终端在库快照"),
    ("30", "bycity/calculate-orchestration-automation-metrics-by-city", "算数", "专线开通与撤退", "自动率中间表"),
    ("31", "collect-youshu-qikuan-install-completed", "采集", "企宽经营", "报表 38598"),
    ("32", "collect-eoms-terminal-removal", "采集", "终端与利旧", "eoms_service_removal_order"),
    ("33", "bycity/calculate-terminal-recovery-by-city", "算数", "终端与利旧", "result_terminal_recovery"),
    ("34", "collect-youshu-complaints", "采集", "投诉质量", "youshu_complaint"),
    ("35", "collect-youshu-install-list", "采集", "企宽经营", "报表 47422"),
    ("36", "collect-orchestration-opening", "采集", "专线开通与撤退", "orch_opening"),
    ("37", "calculate-dedicated-line-install-fault-rate", "算数", "新装质量", "orch_install+eoms"),
    ("38", "collect-youshu-install", "采集", "企宽经营", "youshu_install"),
    ("39", "bycity/calculate-opening-withdrawal-metrics-by-city", "算数", "专线开通与撤退", "integration_opening"),
]
p("分布：采集 14 个（含地市版 1 个）、算数 23 个（含手工 5 个、地市版 4 个）、汇报 2 个（含地市版 1 个），"
  "地市版合计 6 个。本表为卡片骨架，示例与反例需业务方逐卡确认。", size=10)
table(
    "39 个技能清单",
    ["序号", "技能 ID", "类别", "业务域", "主要数据源"],
    APPENDIX_A,
    [1.0, 6.6, 1.5, 2.6, 4.3],
    center_cols=(0, 2),
    size=8,
    header_size=8.5,
)

h1("附录 B　术语种子数据")
table(
    "术语种子（节选）",
    ["别名 / 口语", "标准词", "槽位", "备注"],
    [
        ["保障率、故障率、报障比", "报障率", "indicator", "README 已明确禁用“保障率”"],
        ["撤单率、撤退率、撤单占比", "撤退单率", "indicator", "与“退单率”分子口径不同"],
        ["退单率（企宽）", "企宽退单率", "indicator", "仅 OP_REMARK=退单完成"],
        ["重投率、重复投诉比", "重复投诉率", "indicator", "—"],
        ["企宽、商宽、企业宽带、政企宽带", "企业宽带", "business", "有数平台口径"],
        ["专线、IP 专线、互联网专线", "互联网专线", "business", "与云专线、传输专线互斥"],
        ["千里眼、视频监控", "千里眼", "business", "EOMS 业务类别"],
        ["商客、政企客户", "商客", "business", "企宽+专线汇总口径"],
        ["在网数、净增、存量", "企宽存量", "indicator", "手工 Excel 口径"],
        ["装机、新装", "需区分", "action", "派单口径与报结口径不可混用"],
        ["杭州市、杭、杭州分公司", "杭州", "region", "11 地市之一"],
        ["区县、区县级、县域", "county", "dimension", "仅 bycity 技能支持"],
        ["10 月的报障率", "2026-10 + trailing_3_months", "time", "前两个月加本月"],
        ["10 月的撤退率", "2026-10 + report_month_26_25", "time", "上月 26 日至本月 25 日"],
        ["10 月的开通量", "2026-10 + calendar_month", "time", "自然月"],
    ],
    [4.6, 3.8, 2.0, 5.6],
    center_cols=(2,),
    size=8.5,
)

h1("附录 C　技能卡模板")
p("新建技能时复制以下模板，除 params 由生成器填充外，其余字段需人工补全。all 字段缺省即视为未完成，CI 会拒绝。")
code('''{
  "schema_version": "1.0",
  "skill_id": "<目录名，全局唯一>",
  "display_name": "<中文显示名>",
  "metric_code": "<与 metric_run 对齐，可为空>",
  "action": "collect | calculate | report",
  "domain": "<专线开通与撤退|投诉质量|新装质量|终端与利旧|企宽经营|月报汇报>",
  "business_object": "<企业宽带|互联网专线|千里眼|商客|终端|通用>",
  "dimension_level": ["province"],
  "aliases": ["<常用叫法>", "<历史错词>"],
  "examples": ["<真实问法 ≥ 3 条>"],
  "negative_examples": ["<不归本技能管的说法 ≥ 1 条>"],
  "datasets": ["<config/datasets.py 中的编码>"],
  "upstream_skills": [],
  "params": [],
  "result_tables": ["<result_* 表名>"],
  "caliber": {"summary": "<一句话口径>", "version": "v1", "notes": []},
  "entry_script": "<metrics/... 或 collector/...>",
  "verification": []
}''', 8.0)

h1("附录 D　澄清话术模板")
table(
    "澄清话术",
    ["场景", "话术示例", "设计要点"],
    [
        ["缺月份", "要出哪个月的数据？（2026-08 / 2026-09 / 2026-10）", "给选项，默认最近月报月"],
        ["缺地市", "统计范围是全省，还是某个地市？", "全省为默认，允许跳过"],
        ["两个技能相近", "您是要「企宽新装报障率」还是「商客新装报障率」？前者只看企宽，后者合并企宽与专线。",
         "必须说明口径差异"],
        ["能力外", "目前没有这个指标。最接近的是「专线新装报障率」，需要我按它算吗？", "给替代方案"],
        ["数据未就绪", "该周期的源数据还没取到，要我先跑一次取数吗？", "把补数作为下一步动作"],
    ],
    [2.8, 9.0, 4.2],
    center_cols=(0,),
)

p("（全文完）", indent=False, align=WD_ALIGN_PARAGRAPH.CENTER, color=C_LIGHT, space_after=0)
