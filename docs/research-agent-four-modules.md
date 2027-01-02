# AutoResearch-Agent 四个核心模块研发大纲

2026-12-20 · 设计草案 · 以下新增接口、文件名和验收条件均为提议。首版面向本地单人工作台和可重复的计算实验。

[Agent 强化计划表](agent-strengthening-plan.md) · 先完成独立评测与联网验证，再推进 P11–P15。P11、P12 已有本地首版，效果待测。

## 目标与示例

让研究者看清系统为什么继续检索、哪些证据会推翻假设、下一次实验能检验什么，以及别人能否复现结果。

用仓库自身的证据检索做首个示范课题：在每题最多返回六段引文时，按子问题检索能否比按论文轮流抽取找回更多关键证据？

1. 决策器发现缺少比较基线和人工标签。前者生成补检任务，后者进入待标注队列。
2. 创新性模块查找已有的子问题分解和多文档证据检索方法，记录最相近方案。若已有同类方法，把目标改为在指定语料上复现其效果，保留原假设。
3. 评测模块冻结题目、语料与人工认可的证据集合。实验模块用相同输入和引文预算运行两种方法，评测模块分别计分。
4. 工作台展示逐题差异、漏检证据和复跑记录。没有人工标签时只能报告运行状态和输出差异，不能宣布方法更优。

现有 [三篇论文案例](../examples/research-execution/README.md) 可用于联调。题目和同义词已公开，正式验证需另设未参与调参的留出集。

## 一、自主研究决策

**用户入口**　在 Library 的 Research tasks 中增加“建议下一步”“按预算继续”和决策历史。默认保持离线。用户可为单次任务开启外部检索并限制次数。

**核心功能**　将问题拆成可验证子问题，为每项声明所需证据。按缺口选择本地查找、补检、核对冲突、请求标注、提出实验或停止。展示依据、预期收益、剩余额度和停止原因。

**实现方法**

- 复用 [ResearchTaskExecutor](../services/research_tasks.py) 的租约、步骤检查点和预算。新增 services/research_decision.py，输入当前证据快照、未解决问题、权限和累计用量，输出 Decision，包含动作、依据 ID、参数、预算上限和停止条件。
- 首版用规则选择动作。来源失效先重新核验，有冲突先查适用条件，缺少证据才扩大检索。后续模型可提议动作，执行器统一核验工具白名单、参数、权限与预算。
- 通过 [multi_search](../services/multi_source_search.py) 返回候选，沿用现有筛选与入库流程。新来源形成新快照，保留父计划，整条任务链共享预算。相同快照、动作和参数只提交一次。外部调用结果未知时先对账，避免重复付费。
- 连续两轮无新增可用证据时暂停并列出缺口。预算耗尽、用户取消或需要人工判断分别记录，均不得标记为研究成功。

**验收**　固定模拟检索响应，覆盖补检成功、无新增、来源变更、断点恢复和预算耗尽。默认模式外部请求为零。恢复后已完成步骤不重复执行。

