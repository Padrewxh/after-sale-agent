# 电商售后客服 Agent

面向电商售后场景的对话 Agent：意图分类 → 工具调用（订单/物流/政策）→ 带引用的回答 → 转人工兜底。
**不用 LangChain / LangGraph，ReAct 循环手写**，以便控制每一步的终止条件与 trace。

> 设计与接口契约见 `电商售后Agent_技术方案与接口设计.md`；本文件讲"怎么跑"和"现在到什么程度"。
> 最近更新：2026-11-28

---

## 它现在能做什么

| 能力 | 状态 |
|---|---|
| 6 类意图分类 + 强规则短路（含"人工/投诉"直接转人工，0 ms 不调模型） | ✅ |
| 工具调用：`search_order`（订单+明细+物流）、`get_logistics` | ✅ |
| 多步 ReAct 循环（最多 6 步，每步记录 trace） | ✅ |
| 查不到订单时不编造（返回 `found=false` 并如实告知） | ✅ |
| 政策类问题带引用回答 | ⬜ 明天接检索 |
| 多轮记忆 / 引用校验 / 流式输出 | ⬜ Week1 |

---

## 架构

```
用户 ──→ POST /api/chat
             │
      ┌──────▼───────┐
      │   router     │  6 类意图 + 强规则短路
      └──────┬───────┘
             │  confidence < 0.6 或 label=handoff → 直接转人工（不调模型）
      ┌──────▼────────────────────────────┐
      │  agent loop（最多 6 步）            │
      │  模型 → 决定调工具 → 执行 → 结果回灌 │
      └──────┬────────────────────────────┘
             │
    ┌────────┴──────────┬──────────────────┐
 search_order      get_logistics      search_policy（计划中）
    │                   │
      SQLite（orders / order_items / shipments）
```

关键设计：**工具出错时返回错误而不是抛异常**——错误是给模型看的信息，让它自己改参数重试；抛异常只会变成一个 500。

---

## 实测数据（2026-11-28）

| 指标 | 数值 | 怎么测的 |
|---|---|---|
| 意图分类回归 | **14 / 14** | `scripts/run_router_eval.py`（其中 2 条是提示词调整后覆盖，非独立样本） |
| 单元测试 | **25 passed** | `pytest tests/`，含 15 条解析容错测试 |
| 工具查询延迟 | **4.6 ms** | 单次 `search_order` 实测（本地 SQLite） |
| 单次对话成本 | **¥0.0038** | 2 步（1 次工具 + 1 次回答），1468 + 113 tokens |
| 端到端延迟 | **≈ 4.7 s** | 单次实测，**不是 P95**，样本量不足，勿引用为结论 |
| 模拟数据 | 50 单 / 85 明细 / 30 物流 | `scripts/gen_orders.py`，5 种状态各 10 单 |

> 数字都标注了样本量。**只有 1 次实测的延迟不能叫 P95**，等 Week2 有 80 条评测集后再填正式表格。

---

## 快速开始

```bash
# 1. 虚拟环境
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate

# 2. 依赖
pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple

# 3. 环境变量（复制后填 LLM_API_KEY）
cp .env.example .env

# 4. 建库（7 张表）+ 灌 50 条模拟订单
python scripts/init_db.py
python scripts/gen_orders.py

# 5. 起服务
uvicorn app.main:app --reload
```

打开 http://127.0.0.1:8000/healthz 看到 `"ok": true` 即成功；接口文档在 `/docs`。

**跑一次 Agent：**

```bash
.venv/Scripts/python -c "
import asyncio
from app.core.agent import run
r = asyncio.run(run('s_001', 'SO20261102011 现在什么状态'))
print(r.reply)
print('tools:', [s.tool for s in r.steps], '| cost: ¥%.5f' % r.usage['cost_cny'])
"
```

---

## 目录

```
app/
├── main.py          FastAPI 入口、request_id 中间件、计时
├── config.py        所有配置与策略参数（单价、步数、阈值都在这）
├── api/             chat.py（对话/流式/反馈）、admin.py（healthz/评测）
├── core/
│   ├── agent.py     ★ ReAct 主循环（手写，含步数上限与 trace）
│   ├── router.py    意图分类（强规则短路 + _parse 五重容错）
│   └── prompts.py   所有提示词集中管理，便于 A/B
├── llm/client.py    统一调用层：重试（429/5xx 退避）、超时、token/成本计量
├── tools/
│   ├── base.py      Tool 抽象（name / description / parameters / run）
│   ├── registry.py  参数校验 + 超时 + 错误转返回值
│   └── order.py     search_order / get_logistics
├── rag/             检索（计划中：chunker / ingest / retriever）
└── eval/            评测（计划中）
db/schema.sql        7 张表
scripts/
├── init_db.py       建库
├── gen_orders.py    生成 50 条模拟订单（可复现，seed 固定）
├── run_router_eval.py  跑意图分类回归集
└── check_llm.py     模型连通性自检
tests/               25 个测试（冒烟 / 客户端 / 解析容错）
data/                policies（规则文档）、seed（订单 JSON）、badcase.md
```

---

## 当前进度

| 阶段 | 状态 | 说明 |
|---|---|---|
| D1 骨架 + 建库 + 跑通 | ✅ | 7 张表，`/healthz` 通 |
| D2 意图分类 | ✅ | 6 类 + 规则短路，回归 14/14 |
| D2 LLM 客户端 | ✅ | 重试 / 成本计量 / 结构化日志 |
| D3 数据 + 工具 | ✅ | 50 单 + 2 个只读工具 |
| D4 ReAct 循环 | ✅ | 多步决策、trace、未完成兜底 |
| D5 RAG 检索 | ⬜ | 明天：40 篇规则文档 → 分块 → BM25 → `search_policy` |
| D6 混合检索 | ⬜ | BM25 + 向量 + RRF |
| Week1 记忆 / 引用校验 / 流式 / 前端 | ⬜ | |
| Week2 评测体系（80 条）+ 消融实验 | ⬜ | |

---

## 已知限制（比功能列表更能说明边界）

1. **政策问答目前会幻觉**：还没接知识库，模型会凭常识编"7 天无理由"这类条款。这是**故意的基线**，明天接入检索后做前后对比。
2. **只执行第一个 tool_call**：模型一次要求多个工具时，多余的被丢弃（接口要求每个 `tool_call_id` 都有回应，故回填时只保留执行的那个）。多工具并行是 Week1 的事。
3. **没有多轮记忆**：`session_id` 只是透传，会话未落库，同一 session 的第二句话没有上下文。
4. **没有引用校验**：回答里的 `[n]` 目前无人校验是否真的对应检索结果（`core/guard.py` 待实现）。
5. **意图评测集只有 14 条**，且部分与提示词同源，不足以支撑"准确率"结论。
6. **延迟没有 P95**：目前只有单次实测。

---

## 评测（待填）

> Week2 会把这张表填满：六个指标 × 五组消融配置。
> **没有数据的格子不填结论**——空表格比假数字诚实。

| 配置 | 任务完成率 | 引用支持率 | 平均步数 | P95 延迟 | 单轮成本 |
|---|---|---|---|---|---|
| baseline | - | - | 2.0 | - | ¥0.0038 |
| +hybrid_retrieval | - | - | - | - | - |
| +rerank | - | - | - | - | - |
| +citation_guard | - | - | - | - | - |
| +memory_summary | - | - | - | - | - |
