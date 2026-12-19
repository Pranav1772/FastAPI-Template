"""Prompt templates: versioned files under app/prompts/, rendered with Jinja2.

    app/prompts/chat_system.txt   ->   render_prompt("chat_system", app_name=...)

Keep prompts in files rather than in code, so changes show up clearly in
review. A missing variable is an error, not a blank. Every template also
receives `app_name`.

Templates are not HTML-escaped. Never render untrusted text into a system
prompt; send user input as a user message instead.
"""

from functools import lru_cache
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from app.core.config import get_settings

PROMPTS_DIR = Path(__file__).resolve().parents[2] / "prompts"


@lru_cache
def _environment() -> Environment:
    return Environment(
        loader=FileSystemLoader(PROMPTS_DIR),
        autoescape=False,
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
        keep_trailing_newline=False,
    )


def render_prompt(template: str, /, **context: Any) -> str:
    values = {"app_name": get_settings().app.name, **context}
    return _environment().get_template(f"{template}.txt").render(values).strip()
