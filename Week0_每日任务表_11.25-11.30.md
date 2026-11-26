# Week 0 每日任务表（11/25 三 – 11/30 一）

> 对应《电商售后 Agent 技术方案》D1–D6
> 时间假设：工作日 4h（19:00–23:00），周末 8h（9:00–12:00 / 14:00–19:00）
> 本周唯一目标：**骨架跑通、ReAct 循环能跑、检索能出结果**。不追求好用，追求"能跑 + 能讲"。

---

## 本周三条红线（贴在显示器上）

1. **不做前端**。curl / Swagger 能调通就算完成，界面留到 Week 1。
2. **不做评测、不做 rerank、不做多轮记忆**。这些是 Week 1–2 的事，提前做会拖垮进度。
3. **每天必须 commit**。哪怕只改 3 行，GitHub 绿格子是给 HR 看的。

**本周不碰**：LangGraph、Dify、Coze、多 Agent、MCP。全部手写。

---

## 今日（11/25 周三）只剩晚上 3 小时

别慌，今天本来就是"环境日"，3 小时够。把今天的验收做完，明天开始才是硬仗。

---

## D1｜11/25 周三 19:00–22:00（3h）环境与骨架

### 目标
项目能起来，数据库能建表，代码能推上去。**今天不写任何业务逻辑。**

### 任务

| # | 动作 | 预计 | 具体做法 |
|---|---|---|---|
| 1.1 | 建仓 + 目录骨架 | 20min | 按技术方案第 1 节建 `app/core`、`app/tools`、`app/rag`、`app/api`、`data`、`db`、`tests`；每个目录放 `__init__.py` |
| 1.2 | 写 `requirements.txt` + 虚拟环境 | 20min | `fastapi uvicorn pydantic python-dotenv httpx rank-bm25 qdrant-client openai tiktoken pytest`；`python -m venv .venv` 激活后装 |
| 1.3 | `.env.example` + `config.py` | 25min | 配置项：`LLM_BASE_URL / LLM_API_KEY / MODEL_NAME / EMBED_MODEL / QDRANT_URL / DB_PATH / MAX_STEPS=6 / CTX_BUDGET=6000 / OBS_TRUNCATE=800`。**全部从环境变量读，不许硬编码** |
| 1.4 | `.gitignore` | 5min | `.venv/ .env *.db __pycache__ .pytest_cache` |
| 1.5 | `db/schema.sql` + 建库 | 30min | 照抄技术方案第 4 节 7 张表；`sqlite3 data/app.db < db/schema.sql`；**确认 `tickets.idempotency_key` 是 UNIQUE** |
| 1.6 | `app/main.py` 最小版 | 20min | 只有 `GET /healthz` 返回 `{"ok": true}`；`uvicorn app.main:app --reload` 能起来 |
| 1.7 | 首次 commit + push | 10min | commit message：`chore: 项目骨架与数据库 schema` |
| 1.8 | 建 `NOTES.md` | 10min | 今天先写标题 + 一行"Day1 环境搭建"，以后每天追加 |

### 验收（今晚必须全绿）
- [ ] `uvicorn app.main:app --reload` 启动无报错
- [ ] `curl localhost:8000/healthz` 返回 `{"ok":true}`
- [ ] `sqlite3 data/app.db ".tables"` 输出 7 张表
- [ ] `.env` 没被提交（`git status` 里看不到）
- [ ] GitHub 上有第一个 commit

### 卡点与降级
| 卡住的地方 | 降级方案 |
|---|---|
| 装包太慢/报错 | 换清华源 `-i https://pypi.tuna.tsinghua.edu.cn/simple` |
| sqlite3 命令不存在 | 用 Python 脚本执行 schema（`sqlite3` 模块 `executescript`） |
| Qdrant 暂时装不上 | 今天不装，D5 再说；schema 里没有 qdrant 依赖 |

### 今日产出
`项目骨架 + 7 张表 + healthz 跑通 + 1 个 commit`

---

## D2｜11/26 周四 19:00–23:00（4h）LLM 客户端 + 意图路由

