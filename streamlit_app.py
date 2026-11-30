"""Streamlit 演示前端。

启动（两个终端）：
    uvicorn app.main:app --reload
    .venv/Scripts/python -m streamlit run streamlit_app.py

设计取舍：
- 界面只做三件事：发消息、显示回答、显示"这次用了什么/多贵/多快"。
  后者是给面试官看的，不是给用户看的——它比任何 README 都能证明系统真的在跑。
- 不在这里放业务逻辑，全部走 /api/chat。前端换 Vue 时后端一行都不用改。
"""

from __future__ import annotations

import uuid

import httpx
import streamlit as st

API_URL = "http://127.0.0.1:8000/api/chat"
TIMEOUT_S = 60.0

EXAMPLES = [
    "SO20261102011 现在什么状态",
    "拆封的耳机还能退吗",
    "退货运费是谁出",
    "我手机尾号 1001 的订单到哪了",
    "你们支持七天无理由退货吗",
    "给我转人工",
]

st.set_page_config(page_title="电商售后客服 Agent", page_icon="🛠", layout="centered")
st.title("电商售后客服 Agent")
st.caption(
    "意图分类 → 工具调用（订单/物流/政策检索）→ 带 `[n]` 引用的回答 → 转人工兜底"
    "　｜　ReAct 循环手写，不用 LangChain"
)

# ── 会话状态：刷新页面不丢，点"新会话"才重置 ──────────────────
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
                resp = httpx.post(
                    API_URL,
                    json={
                        "session_id": st.session_state.session_id,
                        "user_id": "u_demo",
                        "message": prompt,
                    },
                    timeout=TIMEOUT_S,
                )
                resp.raise_for_status()
                data = resp.json()

                reply = data.get("reply") or "（没有返回内容）"
                intent = data.get("intent") or {}
                usage = data.get("usage") or {}
                tools = data.get("tool_calls") or []
                meta = (
                    f"intent={intent.get('label')} ({intent.get('confidence', 0):.2f})"
                    f" ｜ 工具={'、'.join(t['name'] for t in tools) or '无'}"
                    f" ｜ {data.get('latency_ms', 0):.0f}ms"
                    f" ｜ ¥{usage.get('cost_cny', 0):.5f}"
                )
                st.session_state.total_cost += float(usage.get("cost_cny", 0) or 0)

            except httpx.ConnectError:
                reply = (
                    "**连不上 API。** 先在另一个终端起服务：\n\n"
                    "`uvicorn app.main:app --reload`"
                )
                meta, tools = "", []
            except httpx.HTTPStatusError as exc:
                reply = f"**接口返回 {exc.response.status_code}**：{exc.response.text[:300]}"
                meta, tools = "", []
            except Exception as exc:  # noqa: BLE001 - 演示界面不该白屏
                reply = f"**请求失败**：{exc.__class__.__name__}: {exc}"
                meta, tools = "", []

        st.markdown(reply)
        if meta:
            st.caption(meta)

    st.session_state.messages.append(
        {"role": "assistant", "content": reply, "meta": meta, "tools": tools}
    )
