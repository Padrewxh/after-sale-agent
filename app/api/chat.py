"""对外对话接口。

对应技术方案 §3.1：
  POST /api/chat            同步返回
  POST /api/chat/stream     SSE 流式（token / tool_call / tool_result / citation / done / error）
  GET  /api/session/{id}    取会话历史
  POST /api/feedback        点赞点踩 -> 落 badcase 池

Day1 全部返回 501。请求/响应模型先定下来，契约比实现先冻结。
"""

from __future__ import annotations
from typing import Any, Literal
from pydantic import BaseModel, Field
import uuid
from fastapi import APIRouter, HTTPException, Request, status
from app.core import memory
from app.core.agent import run as agent_run
from app.llm.client import LLMError
import sqlite3
from datetime import datetime
from pathlib import Path
from app.config import BASE_DIR, settings


router = APIRouter(prefix="/api", tags=["chat"])


class ChatRequest(BaseModel):
    session_id: str | None = Field(default=None, description="前端生成的 uuid，为空则新建")
    user_id: str = "u_anonymous"
    message: str
    stream: bool = False


class IntentInfo(BaseModel):
    label: Literal[
        "order_query", "policy_qa", "refund", "complaint", "chitchat", "handoff"
    ]
    confidence: float


class Citation(BaseModel):
    index: int
    chunk_id: str
    title: str
    score: float


class ToolCallInfo(BaseModel):
    name: str
    args: dict[str, Any]
    ok: bool
    latency_ms: float


class Usage(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_cny: float = 0.0


class ChatResponse(BaseModel):
    request_id: str
    session_id: str
    reply: str
    intent: IntentInfo
    citations: list[Citation] = []
    tool_calls: list[ToolCallInfo] = []
    escalated: bool = False
    usage: Usage = Usage()
    latency_ms: float = 0.0


class FeedbackRequest(BaseModel):
    message_id: int
    rating: Literal[1, -1]
    comment: str | None = None

#1
@router.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest, request: Request) -> ChatResponse:
    request_id = getattr(request.state, "request_id", "req_unknown")
    session_id = req.session_id or f"s_{uuid.uuid4().hex[:8]}"

    # ① 先取历史 —— 必须在写入本轮消息之前
    _, history = await memory.build(session_id)

    # ② 调 Agent，把历史传进去
    try:
        result = await agent_run(session_id, req.message, history=history)
    except LLMError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"模型服务暂不可用：{exc}",
        ) from exc

    # ③ 再写两条消息（顺序：user 在前，assistant 在后）
    await memory.append(session_id, {"role": "user", "content": req.message})
    await memory.append(
        session_id,
        {
            "role": "assistant",
            "content": result.reply,
            "intent": result.intent.label if result.intent else None,
            "confidence": result.intent.confidence if result.intent else None,
        },
    )

    # ④ 组装响应
    intent = result.intent
    return ChatResponse(
        request_id=request_id,
        session_id=session_id,
        reply=result.reply,
        intent=IntentInfo(
            label=intent.label if intent else "handoff",
            confidence=intent.confidence if intent else 0.0,
        ),
        citations=[Citation(**c) for c in result.citations],
        tool_calls=[
            ToolCallInfo(
                name=step.tool,
                args=step.args,
                ok=step.error is None,      # ← 没有 error 就是成功
                latency_ms=step.latency_ms,
            )
            for step in result.steps
        ],
        escalated=result.escalated,
        usage=Usage(
            prompt_tokens=(result.usage or {}).get("prompt_tokens", 0),
            completion_tokens=(result.usage or {}).get("completion_tokens", 0),
            cost_cny=(result.usage or {}).get("cost_cny", 0.0),
        ),
        latency_ms=result.latency_ms,
    )



@router.post("/chat/stream")
async def chat_stream(req: ChatRequest) -> None:
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="未实现：Day6 做 SSE，先打通同步链路再谈流式",
    )


@router.get("/session/{session_id}")
async def get_session(session_id: str) -> dict:
    """回放一个会话：消息列表 + 轮次 + 起止时间。

    不存在的会话返回 404 而不是空列表——空列表会让前端分不清
    "会话不存在"和"会话存在但还没说话"。
    """
    data = await memory.list_messages(session_id)
    if not data["exists"]:
        raise HTTPException(status_code=404, detail=f"会话不存在：{session_id}")
    return {"session_id": session_id, **data}


@router.post("/feedback")
async def feedback(req: FeedbackRequest) -> dict:
    """点赞点踩。👎 会自动进 badcase 池——负样本稀缺，不能靠记性。"""
    conn = sqlite3.connect(settings.db_path)
    try:
        cur = conn.execute(
            "UPDATE messages SET feedback = ?, feedback_comment = ? WHERE id = ?",
            (req.rating, req.comment, req.message_id),
        )
        conn.commit()
        updated = cur.rowcount
    finally:
        conn.close()

    if updated == 0:
        # 404 而不是 500：message_id 不存在是调用方的问题
        raise HTTPException(status_code=404, detail=f"message_id={req.message_id} 不存在")

    if req.rating == -1:
        # 顺着 message_id 反查"用户当时问的是什么"，否则 badcase 池里只有一句评价没有上下文
        conn = sqlite3.connect(settings.db_path)
        conn.row_factory = sqlite3.Row
        try:
            row = conn.execute(
                "SELECT session_id, content FROM messages WHERE id = ?", (req.message_id,)
            ).fetchone()
            question = conn.execute(
                "SELECT content FROM messages "
                "WHERE session_id = ? AND role = 'user' AND id < ? "
                "ORDER BY id DESC LIMIT 1",
                (row["session_id"], req.message_id),
            ).fetchone()
        finally:
            conn.close()

        line = (
            f"| {datetime.now():%Y-%m-%d} | {question['content'][:60] if question else '（未取到）'} | "
            f"用户点踩：{req.comment or '未填原因'}（msg={req.message_id}） | "
            f"待归因 | 待填 | 待修 |\n"
        )
        with (Path(BASE_DIR) / "data" / "badcase.md").open("a", encoding="utf-8") as f:
            f.write(line)

    return {"ok": True, "message_id": req.message_id, "rating": req.rating}
