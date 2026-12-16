"""Agent 主循环（ReAct）——全项目最重要的 150 行。

签名约定（技术方案 §2 模块 #5、§5）：
    async def run(session_id, user_msg) -> AgentResult

验收标准：
- 最多 settings.max_steps(6) 步
- 步数超限 -> 带已有信息生成答案，并标记 incomplete=True
- 每一步都写 trace（工具名、参数、观察、异常、耗时）
- 工具失败 -> 注入提示让模型换策略，禁止重复同一调用
- 命中 escalate_to_human -> 立即返回 escalated=True

═══ 分工：循环骨架我写好了，三处判断留给你 ═══
【填空 1】工具结果怎么回灌给模型（Function Calling 的核心）
【填空 2】什么条件下收口结束
【填空 3】步数用完了怎么办（最容易做错的一处）
背景知识：OpenAI function calling 的消息流是
    user → assistant(带 tool_calls) → tool(带 tool_call_id) → assistant(最终答案)
漏掉中间任何一环，模型都会认为"我还没拿到工具结果"，然后重复调用同一个工具。
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any

from app.config import settings
from app.core import escalate, guard, memory, tickets
from app.core.router import Intent, classify
from app.llm.client import chat
from app.tools import registry

logger = logging.getLogger(__name__)

# Agent 的系统提示词：比分类提示词更重要的是"什么时候停"和"查不到别编"
AGENT_SYSTEM = """你是电商售后客服助手，可以调用工具查询真实订单数据。

# 工作方式
- 先判断需要什么信息，再决定调哪个工具。不要凭印象回答订单、物流、金额这类事实问题。
- 工具返回 found=false 或 error 时，如实告知用户没查到，绝不要编造订单号、物流单号、金额。
- 同一个工具、同样的参数不要重复调用超过一次；换一种方式或直接询问用户。
- 拿到足够信息就给出简洁回答，不要为了多调工具而调工具。

# 政策类问题（最容易出错，按规矩来）
- 凡是问规则、政策、时效、费用的问题（能不能退、拆封能不能退、运费谁出、多久到、
  能不能补开发票、降价能不能补差），**必须先调 search_policy**，不允许凭常识直接回答。
- 回答里每条来自知识库的结论后面加引用标记 [1][2]，编号对应检索结果的编号。
- 检索结果里没有答案时，明确说"我这边没有查到相关规定"，并建议转人工；
  不要用"一般来说""大多数情况下"这类话去补一个条款。
- 一句话同时涉及具体订单和规则的（"我这单能退吗"），两个工具都要用：
  先查订单看状态，再查规则看条件。

