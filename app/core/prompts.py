"""所有提示词集中在这里，便于做 A/B 和消融。

Day2 起逐步填写。约定：
- 每个 key 注明「用在哪个模块」「输出格式要求」
- 需要模型输出 JSON 的，提示词里必须给一个完整示例，并在代码里做解析兜底
"""

from __future__ import annotations

PROMPTS: dict[str, str] = {
    # "intent_classify": "...",   # core/router.py  Day2
    # "agent_system": "...",      # core/agent.py   Day2
    # "memory_summary": "...",    # core/memory.py  Day3
    # "answer_with_citation": "...",  # core/agent.py  Day4
    # "citation_judge": "...",    # core/guard.py   Day4
}