### 目标
能稳定调用模型，且能对一句话判出"这属于哪类问题、有多确定"。

### 任务

| # | 动作 | 预计 | 具体做法 |
|---|---|---|---|
| 2.1 | `llm/client.py` | 60min | 封装 `chat(messages, tools=None, temperature=0.3, timeout=20) -> LLMResult`；`LLMResult` 含 `content / tool_calls / prompt_tokens / completion_tokens / cost / latency_ms`；失败**指数退避重试 2 次**（1s、3s）；每次调用写一行结构化日志 |
| 2.2 | 成本计算 | 20min | 在 `config.py` 里放单价表（元/千 token），`cost = in*price_in + out*price_out`。**今天就把成本算出来，面试要用** |
| 2.3 | `core/prompts.py` 写路由提示词 | 40min | 6 类定义 + 每类给 2 个例子 + 要求输出 JSON `{"label":"...","confidence":0.x,"slots":{}}`；明确"不确定就降置信度" |
| 2.4 | `core/router.py` | 50min | `classify(message, history) -> Intent`；Pydantic 解析 + **JSON 解析失败容错**（剥离 ```json、正则兜底、失败则 label=handoff, conf=0）；强规则短路：含"人工/投诉/客服"直接 handoff，不调模型 |
| 2.5 | 造 24 条测试句 | 30min | 6 类各 4 条，含 2 条歧义句（如"这个能退吗"没上下文）；写进 `tests/fixtures/router_cases.json` |
| 2.6 | 跑测试 + 调提示词 | 40min | 写 `tests/test_router.py`（或简单脚本）；**目标 ≥20/24 正确**，歧义句允许错但要记录 |

### 验收
- [ ] 24 条测试句跑完，准确率 ≥ 80%，把结果表贴进 `NOTES.md`
- [ ] 任意一次调用能打印出 `cost_cny` 和 `latency_ms`
- [ ] 故意传一个超长文本，确认不会崩（截断或报错可控）
- [ ] 断网/错 key 时，重试逻辑生效且最终抛出可读错误

### 卡点与降级
| 卡住的地方 | 降级方案 |
|---|---|
| 模型不支持 JSON mode | 提示词里要求"只输出 JSON，不要解释"，再用 `json.loads` + 正则兜底 |
| 分类准确率上不去 | 先砍到 4 类（order_query / policy_qa / refund / handoff），chitchat 和 complaint 合并进 handoff |
| 成本算不准 | 先用 `tiktoken` 估 token 数，误差 10% 可接受，别在这里纠结 |

### 今日产出
`可复用的 LLM 客户端（带计量）+ 意图路由 80% 准确 + 24 条测试集`

---

## D3｜11/27 周五 19:00–23:00（4h）数据 + 第一个工具 + 接口打通

### 目标
**第一次端到端跑通**：一句话进来，模型自己决定查订单，返回真实数据。这是本周最有成就感的一天。

### 任务

| # | 动作 | 预计 | 具体做法 |
|---|---|---|---|
| 3.1 | 生成 300 条订单 seed | 40min | 写 `data/seed/gen_orders.py`：20 种状态组合（待付款/已发货/运输中/已签收/已关闭 × 有无物流单号）、金额 19–2999、时间分布在近 60 天；同时生成 `order_items` 和 `shipments`；插库 |
| 3.2 | `tools/base.py` | 20min | `Tool` 基类：`name / description / parameters / requires_confirm / run()` |
| 3.3 | `tools/registry.py` | 50min | 注册表 + `call(name, args)`：①Pydantic/JSON Schema 校验 ②校验失败返回 `{"error": msg, "schema": ...}` 而不是抛异常 ③执行超时 5s ④记录耗时 |
| 3.4 | `tools/order.py` | 50min | `search_order(order_id=None, phone=None)`：至少给一个参数，两个都空返回 `{"error":"need order_id or phone"}`；查不到返回 `{"found": false}` 而非空列表；**description 里必须写"查不到时不要编造，如实告知用户"** |
| 3.5 | `api/chat.py` 最小版 | 50min | `POST /api/chat`：收消息 → 调模型（带 tools）→ 有 tool_call 就执行 → 结果回灌 → 再调一次拿最终答案；**暂不做路由、不做循环**（这不是偷懒，是为了明天能清楚看到循环带来的差异） |
| 3.6 | 手工验证 3 个 case | 30min | ①"SO20261205001 到哪了" ②"我手机尾号 1234 的订单" ③"你们支持无理由退货吗"（此时期望它答不上来，因为还没接 RAG） |

### 验收
- [ ] curl 第 1、2 个 case，返回的物流信息与数据库一致（手动对一遍）
- [ ] 给一个不存在的订单号，模型说"没查到"，**没有编造**
- [ ] 故意传空参数调用工具，返回可读 error 且模型能自我纠正
- [ ] 一次请求的完整 JSON 响应里含 `tool_calls` 和 `usage`

### 卡点与降级
| 卡住的地方 | 降级方案 |
|---|---|
| 模型死活不调工具 | ①检查 `tools` 参数格式是否为 OpenAI function calling 标准 ②把工具 description 改成"当用户询问订单时**必须**调用" ③换支持 function calling 的模型 |
| 模型一次调多个工具乱套 | 本轮只允许返回 1 个 tool_call，多余的丢弃并记日志 |
| 数据生成太慢 | 直接 50 条手写也比卡住强，D6 再补到 300 |

### 今日产出
`300 条可用订单数据 + 1 个带校验的工具 + 第一次端到端成功`

---

## D4｜11/28 周六 09:00–19:00（8h）★ 手写 ReAct 循环（本周核心）

### 目标
把 D3 的"一次工具调用"升级成"多步自主循环"。**这一天决定你能不能看懂所有 Agent 框架。**

### 任务

| # | 时间段 | 动作 | 具体做法 |
|---|---|---|---|
| 4.1 | 09:00–10:30 | `core/agent.py` 主循环 | `for step in range(MAX_STEPS)`：调模型 → 有 action 则执行 → 观察回灌 → 无 action 则收口；每步构造 `Step(thought, action, action_input, observation, error, latency_ms)` 存 trace |
| 4.2 | 10:30–11:30 | 三个终止条件 | ①模型不再调工具 ②步数达 6 ③调了 `escalate_to_human`；**超步数时必须输出"未完成 + 已完成部分"**，不能假装完成 |
| 4.3 | 11:30–12:00 | 观察截断 | 工具返回序列化后 > 800 token → 只回灌关键字段 + 一句摘要；写 `truncate(result, budget)` |
| 4.4 | 14:00–15:00 | 防死循环 | 记录 `(action, args)` 指纹，同一指纹出现 2 次 → 注入提示"你已重复同一操作，请换策略或询问用户"，第 3 次强制收口 |
| 4.5 | 15:00–16:30 | 加第 2 个工具 `search_policy` | 先用**朴素向量检索**占位（D5 再优化）；description 写清"政策/规则/时效类问题用它" |
| 4.6 | 16:30–17:30 | 三组对照实验 | ①单工具（查订单）②双工具（先查政策再查订单）③无需工具（闲聊）；记录各用了几步、多少 token |
| 4.7 | 17:30–18:30 | 故障注入测试 | 手动让 `search_order` 抛异常 / 返回脏数据 → 观察模型是否换策略；不换则改提示词"上一次调用失败了，请换一种方式" |
| 4.8 | 18:30–19:00 | 写 `NOTES.md` | 至少记 5 条：循环什么时候停不下来、截断后丢了什么信息、哪个提示词改动最有效 |

### 验收
- [ ] 三个 case 全通，且能在日志里看到逐步 trace（thought → action → observation）
- [ ] 人为制造工具异常，模型能换策略，不崩
- [ ] 同一操作重复时，能在第 3 次被强制收口
- [ ] 长工具结果被截断后，答案依然正确（说明截断策略没伤到关键信息）

### 卡点与降级
| 卡住的地方 | 降级方案 |
|---|---|
| 循环停不下来 | 先把 MAX_STEPS 降到 3，确认能收口，再逐步调回 6 |
| 模型"自言自语"不调工具 | 提示词里加"你必须选择：调用工具 或 给出最终答案，二选一" |
| 双工具场景串不起来 | 这是最难的，允许降级为"单工具 + 政策文本直接拼进上下文"，D6 后再试 |

### 今日产出
`一个真正会多步决策的 Agent + 一份 trace 日志（面试时直接投屏）`

> 今天如果只完成一件事，就完成 4.1 和 4.2。循环写对了，后面全是加法。

---

## D5｜11/29 周日 09:00–19:00（8h）知识库入库 + 朴素检索

### 目标
让 Agent 能回答"政策类"问题，并且答案有出处。

### 任务

| # | 时间段 | 动作 | 具体做法 |
|---|---|---|---|
| 5.1 | 09:00–10:30 | 整理规则文档 | 30–50 篇 markdown，覆盖：退货政策（拆封/未拆封/质量问题）、物流时效、发票、保修、运费险、以旧换新；**每篇 200–600 字，带 `##` 小标题**（结构决定分块质量） |
| 5.2 | 10:30–11:30 | `rag/chunker.py` | 按 `##` 切；单块 ≤400 token；overlap 60；每块带 `heading_path`（如"退货政策 > 拆封商品"）和 `source_file`；写单元测试验证块数与边界 |
| 5.3 | 11:30–12:00 | 选 embedding 方案 | 优先 `bge-m3`（本地或 API）；备选 `text-embedding-3-small`；**先跑 10 条看效果，别一次性全量** |
| 5.4 | 14:00–15:30 | `rag/ingest.py` | 解析 → 分块 → 批量向量化（batch 64）→ 写 Qdrant（payload 存 `heading_path / source_file / chunk_id`）；支持 `--rebuild` 清空重建 |
| 5.5 | 15:30–16:30 | `rag/retriever.py` 朴素版 | 纯向量 top3，返回 `Chunk(id, text, heading_path, score)` |
| 5.6 | 16:30–17:30 | 接进 `search_policy` 工具 | 返回 top3 拼成带编号的文本，**编号就是后续引用标记 [1][2][3]** |
| 5.7 | 17:30–18:30 | 10 条 query 验证 | 造 10 条（含"七天无理由""拆封能退吗""运费谁出"），人工看 top3 命中几条；记录未命中的 query 长什么样 |
| 5.8 | 18:30–19:00 | 更新 NOTES | 记：哪类 query 向量检索失效（大概率是"订单号/型号/具体天数"这类精确词）→ 这就是明天上混合检索的理由 |