**参考**　[Open Deep Research](https://github.com/langchain-ai/open_deep_research) 的研究任务分工和汇总流程。先沿用现有执行器，减少双重状态管理。

## 二、科研质量评测

**用户入口**　在 Reading & Evidence 增加盲审队列，在 Writing 展示逐条主张的证据状态。项目报告分列工程回归、人工质量和模型辅助评判。

**核心功能**　核对引文位置、语义支持、限定条件、跨论文可比性及遗漏证据。允许审核者标记支持、部分支持、矛盾、无关或无法判断，并保存理由和分歧。

**实现方法**

- 扩展 [evaluate_evidence.py](../evaluation/evaluate_evidence.py)，复用现有人工审核包。新增 evaluation/research_quality.py，将问题、主张、页码、引文、语料哈希、评审人和规则版本绑定。来源或主张变更后旧判断仅供历史查询。
- 盲审隐藏方法名，按同一问题与引文去重。争议条目交第二人复核。模型可推荐标签，不能写入人工金标准。测试集标签与执行器隔离。
- 定位准确率按正确定位条数除以已核验定位条数计算。严格支持率按完全支持条数除以已裁定且可判断的主张数计算，另报无法判断数与审核覆盖率。Recall@6 按每题前六条命中的去重金标准证据数除以该题金标准总数，再对有效题取平均。
- 分母为空时返回 null 并列出原因。CI 分开报告固定样例回归与质量变化，仅在数据版本相同、审核覆盖满足预设条件时比较质量。

**验收**　用手算样例验证重复引文、部分支持、零分母、分歧和过期标签。保留当前七条未审核样例的空指标行为。另用独立测试夹具验证计分，不将测试标签写入真实审核记录。

**参考**　[Ragas](https://github.com/explodinggradients/ragas) 的检索与回答分项评测，结合本项目的页码溯源和人工裁定。

## 三、创新性验证

**用户入口**　在 Compare 增加“查找相似工作”。研究者可编辑拟议贡献、检索式和时间范围，逐篇查看相同点、差异和反例。

**核心功能**　区分问题、方法、数据、评价指标和适用条件上的差异。输出最相近工作、已覆盖部分、待验证差异及检索盲区。

**实现方法**

- 扩展 [research_investigation.py](../services/research_investigation.py)，新增 services/novelty_review.py。将候选贡献拆成结构化要素，生成同义词、方法别名和反例检索式。保存检索源、时间、查询、结果数、失败状态和截止日期。
- 先检索本地文献，再按授权调用多源搜索。复用 DOI、arXiv 标识与来源去重。首版用关键词和字段匹配排序，后续用向量重排及引用网络扩展。排序分数仅用于确定阅读顺序。
- 对候选逐项建立差异表，每个判断绑定原文证据。摘要只能提供初筛线索。检索失败、仅有摘要、全文证据不足均单独标记。未找到近似工作时报告检索范围，不推断全球首创。
- 发现高度重合时将对应证据交回决策器，建议复现、调整研究问题或缩小贡献声明，保留用户原始版本。

**验收**　构造同一论文不同版本、换名同方法、同题不同方法、仅摘要、外部源超时五类样例。检查去重、差异依据及不确定性。使用人工确认的相近论文集合评估前十条召回率。

**参考**　[The AI Scientist](https://github.com/SakanaAI/AI-Scientist) 的研究想法生成与相似工作核查流程。将检索证据和最终判断分开保存。

## 四、自动实验与复现

**用户入口**　在 Data & Figures 增加实验方案、运行记录、对照比较及“按原配置复跑”。支持从研究假设创建实验，结果经确认后插入文稿。

**核心功能**　预先确定基线、变量、指标、数据划分、种子、重复次数和容差。保存失败运行、日志、结果和可下载的复现清单。

**实现方法**

- 新增 schemas/experiment_run.py 和 services/experiment_runner.py。ExperimentSpec 固定模板版本、输入哈希、参数、运行环境、资源限制和成功判据。每次执行生成独立 attempt_id，复跑关联原记录。
- 首版仅支持仓库内审核过的两个检索模板。复用 [后台任务](../services/research_jobs.py) 的任务管理机制，使用独立工作进程、只读输入、独立输出目录、超时取消和输出大小限制。禁止传入任意命令。未来执行外部代码须另建默认断网、无凭据、有资源配额的隔离环境。
- 校验结果结构和有限数值后，适配 [实验导入与报告](../services/experiments.py)。保存代码版本、未提交改动摘要、依赖锁、运行平台、输入文件哈希、种子、原始输出与日志。必要输入无法重建时明确标记不可完整复现。
- 确定性任务比较规范化输出哈希，浮点结果按预先声明的容差比较。按题配对报告两种方法的差值，保留失败样本。小样本报告描述性结果，不外推总体效果。

**验收**　同一配置可复跑并追溯。数据变更触发版本提示。超时、取消、异常输出和缺失依赖均留下失败记录，不污染已成功结果。报告中的数字能回查到具体运行和输入。

**参考**　[MLflow Tracking](https://github.com/mlflow/mlflow) 的运行记录、参数和产物管理，以及 [DVC](https://github.com/treeverse/dvc) 的数据版本与流水线复现。首版使用本地存储，后续按需增加适配器。

## 模块交接与开发顺序

四个模块沿用研究记录 run_id，通过 task_id、snapshot_hash 和上游产物 ID 关联。新增版本化记录，保留旧结果。输入变更只把受影响的下游结果标为过期。后台任务完成后重新校验输入版本再提交。

| 阶段 | 交付物 | 进入下一阶段的条件 |
|---|---|---|
| 1 评测基线 | 标签导入、计分、盲审和固定样例 | 手算结果一致，未审核数据不产生质量分 |
| 2 决策循环 | 决策记录、预算、补检和停止 | 离线模拟可回放，重复请求不重复提交 |
| 3 相似工作 | 检索日志、差异表、反例回传 | 已知同类方法被识别，来源失败不会误报创新 |
| 4 实验复现 | 两个模板、运行清单、配对报告 | 从研究问题到复跑结果全程可追溯 |

每阶段先写失败用例，再实现服务、持久化和界面。建议分别新增 tests/test_research_quality.py、tests/test_research_decision.py、tests/test_novelty_review.py、tests/test_experiment_runner.py，最终增加跨模块集成用例。CI 使用固定响应和小型本地语料，真实网络与付费模型另行评测。

首个可交付版本应允许用户从示范课题出发，查看每次决策依据、审阅相近论文、运行两种方法并复现差异。专家标签尚未就绪时，流程仍可演示，科学效果保持待验证。

## P6 离线盲审

在仓库根目录运行。输入使用研究任务评测的 results.json。新生成的独立盲审包不含方法名，保留原有 results-human-review.json 不变。

```powershell
python -m evaluation.research_quality blind examples/research-execution/results.json review.json
python -m evaluation.research_quality score examples/research-execution/results.json review.json
```

审核者对照语料原页，只填写 reviewer、reason 和 verdict，保留条目顺序。可选值为 support（完整支持）、partial（部分支持）、contradiction（矛盾）、unrelated（无关）、unclear（无法判断）。未审保留 null。这里判断引文对题目的支持程度，不能代替文稿主张审核。

可给 score 追加 --gold gold.json。文件结构为 {"snapshot_hash":"复制盲审包中的值","cases":{"题目ID":["证据ID"]}}，须由审核者独立提供完整相关证据集，包含检索未命中的证据。每轮每方法取前六个位置后去重计算召回。无金标准时召回为空，无可判定标签时严格支持率为空。文件哈希用于追踪版本，不认证审核者身份。

## 源码参考与本地取舍（2026-12-20）

- P6 [Ragas EvaluationResult](https://github.com/vibrantlabsai/ragas/blob/main/src/ragas/dataset_schema.py) 保留逐项分数并按指标聚合。本地 score 同时输出 rows 和 summary。先在同题内平均有效轮次，再对题目等权平均，附有效题数 questions 和有效轮数 observations。无有效值返回 null。
- P6 [MLflow MetricThreshold](https://mlflow.org/docs/latest/api_reference/_modules/mlflow/models/evaluation/validation.html) 区分绝对阈值与相对基线的变化。本地 paired_delta 是同题同轮 executor 减 baseline，再按题宏平均。严格支持率差值要求双方审核覆盖率均为 1。单方法均值可含部分审核，不能直接相减替代配对差值。跨版本严格支持率比较见下文。
- P7 [Open Deep Research](https://github.com/langchain-ai/open_deep_research/blob/main/src/open_deep_research/deep_researcher.py) 将 supervisor 和 supervisor_tools 分开。计划让决策器只提议动作，由已有执行器落实权限与预算。
- P8 [AI Scientist](https://github.com/SakanaAI/AI-Scientist/blob/main/ai_scientist/generate_ideas.py) 通过 check_idea_novelty 调用论文搜索。计划保留多轮查询和反例原文，检索失败单列。
- P9 [DVC reproduce](https://github.com/treeverse/dvc/blob/main/dvc/repo/reproduce.py) 将依赖图规划 plan_repro 与单阶段执行分开。计划根据上游输入版本决定哪些步骤需复跑。

以上为设计参考，未引入外部项目依赖。

## P6 双人盲审与跨版本比较

从两个研究任务结果报告生成共同盲审包。两名审核人各自拿到一份 pool.json 副本，独立填写为 a.json、b.json。输出文件使用新路径，避免覆盖历史记录。

```powershell
python -m evaluation.quality_review pool old.json new.json pool.json
python -m evaluation.quality_review merge old.json a.json b.json initial.json --other new.json > initial-audit.json
python -m evaluation.quality_review merge old.json a.json b.json final.json --other new.json --decision judge.json > final-audit.json
python -m evaluation.quality_review compare old.json new.json final.json --allowed-drop 0
```

首次合并保留每条原始意见与理由。pending 表示缺少意见，agreed 表示一致，disputed 表示有分歧。第三人使用空白 pool.json 副本，仅填写 disputed 对应的 uid，保存为 judge.json。裁定后为 resolved。无分歧可直接比较 initial.json。单报告审核可用原 blind 命令生成两份副本，merge 时省略 --other。审核者姓名仅做去空格及大小写检查，不提供身份认证。审计文件含审核人信息，应单独保管。

比较要求语料、问题和轮次一致。两版共用同一批标签。仅比较 executor 严格支持率，所有轮次都须审核完且有可判定项。每题先平均各轮，再按题等权平均。允许下降量为 0 到 1 的绝对值，默认 0。退出码 0 表示在容差内，1 表示回退，2 表示证据不足。自动化调用须同时检查 JSON 状态，命令行错误也可能返回非零。空检索结果会阻止通过，需检查对应题目。

## 工作台盲审入口

在 Reading & Evidence 展开 Blind evidence review，选择由 blind 或 pool 生成的 JSON。核对问题、引文、页码和当前记录中的匹配原文。若来源缺失或文字不匹配，请打开原始资料核查。填写 Reviewer、Verdict 和 Reason 后可跳转下一条待审项。Export review 导出可由 score 或 merge 读取的 JSON。切换项目或刷新前务必导出，浏览器不向服务端上传审核包。

独立裁定时先导入空白包，再选择首次 merge 生成的审计 JSON。界面按 uid 顺序核对后仅显示 disputed 条目。导出的 decision.json 用作 --decision。界面统计审核进度，最终快照、角色与评分校验由 Python 工具执行。

## 计分报告和文稿证据状态

用以下命令在项目根目录生成 JSON。review.json 可以是单人审核包或已合并的审核包。只有在审核者提供金标准后才添加 --gold gold.json。

```powershell
python -m evaluation.research_quality score examples/research-execution/results.json review.json | Set-Content -Encoding utf8 score.json
```

在 Reading & Evidence 展开 Evidence quality report，选择 score.json。表格显示两种方法的审核覆盖率、严格支持率、Recall@6 和配对变化（百分点），附有效问题数和轮数。Unavailable 表示缺少有效观察值。面板展示导入文件中的汇总与快照标识，不验证报告来源，不会将外部报告绑定到当前项目或改变文稿批准状态。

在 Writing 编辑器，逐段检查引用数量、缺失引用和当前修订最近一次模型评审的状态。展开状态可读理由。文稿有未保存改动或来源快照过期时，段落不显示旧模型意见。模型评审不等于独立人工裁定。

## P7 离线决策第一版

在 Library 的 Research tasks 选择已保存计划。Suggest next step 只读检查当前来源快照、状态、预算与依赖，显示下一步、剩余额度和证据缺口。Follow offline suggestions 在每个检查点前重新询问策略，携带 expected_step_id 提交；服务端在申请执行租约前核对步骤，并把采用的建议写入任务事件。Pause after this step 停止后续请求。原有 Continue task 仍按原计划执行。

证据模式会核查其他子问题，再列出没有有效引文的检索建议。研究模式在来源核验未找到有效引文时暂停引导，不自动进入综合分析。建议检索词来自未解决子问题，只有逐次授权后才会发往所选数据库。来源变更时应重新规划；遇到运行中的步骤先刷新，已中断的过期租约可用原 Run next step 恢复。语义可信度仍需人工确认。

原计划和全部派生计划共享根计划的步数、时间与引文上限，已有历史计划也按此规则读取。重新规划不会采用新填的额度。要调整上限，请使用 Increase task limits。同一组计划同时只执行一个步骤，过期租约按预留时间扣除一次。JSON 的 usage 为本计划用量，other_usage 为其余计划用量。界面与 Markdown 展示两者合计。

沿父子链，每个完成全部来源核验的计划计一轮。在相同来源快照下，连续两轮没有新增核验通过的引文 ID 时，离线引导暂停，要求人工检查。新增引文或快照变化会重置计数。仍可手动执行，外部自动补检尚未启用。

## P7 按缺口补检（2026-12-21）

在 Research execution 中查看 Suggest next step。出现建议检索词时，核对其内容，选择 arXiv、Crossref、OpenAlex 或 Semantic Scholar，勾选单次授权，再点击 Search selected databases。更改数据库会清除授权。只选公开可发送的检索词。离线引导不会触发联网。

每个库最多返回 5 条，原计划与所有派生计划共享 4 次数据库调用。一次选择两个库消耗两次。已发起的失败请求计入限额，冷却期拒绝的请求不扣额度。相同计划族、来源快照、检索词、数据库集合和条数上限复用已保存批次。进程中断而结果未知时不自动重发，先检查历史。请求预留和查询历史存放在同一 metadata_searches.sqlite3 事务中。

候选按 DOI 分组，保留原始记录。进入 Library → Search across literature databases → Load saved searches 核查题名、作者和来源。支持的 arXiv PDF 可经用户勾选下载、导入。元数据不会直接充当证据。来源变化后需重新规划并核验引文。

## P7 单来源联网验证

在仓库根目录执行 python -m evaluation.check_live_research，默认仅建立本地空项目并确认任务缺少证据。仅在获得本次联网授权后追加 --allow-arxiv。固定查询 ti:"Attention Is All You Need"，只从前五项选择标题相同且 PDF 编号为 1706.03762 的 arXiv 论文，最多下载一篇。使用临时目录，退出时清理。每次执行会创建新项目，重新联网须另行授权。

联网模式以 verified=true 和退出码 0 表示子任务完成、引用非空且都属于导入论文、旧任务已失效。未命中时查看 matched，下载未完成时查看 download。不得将引文 ID 校验视为人工支持率。自动测试只使用模拟传输和本地 PDF。

## P7 更新证据计划

导入论文后，在 Research execution 选择原任务，点击 Preview updated evidence plan。系统对未核验或仍有缺口的子问题使用本地词项匹配，每题检查排名前三条引文的来源、页码和原文。这个预览不扣执行额度，不代表语义支持。此前已完整覆盖的问题会复核原引文的来源 ID、文件哈希、页码、引文和页面文本。来源被删除、替换或旧任务缺少核验记录时，预览将列出需复查的问题。仍能匹配引文时可创建复核计划，否则保留为证据缺口。无关来源变化不触发该问题复查。

有新匹配时可点击 Create linked evidence plan。新任务仅复查匹配到的子问题，采用证据模式，保留父任务并共享预算。创建后需另行执行。没有新匹配的问题仍在原任务预览中。确认前会重新检查快照，重复提交同一有效预览会返回原子计划。

## P8 本地相似工作初筛

在 Compare → Find similar work 输入研究问题、拟议方法、数据集、评价指标或适用条件，至少填写一项。Search saved papers 只检索本记录全部已解析论文的抽取引文，不受下方对比表勾选范围影响，不向外部发送查询。修改输入会清空旧结果。

每个字段按英文词或中文相邻双字匹配，取重合词最多的一段原文。各字段的匹配词占比之和只用于排序。按相同 PDF 哈希和可识别的 arXiv 基础编号分组，显示排名前十的候选。Inspect page 打开阅读区原文。字段未命中只能说明已抽取引文未找到对应词，不能推断论文没有使用该方法。

无可核验证据、可检索但没有匹配、接口失败分别展示。截断或 OCR 文本需回查 PDF。本阶段不做同义词语义推断、外部查新或原创性裁定。

## P8 方法别名与比较历史

在 Compare 的 Proposed method 填写方法名，Method aliases 每行一个别名，最多八个，每个不超过 150 字符。每个别名独立计算词项覆盖率，方法维度采用最高分并显示命中的检索词。别名由用户提供，检索不会自动断定两个方法等价。

展开 Annotate passage，选择重合、差异、反例或不确定，填写理由并保存。后端重新检索并校验来源快照、维度和引文 ID。仅保存主动标注的结果及其检索条件和范围统计。记录保存在项目存储目录的 novelty.sqlite3，备份时一并保留。Load comparison history 显示当前记录最近 50 条标注。来源快照变化后保留历史引文并停用原文跳转。

## P8 外部查新

Compare → Find similar work 中先搜索本地材料，再展开 External prior-work search。核对可编辑的检索词，选择 arXiv、Crossref、OpenAlex 或 Semantic Scholar，逐次授权后提交。只有检索词及必要的数据库查询参数会发送到所选服务。修改词或库会撤销勾选。若本地来源已变化，请重新做本地比较。

每库仅取首批最多五条。结果按库标示 Metadata only、No results、Failed 或 Outcome unknown。最后一项表示尚未收到完整结果或请求中断，应先查看历史。任何一种结果均不能证明首创。Load prior-work searches 显示本记录查新批次和来源过期提示。Library 的已保存检索可继续用于候选核查与全文获取。

查新沿用 metadata_searches.sqlite3 的项目批次限额和数据源冷却期，与普通文献搜索共享。外部查新独立于 P7 任务补检，不会自动运行。

## P8 研究缺口和方向建议

在 Compare → Find similar work 输入提案并搜索本地论文。Research gaps and next steps 按填写的维度列出匹配数、人工判断和下一步建议。点击论文标题与页码回查原文。保存新判断后，旧摘要和下载入口会隐藏，点击 Refresh research gaps 重新计算。Download gap report (JSON) 导出本次提案、来源快照、检索范围、引文、人工理由与建议。

当前规则仅使用本次展示的最多十篇本地候选。只有提案（含别名）、来源快照、维度、论文、引文编号与引文内容全部匹配的历史判断才参与汇总。不合并外部元数据。反例优先提示核对；重合与差异同时存在时提示处理分歧；单独的差异判断只产生待检验假设。未命中、材料不足、未审核均不构成原创性证据。判断条数不是独立评审人数。

## P8 相似工作评测

默认使用三篇论文和三个固定提案。运行 python -m evaluation.evaluate_novelty 检查本地排序。该语料不足十篇，且提案与论文标题高度相关，仅用于工程回归。不能据此估计真实检索能力或认定原创性。

[空白盲审包](../examples/novelty-evaluation/review.json) 不显示排序。独立评审者应查看[来源材料](../examples/conformal-prediction/outputs/run.json)，逐题核对所有论文。只修改副本中的 reviewer 和 relevant。论文直接研究对应问题且方法或评价对象可比时标 true，仅主题相近或方法不适用时标 false，材料不足则保留 null。评审者身份为自报。正式验证建议准备超过十篇、未用于调参且含易混淆负例的同领域独立语料。先去重，再用同一份 ResearchRun JSON 生成和评估。

```powershell
python -m evaluation.evaluate_novelty --corpus run.json --prepare blind.json
python -m evaluation.evaluate_novelty --corpus run.json --labels blind.json
```

逐题 Recall@10 为前十个结果命中的相关论文数除以全库相关论文数，missed 列出漏检 ID。尚有未标条目时不发布总分，零正例题单列并排除。汇总按有效提案等权平均。此处只评估本地检索，外部元数据和失败响应不计作人工相关性判断。

## P9 离线对照实验第一版

在仓库根目录使用项目 Python 环境运行。首条命令返回 attempt_id，将其填入第二条命令。默认输出至 data/retrieval-experiments，每次创建独立子目录。可用 --output 指定其他根目录，复跑时使用同一路径。

```powershell
python -m services.experiment_runner --repeats 1
python -m services.experiment_runner --replay <attempt_id>
```

固定模板 retrieval-pair-v1 使用三篇论文、五个题目，每题各取最多六段引文。baseline 按论文轮流抽取方法类引文，executor 按子问题查找。允许 1 至 5 轮，不接受外部命令。每次由独立子进程执行，默认超时 120 秒，完成后检查产物总量是否超过 32 MiB。此限制是验收检查，不是运行中磁盘配额。当前没有通用代码沙箱。

manifest.json 包含运行 ID、父记录、环境与依赖版本、Git HEAD、工作区代码和输入摘要、逐题引文 ID、指标与差值。results.json 保留原始输出，results-human-review.json 供人工复核，worker.log 保存运行日志。输入变化返回 inputs_changed。复跑校验原始结果完整性，比较按题和轮次排序的选择、状态与指标，排除随机 ID 和耗时。reproduced 仅表示规范化结果一致。单题 incomplete 会保留，实验成功不表示全部题目有答案。

lexical_delta 是子问题检索减去基线的关键词覆盖率。干扰词也可能命中，不能用来证明语义支持或科学准确性。未导入独立标签时人工评审状态为 pending。

### P9 后台检索实验

展开 Data & Figures → Retrieval experiments，选择 1 至 5 次重复并点击 Start comparison。默认示范使用固定三篇论文和五道题，不修改项目论文、观测或手稿。Paired keyword coverage 按题和轮次显示基线、Agent、百分点差及执行状态。关键词覆盖率不能替代人工证据审核。

项目历史显示最近 50 次尝试。成功记录可用 Replay 按原配置复跑，保留父记录编号。输入变化显示 inputs_changed，输出不一致显示 mismatch。取消请求先进入 cancelling，后台停止后显示 cancelled。失败或超时均保留记录。

每个存储根目录同时允许一项后台实验。任务由服务进程中的线程管理，状态保存在 retrieval-experiments/jobs.sqlite3。服务意外退出后不会自动续跑，查询或新建时会将启动超过 300 秒仍在运行或取消中的任务标记为 interrupted。

### P9 项目证据快照与 P6 盲审

在 Retrieval experiments 选择 Saved project evidence，用 Add question 在同一快照上比较 1 至 5 道不同问题。每题可输入最多 6 个检索子问题，每行一个，留空时检索主问题。Scoring keywords 接受 1 至 6 个不同的英文单词，以逗号分隔，仅用于覆盖率评价。历史中的 Questions and scoring criteria 记录各题编号、实际检索内容和评分条件。该指标只用于诊断。旧版单题 API 仍将关键词兼作检索输入。

提交时冻结已保存的论文页文、证据、审核状态及校验所需的派生内容。快照随实验保存在本地，包含论文文本。复跑沿用题目和关键词，重新读取项目核对输入。发现变化后保留旧记录并提示 inputs_changed，需新建实验。

成功后点击 Download blind review，下载前核对结果摘要。若没有引文则提示无法盲审。在 Reading & Evidence 导入 JSON，人工核验引文。包内隐藏检索方法，实际评分仍需独立审核者完成。

### P9 实验审核历史

在 Reading & Evidence 导出 review.json，回到 Data & Figures 的对应实验，在 Human reviews 中选择 Import reviewed JSON。仅成功实验可导入。文件上限 20 MiB，至少需要一条判定，每条判定须有审核人和理由。服务端从原始实验结果重新生成盲审包，核对快照、题目、引文与顺序。复跑产生相同盲审包时可以共用判定，版本按实验分别保存。

每次导入保存完整审核包，包括审核人、理由和引文。相同内容复用已有版本，变更后新增版本。可通过 Review version 切换并下载。导入校验不能认证审核人身份或验证判定是否真实。

每题、每轮、每种方法分别对去重后的引文计分。覆盖率为有判定的引文占比。严格支持率的分母剔除未审与 unclear，分子仅计 support。无可用分母时显示 N/A。部分审核可能产生选择偏差，不能据此推断总体效果。

### P9 双人审核与裁定

在同一实验的 Human reviews 中选择一个原始版本，再通过 Compare with 选择另一个原始版本，点击 Compare reviews。服务端复用 P6 reconcile，逐条核对原始快照和审核人姓名，忽略姓名首尾空白和大小写。该检查不能验证真实身份或独立性。

无分歧且有共同判定时，可直接保存合并版本。存在分歧时，下载空白盲审包和 Download dispute audit 清单。在 Reading & Evidence 中先载入空白包，再载入清单。清单只包含快照与版本对标识、条目编号和状态，不包含投票内容。第三位审核者完成所有分歧后导出 decision.json，回到相同版本顺序，使用 Import decision and save merge。实验裁定文件附带版本对标识，旧版离线清单仍沿用原导出格式。

合并结果单独保存，保留两个原始版本的编号和一致、已裁定、待审数量。单方判定保留为待审，裁定只能修改分歧条目。合并版本不能直接作为新一轮双人审核的原始版本。

### P9 跨实验严格支持率比较

在 Data & Figures → Retrieval experiments 中，有两次具备结果摘要的成功实验时，展开 Compare experiment quality。选择参考实验和候选实验，确认允许下降的百分点，默认 0。两者必须来自同一项目，保存的语料摘要、题目定义和每题轮次集合必须相同。

下载共同盲审包，在 Reading & Evidence 中审核并导出 JSON，再用 Score reviewed pool 上传。两次实验的引文按题合并去重，审核人看不到来源方法。服务端重新生成共同包并核对内容。此入口可使用单份审核结果，不能据此声称已完成双人审核。

只比较两次 Agent 检索的严格支持率。每题先平均各轮结果，再对各题等权平均。差值为候选减参考。若任一侧有未审引文、空检索或整轮均无法判断，按题和轮次列出原因，不作优劣判断。其余情况展示变化和是否超过允许下降幅度。通过阈值不代表显著提升。临时评分结果可下载，只有主动保存才会进入比较历史。

### P9 共同审核与比较历史

在 Compare experiment quality 选定参考和候选实验后，从 Shared pool reviews 导入已填写的共同审核包。导入会在本地保存审核人、理由、引文及评分明细。空白包由原始实验重新生成。选择两个原始审核版本可比较分歧。裁定时在 Reading & Evidence 使用同一对实验的空白共同包和分歧清单，完成后按原顺序导入裁定文件。逐条姓名检查不能认证审核人身份。

选择审核版本，设置允许下降的百分点，点击 Score and save comparison。服务端重新核验两份实验结果与审核包，保存有方向的实验编号、审核版本、快照、阈值与结果。重复保存相同结果复用已有报告。Saved comparisons 可查看和下载当前方向的报告，反向比较独立保存。单份审核也可计分，不能据此推断已完成双人审核。可从已加载历史中选择较早的成功实验。

### P9 项目报告索引

在 Data & Figures → Retrieval experiments 展开 Project comparison reports。报告按保存时间从新到旧排列，每次加载 10 条。Load older reports 继续向前翻页，Refresh reports 回到最新一页。报告索引不受最近 50 条实验记录限制。

Imported review 表示直接导入，无法推断实际审核人数。Merged review 表示在项目内合并的版本。可下载报告及其对应的审核包，合并记录另可下载双方原始版本。若有已裁定分歧，点击 View adjudications 查看引文、页码、两方判断和裁定理由。服务端读取时核验三份审核包的摘要、条目对应关系和裁定数量。下载及查看时注意审核人姓名与理由的保密要求。

### P9 历史实验定位与复跑

Retrieval experiments 首次加载最近 50 条记录。Experiment status 按状态过滤，Load older experiments 追加更早的记录。隐藏运行中任务时仍可通过 Show active experiment 回到完整列表。切换筛选条件会从最新一页开始，刷新会重新加载当前筛选条件的第一页。

在 Project comparison reports 点击 View original experiments，直接查看参考和候选实验及逐题指标。重新比较时沿用原方向，允许下降幅度需重新确认。点击 Replay 按原记录配置复跑，复跑任务会出现在最新记录中。Back to all experiments 返回完整历史。

### P9 复跑差异诊断

在 Experiment status 选择 inputs changed 或 mismatch。新复跑记录在 manifest.json、命令行输出和历史中提供 diagnostics。原有记录不回填。

输入变化时停止执行，列出语料、来源清单、题目与评分条件、配置、代码与依赖声明、安装依赖、Python 和平台中发生变化的类别。项目来源清单也保存题目，题目变更可能同时触发两项。诊断只展示配置字段名和依赖增删、版本变化数量，不列出包名和主机信息。恢复输入后应从原成功记录复跑。

输出不一致时按题号和轮次对齐，列出执行状态、基线与 Agent 的证据增删或顺序变化、覆盖率和两种方法差值的前后值。只比较规范化结果，不将耗时差异计入复现失败。差异定位不能证明因果关系。

### P9 复跑证据追溯

筛选 mismatch，点击 Inspect evidence changes。服务端限定同一项目的成功原实验与其复跑记录，校验原实验语料及两份结果文件摘要，重新验证证据绑定和指标。项目实验读取原始 run.json，示范实验使用摘要一致的示范语料。若快照或结果不可用，停止生成报告。

报告按题目、轮次和检索方法列出证据新增、移除及排名变化。排名从 1 开始，重复编号按出现次序匹配。Saved page context 展示引文在保存页文首次出现处前后各最多 160 个字符。未重新核验原 PDF。Download evidence diff (JSON) 包含两次运行编号、结果与语料摘要、题目、指标差异、引文和上下文，分享前请核对原文使用权限。

### P9 离线核验复跑差异

从 mismatch 记录下载差异 JSON。在仓库根目录使用安装了项目依赖的 Python 运行下列命令。将 diff.json 替换为实际文件名，将 --root 指向包含两次运行编号子目录的文件夹。多用户部署需选择对应项目所在的存储目录。

```powershell
python -m evaluation.verify_evidence_diff diff.json --root data/research_runs/retrieval-experiments
```

核验需要两份 manifest.json、两份 results.json 及原实验的 run.json。示范实验默认读取仓库中的示范语料；若语料单独归档，可通过 --corpus 指定保存的 run.json。每个文件上限 32 MiB。工具只读本地文件，不使用数据库，不启动实验。运行清单包含环境信息，语料含论文页文，分享前需检查权限。

核验检查运行编号、父子关系、输入一致性、原始结果与语料摘要，再从快照重算引文绑定、指标、排名及上下文，逐项比对导出的差异。JSON 中 verified 对应退出码 0，invalid 对应 1，命令行参数错误对应 2。errors 列出文件及异常类型，diff.json 代表命令行指定的报告。缺少基础文件时，相关内容核验会跳过。该核验无法识别全套材料被同时替换，也不认证原始 PDF、科研结论或报告作者。
## P10 四模块联合验收

**工程状态**　公开案例三轮通过。正式效果待独立留出集和人工标注。固定测试由 tests/test_joint_acceptance.py 进入现有离线 CI 测试集。

### 复核公开案例

在项目根目录执行以下命令，输出目录须为空或尚未创建。已有报告不会被覆盖。

```powershell
python -m evaluation.joint_acceptance --output .verification/p10-demo --repeats 3
```

1. P7 在每个检查点调用 decide，以建议的步骤编号提交任务。保存决策理由、缺口和终止动作。建议补检时本次离线验收不会访问外部数据库。
2. P8 以任务问题为 problem，在同一论文快照上检索相似工作，保留匹配词、引文、页码及排除项。未命中时仍保持 unverified。
3. P9 运行轮流抽取方法类引文的基线及子问题检索，每种方法每题每轮至多六段。真实子进程复跑后核对规范化结果、决策轨迹、相似工作排名和盲审条目。复跑时分配新任务编号。
4. P6 校验标签与问题、来源和引文的绑定。先按每道题平均轮次，再对有正例的题目等权平均。报告中的 paired_delta 为同题同轮 Agent 得分减基线得分，空分母不记零。未完成全部证据相关性判断时不计算 Recall@6。

本次公开联调包含 3 篇论文、262 条保存的证据、5 题各 3 轮。原运行与复跑分别记录 48 个决策步骤，规范化输出摘要相同。表中数量为每轮的检索结果，不表示相关性或正确性。

| 案例 | 基线引文 | Agent 引文 | 相似论文候选 | 终止动作 |
|---|---:|---:|---:|---|
| missing_inputs | 6 | 6 | 3 | 人工复核 |
| perturbed_inputs | 6 | 6 | 3 | 人工复核 |
| sparse_regions | 6 | 6 | 3 | 人工复核 |
| lexical_decoy | 6 | 3 | 1 | 人工复核 |
| absent_topic | 6 | 0 | 0 | 建议补检 |

干扰题仍有词项误命中。公开题库只用来检查流程，三篇论文不足以评估大规模检索的前十名召回率。公开案例即使填入标签也保持 demo_only。

### 正式验收的输入和操作

独立留出集应在开发及调参时隔离。提供已保存的 ResearchRun JSON 和 1 至 5 道预先确定的问题。工具拒绝与示范论文的 SHA-256 重合及重复论文，无法证明语料独立、论文版本无交叉或审核人身份真实。选题和审核应由研究人员独立完成。每道主问题最长 500 字符，最多 6 个检索子问题及 1 至 6 个英文评分关键词。以下仅演示 questions.json 格式。

```json
[
  {
    "question": "Which filters reduce impulsive noise?",
    "subquestions": ["impulsive noise removal", "filter comparison"],
    "keywords": ["median", "noise"]
  }
]
```

```powershell
python -m evaluation.joint_acceptance --corpus holdout/run.json --questions holdout/questions.json --prepare-only --output .verification/p10-prepare --repeats 3
```

第一步只生成 reference-labels.json、paper-labels.json 和 freeze.json，不运行检索或排名。保管原始语料、题目、清单和控制台输出的摘要。将前两张空表复制到 reviewed 目录，独立判断全量相关性。另行记录论文来源、版本、纳排规则与调参记录。

第二步在全量相关性标注后执行。--freeze 校验原始语料文件字节、规范化题目、实验参数、检索和评测代码摘要。语料重新格式化也会导致校验失败。变化时先核实原因，另建目录并重新准备对应批次。清单无法认证独立性、审核人或文件保管过程。

```powershell
python -m evaluation.joint_acceptance --corpus holdout/run.json --questions holdout/questions.json --freeze .verification/p10-prepare/freeze.json --labels reviewed/reference-labels.json --paper-labels reviewed/paper-labels.json --output .verification/p10-blind --repeats 3
```

仅将 p10-blind 下的 blind-review.json 交给引文审核人，不提供方法排名、实验报告或相关性标签。保存审核结果后用同一清单执行第三步。旧命令仍可不带 --freeze 运行，此时报告不含 verified_freeze。

| 文件 | 审核范围 | 填写及计分 |
|---|---|---|
| reference-labels.json | 每题 × 全部已保存证据，含两种方法都漏掉的证据 | 填写 reviewer，逐项填写 relevant 的 true 或 false。分母为该题全部相关证据 ID 数。无正例题在 no_targets 单列 |
| paper-labels.json | 每题 × 全部论文 | 填写 reviewer 与逐篇 relevant，计算论文 Recall@10。与 P8 原固定三题的审核包分开 |
| blind-review.json | 去重后的入选引文 | 在 Reading & Evidence 导入，填写审核人、判定、理由并导出 review.json。严格支持率排除未审及 unclear，配对差需要两种方法都完全覆盖 |

```powershell
python -m evaluation.joint_acceptance --corpus holdout/run.json --questions holdout/questions.json --freeze .verification/p10-prepare/freeze.json --labels reviewed/reference-labels.json --paper-labels reviewed/paper-labels.json --review reviewed/review.json --output .verification/p10-reviewed --repeats 3 --require-joint-measurement
```

acceptance.json 包含快照、两次运行编号、任务编号、决策、相似工作与逐题评分。运行子目录保存清单及原始结果。submitted-*.json 保留提交的标签。报告含论文引文、审核信息及本地运行记录，按项目权限保存。

默认退出码 0 表示工程流程通过。--require-measurement 额外要求非公开语料、完整证据标签及至少一道有正例的题目，未满足时退出码为 2。命令行参数错误也会返回 2，应同时检查报告是否存在及其中的 scientific 字段。运行或输入校验失败返回 1。measured 仅说明已计算证据召回率。论文召回率、引文支持率和审核覆盖率需分别核查。未预设效果提升阈值，不能由退出码推断 Agent 优于基线。

正式联合核对使用 --require-joint-measurement。它保留证据 Recall@6 的条件，另要求论文相关性标签完整且至少一道题有相关论文、入选引文审核完整、每题每轮两个方法均有可计算的严格支持率。没有选出引文或所有判定均为 unclear 时，严格支持率无定义，不能记为零。报告的 measurement.pending 列出三类待审数量，blockers 说明阻塞原因，missing_support 按题号、轮次和方法列出缺口。材料不完整时退出码为 2，仍保留报告。ready 只说明三类指标均可核对，不认证留出集独立性、审核人身份或算法优越性。


## P11 项目内科研经验

在 Research assistant 选中任务，打开 Project lessons。选择 Check saved lessons 才发起读取。对 completed、incomplete 或 failed 任务，填写建议、适用条件、审核人和有效天数（1 到 365 天）。未成功的任务还要记录失败原因。确认审核后保存，重复提交相同内容不会续期。Withdraw lesson 撤回记录，后续查询不再返回，数据库保留撤回时间。

经验存入当前用户存储目录的 task_lessons.sqlite3。仅返回同项目、同工作模式、相同来源快照且主问题一致的有效记录。问题比较忽略大小写和重复空白，子问题与适用条件由使用者核对。来源变化时拒绝旧任务的保存和召回。已打开的页面需再次查询才能反映其他窗口的撤回或到期。

接口位于 /api/research/runs/{run_id}/tasks/{task_id}/lessons。GET 读取，POST 保存，POST 至 /lessons/{lesson_id}/withdraw 时使用原任务编号。审核人由录入者填写，不验证独立审核身份。经验不会作为论文引用、模型输入或执行指令，检索实验与离线策略不读取该库。

验收仍需完成基线后对同类问题设置查看与不查看两组，固定来源和预算，由独立人员记录重复错误及错误引用。当前只验证功能和隔离，不宣称提升质量。


## P12 从差异生成可检验假设

在 Compare → Find similar work 输入拟议方法并查找本地文献。核对原文，选择 difference，填写理由并保存，再刷新研究缺口。仅当方法维度已判为可测试差异且来源 ID 和摘录 ID 仍匹配时，显示 Design a falsifiable test。

选择对照论文，核对具体基线方法，填写数据集、匹配条件、指标及单位、改善方向和正的绝对阈值。高分优先时用拟议方法减基线，低分优先时反向。差值低于阈值表示未达到预测。不可比或缺少实验数据时保留未知。下载的 hypothesis.txt 包含待验证预测、规则、差异理由、论文页码和来源快照。它不包含实验结果，也不证明创新性。

方法重叠时建议复现。任一维度出现冲突或反例时，先打开证据，修改提案重新检索或放弃当前视图中的草稿。未命中、检索失败或证据不确定时不生成方法预测。修改提案、重新检索、关闭页面会丢失未保存的草稿，已保存的比较记录不受影响。

### P12 修订历史与反例检索建议

在可检验草稿中填写 Revision reason 并选择 Save test plan。服务端重新核对当前提案、来源快照和差异标注，发现冲突、反例或无效引用时拒绝保存。GET 和 POST /api/research/runs/{run_id}/hypotheses 分别读取和新增记录，数据保存在用户存储目录的 hypotheses.sqlite3。按项目连续编号，不覆盖历史，连续提交完全相同的计划与理由复用最新编号。

Test plan history → Load saved plans 显示项目最近 50 次修订，可下载单条 JSON。版本记录保留当时的摘录、理由和条件，来源变化时标记过期。历史记录不自动重新评估后续标注。新计划必须重新核对当前证据。

External prior-work search → Suggest counterexample search 将方法或问题与 limitations failure cases 组合成可编辑的检索词。生成建议会撤销旧授权。需人工检查关键词、选择数据库并明确授权后才会发起搜索。外部元数据不能直接视为反例。


## P13 配对均值检查

首个非检索模板 paired-mean-v1 只分析已经导入的观测值。适用于同一样本分别用两种方法测量、算术平均值具有可比性的指标。它不训练模型、不运行用户代码，也不检验统计显著性。

1. 在 Data & figures 导入标题与假设数据集名称一致的观测表。每行一个唯一 sample_id，两列分别是拟议方法与基线，必须声明同一单位。
2. 从 Compare → Find similar work → Test plan history 加载版本，在 Paired observation check 核对计划中的统计量，再选择数据和列。核对样本配对、方法、单位、实验条件，确认后选择 Calculate and replay。列映射变化会清除确认。系统无法自动验证观测是否按计划采集。
3. 服务端重新核对历史提案、来源与差异标注。无效请求在执行前拒绝。有效请求按样本行配对，任意一边缺失则整次无法判定。高分优先用拟议均值减基线均值，低分优先相反。改善量大于等于计划中的绝对阈值记为 met，否则 not_met。按已导入数值的十进制表示转分数，结果可能为分数。
4. 两次启动固定 Python 标准库子进程，每次限时 10 秒。算法无随机性，要求输出完全一致。-I -S 隔离 Python 导入环境，不是任意代码安全沙箱。结果按项目和版本追加保存至 hypotheses.sqlite3，记录输入摘要、数据摘要、脚本摘要、Python 版本和列映射。超时、进程失败与复算差异单列，不覆盖之前的成功记录。历史展示最近 20 条，可下载 JSON。

接口 GET / POST /api/research/runs/{run_id}/hypotheses/{revision}/paired 分别用于历史查询和运行。复算仅说明相同输入的计算可重复，独立采集与复现实验仍需另行完成。


### P13 历史快照复跑

在 Paired observation check 加载历史后，对有快照且两次计算一致的原始记录选择 Replay archived inputs。仅写入者可操作，界面在来源过期时禁用。旧记录没有当时的输入，不能补造快照。POST /api/research/runs/{run_id}/hypotheses/{revision}/paired/{attempt}/replay 按项目、计划版本和原检查编号定位，仅对原始记录执行。

初次检查把计划、样本编号和选中的两列观测随结果一起写入本地 hypotheses.sqlite3。该数据库包含原始观测，应与项目数据同等保护。下载的检查报告不含快照数值和样本编号，不能单独用于异机复跑。摘要用于发现意外变化，不能证明记录来自可信来源。

复跑前核对原记录、快照和计算输入摘要，损坏时拒绝执行。计算脚本变更会记为 worker_changed。复跑使用新临时目录和最小环境变量，运行相同的固定脚本并比较完整输出。原始数据缺失、列值或单位改变时提示历史输入与当前数据不同。结果追加保存，不覆盖原记录。相同的未决结果仍为未决。历史复跑不复核新出现的反例，不能替代在新数据上重新验证。


### P13 资源配额与失败恢复

原始计算、二次核对和历史复跑都经 memory/paired_limits.py 启动固定脚本。每个子进程的 CPU 配额为 3 秒，内存上限 256 MiB，父进程等待上限 10 秒。Windows Job Object 限制用户态 CPU 时间及进程提交内存，Linux 使用 RLIMIT_CPU 和 RLIMIT_AS 限制 CPU 时间和地址空间。其他平台或无法安装限制时拒绝运算。以上限制不隔离网络及文件访问，也不控制所有并发任务的合计用量。

报告记录平台、配额、启动器摘要和失败原因。Windows 配额终止或 Linux 信号退出不能单凭退出码推断具体超限项。失败不写入成功快照。对仍有同一数据集的失败、超时或结果不一致记录，使用 Restore columns for review 恢复列选择，查明原因后重新确认并提交。不会自动重试或覆盖原记录。


### P13 配对改善量中位数

Improvement statistic 默认为配对改善量均值。也可选择 Median of paired improvements，接口参数 template 为 paired-median-v1。先按方向逐行计算改善量，再取中位数。偶数个样本取中间两个改善量的平均数。例子中三个样本分别改善 1、2、-10 个单位，中位数为 1，均值为 -7/3。两者回答的问题不同，建议在查看输出前确定统计量。

旧计划切换统计量时清除确认。检查记录绑定模板和脚本摘要，恢复列时同时恢复模板。未指定模板的旧请求默认使用 paired-mean-v1，已有快照按原计算模板复跑。两个模板均要求完整配对，不做显著性推断。


### P13 按假设版本锁定统计量

在 Design a falsifiable test 的 Planned statistic 中选择均值或中位数。新计划默认均值。下载的文本和保存的修订都包含选择。只修改统计量也会产生新版本。执行时后端拒绝与该版本不一致的模板，界面禁用切换。改变统计量应在保存新版本时写明原因。

检查报告的 registered_template 与 plan_saved_at 分别记录该版本的统计量和保存时间。历史复跑从原快照读取，缺少的字段保留为空。旧计划仍能选择统计量，但界面会标记为探索性分析。不会把实际采用的模板倒填为事前选择。

此功能只能确认统计量已绑定到执行所用的版本。用户可能在保存版本前见过数据或其他版本的结果，因此不能据此认证独立预注册。数据集内容及列的科学含义仍需人工核对。


### P13 绑定观测数据及列顺序

在 Test plan history 打开未绑定版本的 Paired observation check，加载与计划标题相符的观测表，核对摘要前缀、协议、样本数、实验组列与基线列。确认后选择 Save bound revision。此操作只保存新版本，不启动计算。重新加载版本历史，打开新编号，核对锁定项后再确认运行。

保存和执行都校验当前项目的数据集 SHA-256、标题、两个列名和相同的已声明单位。绑定版本不得改用同名的另一份数据或颠倒列顺序。要比较其他数据，回到未绑定计划，另存新版本。未绑定的直接计算标记为探索性分析。

POST hypotheses 中的可选 binding 对象包含 dataset_id、proposed 和 baseline。检查报告与快照复跑报告中的 registered_binding 来自当时保存的计划。旧快照不补写。版本绑定仅记录输入选择，不证明数据采集、样本配对和实验设计正确。


## P14 实验反馈首版

在 Test plan history 打开 Paired observation check，加载历史、计算或复跑后查看 Next step。GET /api/research/runs/{run_id}/hypotheses/{revision}/feedback 按当前项目和计划版本读取记录，不会创建新实验、修改旧计划或联网。加载失败时重新加载历史即可。

- refresh 表示来源快照、已审核比较或观测绑定需要重新核对。review 表示存在反例或冲突，点击 Inspect source 核实原文和适用条件。
- bind 提示将探索性数据绑定到新版本，run 提示进行第一次配对检查。历史复跑不作为新观测，check_id 指向最近的原始检查。
- inspect 提示检查失败、复算异常、输入不符或相同输入的结果冲突。collect 表示缺失配对，补齐观测后需重新绑定。
- replicate 表示本批达到阈值，建议使用独立数据复验。revise 表示本批未达到阈值，需复查假设及反例。二者均不表示通过科学验证。

建议只反映查询时已保存的资料。系统不会自动执行下一步。


### P14 确认后创建本地核查任务

仅 replicate 和 revise 建议显示 Local evidence review。核对两个子问题后选择 1 至 4 步，点击 Confirm and create local task。默认限制 4 步、30 秒、6 段引文。每个子问题包含检索与核查两步，较小预算可能在核查前停止。到 Research assistant 点击 Refresh task，选择对应计划后再执行。刷新列表保留原选择。

POST /api/research/runs/{run_id}/hypotheses/{revision}/feedback/task 需要当前反馈返回的 token、approved=true 和可选 max_steps。服务端重新计算建议，拒绝过期确认。项目、计划版本和建议类型相同时，重复提交复用原任务及其预算、检查点和终止状态。重新计算得到相同建议时，原任务仍保留首次检查编号。调整已有任务的预算须使用任务工作台。

这里只创建本地证据检索计划，不自动运行、联网、修改假设或生成新观测。复验准备只能查找复验依据，独立实验仍需另外完成。

### P14 核查结果回传

执行核查后，在原假设版本点击 Load observations and checks。反馈接口的 linked_review 按项目、版本和建议类型读取已保存的任务，展示决策器建议、剩余步数、停止原因和证据缺口。已有任务隐藏创建入口。刷新不会推进任务或追加实验记录。

每个子问题区分待核查、核查后无可用引文和已核对原文。只有完成来源检查且快照一致的引文才可回看。页码与原文匹配后，仍需人工判断引文是否支持假设。出现反例、冲突或来源变化时优先处理这些问题。

### P14 人工接管与恢复

原版本反馈在同一次只读事务内汇总原任务及其派生任务的消耗，再决定是否建议继续。子任务耗尽共享预算时，原任务的保存状态可能仍为暂停，下一步建议会提示检查预算。人工增加预算后从未完成步骤继续，已完成的检查点保留。取消原任务后，再次确认同一建议会返回已取消的任务。配对数据缺失时先补齐观测并保存新版本，系统不创建补证任务。

### P14 执行中断与租约

当任务仍显示 running 时，点击 Suggest next step 检查租约。有效期内等待，过期后停止跟随建议，并显示扣除预留时间后的预计余额。查看建议不会修改检查点或实际扣费。租约到期无法证明原进程已经退出。

若提示增加预算，先在 Increase task limits 调整共享上限。刷新任务后确认当前步骤，点击 Run next step 单步重试。执行器收回过期租约时计入预留时间，原尝试次数保留，重试另计一次。界面在 running 状态禁用 Continue task。

### P14 多窗口重试

工作台向任务的 next、cancel 和 budget 三个 POST 接口传递 expected_checkpoint。格式为「任务状态:本任务已用尝试次数/共享步数上限:秒数上限:引文上限/关联任务已用步数:秒数:引文数」，例如 running:1/24:60:30/2:0.125:1。调整预算时使用页面加载的原上限，拟申请的新上限放在请求体中。跟随建议同时传递 expected_step_id。服务端在操作开始的写事务内比较检查点，发现变化时返回 HTTP 409。刷新后重新确认当前步骤。旧客户端可省略 expected_checkpoint，省略时没有此项保护。旧格式 running:1 仅校验状态和次数，running:1/24:60:30 额外校验上限。

租约被另一窗口收回后，原执行器迟到的结果不能写入。连续执行收到尝试次数跳增的响应时暂停并提示刷新。该机制保护检查点提交，无法保证失去租约的进程已停止计算。

双页面回归步骤（独立浏览器上下文，共用同一临时任务）：

1. A、B 均看到 24 步上限。A 调整为 25，B 使用旧页面执行一步应收到 409。
2. B 刷新后执行一步。A 使用旧页面取消应收到 409，刷新后确认取消应成功。
3. B 再执行一步应收到 409。刷新后两页均显示已取消，后台累计一次尝试，上限仍为 25。页面通过 Refresh task 同步，没有后台轮询。

### P14 父子任务共享用量

关联用量取同一根计划下除当前任务外的所有任务之和。工作台显示关联用量和共享剩余尝试次数，提交时保留秒数原始精度。服务端允许浮点求和顺序造成的微小误差。若关联用量发生变化，执行、取消和追加预算均返回 409，刷新后再确认。独立根计划互不影响。

双页面回归时，A 选父任务，B 选子任务。B 执行一步后，A 的旧执行请求应被拒绝。A 刷新并执行一步后，B 的旧取消请求也应被拒绝。B 刷新后可取消子任务。共享上限为 24 次时，最终剩余 22 次，父子任务各执行一次。

### P14 连续执行期间调整共享上限

Continue task 和 Follow offline suggestions 每次收到步骤结果时，比较请求前后的尝试次数、有效秒数和引文数量上限。任一上限发生变化，页面先接收执行器返回的最新检查点，再显示变更前后的数值并停止自动请求。用户核对后可点击 Run next step 单步执行，或重新启动连续执行。此处只停止当前页面的请求循环，不会取消其他窗口的任务。若上限在下一次请求到达服务器前发生变化，原有检查点校验仍返回 409。

双页面回归时，在 A 领取第一步后暂缓计算。B 刷新确认任务处于 running，将尝试次数上限从 24 提高到 25。恢复计算后确认 A 显示 1 / 25 和上限变更提示，未自动请求第二步。手动单步后应显示 2 / 25。两种连续模式分别验证。

### P14 本机端到端回归

在安装了项目依赖、Python Playwright 和 Chrome 的环境中，确保 3000 端口空闲，在仓库根目录运行 `python tests/browser_budget_handoff.py`。脚本单独运行，不加入默认 pytest。它启动 Next.js 开发服务和独立的 Uvicorn 子进程，使用临时 SQLite 目录与合成项目。两个独立 Chrome 上下文访问完整工作台，通过实际 HTTP 请求执行测试。为了复现并发顺序，第一步计算会等待第二个窗口调整预算，最长等待 20 秒。

分别验证 Continue task 和 Follow offline suggestions。上限从 24 调到 25 后，A 保存第一步并停止自动请求。第一步提交后，脚本保留两个浏览器页面，正常关闭后端进程，使用同一端口和临时数据库启动新进程。核对进程编号已变，再通过 HTTP 读取任务，逐项比对任务编号、状态、预算、用量、步骤及事件记录。B 按旧状态重试收到 409，页面禁用重试，数据库检查点保持不变。A 整页刷新后手动执行第二步，B 刷新同步，最终累计两次尝试，第一步结果不变。此测试覆盖本机开发服务，不覆盖生产构建、部署鉴权或真实论文质量。

### P14 计算中异常退出回归

同一脚本还创建两个独立临时任务，初始尝试上限分别为 4 和 2。两个任务均已保存第一步，第二步领取后在计算入口等待。脚本只强制终止自己启动的 Uvicorn 子进程，然后使用相同临时库和端口启动新进程。浏览器、Next.js 和数据库文件在此期间保持可用。

- 重启后，租约仍有效时应提示等待。手动请求不得产生新尝试，也不能改写第一步。
- 使用实际 30 秒租约，不修改系统时钟。过期后，跟随建议应停止执行。查询和查看建议不会修改任务。剩余额度充足时由用户手动重试，额度耗尽时先通过页面将上限从 2 提高到 4。
- 恢复后第一步保持原样，第二步累计尝试两次。总尝试数为 3，记录一条 lease_recovered 事件，累计用时包含原租约预留的 30 秒。重发旧检查点应返回 409，整页刷新后任务快照保持一致。

脚本会主动终止测试进程，运行时请保持 3000 端口空闲。测试使用合成数据，不调用外部模型。异常退出覆盖计算已开始且未提交的场景，未模拟整机断电或数据库损坏。

### P8/P10 独立标注预检

在仓库根目录执行 `python -m tools.annotation_preflight run.json questions.json batch`。batch 目录包含准备阶段生成的 freeze.json、paper-labels.json 和 reference-labels.json。工具使用冻结清单中的重复次数在临时目录重新生成空表，检查语料、题目、配置、代码及两张原始空表。仅准备材料，不执行检索或评分。

分别复制两张空表到两个独立目录。每位审核人在自己的两张表中填写相同的 reviewer 标识，只修改 relevant 下的值。true 和 false 都表示已判定，null 表示待定。两人提交后在上述命令末尾添加 `--reviewers reviewer-a reviewer-b`。每题的 pending 是至少一人未完成的条目数，disagreements 仅列双方都已判断且结论不同的 ID。报告留在本地，分歧由第三人裁定。退出码 0 仅表示输入检查通过，不能证明审核人独立、标签完整或科研效果达标。

### P8/P10 离线单题试标

在仓库根目录按审核人分别创建全新目录。每个目录只供一名审核人使用，避免同时编辑同一份文件。准备命令拒绝覆盖现有目录。

```powershell
python -m tools.pilot_annotation run.json questions.json batch reviewer-a --prepare pilot-a
python -m tools.pilot_annotation run.json questions.json batch reviewer-a --question 1
```

题号从 1 开始。先独立阅读论文原文，再依次判断论文和摘录。输入 y 表示相关，n 表示不相关，? 保持未判定，q 暂停。选项后加空格可附注，例如「? 跨页段落缺失」。每次确定判断后替换对应审核副本，重跑同一题跳过已判定项。notes.jsonl 保存选项、备注和从显示条目到输入的秒数，不含暂停期间及事先阅读时间。若输入中断，以审核副本中的实际判断为准。两人完成后用 annotation_preflight 的 --reviewers 核对，不合并或自动裁决分歧。审核副本和备注只保存在本地。

### P8/P10 单题分歧裁定

两名审核人完成同一道题的全部论文和摘录判断后，在仓库根目录运行以下命令。其他题目可以暂时留空。两个审核目录的顺序须保持一致。

```powershell
python -m tools.pilot_adjudication run.json questions.json batch reviewer-a reviewer-b draft.json --question 1
```

第三位审核人复制 draft.json 为 reviewed.json，填写 adjudicator，并对 conflicts 中每项填写布尔值 relevant 和非空理由 reason。按来源和页码查看原文，无法判断时保留空值，待复核后再导出。无分歧时也需第三人署名。

```powershell
python -m tools.pilot_adjudication run.json questions.json batch reviewer-a reviewer-b resolved.json --question 1 --completed reviewed.json
```

导出时重新核对冻结清单、原始表和本题双人判断。原判断或分歧清单变化时须重新准备。输出保留双人原始判断、裁定理由和合并结果，标记 pilot_only，仅供试标分析。工具拒绝覆盖已有输出，只能检查署名不同，审核独立性由组织者确认。文件包含本地资料，保存在忽略目录中。

### P8/P10 试标进度与工作量

协调人可运行 `python -m tools.pilot_summary run.json questions.json batch --reviewers reviewer-a reviewer-b`。命令先核对冻结版本和审核表，再逐题分别汇总论文与摘录。输出按输入目录顺序区分两位审核人，不列姓名、条目 ID、原文或备注。

- paired 仅统计双方都已判定的条目。disagreement_rate 为分歧条数除以 paired，没有共同判断时返回 null。两类条目都没有待定项时，ready_for_adjudication 才为 true。
- completed 取自审核表。timed_completed 仅统计最后一条日志与已判定结果相符的条目。deferred_events 统计待复核操作次数，重复操作分别计入。
- recorded_seconds 累加本题该类全部日志，包括待复核和回访。没有日志时返回 null。该值不包含事先阅读时间，不能直接当作完整审核工时。日志异常会中止汇总。分歧率只描述试标一致程度，不能衡量检索质量。

## 复杂 PDF 阅读基线

在仓库根目录运行 `python -m tools.pdf_layout_baseline`。工具在内存中生成 12 份英文合成 PDF，经 PaperProcessor 和实际解析子进程读取，不访问项目文献或模型。运行 `python -m pytest tests/test_pdf_layout_baseline.py -q` 可重放回归检查。

pypdf 6.14.2 下，12 份文件的页数与页内文字片段均符合预期。仅合并空白字符，要求一份文件的所有指定目标均能在单页文本内连续匹配。9 份包含目标，5 份匹配。此项衡量原始文本能否直接引用，不代表语义或结构理解准确率。

| 类别 | 正常 | 歧义 | 缺失 |
|---|---|---|---|
| 表格，第 1 页 | 行序写入，两个值均匹配 | 同一网格按列写入，值与行名分离 | Alpha 83 保留，Beta 留空 |
| 公式，第 1 页 | 明写 x^2 可匹配 | 排版上标变为 x 2 | 等号后无内容 |
| 图注，第 1 页 | 图注文本保留 | 两个 Figure 2 均保留，不能凭编号唯一定位 | 无图注，仅保留标题 |
| 跨页，第 1–2 页 | 两段原文保留，整句无法单页匹配 | 页眉和连字符打断单词 | 末句未完，次页为参考文献 |

四个缺失样例另用全文对照检查不补造内容。缺失公式、图注和句尾没有可匹配的完整目标，不计入分母。缺失表格仍有完整的 Alpha 行。后续结构提取应保留原页文本与坐标依据，跨页拼接不能伪装成单页逐字引文。合成样例仅供开发回归，不进入正式留出集。

### 有框表格坐标恢复

运行 `python -m tools.pdf_tables PATH.pdf`，标准输出为 JSON。工具在独立子进程内读取最多 20 MiB、前 50 页，超时 45 秒。输出包含 PDF 的 SHA-256、截断标记、页码和原始页文。请将含论文文本的输出保留在本地。

原型只处理单个描边矩形和贯穿网格的横竖线。根据文字绘制指令的位置分配解码文本，按从上到下、从左到右输出 rows。x_edges、y_edges 和 origin 使用 PDF 页面坐标。空单元格为 null，不能由相邻行补值。candidate 仅表示可供核查的候选表格。多外框、断线、边界文字、同格多块文字或操作数量不匹配等情况返回 unknown。无框、多行、旋转及扫描件未覆盖。

原始页文仍用于逐字引用。工具没有改动现有导入、证据或评分接口，也未把结构化候选作为新证据。可运行 `python -m pytest tests/test_pdf_tables.py -q` 复核。

### 简单公式上下标恢复

运行 `python -m tools.pdf_formulas PATH.pdf`。与表格工具共用有大小、页数和超时限制的独立解析进程。输出保留文件摘要、页码和原始页文。formulas 中每个候选记录表达式、类型、参与构造的文字块、起点坐标与字号。literal 表示原文已有显式标记，superscript 和 subscript 分别表示由位置推断的上标和下标。推断结果只供核对，不作为逐字引文。

当前仅处理原生文本中的简单单字母等式及数字上下标。根据字号比例、垂直偏移和估算的水平距离筛选。无法区分的普通数字、远处标号、缺失右侧、旋转或不支持的定位方式返回 unknown。未覆盖扫描公式、分式、矩阵、嵌套上下标或符号含义。启发式宽度估计可能受字体影响。用 `python -m pytest tests/test_pdf_formulas.py -q` 回归。

### 图形与图注关联

运行 `python -m tools.pdf_captions PATH.pdf`。工具保留文件摘要、页码和原始页文。figures 列出嵌入图片或描边矩形的位置，bbox 依次为左、下、右、上坐标。captions 保留图号、文字和起点。figure 为同页 figures 数组中从 0 开始的索引，未配对时为 null。

候选要求图形宽高均至少 36 个页面单位，图注起点位于图形水平范围内或向左超出不超过图宽的 15%（最多 40 个单位），基线位于下方 48 个单位以内。支持以 Figure、Fig. 或图开头且编号后带标点的单行说明。只接受同页一对一匹配。多图竞争或多条说明争用同一图形时标为 ambiguous。已读取页面中重复出现的编号标为 duplicate_label，不按文本出现顺序强配。其余无法定位的情况保留 unknown。

仅检查前 50 页，截断时不保证全文图号唯一。图框可能是其他类型的矩形，候选需人工核对。没有识别图中数据或推断图意，不支持扫描图注、复杂组合图与跨页配对。用 `python -m pytest tests/test_pdf_captions.py -q` 复核。

### 跨页续句与统一阅读输出

从项目根目录运行 `python -m tools.pdf_reading PATH.pdf`。程序在受限子进程中生成一份 JSON，包含原文件摘要、截断标记及各页原文。每页的 tables、formulas、graphics 分别保存表格、公式和图注候选。continuation 描述本页末尾与紧邻下一页开头的关系，最后一页始终为空。输出含论文原文，请仅在本地保存。

- 当前只处理原生英文文本。要求前一段位于页面底部 15% 以内，后一段位于下一页顶部 18% 以内，字号和左边距接近。下一页以小写字母开头，上一页无明确句末标点时才考虑续句。
- 页顶的独立页码或类似 Results | 2 的页眉只有在号码与物理页码一致时才跳过。跳过的文字保留在原文和 skipped_header 中。多列、旋转、无法对齐文字位置或疑似图注与参考文献时保守放弃。
- fragments 保存两段原文、各自页码、文字起点坐标、字号及字符范围。用对应页的 Python 字符串 text[start:end] 可回读片段。alternatives 只用于辅助阅读。跨页连字符标记为 ambiguous，同时保留两种拼写。引用时须分别核对原文，不能将合成句当作单页引文。

这是一项离线布局实验，未改变工作台导入流程、证据快照或评分逻辑。运行 `python -m pytest tests/test_pdf_reading.py -q` 检查统一输出和拒绝拼接的边界情况。

### 真实开发文档抽查

使用[公开视频检测示例](../examples/video-detection/paper.md)相关的五份本地论文副本，仅用于开发。四篇 arXiv 版本 2403.16638、2404.15955、2501.11340、2503.06624 和 D3 的 ICCV 版本共 47 页。不得作为独立留出集。

当绘制指令与文本块数量不一致时，仅在图注起点与页面绘制位置吻合且页面变换受支持时使用文本块坐标。若同排紧邻的图形没有单独说明，优先保留组合图歧义。例如 2404.15955 第 4 页的 12 张子图不应把总图注单独分给左下角图片。

五份文档分别识别 3、6、4、4、4 个图注开头，调整后分别给出 1、3、0、3、0 个配对候选。用 PyMuPDF 独立提取图片边框及图注文字起点，转换坐标后 7 个候选均能找到对应位置。此检查无法证明配对语义正确，也无法估计未识别图注的数量。另三类结构均未产出候选，已知 2403.16638 第 4 页表 III 和 2404.15955 第 8 页表 7–9 未被恢复。

### 多表页面的数值行候选

当完整网格无法还原时，`tools.pdf_tables` 和 `tools.pdf_reading` 追加 numeric_groups。工具查找横线围出的行区间，要求至少两行左侧位置接近、末尾数值个数一致，且有可区分的邻近表号。支持上下排列及左右分栏的表格。重复表号或多个行组争用同一表号时不强制匹配。table 仍为 null 时，不能把这些候选当作已还原的完整单元格。

每组包含 caption_id 和 rows。每行保留原文 text、起点 origin、字符范围 start 和 end、候选行名 label 以及按原顺序排列的字符串 values。逗号、百分号和斜线保留，不能自动解释斜线分隔的指标、单位或多层表头。行名末尾的独立数字也可能被误作数据。没有横线或表号、跨页表格和跨行分组仍需人工检查。

再次检查上节五份开发文档，得到 7 组共 51 行。2403.16638 第 4 页表 III 为 13 行，2404.15955 第 8 页表 7、8、9 分别为 4、4、3 行。另有该文第 6 页表 5、6 各 8 行，2503.06624 第 5 页表 3 为 11 行。用 PyMuPDF 按原点所在行核对数值字符串，51 行均能找到对应序列。此检查不评价表格召回率或列名正确率。以上文档用于开发调试，不能用作独立评测。

### 数值列表头与原文定位

每组的 header_candidate 保存候选表头原点和按列排列的 columns。每列含 text、start、end。每行的 value_offsets 与 values 一一对应，均使用同页提取文本的左闭右开字符范围。用原文切片可复核列名和数值，例如提取器产生的 A verage 保留原有空格。

工具在数据行上方找有横线分隔的单行表头，根据 PDF 文字间距拆列，再逐字核对去空白后的原文。仅接受唯一且列数相符的候选。允许跳过前导描述列，若有两个描述列则要求第二列命中已知描述词。列名重复、缺少间距或只有数字时保留空候选。对 Method、Model、Dataset 后接四位年份且下有分隔线的首行，在另有至少两行数据时排除该年份行。

重跑五份开发文档，7 组 51 行共得到 21 个候选列名与 145 个数值，均可从页文本按范围取回。另用 PyMuPDF 在相应基线上按顺序匹配词框，比较数值中心与各列名中心的水平距离，145 个数值的最近列均与候选顺序一致。这个检查仅覆盖已提取行。多层表头、单位、跨列分组及指标含义仍待验证。

### 分层表头与单位

离线工具在首行数据和候选表头上方最近横线之间检查其他文本块。检查范围限于当前横线的水平跨度（左侧容差 2 点），缺少上界时检查首行上方 36 点。若发现额外文本块则放弃该候选，避免把跨列分组或独立单位行误作单层列名。横线不完整时仍可能漏判，单行分块排版也可能被拒绝。

列名末尾圆括号或方括号中明确标出的 %、ms、s、min、MB、GB、Hz、fps 可生成 unit，包含 text、start、end。保留大小写和原始列名，不根据数值推断或换算单位。

五份开发文档的 7 组 51 行与上轮逐行一致。2404.15955 表 5、6 的 Method Videos 与指标行分开，表 7 有 Test-only 等上层文字，三张表暂时返回空表头。其余四张表保留 9 个候选列名。新增 8 个合成测试，单位提取尚缺真实文档验证。

### 单个跨列组名

当行名区有额外文字时，工具核对表头上沿、中间分隔线和下沿的数值列分段。三层边界须逐列匹配（容差 1 点）。数值区要求上层只有一个文字操作，下层只有一个包含所有列名的文字操作。组名仅接受以英文字母开头的 ASCII 单词，可含数字、连字符和下划线，并要求在对应表头前文唯一出现。header_candidate.group 保存 text、origin 和页内字符范围 start、end，适用于该候选的所有数值列。多组并列、分段缺失、边界偏移或组名重复时不据此恢复表头。

开发样本中，表 5、6 恢复 Videos，表 7 恢复 Test-only。五份文档中 7 张表的 21 个末级列名、51 行及数值位置与最初的单层候选一致。此结果仅用于调试，尚未独立评估分组准确率。
