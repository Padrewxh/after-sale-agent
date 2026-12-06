# 电商售后客服 Agent

**在线演示**：https://after-sale-agent-wxh.streamlit.app

面向电商售后场景的对话 Agent：意图分类 → 工具调用（订单/物流/政策检索）→ 带引用的回答 → 转人工兜底。
**不用 LangChain / LangGraph，ReAct 循环手写**，以便控制每一步的终止条件与 trace。

> 当前状态：**接口可用 + 多轮记忆 + 可演示界面**。下一步是引用校验与评测体系（12/10 开始投递）。
> 最近更新：2026-11-30

---

## 它现在能做什么

| 能力 | 状态 |
|---|---|
| 6 类意图分类 + 强规则短路（"人工/投诉"直接转人工，0 ms 不调模型） | ✅ |
| 工具调用：`search_order`、`get_logistics`、`search_policy` | ✅ |
| 多步 ReAct 循环（最多 6 步，每步记录 trace） | ✅ |
| 多轮记忆（`messages` 落库，第二句能接上"这单"） | ✅ |
| `POST /api/chat` 同步接口 + Streamlit 演示界面 | ✅ |
| 查不到订单/政策时不编造（`found=false` + 如实告知） | ✅ |
| 政策类问题：BM25 检索 + `[n]` 引用 | ✅ |
| 引用校验（规则版：编号合法性 + 断言是否带引用） | ✅ |
| 转人工五条件（E1–E5 编号可统计）+ 工单落库（幂等） | ✅ |
| 用户反馈入库（👎 自动进 badcase 池） | ✅ |
| 流式 SSE／badcase 自动归档 | ⬜ 见"已知限制" |

### 演示

```bash
uvicorn app.main:app --reload                            # 终端 1
.venv/Scripts/python -m streamlit run streamlit_app.py   # 终端 2
```

界面里每条回答下面有一行小字：`intent=policy_qa (0.92) ｜ 工具=search_policy ｜ 3821ms ｜ ¥0.00560`。
展开还能看到每次工具调用的参数、是否成功、耗时——**这是"系统真的在跑"最直接的证据**。

> 截图放 `docs/screenshot.png`（待补）

---

## 架构

```
前端（Streamlit）
     │  POST /api/chat
     ▼
┌──────────────────────────────────────────────────────┐
│ api/chat.py   只做搬运：读记忆 → 调 agent → 组装响应      │
└──────┬───────────────────────────────────────────────┘
       │
┌──────▼───────┐   confidence<0.6 或 label=handoff → 直接转人工
│   router     │   6 类意图 + 强规则短路
└──────┬───────┘
       │
┌──────▼────────────────────────────┐
│ agent loop（最多 6 步）             │  模型 → 选工具 → 执行 → 结果回灌
└──────┬────────────────────────────┘
       │
   ┌───┴──────────┬─────────────────┬────────────────┐
search_order  get_logistics    search_policy      （D7：guard）
   │                │                 │
SQLite 三张表              BM25 索引（40 篇 / 120 chunk）

       ▲
┌──────┴───────┐
│  memory.py   │  messages / sessions 落库，build() 取最近 6 条
└──────────────┘
```

三条贯彻始终的设计原则：

1. **工具出错返回错误，不抛异常**——错误是给模型看的信息，让它自己改参数重试；抛异常只会变成一个 500。
2. **检索为空时明确告知"没查到，不要用常识补充"**——模型对售后规则有大量先验知识，不禁止就会盖过检索结果。
3. **接口层要薄**——业务在 `core/`，接口只搬运。所以换前端（Vue）后端一行不用改。

---

## 实测数据（截至 2026-11-30）

| 指标 | 数值 | 怎么测的 |
|---|---|---|
| 意图分类回归 | **14 / 14** | `scripts/run_router_eval.py`（其中 2 条为提示词调整后覆盖） |
| 单元测试 | **46 passed** | `pytest tests/`（含 15 条解析容错、4 条分块结构） |
| 检索召回 | **10 / 10** | 10 条手写 query，top5 命中正确章节，平均 **37 ms** |
| 政策问答引用支持 | **6 / 6** | 带 `[n]` 且与知识库一致；改前为 **0 / 5**（对照见 `data/baseline_policy_qa.md`） |
| 多轮记忆 | **通过** | 第 2 句未调订单工具，却说出"已发货 / 等待揽收"（该状态只存在于历史） |
| 工具查询延迟 | **1.8–4.6 ms** | 本地 SQLite 单次查询 |
| 单次对话成本 | **¥0.0055–0.0097** | 2 步（检索 + 回答）；无检索时 ¥0.0027 |
| 端到端延迟 | **3.6–4.7 s** | 单次实测，**不是 P95**，样本不足，勿引用为结论 |
| 模拟数据 | 50 单 / 85 明细 / 30 物流 | `scripts/gen_orders.py`，5 种状态各 10 单 |
| 知识库 | 40 篇 / 120 chunk | `data/policies/`，6 个主题 |

> **只有几次实测的延迟不能叫 P95。** 正式指标等 80 条评测集跑完再填（见文末评测表）。

---

## 快速开始

```bash
# 1. 虚拟环境
python -m venv .venv
.venv\Scripts\activate                    # macOS/Linux: source .venv/bin/activate

# 2. 依赖
pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
pip install streamlit                     # 演示界面

# 3. 环境变量（复制后填 LLM_API_KEY）
cp .env.example .env

# 4. 建库 + 灌数据 + 建检索索引
python scripts/init_db.py
python scripts/gen_orders.py
python -m app.rag.ingest

# 5. 起服务
uvicorn app.main:app --reload
```