### 验收
- [ ] 知识库入库成功，`curl` Qdrant 能看到 collection 点数 = 分块数
- [ ] 10 条 query 中，top3 至少命中 7 条（人工判断）
- [ ] 回答里出现 `[1]` 这类标记，且编号能对上 chunk
- [ ] 记录下至少 2 条"向量检索明显失效"的 query（写进 NOTES，明天做对比用）

### 卡点与降级
| 卡住的地方 | 降级方案 |
|---|---|
| Qdrant 起不来 | 换 `chromadb` 或直接用 numpy 暴力算余弦（几百块 chunk 完全够） |
| 没有 embedding key | 用 `sentence-transformers` 本地小模型（`bge-small-zh`，CPU 也能跑） |
| 分块效果差 | 先粗暴按 400 字切，但**必须保留 heading_path**，否则引用做不了 |

### 今日产出
`50 篇知识库 + 可检索的 chunks + 带引用的回答 + 2 条失效样本`

---

## D6｜11/30 周一 19:00–23:00（4h）混合检索 + 周复盘 + Docker

### 目标
把昨天的"失效样本"修掉，同时给本周收口。

### 任务

| # | 动作 | 预计 | 具体做法 |
|---|---|---|---|
| 6.1 | BM25 索引 | 40min | `rank_bm25` 对同一批 chunk 建索引；中文需先分词（`jieba`） |
| 6.2 | RRF 融合 | 40min | `score = Σ 1/(60 + rank_i)`；两路各取 top20 → 融合 → 取 top10 |
| 6.3 | A/B 对比 | 40min | 用昨天的 10 条 query + 新增 5 条含订单号/型号的 query，**做一张表**：纯向量命中数 vs 混合命中数；把表贴进 README |
| 6.4 | 接回 retriever | 20min | `search(query)` 默认走混合；用一个开关 `RETRIEVER_MODE=vector\|hybrid` 方便切 |
| 6.5 | `Dockerfile` + compose | 40min | Dockerfile（python:3.11-slim）；compose 里 api + qdrant；**今天不要求公网部署**，本地 `docker compose up` 能起即可 |
| 6.6 | README 初版 | 30min | 架构图（ASCII 也行）、快速开始、目录说明、已知问题 |
| 6.7 | `NOTES.md` 整理成 ≥8 条坑 | 30min | 每条格式：现象 → 原因 → 怎么解的。**这就是面试的素材库** |
| 6.8 | 周复盘 | 20min | 回答三个问题：①骨架是否真跑通 ②哪一天超时最多、为什么 ③下周要砍掉什么 |

