from pathlib import Path

import pytest
from jinja2 import UndefinedError

from app.core.ai import prompts
from app.core.ai.prompts import render_prompt
from app.core.config import get_settings


def test_chat_system_prompt_includes_app_name() -> None:
    text = render_prompt("chat_system")
    assert get_settings().app.name in text
    assert text == text.strip()


def test_missing_variable_is_an_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "greet.txt").write_text("Hello {{ name }}\n")
    monkeypatch.setattr(prompts, "PROMPTS_DIR", tmp_path)
    prompts._environment.cache_clear()
    try:
        assert render_prompt("greet", name="Asha") == "Hello Asha"
        with pytest.raises(UndefinedError):
            render_prompt("greet")
    finally:
        prompts._environment.cache_clear()
