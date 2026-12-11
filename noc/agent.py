"""The NOC agent: a small, explicit tool-calling loop on top of Ollama.

    question -> [LLM -> tool calls -> tool results]* -> final answer

The agent knows nothing about deepeval. It returns its answer plus a trace
of the tool calls it made, and the eval layer turns that into deepeval objects.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from noc.simulator import stale_path
from noc.tools import TOOL_SCHEMAS, NocTools

DEFAULT_MODEL = os.getenv("AGENT_MODEL", "qwen3:8b")
OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://localhost:11434")
MAX_TOOL_ROUNDS = 6

SYSTEM_PROMPT = """You are a Network Operations Center (NOC) assistant for a leaf-spine data center fabric
(2 spines: spine-01..02, 4 leaves: leaf-01..04, servers srv-LL-NN).

Rules:
- ALWAYS call tools to check the live state before answering. Never guess or rely on memory.
- Pick the most specific tool for the question:
    * fabric links up/down or utilization/congestion -> get_link_status
    * BGP sessions                                    -> get_bgp_sessions
    * CPU / memory / temperature right now            -> get_device_health
    * how a metric changed over time                  -> get_metric_history
    * interface errors / CRC                          -> get_interfaces
    * "is anything wrong?" / overall health           -> get_active_alerts
- Answer concisely. Always name the exact devices and interfaces, and include the relevant numbers and states.
- If everything is healthy, say so plainly. Do not invent problems.
"""


@dataclass
class ToolCallRecord:
    name: str
    arguments: dict[str, Any]
    output: Any


@dataclass
class AgentResult:
    answer: str
    tool_calls: list[ToolCallRecord] = field(default_factory=list)


class NocAgent:
    def __init__(self, db_path: str | Path, model: str = DEFAULT_MODEL, host: str = OLLAMA_HOST):
        from ollama import Client  # imported lazily so the data plane works without ollama installed

        self.client = Client(host=host)
        self.model = model
        self.bug = os.getenv("NOC_AGENT_BUG", "").strip()  # "", "skip_tools" or "stale"

        if self.bug == "stale" and stale_path(db_path).exists():
            db_path = stale_path(db_path)  # BUG: reads a pre-fault snapshot
        self.tools = NocTools(db_path)
        self.registry = self.tools.registry()

    def _chat(self, messages: list, use_tools: bool):
        kwargs: dict[str, Any] = dict(model=self.model, messages=messages, options={"temperature": 0})
        if use_tools:
            kwargs["tools"] = TOOL_SCHEMAS
        try:
            return self.client.chat(think=False, **kwargs)
        except Exception as e:  # models without a "thinking" mode reject the flag
            if "think" not in str(e).lower():
                raise
            return self.client.chat(**kwargs)

    def ask(self, question: str, history: list | None = None) -> AgentResult:
        messages: list = [{"role": "system", "content": SYSTEM_PROMPT}, *(history or []),
                          {"role": "user", "content": question}]
        use_tools = self.bug != "skip_tools"  # BUG: the model never sees the tools
        trace: list[ToolCallRecord] = []

        for _ in range(MAX_TOOL_ROUNDS):
            response = self._chat(messages, use_tools)
            msg = response.message
            messages.append(msg)
            if not msg.tool_calls:
                return AgentResult(answer=(msg.content or "").strip(), tool_calls=trace)

            for call in msg.tool_calls:
                name, args = call.function.name, dict(call.function.arguments or {})
                fn = self.registry.get(name)
                try:
                    output = fn(**args) if fn else {"error": f"unknown tool {name!r}"}
                except TypeError as e:
                    output = {"error": f"bad arguments for {name}: {e}"}
                trace.append(ToolCallRecord(name, args, output))
                messages.append({"role": "tool", "tool_name": name, "content": json.dumps(output)})

        # Out of tool budget: force a final answer without tools.
        messages.append({"role": "user", "content": "Answer now using the tool results above."})
        final = self._chat(messages, use_tools=False).message
        return AgentResult(answer=(final.content or "").strip(), tool_calls=trace)
