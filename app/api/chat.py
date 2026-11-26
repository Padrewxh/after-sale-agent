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

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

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


@router.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest) -> ChatResponse:
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="未实现：Day2 先写 core/router.py + core/agent.py 最小循环",
    )


@router.post("/chat/stream")
async def chat_stream(req: ChatRequest) -> None:
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="未实现：Day6 做 SSE，先打通同步链路再谈流式",
    )


@router.get("/session/{session_id}")
async def get_session(session_id: str) -> dict:
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="未实现：Day3 接 core/memory.py 后一起做",
    )


@router.post("/feedback")
async def feedback(req: FeedbackRequest) -> dict:
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="未实现：Day7 落 badcase 池",
    )
