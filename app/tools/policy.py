"""政策问答检索（走 RAG）。

验收标准（技术方案 §2 模块 #9 对应 policy）：
- search_policy(query, top_k=5) -> 带 chunk_id / heading_path 的片段
- 返回为空时明确说明「无相关政策」，由上层降级话术，不允许模型编政策

设计要点（面试会问）：
1. brief 里带 [1][2] 编号 + heading_path：编号是引用标记的来源，出处处是可信度的来源。
2. 检索为空时返回 found=False + 明确指令"不要凭常识补充"。
   模型对售后规则有大量先验知识，不明确禁止，它就会用常识盖过检索结果。
3. citations 另存一份结构化数据，给后续引用校验（core/guard.py）用。
"""

from __future__ import annotations

from app.config import settings

from typing import Any

from app.rag.retriever import search
from app.tools.base import Tool


class SearchPolicyTool(Tool):
    name = "search_policy"
    description = (
        "检索售后政策原文（退货、换货、物流、运费、发票保修、价格保护等规则）。"
        "用户问「能不能退」「运费谁出」「多久到」「能不能补开发票」「降价能补差吗」这类规则问题时使用。"
        "只能依据返回的片段回答，不要用你自己的常识补充或改写条款；"
        "片段里没有答案时，如实告知用户没有查到相关规定。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "检索用的自然语言问题，直接放用户原话即可"},
            "top_k": {"type": "integer", "default": 5, "minimum": 1, "maximum": 5},
        },
        "required": ["query"],
    }

    async def run(self, query: str = "", top_k: int | None = None, **_: Any) -> dict:
        query = (query or "").strip()
        if not query:
            return {
                "ok": False,
                "error": "need query：请传入检索关键词",
                "data": None,
                "brief": "缺少检索词",
            }

        # 默认值来自配置（消融实验会调它），模型显式传的仍然优先
        top_k = max(1, min(int(top_k or settings.gate_topk), 5))
        chunks = await search(query, top_k=top_k)

        if not chunks:
            return {
                "ok": True,
                "data": {"found": False, "query": query},
                "error": None,
                "brief": (
                    "知识库中没有找到与这个问题相关的规定。"
                    "请如实告知用户没有查到，不要用常识补充条款。"
                ),
            }

        # 编号 + 出处 + 原文，一份给模型读，一份留着做引用校验
        brief = "\n\n".join(
            f"[{i}] {c.heading_path}\n{c.text.strip()}"
            for i, c in enumerate(chunks, start=1)
        )

        return {
            "ok": True,
            "data": {
                "found": True,
                "query": query,
                "count": len(chunks),
                "chunks": [
                    {
                        "index": i,
                        "chunk_id": c.chunk_id,
                        "heading_path": c.heading_path,
                        "text": c.text,
                        "score": c.score,
                    }
                    for i, c in enumerate(chunks, start=1)
                ],
            },
            "citations": [
                {"index": i, "chunk_id": c.chunk_id, "title": c.heading_path, "score": c.score}
                for i, c in enumerate(chunks, start=1)
            ],
            "error": None,
            "brief": brief,
        }
