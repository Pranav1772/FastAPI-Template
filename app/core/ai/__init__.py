"""Model-agnostic AI building blocks. Pick a provider and model with AI_* env vars.

types.py        LLMRequest / LLMResponse / Message / StreamEvent (provider-neutral)
provider.py     LLMProvider interface + registry (register_provider, create_provider)
providers/      built-in adapters: openai_compatible, echo, fake
client.py       LLMClient: defaults, usage logging, structured output; LLMDep, create_llm
tools.py        Tool + run_tool_loop: let a model call your functions
prompts.py      render_prompt(): Jinja2 templates in app/prompts/
rate_limit.py   AIRateLimiter: requests per minute per key (Redis), if you expose AI
errors.py       AIDisabledError (503), AIInvalidOutputError (502), AIRateLimitError (429)

To add a provider, see app/integrations/__init__.py.
"""

from app.core.ai.client import LLMClient, LLMDep, create_llm, get_llm
from app.core.ai.errors import AIDisabledError, AIInvalidOutputError, AIRateLimitError
from app.core.ai.prompts import render_prompt
from app.core.ai.provider import LLMProvider, create_provider, register_provider
from app.core.ai.tools import Tool, ToolLoopResult, run_tool_loop
from app.core.ai.types import (
    LLMRequest,
    LLMResponse,
    Message,
    Role,
    StreamEvent,
    ToolCall,
    ToolSpec,
    Usage,
)

__all__ = [
    "AIDisabledError",
    "AIInvalidOutputError",
    "AIRateLimitError",
    "LLMClient",
    "LLMDep",
    "LLMProvider",
    "LLMRequest",
    "LLMResponse",
    "Message",
    "Role",
    "StreamEvent",
    "Tool",
    "ToolCall",
    "ToolLoopResult",
    "ToolSpec",
    "Usage",
    "create_llm",
    "create_provider",
    "get_llm",
    "register_provider",
    "render_prompt",
    "run_tool_loop",
]
