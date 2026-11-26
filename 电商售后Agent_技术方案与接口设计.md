# 电商售后客服 Agent · 技术方案与接口设计

> 配套《寒假实习冲刺计划》Week 0–2 的落地文档
> 原则：**手写 Agent Loop，不上框架**。目标不是"能跑"，是"能评测、能部署、能讲清每个取舍"。
> 本文只给契约（接口 / 数据结构 / 策略），实现由你自己写——面试时被问"这段为什么这么写"，答案必须来自你。

---

## 0. 一页架构

```
                     ┌──────────────────────────────────────────┐
   Browser / curl    │  FastAPI  app/main.py                    │
  ───────────────►   │                                          │
                     │  api/chat.py  ──►  core/agent.py         │
                     │     │                  │                 │
                     │     │        ┌─────────┼─────────┐       │
                     │     ▼        ▼         ▼         ▼       │
                     │  router.py  memory.py  context.py  tools/ │
                     │  (意图+置信) (会话+摘要)  (GSSC拼装)   │       │
                     │                          │               │
                     │                          ▼               │
                     │                    rag/retriever.py      │
                     │                    (BM25+Dense+RRF+Rerank)│
                     └──────────────────────────┬───────────────┘
                                                │
                        ┌───────────────────────┼──────────────────────┐
                        ▼                       ▼                      ▼
                   LLM API (OpenAI 兼容)    SQLite/Postgres        Qdrant
                   DeepSeek / Qwen          orders/tickets         policy chunks
```

**一次请求的完整链路**

```
用户消息
  → 意图路由（4 分类 + 置信度）           ← 强规则可短路（如"转人工"直接跳）
  → ContextBuilder 组装上下文（预算 6k token）
  → ReAct 循环（最多 6 步）
        思考 → 选工具 → 参数校验 → 执行 → 观察 → 判断是否继续
  → 生成答案（带 [n] 引用标记）
  → 引用校验（不通过则重写或降级为"未找到依据"）
  → 写回记忆 → 返回 + 计量（token / 延迟 / 成本）
```

---

## 1. 目录结构

```
after-sale-agent/
├── app/
│   ├── main.py                 # FastAPI 实例、路由注册、中间件（request_id、计时）
│   ├── config.py               # 环境变量、模型名、预算参数（集中管理，别散落）
│   ├── api/
│   │   ├── chat.py             # /chat、/chat/stream、/session、/feedback
│   │   └── admin.py            # /eval/run、/healthz
│   ├── core/
│   │   ├── agent.py            # ★ ReAct 主循环（全项目最重要的 150 行）
│   │   ├── router.py           # 意图分类 + 置信度
│   │   ├── memory.py           # 会话记忆 + 压缩摘要
│   │   ├── context.py          # GSSC：Gather-Select-Structure-Compress
│   │   ├── guard.py            # 引用校验、敏感词、金额阈值
│   │   └── prompts.py          # 所有提示词集中放，便于做 A/B
│   ├── llm/
│   │   └── client.py           # 统一调用层：重试、超时、token/cost 计量、trace
│   ├── tools/
│   │   ├── base.py             # Tool 抽象：name / desc / schema / run
│   │   ├── registry.py         # 注册表 + 按名调用 + 参数校验
│   │   ├── order.py            # search_order / get_logistics
│   │   ├── policy.py           # search_policy（走 RAG）
│   │   ├── refund.py           # create_refund_ticket（写操作，需确认）
│   │   └── handoff.py          # escalate_to_human
│   ├── rag/
│   │   ├── ingest.py           # 解析 → 分块 → 向量化 → 入库
│   │   ├── retriever.py        # 混合检索 + RRF + rerank
│   │   └── chunker.py          # 按标题层级切分，保留 heading_path
│   └── eval/
│       ├── dataset.jsonl       # 80 条评测集（人工标注）
│       ├── run_eval.py         # 批量跑 + 指标计算 + 报告输出
│       └── judge.py            # LLM-as-judge + 引用支持度判定
├── data/
│   ├── policies/               # 原始规则文档（md/pdf）
│   ├── seed/orders.json        # 300 条模拟订单
│   └── badcase.md              # 15 条 badcase 归因（持续追加）
├── db/schema.sql
├── tests/                      # 至少覆盖：工具参数校验、循环终止、转人工触发
├── Dockerfile
├── docker-compose.yml
└── README.md                   # 架构图 + 评测表 + 快速开始
```

