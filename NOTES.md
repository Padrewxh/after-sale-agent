# NOTES —— 面试弹药库

> 格式固定：**现象 → 原因 → 解法**。每条都是面试时能直接讲 2 分钟的故事。
> 每天收尾追加 3 行，不追求文采，追求"三个月后自己还看得懂"。
> 这份文件的密度，决定你面试时"项目深挖"这一关的分数。

---

## 两条规则（违反就会退化成 AI 的操作员）

1. **20 分钟规则**：报错/想不通，先自己查文档、加 print、读源码，卡满 20 分钟再问 AI。
   卡住的那 20 分钟才是能力长出来的地方；直接问 = 跳过生长。
2. **复述规则**：每次问完 AI，合上对话框，用自己的话写三行——问题是什么、为什么这么解、换个场景还成立吗。
   写不出来 = 没懂，这段代码就是项目里的定时炸弹（面试第一个追问就会响）。

**适用边界**：胶水代码（依赖、配置、建表、路由注册）跳过无所谓；`core/agent.py`、`tools/registry.py`、
`core/memory.py`、`core/guard.py` 这四处**必须自己卡出来**，它们是面试问的全部。

---

## Day 1｜2026-11-25 环境与骨架

**环境**：Python 3.13.7（项目 .venv 内），SQLite，FastAPI + pydantic-settings。
注意：技术方案写的是 3.11，实际 3.13 也能跑；如果某个包在 3.13 装不上，降到 3.11 即可，不要在这纠缠。

**验证结果**（都是实际跑过的）：
- `python scripts/init_db.py` → `共 7 张表: eval_runs, messages, order_items, orders, sessions, shipments, tickets`
- `pytest -q` → 6 passed
- `uvicorn app.main:app` → `GET /healthz` 200，返回 `{"ok":true,...}`，响应头带 `X-Request-ID / X-Latency-Ms`

**今天的坑（已修）**：

1. **现象**：`orders` 表没有 `phone` 字段，但 `tools/order.py` 的 `search_order` 声明了 `phone` 参数。
   **原因**：技术方案 §3.1 的验收案例是"我手机尾号 1234 的订单"，schema 却只按 `user_id` 设计。
   **解法**：加 `phone` 列 + `idx_orders_phone` 索引，趁库是空的直接重建。
   **教训**：schema 和工具签名要对一遍——工具声明什么参数，表里就得有对应字段，否则 D3 一定卡住。

2. **现象**：改了 `db/schema.sql` 之后重跑 `init_db.py`，字段没变。
   **原因**：`CREATE TABLE IF NOT EXISTS` 对已存在的表直接跳过，不比对结构。
   **解法**：`rm data/after_sale.db && python scripts/init_db.py`。项目早期（无数据）就这么干，别上 Alembic 折腾。
   **教训**：这就是"迁移"问题的原始版，Week2 之后有真数据了就不能再删库。

3. **现象**：`messages` 表原本只有 content 和 tokens。
   **原因**：只想着"存对话"，没想到评测要按意图分组、引用校验要回溯 citations、成本要按请求算。
   **解法**：补 `intent / confidence / tool_name / tool_args / citations / usage_json / latency_ms`。
   **教训**：**trace 不是日志，是评测的原料**。Day1 不落这些列，Week2 做评测时你会想砸键盘。

---

## Week0 学习清单（总预算 6 小时，超了说明你在用看视频逃避写代码）

### 视频：只看目录和架构，别跟着敲

- [ ] `BV1hccSeJEUD` RAG 全集 —— 只看 1–5、9–18 讲，1.25x，**2 小时内**
      用法：建立"分块 / 向量 / 混合检索 / RRF / rerank"的术语地图。代码别抄，它走 LlamaIndex，跟你手写路线冲突。
- [ ] `BV15fs86rEwM` 锋哥 LangGraph 电商客服（6 讲免费）—— 只看**意图分派 + 降级规则**两讲，40 分钟
      用法：你的场景几乎一样，抄它的"分派表"设计思路，别抄代码（它用 Cursor 生成 + LangGraph）。
