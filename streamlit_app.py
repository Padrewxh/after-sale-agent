"""Streamlit 演示前端（单进程直连 agent）。

两种跑法都支持：

  ① 本地（推荐，最快）：不启动 uvicorn 也能跑
     .venv/Scripts/python -m streamlit run streamlit_app.py

  ② 云端（Streamlit Community Cloud）：不用信用卡
     把仓库连上去即可，密钥填在 App 的 Secrets 里

为什么改成直连 agent 而不是调 HTTP 接口：
原来要起两个服务（uvicorn + streamlit），云端就得部署两份、还要互相能访问。
单进程直连后只有一个服务，省掉跨服务网络问题和一半的部署成本。
代价是公网看不到 /docs——但演示时"一个能聊天的界面"比"一个接口文档页"有用得多，
接口能力在本地跑 uvicorn 随时可以截 /docs 的图。

界面只做三件事：发消息、显示回答、显示"这次用了什么/多贵/多快"。
最后那一行是给面试官看的，不是给用户看的——它比任何 README 都能证明系统真的在跑。
"""

from __future__ import annotations

import asyncio
import os
import uuid

import streamlit as st

# ── 密钥桥接：必须在 import app.* 之前 ──────────────────────────
# 云端的密钥放在 Streamlit Secrets 里，而 app/config.py 是读环境变量的，
# 所以先把它搬到 os.environ，否则 config 一被 import 就定型了。
try:
    for _k in ("LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL"):
        if _k in st.secrets and not os.getenv(_k):
            os.environ[_k] = str(st.secrets[_k])
except Exception:      # noqa: BLE001 - 本地没有 secrets.toml 时会走到这里
    pass

from app.core.agent import run_with_memory  # noqa: E402

EXAMPLES = [
    "SO20261102011 现在什么状态",
    "拆封的耳机还能退吗",
    "退货运费是谁出",
    "我手机尾号 1001 的订单到哪了",
    "你们支持七天无理由退货吗",
    "给我转人工",
]


@st.cache_resource(show_spinner=False)
def _warmup() -> bool:
    """启动引导只跑一次：建库 → 灌数据 → 建索引 → 预热。

    云端容器的文件系统是临时的，data/after_sale.db 和 bm25.pkl 都不在仓库里，
    所以每次冷启动都要重建。复用 app.main 里的同一套逻辑，不重复实现。
    """
    from app.main import _bootstrap

    _bootstrap()
    return True


st.set_page_config(page_title="电商售后客服 Agent", page_icon="🛠", layout="centered")
st.title("电商售后客服 Agent")
st.caption(
    "意图分类 → 工具调用（订单/物流/政策检索）→ 带 `[n]` 引用的回答 → 转人工兜底"
    "　｜　ReAct 循环手写，不用 LangChain"
)

with st.spinner("正在准备知识库…（首次启动约 30 秒）"):
    _warmup()

# ── 会话状态 ──────────────────────────────────────────────────
if "session_id" not in st.session_state:
    st.session_state.session_id = f"s_{uuid.uuid4().hex[:8]}"
if "messages" not in st.session_state:
    st.session_state.messages = []
if "total_cost" not in st.session_state:
    st.session_state.total_cost = 0.0

with st.sidebar:
    st.subheader("会话")
    st.code(st.session_state.session_id, language=None)
    st.metric("累计成本", f"¥{st.session_state.total_cost:.5f}")
    st.metric("轮次", len(st.session_state.messages) // 2)

    if st.button("新会话", use_container_width=True):
        st.session_state.session_id = f"s_{uuid.uuid4().hex[:8]}"
        st.session_state.messages = []
        st.session_state.total_cost = 0.0
        st.rerun()

    st.divider()
    st.caption("点一下就发（含多轮上下文的例子）")
    for i, q in enumerate(EXAMPLES):
        if st.button(q, key=f"ex_{i}", use_container_width=True):
            st.session_state.pending = q
            st.rerun()

    st.divider()
    st.caption("提示：先问订单，再问「那这单能退吗」，可以看到多轮记忆生效。")


# ── 历史消息 ──────────────────────────────────────────────────
for m in st.session_state.messages:
    with st.chat_message(m["role"]):
        st.markdown(m["content"])
        if m.get("meta"):
            st.caption(m["meta"])
        if m.get("tools"):
            with st.expander("本次调用了哪些工具"):
                for t in m["tools"]:
                    st.text(f"{t['name']}({t['args']}) → ok={t['ok']} {t['latency_ms']:.0f}ms")


# ── 输入 ──────────────────────────────────────────────────────
prompt = st.chat_input("问点什么，比如：拆封的耳机还能退吗")
if "pending" in st.session_state:
    prompt = st.session_state.pop("pending")

if prompt:
    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)

    with st.chat_message("assistant"):
        with st.spinner("思考中…"):
            try:
                result = asyncio.run(run_with_memory(st.session_state.session_id, prompt))
                reply = result.reply or "（没有返回内容）"
                usage = result.usage or {}
                intent = getattr(result.intent, "label", "-")
                confidence = getattr(result.intent, "confidence", 0.0)
                tools = [
                    {"name": s.tool, "args": s.args, "ok": s.error is None,
                     "latency_ms": s.latency_ms}
                    for s in result.steps
                ]
                meta = (
                    f"intent={intent} ({confidence:.2f})"
                    f" ｜ 工具={'、'.join(t['name'] for t in tools) or '无'}"
                    f" ｜ {result.latency_ms:.0f}ms"
                    f" ｜ ¥{usage.get('cost_cny', 0):.5f}"
                )
                if result.escalated:
                    meta += " ｜ 已转人工"
                st.session_state.total_cost += float(usage.get("cost_cny", 0) or 0)
            except Exception as exc:  # noqa: BLE001 - 演示界面不该白屏
                reply = f"**请求失败**：{exc.__class__.__name__}: {exc}"
                meta, tools = "", []

        st.markdown(reply)
        if meta:
            st.caption(meta)

    st.session_state.messages.append(
        {"role": "assistant", "content": reply, "meta": meta, "tools": tools}
    )
    # 侧边栏的"累计成本/轮次"在本轮开始时就算完了，不重跑一遍会显示上一轮的值
    st.rerun()