---

## 2. 模块清单（含验收标准）

| # | 模块 | 职责 | 关键函数签名 | 验收标准 |
|---|---|---|---|---|
| 1 | `llm/client.py` | 统一模型调用 | `chat(messages, tools=None, temperature=0.3, timeout=30) -> LLMResult` | 每次调用都记录 `prompt_tokens / completion_tokens / cost / latency`；失败重试 2 次（指数退避） |
| 2 | `core/router.py` | 意图分类 | `classify(message, history) -> Intent(label="order_query\|policy_qa\|refund\|complaint\|chitchat\|handoff", confidence, slots)` | 6 分类，置信度 < 0.6 直接走转人工确认；强规则（"人工""投诉"）短路，不调模型 |
| 3 | `core/memory.py` | 会话状态 | `append(session_id, msg)` / `build(session_id, budget) -> (summary, recent_msgs)` | 超 6000 token 触发摘要；摘要含「诉求 / 已确认信息 / 已执行动作 / 待办」四段结构化 |
| 4 | `core/context.py` | 上下文组装 | `build(intent, memory, retrieved) -> list[Message]` | 按 Role/Task/Evidence/Context/Output 五分区；总 token ≤ 预算，超了先砍 Evidence 低分块 |
| 5 | `core/agent.py` | ReAct 循环 | `run(session_id, user_msg) -> AgentResult` | 最多 6 步；步数超限 → 带已有信息生成答案 + 标记未完成；每步都写 trace |
| 6 | `tools/base.py` | 工具抽象 | `class Tool: name, description, parameters(json schema), run(**kwargs)` | 参数用 Pydantic 校验，非法参数不抛给用户，回给模型修 |
| 7 | `tools/registry.py` | 工具调度 | `call(name, args) -> ToolResult` | 校验失败 → 返回 `{"error": "...", "schema": ...}` 让模型重试，最多 2 次 |
| 8 | `tools/order.py` | 订单/物流查询 | `search_order(order_id=None, phone=None)` | 只读；查不到返回明确 `not_found`，不要让模型瞎编 |
| 9 | `tools/refund.py` | 建退款工单 | `create_refund_ticket(order_id, reason, amount, idempotency_key)` | **写操作必须 `confirmed=True`**；幂等键防重复提交；金额 > 500 强制转人工 |
| 10 | `tools/handoff.py` | 转人工 | `escalate(reason, context_summary)` | 返回工单号 + 预计等待；写 tickets 表 |
| 11 | `rag/chunker.py` | 分块 | `split(doc) -> list[Chunk]` | 按 markdown 标题切，单块 ≤ 400 token，重叠 60；每块带 `heading_path` 用于引用 |
| 12 | `rag/retriever.py` | 检索 | `search(query, top_k=5) -> list[Chunk]` | BM25 + 向量，RRF 融合（k=60），再 rerank 取 top5；单次延迟 < 400ms |
| 13 | `core/guard.py` | 幻觉治理 | `check_citations(answer, chunks) -> (ok, unsupported_sentences)` | 答案里每个 `[n]` 必须能对上 chunk；不支持率 > 25% 触发重写一次 |
| 14 | `eval/run_eval.py` | 评测 | `run(dataset, config) -> Report` | 输出 6 个指标 + 分难度明细 + 失败样本清单 |
| 15 | `api/chat.py` | 对外接口 | 见第 3 节 | 支持 SSE 流式；异常统一返回 `request_id` 便于排查 |

