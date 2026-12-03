# FastAPI 面试 6 题（对着我自己的代码答）

> 用法：每题先看"我项目里的位置"，打开那个文件读一遍，再口述 30 秒版。
> 不看代码背答案，问一句追问就崩。
> Q6 是"异步是不是真异步"——这题最能区分"会用 async"和"懂并发"。

---

## Q1｜`request.state.request_id` 是怎么传进来的？

**可能会这么问**："你的 request_id 哪来的？跨函数怎么传？"

### 我项目里的位置

- `app/main.py:42-65` —— 中间件里 `request.state.request_id = request_id`
- `app/api/chat.py` —— `def chat(req: ChatRequest, request: Request)`，用 `getattr(request.state, "request_id", "req_unknown")`

### 30 秒版

> 两层配合：中间件在请求进来时生成 id 并挂到 `request.state` 上；处理函数的参数里声明 `request: Request`，FastAPI 就会把当前请求对象注入进来，从 `state` 里读。
> `request.state` 是**每个请求独立的容器**（ASGI 的 scope 里），所以并发安全——这是它比全局变量正确的原因。

### 追问

| 追问 | 怎么答 |
|---|---|
| 为什么不用全局变量？ | 并发下会串号。两个请求同时进来，全局变量只剩最后一次的值 |
| 为什么 `getattr(..., "req_unknown")` 给默认值？ | 单测里直接调函数时没有中间件，`state` 上没有这个属性会 AttributeError |
| 能不能用 `ContextVar`？ | 可以，日志场景常用。但 `state` 更直观，而且只在这个请求的生命周期内有效，不需要手动清理 |
| FastAPI 怎么知道要注入 `Request`？ | 看类型注解。这是依赖注入最基础的一层：参数类型是 `Request` 就注入请求对象 |

### 别这么说

> ❌ "我用了全局变量记录 request_id。" —— 并发场景直接错。

---

## Q2｜`APIRouter` 和 `prefix` 是怎么拼出 `/api/chat` 的？

**可能会这么问**："你的路由怎么组织的？为什么不全写在 main.py？"

### 我项目里的位置

- `app/api/chat.py` —— `router = APIRouter(prefix="/api", tags=["chat"])`，函数上是 `@router.post("/chat")`
- `app/main.py:68-69` —— `app.include_router(chat.router)`

### 30 秒版

> 两层拼接：router 上带 `prefix="/api"`，函数上带 `"/chat"`，`include_router` 时合起来就是 `/api/chat`。
> 拆 router 的理由是**按资源分模块**：chat 和 admin 各自一个文件，各自能单独测，`main.py` 只负责组装。
> `tags` 只影响 `/docs` 的分组展示，不影响路由。

### 追问

| 追问 | 怎么答 |
|---|---|
| `include_router` 时还能再加前缀吗？ | 能：`include_router(chat.router, prefix="/v2")` → `/v2/api/chat`。做版本化时用 |
| 依赖（Depends）能挂在 router 上吗？ | 能，`APIRouter(dependencies=[...])` 对该 router 下所有路由生效，适合做统一鉴权 |
| 为什么 chat 和 admin 分开？ | 一个对用户、一个对运维（healthz/评测），出问题时的排查路径不同，日志也想分开看 |

### 别这么说

> ❌ "全写在 main.py 也一样跑。" —— 能跑，但 7 个接口堆一起，改一个要读整篇。

---

## Q3｜Pydantic 模型在做什么？422 是谁返回的？

**可能会这么问**："前端传错参数会怎样？谁校验的？"

### 我项目里的位置

- `app/api/chat.py` —— `class ChatRequest(BaseModel)`、`response_model=ChatResponse`
- `tests/test_smoke.py::test_chat_validates_missing_message` —— 缺 `message` 应返回 422

### 30 秒版

> 三层作用：
> ① **入参校验**：函数签名写 `req: ChatRequest`，FastAPI 自动把 JSON 反序列化成模型，字段缺失/类型错**自动返回 422**，还带出错字段的位置——不用写一行 if。
> ② **出参约束**：`response_model=ChatResponse` 保证返回结构固定，多出来的字段会被过滤掉（不会把内部字段漏给前端）。
> ③ **文档**：`/docs` 里的请求/响应结构、示例，都是从这两个模型自动生成的。

### 追问

| 追问 | 怎么答 |
|---|---|
| 422 和 400 有什么区别？ | 422 是"格式对、语义不对"（缺字段、类型错），FastAPI 校验失败默认用它；400 更像"请求本身有逻辑问题"，我自己按需返回 |
| 怎么限制字段？ | `Field(min_length=1, max_length=2000)`。**我这块现在有个洞**：`message: str` 没加 `min_length`，所以传空字符串会通过校验，然后进分类器白跑一次 |
| `response_model` 会不会拖慢？ | 会多做一次序列化校验，但换来契约稳定和文档，值得。数据量大时可以用 `response_model_exclude_none` 精简 |

### 别这么说

> ❌ "我写了很多 if not req.message: raise ..." —— 那是没用到 FastAPI 的核心能力。

---

## Q4｜中间件的执行顺序是什么？异常怎么兜？

**可能会这么问**："你一个中间件做了几件事？多个中间件谁先跑？"

### 我项目里的位置

- `app/main.py:42-65` —— 一个 `@app.middleware("http")` 同时干四件事：生成/透传 request_id、计时、异常兜底、写响应头

### 30 秒版

> 中间件是"洋葱模型"：请求从外往里穿，响应从里往外回。我的中间件在 `call_next` 之前做准备工作，之后做收尾（记耗时、加响应头）。
> 多个中间件时，**后注册的在外层**（先执行）。所以如果加了鉴权中间件，要注意它跟 request_id 中间件的先后——鉴权失败时也想带上 request_id 记日志，就得让 request_id 那层在外。
> 异常处理上：`call_next` 外面套 try/except，兜住路由里的**未捕获异常**，返回 500 并带 request_id，不把栈信息吐给用户。

### 追问

| 追问 | 怎么答 |
|---|---|
| 那 `HTTPException`（比如 404/501）会被你的 except 吞掉吗？ | 不会。FastAPI 内部有 `ExceptionMiddleware` 在**更内层**把 `HTTPException` 转成正常响应，我的中间件拿到的是 Response 而不是异常 |
| 为什么要把时间放在响应头？ | 排查慢请求时不用翻日志，前端或 curl 直接能看到 `X-Latency-Ms` |
| 中间件里能拿 request body 吗？ | 能但要小心：读了 body 之后下游就读不到了（流只能读一次），需要重新塞回去。所以我只在中间件里读 header |

### 别这么说

> ❌ "中间件就是拦截器，跟 Java 的 Filter 一样。" —— 类比可以，但说不出"洋葱模型"和"顺序"就露了。

---

## Q5｜为什么用 FastAPI，不用 Flask 或 Django？

**可能会这么问**："这几个框架你都了解吗？为什么选这个？"

### 30 秒版

> 三个原因，按重要性排：
> ① **异步**。我的核心链路是等模型返回，一次 3–4 秒全是 IO 等待。FastAPI 基于 ASGI，这种等待不会占住线程；Flask 是 WSGI 同步模型，并发上来就排队。
> ② **校验与文档免费**。Pydantic 模型给入参校验 + `/docs` 自动生成 OpenAPI——面试时对方直接点开就能试。
> ③ **依赖注入够用**。`Request`、`Depends` 这些机制让我不用自己写上下文传递。
> Django 是全套方案（ORM/admin/模板），但我只有 7 张表和几个接口，用它是杀鸡用牛刀，而且它偏同步。

### 追问

| 追问 | 怎么答 |
|---|---|
| Flask 也能上 async 吧？ | 能，但生态和中间件大多还是同步写法；FastAPI 从设计上就是 async 优先 |
| ASGI 和 WSGI 的区别？ | WSGI 是"一个请求一个线程/进程"的同步协议；ASGI 支持异步、长连接、WebSocket。SSE 流式输出（我 D10 要做）在 ASGI 里是天然的 |
| FastAPI 有什么缺点？ | 生态比 Django 小，很多东西要自己拼（比如 ORM、迁移）；文档相对新，遇到坑要靠读源码 |

