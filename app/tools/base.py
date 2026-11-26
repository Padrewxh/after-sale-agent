"""Tool 抽象：name / description / parameters(JSON Schema) / run。

验收标准（技术方案 §2 模块 #6）：
- 参数用 Pydantic 校验，非法参数不抛给用户，而是回给模型让它改
- description 必须写清「什么时候用、什么时候别用」，这是模型选对工具的唯一依据
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class Tool(ABC):
    name: str = ""
    description: str = ""
    parameters: dict[str, Any] = {"type": "object", "properties": {}}

    @abstractmethod
    async def run(self, **kwargs) -> dict:
        """返回 dict，形如 {"ok": bool, "data": ..., "error": str | None, "brief": str}"""

    def schema(self) -> dict:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }
