"""政策问答检索（走 RAG）。

验收标准（技术方案 §2 模块 #9 对应 policy）：
- search_policy(query, top_k=5) -> 带 chunk_id / heading_path 的片段
- 返回为空时明确说明「无相关政策」，由上层降级话术，不允许模型编政策
"""

from __future__ import annotations

from app.tools.base import Tool


class SearchPolicyTool(Tool):
    name = "search_policy"
    description = (
        "检索售后政策原文（退换货条件、运费规则、时效承诺等）。"
        "用户问「能不能退」「运费谁出」「多久能到」这类规则问题时使用。"
        "答案必须带 [n] 引用，n 对应返回片段的 index。"
    )
    parameters = {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "检索用的自然语言问题"},
            "top_k": {"type": "integer", "default": 5, "minimum": 1, "maximum": 10},
        },
        "required": ["query"],
    }

    async def run(self, **kwargs) -> dict:
        raise NotImplementedError("Day5 实现：接 rag/retriever.py")