- [ ] `BV1QeYk6REuz` 羊羊小栈 多 Agent 客服 —— 5 分钟，只看成品长什么样
- [ ] `BV1javhBvEUs` rerank / 高级分块 —— **留到 Week2 再点开**，现在看用不上，看完就忘

> 视频链接来自搜索，质量我没替你看过。点开先拉进度条看目录，不合用立刻关掉，不要"既然打开了就看完"。

### 文档：密度比视频高一个量级，遇到具体问题优先查这些

- [ ] OpenAI `tools` 参数规范（function calling）—— `tools/registry.py` 直接照这个设计 schema
- [ ] DeepSeek / Qwen 的 OpenAI 兼容接口说明 —— 换模型只改 `LLM_BASE_URL` + `LLM_MODEL`
- [ ] Qdrant Hybrid Search + RRF 文档 —— 公式就两行，比视频讲 14 分钟清楚（Week0 可以先用 numpy 顶着）
- [ ] FastAPI 依赖注入 + 中间件官方教程 —— 面试题 C16 会问"为什么选 FastAPI 不选 Flask"

---

## 卡点记录区（每天往下加，目标 Week0 结束 ≥8 条）

<!-- 模板

### N. 一句话标题
- 现象：
- 原因：
- 解法：
- 面试怎么讲：
-->
-  启动：uvicorn app.main:app --reload
- .env文件就是环境文件，：.gitignore是需上传的，.env是被规则排除的，不用上传
- 成本怎么降 50%”的第一条答案：**分类任务换非推理模型**
- messages ->聊天记录
- resp->代表模型这次说了什么
- steps ->已经做过的动作
- 

---

## 重试与异常（Day3 自测三题｜2026-11-27）

> 这是整理稿。明天花 5 分钟**不看原文**改成你自己的话——改不动的地方，就是还没懂的地方。

**Q1｜429 要重试、401 不重试，凭什么分？**
A：不看"谁的责任"，看**这次失败是不是暂态的**。429 是限流、5xx 是对方服务端抖动，等几秒可能就恢复 → 指数退避重试；401/400/404 是确定性错误（key 错、参数错、地址错），重试一百次结果一样，只会白等 3 秒 → 立刻抛。
易错点：按"谁的问题"分会分错——429 恰恰是你自己请求太快引起的。

**Q2｜第 3 次尝试失败还会 sleep 吗？哪一行保证的？**
A：不会。`if attempt < max_attempts:` 挡住最后一次。有它最坏多等 3 秒（1+2）；没它要多等 7 秒（1+2+4）——多出的 4 秒没有任何意义，只是让用户干等。

**Q3｜`except httpx.HTTPError` 抓得到 TimeoutException 吗？为什么抓父类？**
A：抓得到。继承链：TimeoutException → TransportError → RequestError → HTTPError。
抓父类的理由是**处理方式一样**：超时、连不上、读中断都属于"网络抖了一下"，都该重试；只抓 TimeoutException 会漏掉 ConnectError。
边界：抓父类 ≠ `except Exception`。后者会把 KeyError / TypeError 这类自己的 bug 一起吞掉，重试只是在掩盖问题。
追问陷阱：`HTTPStatusError` 也是 HTTPError 的子类，所以如果图省事用 `resp.raise_for_status()`，404 会被当成网络错误去重试。这就是这里手判 `status_code`、不用 raise_for_status 的原因。

---

## 面试必被追问的 5 个问题（提前攒答案，别看空）

- [ ] 为什么自己写循环而不用 LangGraph？什么时候会换？（D4 写完后立刻答，别等面试）
- [ ] 工具调用失败 / 参数错了怎么办？（你的 `registry.py` 就是答案，要有具体数字：重试 2 次、5s 超时）
- [ ] 用户改口径了怎么处理？（记忆怎么覆盖旧值）
- [ ] 准确率 82%，剩下 18% 错在哪？举 3 个 badcase（现在就开始记，别 Week2 补）
- [ ] 成本怎么降 50%？（上下文压缩 + 结果截断 + 小模型分流，三条各能省多少）