打开 http://127.0.0.1:8000/healthz 看到 `"ok": true` 即成功；接口文档在 `/docs`。

**命令行跑一次 Agent：**

```bash
.venv/Scripts/python -c "import asyncio; from app.core.agent import run; r=asyncio.run(run('s_1','拆封的耳机还能退吗')); print(r.reply); print([s.tool for s in r.steps], r.usage)"
```

---

## 目录

```
app/
├── main.py          FastAPI 入口；request_id 中间件；JSON 响应声明 charset=utf-8
├── config.py        所有配置与策略参数（单价、步数、阈值）
├── api/
│   ├── chat.py      POST /api/chat（读记忆 → 调 agent → 组装响应）
│   └── admin.py     /healthz、评测触发（待做）
├── core/
│   ├── agent.py     ★ ReAct 主循环（手写）
│   ├── router.py    意图分类（强规则短路 + _parse 五重容错）
│   ├── memory.py    会话记忆（append / build，最近 6 条）
│   └── prompts.py   提示词集中管理
├── llm/client.py    统一调用层：重试（429/5xx 退避）、超时、token/成本计量
├── tools/
│   ├── base.py      Tool 抽象
│   ├── registry.py  参数校验 + 超时 + 错误转返回值
│   ├── order.py     search_order / get_logistics
│   └── policy.py    search_policy（BM25 + [n] 编号）
├── rag/
│   ├── chunker.py   按 ## 标题切块，保留 heading_path
│   ├── ingest.py    jieba 领域词典 + BM25 建索引
│   └── retriever.py 关键词召回（索引模块级缓存）
└── eval/            评测（计划中）
streamlit_app.py     演示前端（不含业务逻辑，全走 /api/chat）
db/schema.sql        7 张表
scripts/             init_db / gen_orders / run_router_eval / check_llm
docs/                SQL速查.md、截图
data/
├── policies/        40 篇模拟政策文档（含 3 条"不可猜"的具体条款）
├── baseline_policy_qa.md  改前/改后对照（引用支持 0/5 → 6/6）
├── seed/orders.json 订单快照
└── badcase.md       badcase 池
tests/               29 个测试（冒烟 / 客户端 / 解析容错 / 分块结构）
```

---

## 当前进度

| 阶段 | 状态 | 说明 |
|---|---|---|
| D1 骨架 + 建库 | ✅ | 7 张表，`/healthz` 通 |
| D2 意图分类 + LLM 客户端 | ✅ | 14/14；重试 / 成本 / 日志 |
| D3 数据 + 工具 | ✅ | 50 单；2 个订单类工具 |
| D4 ReAct 循环 | ✅ | 多步决策、trace、未完成兜底 |
| D5 RAG 检索 | ✅ | 40 篇 → 120 chunk；召回 10/10 |
| D6 接口 + 记忆 + 前端 | ✅ | `/api/chat`、多轮记忆、Streamlit |
| D7 引用校验 + badcase | ✅ | guard 规则版；badcase 池 12 条 |
| D8 转人工五条件 + 工单 + 反馈 | ✅ | `escalate.py` / `tickets.py` / `/api/feedback` |
| D8–D9 评测体系（80 条）+ 消融 | ⬜ | 12/5 前 |
| 部署公网 + 演示视频 | ⬜ | 12/6 |
| 简历 + 项目讲解稿 | ⬜ | 12/7–12/9，12/10 投递 |

---

## 已知限制（比功能列表更能说明边界）

1. **引用校验只做到规则层**：能抓"引用了不存在的编号"和"该引用却没引用"两类，**不能判断"引用的那条内容是否真的支持这句话"**（语义蕴含需要 LLM judge，留 Week2）。另外 `guard` 不通过时会降级转人工，可能误伤，需要用评测集量出误伤率。
2. **只执行第一个 tool_call**：模型一次要求多个工具时，多余的被丢弃（接口要求每个 `tool_call_id` 都有回应）。
3. **没有"同参数重复调用"的拦截**：模型可能对同一句话反复调同一个工具（死循环风险）。注意**不能只按工具名去重**——实测中 `search_policy` 被调两次是合理的（一句话里两个子问题：拆封能不能退 + 运费谁出），参数不同。正确的拦截依据是 `(tool_name, args)` 指纹，还没做。
4. **只有单路 BM25 检索**：用户问法与文档用词差得远时召回会掉。实测过 `top_k=3` 漏掉运费条款，现用 `top_k=5` 兜住。
5. **记忆不做压缩**：只取最近 6 条，超长会话会丢早期信息（摘要留到 Week2）。
6. **意图评测集只有 14 条**，且部分与提示词同源，不足以支撑"准确率"结论。
7. **延迟没有 P95**，只有单次实测。
8. **无鉴权**：`user_id` 直接从请求体取，生产环境需要登录态。

---

## 评测（待填）

> 80 条评测集跑完后填满：六个指标 × 五组消融配置。
> **没有数据的格子不填结论**——空表格比假数字诚实。

| 配置 | 任务完成率 | 引用支持率 | 平均步数 | P95 延迟 | 单轮成本 |
|---|---|---|---|---|---|
| baseline（BM25，无 rerank） | - | 6/6（6 条样本） | 2.0 | - | ¥0.0055 |
| +hybrid_retrieval | - | - | - | - | - |
| +rerank | - | - | - | - | - |
| +citation_guard | - | - | - | - | - |
| +memory_summary | - | - | - | - | - |