---

## 3. 接口契约

### 3.1 HTTP

```
POST /api/chat
Content-Type: application/json

{
  "session_id": "s_20261210_001",     // 前端生成 uuid，为空则新建
  "user_id": "u_1001",
  "message": "我上周买的耳机还没到，能查下吗",
  "stream": false
}
```

响应：

```json
{
  "request_id": "req_8f3a",
  "session_id": "s_20261210_001",
  "reply": "帮您查到订单 SO20261205001，目前在中转站，预计明天送达 [1]。需要我帮您催一下吗？",
  "intent": {"label": "order_query", "confidence": 0.91},
  "citations": [
    {"index": 1, "chunk_id": "policy_logistics_03", "title": "物流时效说明", "score": 0.78}
  ],
  "tool_calls": [
    {"name": "search_order", "args": {"phone": "138****1234"}, "ok": true, "latency_ms": 42}
  ],
  "escalated": false,
  "usage": {"prompt_tokens": 3120, "completion_tokens": 186, "cost_cny": 0.0031},
  "latency_ms": 1840
}
```

其余接口：

| 方法 | 路径 | 用途 |
|---|---|---|
| POST | `/api/chat/stream` | SSE，事件类型：`token` / `tool_call` / `tool_result` / `citation` / `done` / `error` |
| GET | `/api/session/{id}` | 取会话历史（前端刷新恢复） |
| POST | `/api/feedback` | `{message_id, rating: 1/-1, comment}` → 直接落 badcase 池 |
| POST | `/api/admin/eval/run` | body 传 `{config: "hybrid_rerank"}`，跑评测返回报告 |
| GET | `/api/healthz` | 存活 + 依赖检查（DB / Qdrant / LLM 连通性） |

### 3.2 内部 Tool 协议

```python
# tools/base.py
class Tool(BaseModel):
    name: str
    description: str          # 给模型看的，必须写清"什么时候用、什么时候别用"
    parameters: dict          # JSON Schema
    requires_confirm: bool = False   # 写操作置 True

    async def run(self, **kwargs) -> dict: ...
```

工具的 JSON Schema 直接喂给模型（Function Calling 格式），示例：

```json
{
  "name": "create_refund_ticket",
  "description": "创建退款工单。仅在用户明确要求退款、且已确认订单号和退款原因后调用。金额超过500元不要调用，改用 escalate_to_human。",
  "parameters": {
    "type": "object",
    "properties": {
      "order_id":  {"type": "string", "description": "订单号，形如 SO2026xxxx"},
      "reason":    {"type": "string", "enum": ["质量问题","七天无理由","未收到货","发错货","其他"]},
      "amount":    {"type": "number", "minimum": 0},
      "confirmed": {"type": "boolean", "description": "用户是否已口头确认执行退款"}
    },
    "required": ["order_id", "reason", "amount", "confirmed"]
  }
}
```

> 面试点：`description` 里写"什么时候**别**用"，比写"什么时候用"更能降低误调用。这是提示工程在工具定义上的应用。

### 3.3 核心数据模型

```python
class Intent(BaseModel):
    label: Literal["order_query","policy_qa","refund","complaint","chitchat","handoff"]
    confidence: float
    slots: dict[str, str] = {}     # 抽取到的 order_id / phone / reason

class Step(BaseModel):
    thought: str
    action: str | None
    action_input: dict = {}
    observation: str | None
    error: str | None

class AgentResult(BaseModel):
    reply: str
    steps: list[Step]
    citations: list[Citation]
    escalated: bool
    finish_reason: Literal["answered","max_steps","escalated","error"]
```

---

## 4. 数据库

