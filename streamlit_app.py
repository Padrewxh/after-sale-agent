"""Streamlit 演示前端（单进程直连 agent）。

两个页面：
  对话   —— 问问题，看回答 + 意图/工具/耗时/成本
  工单台 —— 转人工产生的工单队列，可改状态（open → processing → resolved）

为什么要有工单台：
  转人工如果只回一句"已转接人工客服"而没人接手，比不转更糟——那是失信。
  把队列做出来，才能证明"转人工"是一条真链路，不是一句话术。

启动：
    .venv/Scripts/python -m streamlit run streamlit_app.py
"""

from __future__ import annotations

import asyncio
import os
import uuid

import streamlit as st

# ── 密钥桥接：必须在 import app.* 之前 ──────────────────────────
try:
    for _k in ("LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL"):
        if _k in st.secrets and not os.getenv(_k):
            os.environ[_k] = str(st.secrets[_k])
except Exception:      # noqa: BLE001 - 本地没有 secrets.toml
    pass

from app.core import tickets as tickets_store  # noqa: E402
from app.core.agent import run_with_memory  # noqa: E402

EXAMPLES = [
    "SO20261102011 现在什么状态",
    "拆封的耳机还能退吗",
    "退货运费是谁出",
    "我手机尾号 1010 的订单到哪了",
    "你们支持七天无理由退货吗",
    "给我转人工",
]

STATUS_CN = {"open": "待处理", "processing": "处理中", "resolved": "已解决"}

def _admin_key() -> str:
    """商家视角口令：优先 Secrets / 环境变量，本地默认 demo。

    做这个闸门是为了让"工单台"成为商家视角，而不是用户也能点进去的后台。
    演示项目不追求真正的鉴权（Streamlit 也不适合），但**角色边界要说清楚**。
    """
    try:
        if "ADMIN_KEY" in st.secrets:
            return str(st.secrets["ADMIN_KEY"])
    except Exception:      # noqa: BLE001 - 本地无 secrets.toml
        pass
    return os.getenv("ADMIN_KEY", "demo")


@st.cache_resource(show_spinner=False)
def _warmup() -> bool:
    """启动引导只跑一次：建库 → 灌数据 → 建索引 → 预热。"""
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
    is_admin = st.session_state.get("is_admin", False)
    if not is_admin:
        with st.expander("商家登录（看工单台）", expanded=False):
            pw = st.text_input("口令", type="password", key="admin_pw",
                               placeholder="演示口令：demo")
            if st.button("进入商家视角", use_container_width=True):
                if pw == _admin_key():
                    st.session_state.is_admin = True
                    st.rerun()
                else:
                    st.error("口令不对")
    else:
        st.success("商家视角已开启")
        if st.button("退出商家视角", use_container_width=True):
            st.session_state.is_admin = False
            st.rerun()

    views = ["用户提问"] + (["商家·工单台"] if is_admin else [])
    page = st.radio("视角", views, label_visibility="collapsed")

    st.divider()
    st.caption("当前会话")
    st.code(st.session_state.session_id, language=None)
    st.metric("累计成本", f"¥{st.session_state.total_cost:.5f}")
    st.metric("轮次", len(st.session_state.messages) // 2)

    if st.button("新会话", use_container_width=True):
        st.session_state.session_id = f"s_{uuid.uuid4().hex[:8]}"
        st.session_state.messages = []
        st.session_state.total_cost = 0.0
        st.rerun()

    if page == "用户提问":
        st.divider()
        st.caption("点一下就发")
        for i, q in enumerate(EXAMPLES):
            if st.button(q, key=f"ex_{i}", use_container_width=True):
                st.session_state.pending = q
                st.rerun()
        st.divider()
        st.caption("提示：先问订单，再问「那这单能退吗」，可以看到多轮记忆生效。")


# ----------------------------------------------------------------
# 页面一：对话
# ----------------------------------------------------------------
if page == "用户提问":
    for m in st.session_state.messages:
        with st.chat_message(m["role"]):
            st.markdown(m["content"])
            if m.get("meta"):
                st.caption(m["meta"])
            if m.get("tools"):
                with st.expander("本次调用了哪些工具"):
                    for t in m["tools"]:
                        st.text(f"{t['name']}({t['args']}) → ok={t['ok']} {t['latency_ms']:.0f}ms")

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
        st.rerun()      # 刷侧边栏的累计成本/轮次


# ----------------------------------------------------------------
# 页面二：工单台
# ----------------------------------------------------------------
else:
    st.subheader("客服工单队列")
    st.caption(
        "转人工产生的工单。默认只看真实会话——评测跑了 40 条 × N 次，"
        "会造出上百条工单，混在一起会让队列变成垃圾场。"
    )

    c1, c2, c3 = st.columns([1, 1, 1])
    with c1:
        status_filter = st.selectbox("状态", ["全部", "open", "processing", "resolved"])
    with c2:
        include_eval = st.checkbox("包含评测工单", value=False)
    with c3:
        if st.button("刷新", use_container_width=True):
            st.rerun()

    rows = tickets_store.list_tickets(
        status_filter=None if status_filter == "全部" else status_filter,
        include_eval=include_eval,
        limit=50,
    )

    if not rows:
        st.info("队列为空。切到「对话」页说一句「我要投诉」，工单就会出现在这里。")
    else:
        counts: dict[str, int] = {}
        for r in rows:
            counts[r["status"]] = counts.get(r["status"], 0) + 1
        st.caption(
            f"共 {len(rows)} 条　"
            + "　".join(f"{STATUS_CN.get(k, k)} {v}" for k, v in counts.items())
        )

        for r in rows:
            head = (
                f"{r['ticket_id']}　{r['reason']}　"
                f"{STATUS_CN.get(r['status'], r['status'])}　{r['created_at']}"
            )
            with st.expander(head):
                st.markdown(f"**会话**　`{r['session_id']}`")
                st.markdown(f"**类型**　{r['type']}　**原因**　{r['reason']}")
                if r.get("order_id"):
                    st.markdown(f"**订单**　{r['order_id']}")
                st.markdown("**上下文摘要**")
                st.text(r.get("summary") or "（无）")

                next_states = [s for s in ("processing", "resolved") if s != r["status"]]
                cols = st.columns(len(next_states))
                for col, ns in zip(cols, next_states):
                    with col:
                        if st.button(
                            f"标为{STATUS_CN[ns]}",
                            key=f"{r['ticket_id']}_{ns}",
                            use_container_width=True,
                        ):
                            tickets_store.update_ticket_status(r["ticket_id"], ns)
                            st.rerun()