### 一个能加分的小细节（我项目里真实存在）

> "默认的 `application/json` 不带 charset，浏览器会按 UTF-8 猜对，但 PowerShell 的 `Invoke-RestMethod` 会按 GBK 解，中文全乱。所以我自定义了 `default_response_class` 显式声明 `charset=utf-8`。"

**这种细节比背八股值钱**——它证明你真的调过、被坑过。

---

## Q6｜你的异步是真异步吗？（这题最能体现你懂不懂并发）

**可能会这么问**："你全链路都是 async 的吗？有没有阻塞调用？"

### 我项目里的位置

- `app/tools/order.py` —— `async def run()` 里直接 `sqlite3.connect()` + `conn.execute()`
- `app/core/memory.py` —— 同上
- `app/rag/ingest.py` —— `jieba` 加载、`pickle` 读写，全是同步
- `app/llm/client.py` —— 这里**是真异步**：`httpx.AsyncClient` + `await client.post()`

### 30 秒版

> 部分是。HTTP 层是真异步：uvicorn + FastAPI + `httpx.AsyncClient`，等模型返回那 1–2 秒完全不占线程。
> 但**工具层的 SQLite 是同步的**——`sqlite3.execute()` 里没有 `await`，它不会让出事件循环，会卡住单线程的 loop。
> 我知道这个洞，也量过影响：所有查询 2–5ms、表里 50 行，阻塞时间远小于一次模型调用。所以现在不改。
> **什么时候必须改**：并发上到几十、或单次查询超过 50ms、或出现 N+1 查询。改法三档——`asyncio.to_thread` 最小改动，`aiosqlite` 彻底换驱动。

### 追问

| 追问 | 怎么答 |
|---|---|
| 为什么 `asyncio.to_thread` 能解决？ | 把阻塞调用丢到线程池，事件循环立刻去调度别的协程，`await` 的是那个 future。**协程让出的前提是有 await，不是有 async 关键字** |
| 线程池开多大？ | 默认 `min(32, CPU*5)`。SQLite 要注意 `check_same_thread`，每个线程一个连接，别跨线程共用一个 conn |
| 你项目里哪一处阻塞最明显？ | **首次请求**：jieba 加载词典 0.35s + pickle 反序列化索引，合计实测 **368ms**。第一个用户承担了所有人的预热成本。改法是在 FastAPI 的 startup 事件里预热 `init_jieba()` + `load_index()` |
| 还有别的地方吗？ | 文件 IO：读 `policies/*.md`、写 `badcase.md`。量小但同样是同步的 |
| 那你怎么证明影响可接受？ | 我记了实际耗时：工具调用 1.8–4.6ms，端到端 3.6–4.7s。阻塞占比不到千分之一，优化收益远小于改造成本 |

### 别这么说

> ❌ "我全链路都是异步的。" —— 面试官只要问"你的数据库驱动是异步的吗"，就崩了。
> ❌ "SQLite 很快所以没问题。" —— 没有数据支撑的"很快"不成立，要给毫秒数。

### 为什么这题值得单列

**"知道自己哪里不是异步"比"声称自己全异步"值钱得多。**
面试官问这个，考的不是你能不能改成全异步，而是**你有没有意识到阻塞的存在、有没有量化过它**。

这也是今天学并发的真正收获：**不是会用 `async def`，是能指出哪一行会让出、哪一行不会。**

### 一个可以主动说的加分点

> "我打算把检索索引和 jieba 词典预热放到 startup 里——现在首个请求要多吃 368ms，虽然不影响正确性，但对'第一次演示'的体验有影响。"

**主动说出一个你知道但还没修的问题**，比装作没问题可信。

---

## 附：这 6 题的共同结构

```
1. 结论（一句话）
2. 我项目里在哪（文件:行号）
3. 为什么这么做（设计理由）
4. 边界（什么时候不适用 / 已知缺陷）
```

**第 4 段永远是加分项。** 比如 Q3 里我主动说"`message` 没加 `min_length` 是个洞"——面试官会认为你真的在 review 自己的代码。