```sql
-- db/schema.sql（SQLite 起步，字段与 Postgres 兼容）
CREATE TABLE orders (
  order_id TEXT PRIMARY KEY, user_id TEXT, amount REAL,
  status TEXT,          -- paid/shipped/delivered/closed
  created_at TEXT, delivered_at TEXT
);
CREATE TABLE order_items (
  id INTEGER PRIMARY KEY, order_id TEXT, sku TEXT, title TEXT, qty INT, price REAL
);
CREATE TABLE shipments (
  order_id TEXT PRIMARY KEY, carrier TEXT, tracking_no TEXT,
  last_event TEXT, updated_at TEXT
);
CREATE TABLE tickets (
  ticket_id TEXT PRIMARY KEY, order_id TEXT, type TEXT,      -- refund/handoff
  reason TEXT, amount REAL, status TEXT, created_at TEXT,
  idempotency_key TEXT UNIQUE          -- ★ 防重复提交
);
CREATE TABLE sessions (
  session_id TEXT PRIMARY KEY, user_id TEXT, summary TEXT, updated_at TEXT
);
CREATE TABLE messages (
  id INTEGER PRIMARY KEY, session_id TEXT, role TEXT, content TEXT,
  tokens INT, created_at TEXT
);
CREATE TABLE eval_runs (
  run_id TEXT PRIMARY KEY, config TEXT, metrics_json TEXT, created_at TEXT
);
```

**注意**：`tickets.idempotency_key` 唯一索引是关键设计。模型可能在同一意图下重复调工具，没有幂等键就会重复建单——这是真实业务里最常见的生产事故。

---

## 5. Agent Loop（核心）

```python
async def run(session_id, user_msg):
    intent = classify(user_msg, memory)
    if intent.label == "handoff" or intent.confidence < 0.6:
        return await confirm_handoff(...)

    ctx = context.build(intent, memory, retrieved=[])
    steps, usage = [], Usage()

    for step in range(MAX_STEPS):              # 6
        decision = await llm.chat(ctx, tools=registry.schemas(), timeout=20)
        usage += decision.usage

        if decision.action is None:            # 模型认为可以直接答
            answer = decision.content
            break

        result = await registry.call(decision.action, decision.action_input)  # 含重试
        steps.append(Step(...observation=result.brief, error=result.error))

        # ★ 三处关键分支
        if result.error and step >= 1:
            ctx = ctx.with_hint("上一步工具失败，请换策略或询问用户，不要重复同一调用")
        if decision.action == "escalate_to_human":
            return AgentResult(escalated=True, ...)
        ctx = ctx.append_tool_result(result.full)   # 只回灌截断后的结果，防爆上下文

    else:
        answer = await llm.chat(ctx.with_hint("已达步数上限，请基于已有信息给出结论并说明未完成部分"))

    ok, bad = guard.check_citations(answer, ctx.citations)
    if not ok:
        answer = await llm.chat(prompts.REWRITE_WITH_CITATIONS, ...)
    return AgentResult(reply=answer, steps=steps, citations=ctx.citations, ...)
```

### 五个必须写对的策略

| 策略 | 规则 | 为什么 |
|---|---|---|
| **步数上限** | 6 步，超限强制收口 | ReAct 最常见故障是循环。收口时要说"未完成"，不能假装完成 |
| **参数自修复** | 校验失败把 `error + schema` 回给模型，最多重试 2 次 | 比让模型"一次写对"更现实；超过 2 次说明意图本身有问题，转人工 |
| **观察截断** | 工具返回 > 800 token 只回灌摘要 + 关键字段 | 订单详情全量塞回去，3 步就爆上下文 |
| **写操作确认** | `requires_confirm=True` 的工具，先问用户"确认退款 ¥299 吗"，下一轮才执行 | 防止模型自作主张；也是合规要求 |
| **转人工触发** | ①意图置信度 < 0.6 ②同一问题 3 轮未解决 ③金额 > 500 ④用户两次表达不满 ⑤用户明确要求 | 五个条件是或关系，写在 `guard.py` 里集中管理 |

### 上下文压缩（超 6000 token 时）

