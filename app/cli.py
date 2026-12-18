"""Management commands.

python -m app.cli bootstrap
    Create the first superuser from AUTH_FIRST_SUPERUSER_EMAIL/PASSWORD if
    both are set and the user does not exist yet. Safe to run repeatedly;
    the migrate service runs it after every `alembic upgrade head`.

python -m app.cli create-superuser --email admin@example.com
    Create a superuser interactively (password is prompted).

python -m app.cli send-test-email --to you@example.com
    Send one email right now (no queue) to check the EMAIL_SMTP_* settings.

python -m app.cli http-check https://example.com
    Make one GET through the shared external HTTP client, to check that this
    container can reach the internet (network, DNS, proxy, CA certificates).
"""

import argparse
import asyncio
import getpass
import logging
import sys

import httpx
from pydantic import ValidationError

from app.core.config import get_settings
from app.core.exceptions import ConflictError
from app.core.http_client import ExternalServiceError, HttpClient
from app.core.logging_config import setup_logging
from app.db.session import SessionLocal, engine
from app.modules.notifications.sender import OutgoingEmail, get_email_sender
from app.modules.notifications.templates import EmailTemplate, render_email
from app.modules.users.repository import UserRepository
from app.modules.users.schemas import UserCreate
from app.modules.users.service import UserService

logger = logging.getLogger("app.cli")


async def _create_superuser(email: str, password: str) -> int:
    try:
        data = UserCreate(email=email, password=password)
    except ValidationError as exc:
        logger.error("Invalid superuser details: %s", exc.errors(include_input=False))
        return 1
    async with SessionLocal() as session:
        try:
            user = await UserService(session).create_user(data, is_superuser=True)
        except ConflictError:
            logger.error("A user with email %s already exists", data.email)
            return 1
    logger.info("Superuser created", extra={"user_id": str(user.id)})
    return 0


async def _bootstrap() -> int:
    auth = get_settings().auth
    if not (auth.first_superuser_email and auth.first_superuser_password):
        logger.info("Bootstrap: AUTH_FIRST_SUPERUSER_* not set, nothing to do")
        return 0
    async with SessionLocal() as session:
        if await UserRepository(session).get_by_email(auth.first_superuser_email):
            logger.info("Bootstrap: first superuser already exists")
            return 0
    return await _create_superuser(
        auth.first_superuser_email, auth.first_superuser_password.get_secret_value()
    )


def _send_test_email(to: str) -> int:
    settings = get_settings().email
    rendered = render_email(EmailTemplate.TEST_EMAIL, {})
    try:
        get_email_sender(settings).send(
            OutgoingEmail(to=to, subject=rendered.subject, text=rendered.text, html=rendered.html)
        )
    except OSError as exc:  # smtplib.SMTPException is an OSError
        logger.error("Sending failed via %s:%s: %s", settings.smtp_host, settings.smtp_port, exc)
        return 1
    logger.info("Test email sent via %s:%s", settings.smtp_host, settings.smtp_port)
    return 0


def _http_check(url: str) -> int:
    shown = str(httpx.URL(url).copy_with(query=None))  # query strings may hold keys
    try:
        with HttpClient("http-check") as client:
            response = client.get(url, raise_for_status=False)
    except ExternalServiceError as exc:
        logger.error("Could not reach %s: %s %s", shown, exc.code, exc.__cause__ or "")
        return 1
    logger.info("Reached %s: HTTP %s", shown, response.status_code)
    return 0


async def _run(args: argparse.Namespace) -> int:
    try:
        if args.command == "bootstrap":
            return await _bootstrap()
        if args.command == "send-test-email":
            return _send_test_email(args.to)
        if args.command == "http-check":
            return _http_check(args.url)
        password = args.password or getpass.getpass("Password: ")
        return await _create_superuser(args.email, password)
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("bootstrap", help="Create the first superuser from env vars")
    create = commands.add_parser("create-superuser", help="Create a superuser")
    create.add_argument("--email", required=True)
    create.add_argument("--password", help="Prompted if omitted (preferred)")
    test_email = commands.add_parser("send-test-email", help="Check SMTP settings")
    test_email.add_argument("--to", required=True)
    http_check = commands.add_parser("http-check", help="Check outbound internet access")
    http_check.add_argument("url")

    args = parser.parse_args()
    setup_logging(get_settings().log, service_name="cli")
    sys.exit(asyncio.run(_run(args)))


if __name__ == "__main__":
    main()