### 验收
- [ ] 混合检索在"订单号/型号/具体天数"类 query 上明显优于纯向量（有表格为证）
- [ ] `docker compose up` 能起服务（哪怕还需要手动灌数据）
- [ ] README 里能看到架构图和那张 A/B 表
- [ ] `NOTES.md` ≥8 条，每条都有"现象-原因-解法"
- [ ] 本周 commit ≥6 个

### 卡点与降级
| 卡住的地方 | 降级方案 |
|---|---|
| Docker 构建太慢/失败 | **直接放弃 Docker**，用 `uvicorn` 本地跑 + 一份 `run.sh`；D10 再补部署。不要为工具链牺牲进度 |
| RRF 调参纠结 | k=60 是默认值，别调，直接用 |
| 时间不够 | 砍 6.6 和 6.5，保 6.1–6.4 和 6.8 |

### 今日产出
`混合检索可用 + Docker 骨架 + README + 8 条坑`

---

## 本周时间总账

| 日期 | 可用时长 | 主题 | 必须完成的那一件事 |
|---|---|---|---|
| 11/25 三 | 3h | 环境与骨架 | 7 张表建好 + healthz 通 |
| 11/26 四 | 4h | 客户端 + 路由 | 24 条测试 ≥80% |
| 11/27 五 | 4h | 工具 + 端到端 | 第一次真实查到订单 |
| 11/28 六 | 8h | **ReAct 循环** | 多步决策 + trace 可打印 |
| 11/29 日 | 8h | 入库 + 检索 | 带 [1] 引用的回答 |
| 11/30 一 | 4h | 混合检索 + 复盘 | A/B 对比表 |
| **合计** | **31h** | | **一个能演示的 v0.1** |

---

## 每日固定 15 分钟收尾（雷打不动）

1. `git add -A && git commit -m "dayN: <一句话>"`  
2. `NOTES.md` 追加 3 行：今天学了什么 / 卡在哪 / 明天第一件事  
3. 把明天的第一个任务写在便签上（降低明天启动成本）

---

## 如果整体落后了，按这个顺序砍

> 砍功能优先级（从先砍到后砍）：

1. Docker（直接用 uvicorn 跑）
2. 300 条数据 → 50 条
3. 混合检索（纯向量先顶着）
4. 第 2 个工具（只留查订单）
5. 防死循环（加个 MAX_STEPS=3 硬顶）

**永远不砍**：ReAct 循环本身、trace 日志、NOTES 里的坑。这三样是面试的全部弹药。

---

## Week 1 预告（12/1 起，提前知道方向就行）

前端聊天页 → 多轮记忆 + 压缩摘要 → 转人工五条件 → 引用校验 → 部署公网 → **12/10 开始投递**。
