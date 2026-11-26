# 电商售后客服 Agent

面向电商售后场景的对话 Agent：意图分类 → 工具调用（订单/物流/政策/退款）→ 带引用的回答 → 引用校验 → 转人工兜底。

> 设计与接口契约见 `电商售后Agent_技术方案与接口设计.md`，本文只讲怎么跑。

## 快速开始

```bash
# 1. 建虚拟环境（已建过可跳过）
python -m venv .venv

# 2. 激活（Windows）
.venv\Scripts\activate
# macOS / Linux: source .venv/bin/activate

# 3. 装依赖
pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple

# 4. 配环境变量
cp .env.example .env      # 然后填 LLM_API_KEY

# 5. 建库（7 张表）
python scripts/init_db.py

# 6. 起服务
uvicorn app.main:app --reload
```

打开 http://127.0.0.1:8000/healthz ，看到 `"ok": true` 即成功。
接口文档：http://127.0.0.1:8000/docs

## 目录

```
app/
├── main.py          FastAPI 入口、request_id 中间件、计时
├── config.py        所有配置与策略参数（魔法数字不许散落在业务代码里）
├── api/             chat.py（对话/流式/反馈）、admin.py（healthz/评测）
├── core/            agent.py（ReAct 主循环，核心）、router.py、memory.py、
│                    context.py、guard.py、prompts.py
├── llm/client.py    统一模型调用层（重试/超时/token/成本计量）
├── tools/           base.py、registry.py、order/policy/refund/handoff
├── rag/             chunker / retriever / ingest
└── eval/            run_eval.py、judge.py、dataset.jsonl
db/schema.sql        7 张表
scripts/init_db.py   建库
data/                policies（规则文档）、seed（模拟订单）、badcase.md
tests/               冒烟测试
```

## 当前进度

| 阶段 | 状态 | 说明 |
|---|---|---|
| Day1 骨架 + 建库 + 跑通 | ✅ | 服务可起，7 张表已建，`/healthz` 通 |
| Day2 意图分类 + Agent 循环 | ⬜ | `core/router.py`、`core/agent.py` |
| Day3 记忆 + 上下文组装 | ⬜ | `core/memory.py`、`core/context.py` |
| Day4 工具 + 幻觉治理 | ⬜ | `tools/*`、`core/guard.py` |
| Day5 RAG 检索 | ⬜ | `rag/*` |
| Day6 流式 + 前端 | ⬜ | `api/chat.py` |
| Day7 日志 + badcase | ⬜ | `data/badcase.md` |
| Day8 评测 + 消融 | ⬜ | `eval/*` |

## 评测结果

> 尚未跑评测（Day8）。此表将放：六个指标 × 五组消融配置。
> 填之前不要写结论，没有数据的表格比空表格更容易骗自己。

| 配置 | 任务完成率 | 引用支持率 | 平均步数 | P95 延迟 | 单轮成本 |
|---|---|---|---|---|---|
| baseline | - | - | - | - | - |
| +hybrid_retrieval | - | - | - | - | - |
| +rerank | - | - | - | - | - |
| +citation_guard | - | - | - | - | - |
| +memory_summary | - | - | - | - | - |