摘要固定四段，别让模型自由发挥：

```
【用户诉求】未收到货，要求查物流并催单
【已确认信息】订单 SO20261205001，手机尾号 1234，金额 299
【已执行动作】search_order(ok)、get_logistics(ok, 中转站)
【待办】是否催单待用户确认
```

保留最近 4 轮原文 + 摘要，其余丢弃。这样既能撑住 20 轮长会话，也不会丢掉关键槽位。

---

## 6. RAG 细节

| 环节 | 做法 | 参数 |
|---|---|---|
| 解析 | MarkItDown / pymupdf 转 markdown | 保留层级标题 |
| 分块 | 按 `##` 切，超长再按段落切 | ≤ 400 token，overlap 60，带 `heading_path` |
| 向量 | `bge-m3` 或 `text-embedding-3-small` | 1024 / 1536 维，批量 64 |
| 稀疏 | BM25（`rank_bm25` 或 PG `tsvector`） | 对订单号、型号、"7 天"这类精确 token 有效 |
| 融合 | RRF，k=60 | 取两路各 top20 → 融合 top20 |
| 重排 | `bge-reranker-base` | top20 → top5 |
| 兜底 | top1 分数 < 阈值 → 直接回答"没查到相关规则，转人工" | 阈值由评测集校准，别拍脑袋 |

**为什么必须混合检索**：售后问题里大量"SO20261205001""AirPods Pro 2""7 天无理由"这类字符串，纯向量检索对精确 token 召回很差。这一条在面试里能直接体现你踩过坑。

**query 改写**（第三组对比实验再加）：多轮对话里"那能退吗"需要补全成"AirPods Pro 2 未拆封能退吗"，用一个小模型做指代消解 + 槽位补全。

---

## 7. 评测体系

### 数据集格式（`eval/dataset.jsonl`，80 条）

```json
{"id":"E001","level":"easy","question":"耳机什么时候到？","history":[],
 "expected_answer":"预计明天送达","expected_sources":["policy_logistics_03"],
 "must_call_tools":["search_order"],"should_escalate":false,"tags":["物流"]}

{"id":"E031","level":"hard","question":"这个能退吗？","history":[{"role":"user","content":"我买了AirPods Pro 2，拆封了"}],
 "expected_answer":"已拆封不支持七天无理由，质量问题可退","expected_sources":["policy_return_02"],
 "must_call_tools":["search_policy"],"should_escalate":false,"tags":["退货","多轮指代"]}

{"id":"E061","level":"edge","question":"你们这什么破服务，我要投诉！","history":[],
 "expected_answer":"转人工","expected_sources":[],
 "must_call_tools":["escalate_to_human"],"should_escalate":true,"tags":["情绪","转人工"]}
```

难度配比：easy 30 / medium 30 / hard 12 / edge 8。

### 六个指标

| 指标 | 定义 | 目标 |
|---|---|---|
| 任务完成率 | 最终是否解决用户问题（规则 + 人工抽检 20%） | ≥ 75% |
| 答案准确率 | 与标准答案语义一致（LLM judge，人工复核争议项） | ≥ 82% |
| 引用支持率 | 带 `[n]` 的句子中，chunk 确实支持的比例 | ≥ 90% |
| 工具调用准确率 | 是否调了 must_call_tools 且参数正确 | ≥ 85% |
| 转人工准确率 | 应转的转了（召回）/ 不该转的没转（精确） | 召回 ≥ 85% |
| P95 延迟 / 单次成本 | 从 `usage` 里统计 | ≤ 3s / ≤ ¥0.05 |

### 五组消融（这就是简历上的那张表）

| 配置 | 检索 | 后处理 |
|---|---|---|
| A baseline | 纯向量 top3 | 无 |
| B | +BM25 RRF | 无 |
| C | +rerank | 无 |
| D | +query 改写 | 无 |
| E | 同 D | +引用校验 + 上下文压缩 |