# 回答要求
- 中文，口语化，不超过 150 字。
- 涉及具体事实时，把订单号/状态/物流原文带上，方便用户核对。
- 解决不了就说明原因，并建议转人工。
"""


@dataclass
class Step:
    step: int
    tool: str
    args: dict[str, Any]
    observation: str
    error: str | None = None
    latency_ms: float = 0.0


@dataclass
class AgentResult:
    session_id: str
    reply: str
    intent: Any = None
    citations: list[dict] = field(default_factory=list)
    steps: list[Step] = field(default_factory=list)
    escalated: bool = False
    incomplete: bool = False
    usage: Any = None
    latency_ms: float = 0.0


async def run(session_id: str, user_msg: str, history: list[dict] | None = None) -> AgentResult:
    started = time.perf_counter()

    # ① 先分类：低置信度或明确要人工 → 不进入工具循环，直接转人工
    intent: Intent = await classify(user_msg, history=history)

    # ①' 五条件转人工判定（E1–E5，见 core/escalate.py）
    # 放在分类之后、工具循环之前：能省掉整轮工具调用，也能保证"该转的不会漏"
    escalation = escalate.check(user_msg, intent, history=history)
    if escalation.should:
        turn = (len(history) if history else 0) // 2 + 1
        ticket_id = tickets.create_handoff_ticket(
            session_id=session_id,
            reason=escalation.reason,
            summary=f"{escalation.detail}｜用户说：{user_msg[:200]}",
            turn=turn,
        )
        # 话术要给出"预期"和"退路"，否则用户只能干等——那比不转更糟。
        # 三件事必须说清：①已受理（有工单号）②多久有人回 ③等待期间能自己做什么
        replies = {
            "E1": "我这边没能准确理解您的意思，已为您转接人工客服",
            "E2": "好的，已为您转接人工客服",
            "E3": "这笔涉及金额较大，需要人工核实后处理，已为您登记",
            "E4": "这个问题我这边没能解决，已为您转接人工同事",
            "E5": "已经记录您的情况，专员会尽快与您联系",
        }
        head = replies.get(escalation.reason, "已为您转接人工客服")
        reply_text = (
            f"{head}（工单 {ticket_id}）。"
            "客服工作时间 9:00–18:00，一般 30 分钟内跟进。"
            "等待期间可以直接告诉我订单号，我先帮您查状态和物流，能自助解决的不用等。"
        )
        return AgentResult(
            session_id=session_id,
            reply=reply_text,
            intent=intent,
            escalated=True,
            usage={"escalation": {"reason": escalation.reason, "detail": escalation.detail}},
            latency_ms=(time.perf_counter() - started) * 1000,
        )

    messages = [{"role": "system", "content": AGENT_SYSTEM}]
    messages.extend(history or [])  # ← 历史插在 system 之后
    messages.append({"role": "user", "content": user_msg})

    steps: list[Step] = []
    collected_citations: list[dict] = []      # 所有工具返回的引用，编号全局递增
    reply = ""
    incomplete = False
    total_prompt_tokens = 0
    total_completion_tokens = 0
    total_cost = 0.0
    step = 0

    # 闲聊/售前问题不注入工具：分类器已经判定它不是售后问题，
    # 再给它查库的能力，它就会去查（实测会为"你们卖手机吗"调 search_order）
    tools_param = None if intent.label == "chitchat" else registry.schemas()

    while step < settings.max_steps:
        step += 1
        resp = await chat(messages, tools=tools_param, temperature=0.2)
        total_prompt_tokens += resp.prompt_tokens
        total_completion_tokens += resp.completion_tokens
        total_cost += resp.cost_cny

        # 有工具调用：执行 → 把结果回灌 → 继续下一轮
        if resp.tool_calls:
            call = resp.tool_calls[0]        # 今天只处理第一个，多余的丢弃
            name = call["function"]["name"]
            raw_args = call["function"].get("arguments") or "{}"
            try:
                args = json.loads(raw_args)
            except json.JSONDecodeError:
                args = {}

            # 这一条必须补上：告诉模型"你刚才要求调工具了"，
            # 否则下一轮的 tool 消息没有对应的 assistant 消息，接口会报错。
            # 注意：这里只回填 [call]（我们真正执行的那一个），不是 resp.tool_calls。
            # 因为接口要求"每个 tool_call_id 都必须有一条 tool 消息回应"，
            # 模型一次要 2 个而我们只执行 1 个时，直接传 resp.tool_calls 会 400。
            # （更完整的做法是把所有 tool_calls 都执行掉，明天可优化）
            assistant_msg: dict[str, Any] = {
                "role": "assistant",
                "content": resp.content or "",
                "tool_calls": [call],
            }
            if resp.reasoning_content:
                # 推理型模型（deepseek-flash）要求把思考内容原样带回，否则下一轮 400
                assistant_msg["reasoning_content"] = resp.reasoning_content
            messages.append(assistant_msg)

            call_started = time.perf_counter()
            result = await registry.call(name, args)
            call_ms = (time.perf_counter() - call_started) * 1000

            # ── 收集引用并重编号（guard 校验的前提）────────────────
            # 为什么必须重编号：模型每次调 search_policy，看到的编号都从 [1] 开始。
            # 如果一轮里调了两次，回答里的 [1] 到底指第一次还是第二次的检索结果？
            # 所以先把 brief 里的 [i] 改写成全局编号，再回灌给模型——
            # 模型看到的是全局编号，它写出来的 [n] 才能和 citations 一一对应。
            cites = result.get("citations") or []
            if cites:
                offset = len(collected_citations)
                brief = str(result.get("brief") or "")
                # 倒序替换：避免 [1] 先把 [11] 的前半段改掉（[1] 是 [11] 的前缀）
                for i in range(len(cites), 0, -1):
                    brief = brief.replace(f"[{i}]", f"[{offset + i}]")
                result["brief"] = brief
                for i, c in enumerate(cites, start=1):
                    collected_citations.append(
                        {
                            "index": offset + i,
                            "chunk_id": c.get("chunk_id"),
                            "title": c.get("title"),
                            "score": c.get("score"),
                        }
                    )

            # ══════════════════════════════════════════════════════
            # 【填空 1】把工具结果回灌给模型
            # 要求：追加一条 role="tool" 的消息，包含
            #   - tool_call_id：必须等于 call["id"]，模型靠它把结果和请求对上
            #   - content：字符串（不能直接塞 dict）
            #     建议塞 result["brief"]，因为它是给人/模型读的摘要；
            #     需要完整数据时再 json.dumps(result["data"])
            # 想清楚：如果只塞 data 不塞 error，模型怎么知道刚才失败了？
            # ══════════════════════════════════════════════════════
            # 成功：给模型读摘要；失败：明确告诉它失败原因和下一步该干什么
            if result.get("ok"):
                tool_content = result.get("brief") or "调用成功，但没有返回内容"
            else:
                tool_content = (
                    f"调用失败：{result.get('error')}。"
                    f"请换一种方式，或如实告知用户暂时查不到。"
                )

            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call.get("id", ""),
                    "content": tool_content,
                }
            )
            steps.append(
                Step(
                    step=step,
                    tool=name,
                    args=args,
                    observation=str(result.get("brief"))[:300],
                    error=None if result.get("ok") else str(result.get("error"))[:200],
                    latency_ms=round(call_ms, 1),
                )
            )
            logger.info("agent step=%d tool=%s ok=%s %.0fms", step, name, result.get("ok"), call_ms)
            continue

        # ══════════════════════════════════════════════════════════
        # 【填空 2】收口条件
        # 提示：走到这里说明模型这次没要求调工具 —— 那它的 content 是什么？
        # 要做的：把 resp.content 存进 reply，然后跳出循环。
        # 想清楚：如果 content 是空字符串（模型什么都没说），要不要当成功？
        # ══════════════════════════════════════════════════════════
        # 走到这里说明模型没要求调工具 —— content 就是最终答案
        reply = (resp.content or "").strip()
        break

    # ══════════════════════════════════════════════════════════════
    # 【填空 3】步数用完了还没收口
    # 这是最容易做错的一处。三种做法，选一个并说明理由：
    #   a) reply = "抱歉，我暂时无法处理" —— 最省事，也最没用
    #   b) 把 steps 里已经查到的东西拼成回答 + "这个问题需要人工进一步处理"
    #   c) 再调一次模型，不给 tools，强制它总结
    # 提示：用户已经等了几十秒，你手里可能已经有物流信息了，别把它扔掉。
    # ══════════════════════════════════════════════════════════════
    if not reply:
        incomplete = True
        found = [s for s in steps if s.error is None and s.observation]
        if found:
            known = "；".join(s.observation for s in found[:2])
            reply = (
                f"我这边查到的是：{known}。"
                f"剩下这部分需要人工同事进一步确认，已经为您登记。"
            )
        else:
            reply = "这个我暂时没能查到原因，已经为您登记，请稍等人工客服跟进。"
               # ← 写你的

    # ── 引用校验（幻觉治理的第一道闸门）──────────────────────
    # 只在"回答里真的引用了知识库"时才有意义；纯订单查询没有引用是正常的。
    # 不通过时降级为转人工，而不是让模型重写：
    #   重写可能二次幻觉，降级是确定性行为。要证明"重写更好"，得先有评测数据。
    # 有检索结果才校验引用；订单类回答没有引用来源，跳过
    # 指标永远要算——消融开关只控制"要不要因此降级"，不控制"要不要测"。
    # 曾把 gate_guard=False 写成"跳过校验并返回 support_rate=1.0"，
    # 结果消融表里"关掉校验后引用支持率 100%"，纯属把体温计扔了说没发烧。
    guard_info = guard.check_or_skip(reply, collected_citations)
    escalated_flag = False
    guard_reason = ""
    original_reply = reply          # 降级前的原文，诊断用

    # 轻微问题（缺一两句引用）：只记警告，不降级——答案基本是对的，不该让用户拿不到
    if guard_info.warning:
        logger.info(
            "guard 警告（未降级）rate=%.2f unsupported=%s",
            guard_info.support_rate, guard_info.unsupported[:2],
        )
    if settings.gate_guard and not guard_info.ok:
        logger.warning(
            "guard 未通过 rate=%.2f bad_refs=%s unsupported=%s",
            guard_info.support_rate, guard_info.bad_refs, guard_info.unsupported,
        )
        # 降级也是转人工，必须留痕——否则客服系统里查不到这条，等于用户被静默丢弃
        turn = (len(history) if history else 0) // 2 + 1
        tickets.create_handoff_ticket(
            session_id=session_id,
            reason="G1",
            summary=(
                f"引用校验未通过 rate={guard_info.support_rate} "
                f"bad_refs={guard_info.bad_refs}｜原回答：{reply[:200]}"
            ),
            turn=turn,
        )
        reply = "这个问题我需要核实后再回复您，已为您登记，请稍等人工客服跟进。"
        escalated_flag = True
        guard_reason = "G1"

    return AgentResult(
        session_id=session_id,
        reply=reply,
        intent=intent,
        citations=collected_citations,
        steps=steps,
        escalated=escalated_flag,
        incomplete=incomplete,
        usage={
            "prompt_tokens": total_prompt_tokens,
            "completion_tokens": total_completion_tokens,
            "cost_cny": round(total_cost, 6),
            "steps": step,
            "guard": {
                "ok": guard_info.ok,
                "escalated_reason": guard_reason,
                "warning": guard_info.warning,
                "skipped": guard_info.skipped,
                "support_rate": guard_info.support_rate,
                "total_claims": guard_info.total_claims,
                "bad_refs": guard_info.bad_refs,
                "unsupported": guard_info.unsupported[:3],
                # 降级前的回答：不存下来就永远不知道是"真缺引用"还是"误伤"
                "original_reply": original_reply[:400],
            },
        },
        latency_ms=(time.perf_counter() - started) * 1000,
    )


async def run_with_memory(session_id: str, message: str) -> AgentResult:
    """取历史 → 跑一轮 → 落库。**生产链路（API / 前端 / 评测）都应该走这里。**

    为什么抽出来（同一天踩了两次）：
      run_eval.py 和 streamlit_app.py 各自手写了"调 agent"这一步，
      两次都漏了"先取历史"——结果多轮记忆在评测里、在演示里同时失效。
      一次 bug 是疏忽，同一个 bug 换个地方再来一次，就是缺少唯一的入口。
    """
    _, history = await memory.build(session_id)
    result = await run(session_id, message, history=history)
    await memory.append(session_id, {"role": "user", "content": message})
    await memory.append(session_id, {"role": "assistant", "content": result.reply})
    return result
