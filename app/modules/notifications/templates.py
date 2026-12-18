"""Email templates.

Each template is a folder under templates/ with three files:
    subject.txt   one line (whitespace is collapsed)
    body.txt      plain-text part
    body.html     HTML part (autoescaped; usually extends base.html)
Every template also receives `app_name` and `frontend_url`.
"""

from dataclasses import dataclass
from enum import StrEnum
from functools import lru_cache
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from app.core.config import AppSettings, get_settings

TEMPLATES_DIR = Path(__file__).parent / "templates"


class EmailTemplate(StrEnum):
    WELCOME = "welcome"
    PASSWORD_CHANGED = "password_changed"
    TEST_EMAIL = "test_email"


@dataclass(frozen=True, slots=True)
class RenderedEmail:
    subject: str
    text: str
    html: str


@lru_cache
def _environment() -> Environment:
    return Environment(
        loader=FileSystemLoader(TEMPLATES_DIR),
        autoescape=select_autoescape(enabled_extensions=("html",), default_for_string=False),
        undefined=StrictUndefined,  # a missing variable is an error, not a blank
        trim_blocks=True,
        lstrip_blocks=True,
    )


def render_email(
    template: EmailTemplate, context: dict[str, str], settings: AppSettings | None = None
) -> RenderedEmail:
    app = settings or get_settings().app
    values = {"app_name": app.name, "frontend_url": app.frontend_url, **context}
    env = _environment()

    def render(file: str) -> str:
        return env.get_template(f"{template.value}/{file}").render(values)

    return RenderedEmail(
        # One line only: a newline in a header would be rejected (or worse, injected).
        subject=" ".join(render("subject.txt").split()),
        text=render("body.txt"),
        html=render("body.html"),
    )