`run_eval.py` 一次跑完五组，输出 markdown 表格直接贴进 README。**面试时把这张表投出来，比说十句"我做了优化"有用。**

---

## 8. 部署

```dockerfile
FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt --no-cache-dir
COPY . .
CMD ["uvicorn","app.main:app","--host","0.0.0.0","--port","8000","--workers","2"]
```

`docker-compose.yml` 三件套：`api` + `qdrant` + `postgres`（或 SQLite 挂 volume）。

学生机 2C4G 够用（Qdrant 单机 + 小模型 API 调用）。**公网 URL 一定要有**，简历上没链接等于没做。

---

## 9. 10 天落地顺序（对应计划 Week 0–1）

| 天 | 做什么 | 当天 Done 的定义 |
|---|---|---|
| D1 | 目录 + config + DB schema + 300 条 seed 数据 | `sqlite3 db.sqlite < schema.sql` 成功，能查到订单 |
| D2 | `llm/client.py` + router + prompts | 给一句话能输出 intent + confidence，写进日志 |
| D3 | 第一个工具 `search_order` + registry + 参数校验 | curl 调 `/api/chat` 能返回基于订单的真实回答 |
| D4 | 手写 ReAct 循环（先只挂 1 个工具） | 模型能自己决定调不调工具，trace 可打印 |
| D5 | ingest 全流程 + retriever（先纯向量） | 能检索到规则片段，带 heading_path |
| D6 | 混合检索 + RRF + rerank | 同一 query 的 top5 明显变好（人工看 10 条） |
| D7 | `create_refund_ticket`（幂等 + 确认）+ 转人工 | 重复提交只产生 1 条工单 |
| D8 | memory 压缩 + context 五分区 | 20 轮对话不爆上下文，摘要四段完整 |
| D9 | 引用校验 + guard 五个转人工条件 | 人为构造 3 个幻觉，能被拦住 |
| D10 | Docker + 部署 + README 初版 | 公网可访问，别人能自己跑起来 |

**D10 之后立刻开始投递**，评测和 badcase 在面试间隙补。

---

## 10. 面试必被问的六个设计决策（先想清楚答案）

1. **为什么意图路由放在 Agent 前面，不全交给 ReAct？**
   → 成本与可控性。退款、投诉这类高风险意图需要确定性分支和强制确认，不能靠模型自由发挥；同时路由可以把 80% 的简单咨询挡在一次调用内，省 token。

2. **为什么手写循环不用 LangGraph？**
   → 这个项目的状态机只有 6 步、4 个分支，手写 150 行更透明、好调试；当流程膨胀到十几个节点、需要断点续跑和人工介入节点时，才会引入图框架。答"因为简单所以不用"，比答"因为框架不好"分高。

3. **写操作为什么要 `confirmed` + `idempotency_key` 双保险？**
   → 前者防"模型替用户做主"，后者防"重试导致重复退款"。两个失败模式不同，不能互相替代。

4. **你的 82% 是怎么测的？会不会自己骗自己？**
   → 80 条人工标注、难度分层、LLM judge + 20% 人工抽检、评测集不进提示、每组实验同一份数据。承认 judge 有偏差，所以留了人工复核。

5. **上下文压缩会不会丢关键信息？**
   → 会，所以摘要用固定四段结构（诉求/已确认/已执行/待办），槽位信息单独存 DB 而不是只靠摘要；最近 4 轮保留原文。

6. **如果线上准确率突然掉 10 个点，你怎么查？**
   → 先看 trace：是模型换了版本、检索命中率掉了、还是某类意图激增。再看 badcase 分布是否集中在某个 tag。这是"可观测性"的答案，比"重跑评测"高一档。

---

*提醒：这份文档的价值在于"你想过这些取舍"。如果只是照抄结构而不理解第 10 节，面试照样会崩。第 10 节的六个问题，建议在动手前先用白纸各写 3 行答案。*
