import pytest
from jinja2 import UndefinedError

from app.core.config import AppSettings
from app.modules.notifications.templates import EmailTemplate, render_email

APP = AppSettings(name="Acme", frontend_url="https://app.acme.test")

SAMPLE_CONTEXT: dict[EmailTemplate, dict[str, str]] = {
    EmailTemplate.WELCOME: {"full_name": "Alice"},
    EmailTemplate.PASSWORD_CHANGED: {"full_name": "Alice", "changed_at": "2026-12-17 10:00 UTC"},
    EmailTemplate.TEST_EMAIL: {},
}


@pytest.mark.parametrize("template", list(EmailTemplate))
def test_every_template_renders(template: EmailTemplate) -> None:
    rendered = render_email(template, SAMPLE_CONTEXT[template], APP)

    assert rendered.subject and "\n" not in rendered.subject
    assert "Acme" in rendered.subject
    assert rendered.text.strip()
    assert rendered.html.startswith("<!DOCTYPE html>")


def test_welcome_links_to_the_frontend() -> None:
    rendered = render_email(EmailTemplate.WELCOME, {"full_name": "Alice"}, APP)

    assert "Hi Alice," in rendered.text
    assert "https://app.acme.test/login" in rendered.text
    assert 'href="https://app.acme.test/login"' in rendered.html


def test_html_is_escaped_but_text_is_not() -> None:
    rendered = render_email(EmailTemplate.WELCOME, {"full_name": "<b>Eve</b>"}, APP)

    assert "&lt;b&gt;Eve&lt;/b&gt;" in rendered.html
    assert "<b>Eve</b>" in rendered.text


def test_blank_name_falls_back_to_there() -> None:
    assert "Hi there," in render_email(EmailTemplate.WELCOME, {"full_name": ""}, APP).text


def test_missing_variable_is_an_error() -> None:
    with pytest.raises(UndefinedError):
        render_email(EmailTemplate.PASSWORD_CHANGED, {"full_name": "Alice"}, APP)
