# FastAPI Template

[![CI](https://github.com/Pranav1772/FastAPI-Template/actions/workflows/ci.yml/badge.svg)](https://github.com/Pranav1772/FastAPI-Template/actions/workflows/ci.yml)

Production-style FastAPI backend template. Everything runs in Docker: API, database, cache, a Celery
background worker, a Celery beat scheduler and (in dev) a Mailpit mail catcher. Dependencies are managed with [uv](https://docs.astral.sh/uv/).

| | |
|---|---|
| Language | Python 3.13 |
| Framework | FastAPI, Pydantic v2, pydantic-settings |
| Database | PostgreSQL 16, SQLAlchemy 2.1 (async, asyncpg), Alembic |
| Cache / broker | Redis 7 |
| Background jobs | Celery 5.7 (worker + beat) |
| Email | SMTP (stdlib) + Jinja2 templates; Mailpit in dev |
| Auth | OAuth2 password flow, JWT (PyJWT), argon2 (pwdlib) |
| AI | Model-agnostic LLM layer; adapter for any OpenAI-compatible API (OpenAI, Ollama, vLLM, ...) |
| Testing | pytest, pytest-asyncio, httpx, pytest-cov |
| Tooling | uv, Ruff (lint and format), mypy (strict), pre-commit, GitHub Actions, Dependabot |

Exact versions are pinned in `uv.lock`; `pyproject.toml` holds the minimum versions.

## Prerequisites

- **Docker Desktop** (or Docker Engine with Compose v2), running. Everything else runs in containers.
- **uv**, only for work outside Docker: git hooks, unit tests, lint and type checks.
- **git**. `make` is optional; every command below also works without it.

## Quick start

```bash
git clone https://github.com/Pranav1772/FastAPI-Template.git
cd FastAPI-Template
cp .env.example .env            # then change DB_PASSWORD and the secret keys
docker compose up -d --build    # db → redis → migrate → api, worker, scheduler
uv sync && uv run pre-commit install   # optional: local tooling and git hooks
```

If `docker compose` reports that it can't connect to `dockerDesktopLinuxEngine`, Docker Desktop
isn't running. Start it and try again.

- API docs: http://localhost:8000/docs
- Liveness: http://localhost:8000/health/live
- Readiness (DB + Redis): http://localhost:8000/health/ready
- Mailpit (every email the app sends in dev): http://localhost:8025

On first start the `migrate` service creates a superuser from `AUTH_FIRST_SUPERUSER_EMAIL` and
`AUTH_FIRST_SUPERUSER_PASSWORD`. In `/docs`, click **Authorize** and log in with that email and
password.

Code under `app/` is bind-mounted. The API, the worker and the scheduler restart when you save a file.

## Common commands

`make help` lists all of them. If you don't have `make` on Windows, run the commands below directly.

| Task | Command |
|---|---|
| Start / stop | `docker compose up -d --build` / `docker compose down` |
| After `git pull` changes dependencies | `docker compose up -d --build` (containers keep old packages until the image is rebuilt) |
| Container status | `docker compose ps -a` |
| Logs | `docker compose logs -f api worker scheduler` |
| Ping the workers | `docker compose exec worker celery -A app.worker.celery_app inspect ping` |
| Queues a worker consumes | `docker compose exec worker celery -A app.worker.celery_app inspect active_queues` |
| Scale workers | `docker compose up -d --scale worker=3` |
| Full test suite (isolated DB) | `docker compose -f docker-compose.test.yml run --rm --build test` then `docker compose -f docker-compose.test.yml down -v` |
| Unit tests only (no Docker) | `uv run pytest tests/unit` |
| New migration | `docker compose run --rm api alembic revision --autogenerate -m "add orders table"` |
| Apply migrations | `docker compose run --rm api alembic upgrade head` |
| Models match migrations? | `docker compose exec api alembic check` |
| Lint / format / types | `uv run ruff check .` / `uv run ruff format .` / `uv run mypy` |
| Install git hooks (once per clone) | `uv run pre-commit install` |
| All hooks on all files | `uv run pre-commit run --all-files` |
| Migration round-trip check | `docker compose -f docker-compose.test.yml run --rm test sh -c "alembic upgrade head && alembic check && alembic downgrade base && alembic upgrade head"` |
| Check outbound internet from a container | `docker compose exec worker python -m app.cli http-check https://example.com` |
| Send a test email (checks SMTP settings) | `docker compose exec api python -m app.cli send-test-email --to you@example.com` |
| Create a superuser | `docker compose exec api python -m app.cli create-superuser --email you@example.com` |
| psql | `docker compose exec db sh -c 'psql -U $POSTGRES_USER -d $POSTGRES_DB'` |

## Project structure

```
app/
├── main.py                 # app factory: middleware, exception handlers, routers
├── core/                   # cross-cutting concerns
│   ├── config.py           # root Settings composed of per-concern groups
│   ├── settings_base.py    # shared .env loading for every settings group
│   ├── logging_config.py   # LogSettings + setup_logging() (json | console)
│   ├── email_config.py     # EmailSettings (EMAIL_*: SMTP host, TLS mode, sender)
│   ├── middleware.py       # X-Request-ID + one access-log line per request
│   ├── exceptions.py       # AppError hierarchy + uniform error responses
│   ├── security.py         # argon2 passwords, JWT access tokens, refresh-token hashing
│   ├── oauth2.py           # OAuth2 scheme, Scope enum, role → scopes
│   ├── internal_auth.py    # service-to-service tokens (worker → api)
│   ├── internal_client.py  # InternalApiClient: sync httpx client for /internal
│   ├── http_client.py      # HttpClient / AsyncHttpClient for third-party APIs
│   ├── ai/                 # model-agnostic LLM layer (see "AI (any model)")
│   └── redis.py            # shared async Redis client
├── db/
│   ├── base.py             # Base, naming convention, UUID/timestamp mixins
│   ├── session.py          # async engine, get_db, task_session (for Celery tasks)
│   ├── models.py           # model registry (Alembic + tests import this)
│   └── migrations/         # Alembic
├── api/
│   ├── deps.py             # shared dependencies (DbSession, SettingsDep)
│   ├── health.py           # /health/live, /health/ready
│   ├── internal/           # /internal/* for other services (service token, hidden from docs)
│   └── v1/router.py        # mounts every module router under /api/v1
├── worker/
│   ├── celery_app.py       # Celery instance + config; TASK_MODULES lists task modules
│   ├── queues.py           # TaskQueue enum + task → queue routing
│   ├── schedule.py         # beat schedule (periodic jobs)
│   ├── signals.py          # logging setup + request-id propagation
│   ├── runner.py           # run_async(): call async code from a task
│   └── tasks.py            # system tasks (system.ping, system.report_stats)
├── common/pagination.py    # Pagination dependency + Page[T]
├── cli.py                  # python -m app.cli bootstrap | create-superuser | send-test-email | http-check
├── integrations/<provider>/ # third-party API clients (settings, schemas, client)
├── prompts/                # AI prompt templates (Jinja2), e.g. chat_system.txt
├── modules/ai/             # ai.generate task (no AI endpoints)
├── modules/notifications/  # email: service (queue), tasks (send), templates/, sender
└── modules/<domain>/       # one folder per business domain
    ├── models.py           # SQLAlchemy models
    ├── schemas.py          # Pydantic request/response models
    ├── repository.py       # DB queries only (flush, never commit)
    ├── service.py          # business rules, owns the commit
    ├── dependencies.py     # FastAPI wiring for the service
    ├── router.py           # HTTP layer only
    └── tasks.py            # Celery tasks for this domain (optional)
tests/
├── conftest.py             # DB-per-test transaction rollback, HTTP clients
├── factories/              # test-data builders
├── unit/                   # no I/O: mocked repositories, pure functions
└── integration/            # real HTTP → real Postgres/Redis
docker/
├── Dockerfile              # multi-stage: base → deps → dev | prod
└── certs/                  # optional extra root CAs (corporate proxy)
```

**Layering rule:** `router → service → repository → model`. A router never queries the DB, and a
repository never commits. Because of this, services can be unit-tested with a mocked repository.

## Conventions

| Thing | Convention | Example |
|---|---|---|
| Files / modules | `snake_case` | `user_service.py`, `logging_config.py` |
| Classes | `PascalCase` + role suffix | `UserService`, `UserRepository` |
| Schemas | `<Entity>Create / Update / Read` | `UserCreate`, `UserRead` |
| Functions | verb first | `get_user_by_email`, `create_user` |
| Tables | plural `snake_case` | `users`, `order_items` |
| Constraints | automatic via naming convention | `pk_users`, `ix_users_email` |
| Routes | plural nouns, kebab-case, versioned | `/api/v1/users/{user_id}` |
| Env vars | `UPPER_SNAKE`, prefixed by group | `APP_ENV`, `DB_HOST`, `LOG_LEVEL` |
| Error codes | `snake_case`, domain-prefixed | `user_not_found`, `user_email_taken` |
| Task names | `<module>.<action>` | `auth.purge_expired_refresh_tokens` |
| Beat entries | kebab-case | `purge-expired-refresh-tokens` |
| Tests | `test_<unit>_<scenario>_<expected>` | `test_create_user_duplicate_email_returns_409` |

### Errors

Every error uses the same response shape:

```json
{"error": {"code": "user_not_found", "message": "User not found.", "details": null}}
```

To return an error, raise an `AppError` subclass (`NotFoundError`, `ConflictError`, and so on)
from a service. Don't raise `HTTPException` in business code.

### Authentication (OAuth2 + JWT)

| Endpoint | Purpose |
|---|---|
| `POST /api/v1/auth/register` | Sign up as a regular user |
| `POST /api/v1/auth/token` | OAuth2 password grant (form: `username`=email, `password`, optional `scope`) |
| `POST /api/v1/auth/refresh` | Exchange a refresh token for a new pair (rotation) |
| `POST /api/v1/auth/logout` | Revoke the current access token and, optionally, the refresh token |
| `GET/PATCH /api/v1/users/me` | Own profile (scope `me`) |
| `/api/v1/users[/{id}]` | Administration (scopes `users:read`, `users:write`) |

- **Access token:** a JWT that lives 15 minutes. It carries `sub`, `jti`, `scope`, `iss`, `aud`,
  `iat` and `exp`. It is stateless, but logout puts its `jti` on a Redis denylist until it expires.
- **Refresh token:** a random string that lives 7 days. Only its SHA-256 hash is stored, in
  `refresh_tokens`. Each refresh revokes the old token and issues a new one in the same *family*.
  If a revoked token is used again, the whole family is revoked, because that usually means the
  token was stolen.
- **Scopes:** roles decide which scopes a user may hold (`app/core/oauth2.py`). Regular users get
  `me`, and superusers get every scope. A client may ask for fewer. Routes declare what they need:

  ```python
  @router.get("/orders", dependencies=[Security(get_current_user, scopes=[Scope.ORDERS_READ])])
  async def list_orders(user: CurrentUser): ...
  ```
- The user is loaded on every request, so deactivating or deleting a user takes effect
  immediately. Changing a password or disabling an account revokes all of that user's refresh
  tokens.
- **Errors:** 401 responses use the codes `invalid_credentials`, `token_expired`, `invalid_token`,
  `token_revoked`, `inactive_user` and `refresh_token_reused`. A missing scope returns 403
  `insufficient_scope`. All of them include a `WWW-Authenticate` header as RFC 6750 requires.
- **Adding a permission:** add a member to `Scope` with a description, add it to the role's set,
  and use it in a route.
- When `APP_ENV` is `staging` or `prod`, startup fails if `AUTH_JWT_SECRET_KEY` is still the
  default value.

### Logging

Call `setup_logging(settings.log, service_name=...)` once per process. Every line carries
`service` and `request_id`. Set `LOG_FORMAT=json` in deployed environments and `console` locally.
The worker and scheduler set this up through a Celery signal and take their service name from
`SERVICE_NAME`. Celery's "Task ... succeeded" line shows `<not logged>` instead of the task's
return value, which can hold personal data.

### Background jobs (Celery)

```python
# app/modules/orders/tasks.py
@celery_app.task(name="orders.send_receipt", autoretry_for=(OperationalError,), retry_backoff=True)
def send_receipt_task(order_id: str) -> None:
    async def _run() -> None:
        async with task_session() as session:  # not get_db / SessionLocal
            ...

    run_async(_run())


# in a service or router
send_receipt_task.delay(str(order.id))
```

- **Adding tasks:** put them in `app/modules/<name>/tasks.py`, add that module to `TASK_MODULES` in
  `app/worker/celery_app.py`, and route it in `app/worker/queues.py` if it shouldn't go to `default`.
- **Arguments** are JSON, so pass ids, not ORM objects.
- **Idempotent tasks:** `task_acks_late` is on, so if a worker dies mid-task the job runs again.
  Write tasks so that running twice is harmless.
- **Async code:** tasks are sync functions. Wrap async code in `run_async()` and use
  `task_session()`, which opens its own connection, because the API's pooled engine belongs to
  another event loop.
- **Request id:** when the API enqueues a job, the current `X-Request-ID` travels in the message
  headers, and every log line the task writes carries it. Jobs started by beat use their task id.
- **Queues:** `default`, `maintenance`, `emails` and `ai`. The dev worker consumes all four. In production you can run
  separate workers per queue (`-Q maintenance`) so housekeeping never delays user-facing jobs.
- **Periodic jobs** live in `app/worker/schedule.py` (UTC). Run exactly one scheduler, or every
  job runs once per scheduler. The template ships with an hourly purge of expired refresh tokens and a stats report every
  15 minutes (`system.report_stats`, which calls the internal API).
- **Settings:** `CELERY_BROKER_URL` (Redis db 1) and `CELERY_RESULT_BACKEND` (Redis db 2), kept
  apart from the app cache (db 0). Time limits are 300 s hard and 240 s soft by default.

### Email

```python
# in a service, after the commit
await self.notifications.send_welcome(email=user.email, full_name=user.full_name)
```

- **Flow:** a service calls `NotificationService` after it commits. That queues
  `notifications.send_email` on the `emails` queue. The worker renders the template and sends it
  over SMTP. A rolled-back change therefore never sends mail, and a slow SMTP server never slows a
  request.
- **Emails sent today:**
  - *Welcome:* on self-registration only. Admin-created users and the bootstrap superuser get none.
  - *Password changed:* when a user changes their own password or an admin resets it. It goes to
    the address on record *before* the change, so an attacker who changes the email and the
    password together still alerts the real owner.
- **Templates:** `app/modules/notifications/templates/<name>/` holds `subject.txt`, `body.txt` and
  `body.html` (which extends `base.html`). They render with Jinja2: HTML is autoescaped and a
  missing variable is an error. Each also gets `app_name` and `frontend_url` (`APP_FRONTEND_URL`).
- **Adding an email:** add a member to `EmailTemplate`, create its folder, add a
  `NotificationService.send_<name>()` method, and add sample context to
  `tests/unit/notifications/test_templates.py`.
- **Failures:**
  - Network and SMTP errors retry with exponential backoff, up to 5 times within about 30 minutes.
    A refused recipient is not retried.
  - If the broker is down when a job is queued, the error is logged and the request still
    succeeds.
  - Delivery is at-least-once, so a worker crash mid-send can send an email twice.
- **Privacy:** recipients are never logged.
- **Settings:** `EMAIL_*` in `app/core/email_config.py`. Dev defaults point at Mailpit
  (`mailpit:1025`, no TLS). In production, set `EMAIL_SMTP_HOST`, port, credentials and
  `EMAIL_SECURITY` (`starttls` on 587 or `ssl` on 465). With `APP_ENV=staging|prod`, startup fails
  while the host is still `mailpit`. `EMAIL_ENABLED=false` logs mail instead of sending it, which
  the test stack uses.
- **Tests:** API tests capture queued emails in the `outbox` fixture, so nothing reaches the broker:

  ```python
  async def test_register_queues_welcome_email(client, outbox): ...
  ```

### Internal API (service-to-service)

The worker (and any future service) calls the API at `http://api:8000/internal/...` over the
internal Docker network:

```python
from app.core.internal_client import InternalApiClient

with InternalApiClient.from_settings() as api:
    stats = api.get("/internal/stats")
```

| Endpoint | Purpose |
|---|---|
| `GET /internal/ping` | Checks connectivity and credentials; returns the caller's name |
| `GET /internal/stats` | User and active-session counts (used by the `system.report_stats` beat job) |
| `GET /internal/users/{id}` | One user, for jobs that need current user data |

- **Auth:** each call sends a JWT the client creates itself. Its `sub` is the caller's service
  name (`SERVICE_NAME`), its audience is `internal-api`, and it lives 60 s. It is signed with
  `INTERNAL_SECRET_KEY`, a different key from user tokens, so a user's token is never accepted
  here.
- **Allowed callers:** only services listed in `INTERNAL_ALLOWED_CALLERS` (default
  `["worker","scheduler"]`) get through. Any other service name gets 403 `service_not_allowed`.
- **Error codes:** `service_token_missing`, `service_token_expired`, `invalid_service_token`
  (401) and `service_not_allowed` (403). The client raises them as `InternalApiError`.
- **Protection by design:** the auth dependency sits on the router, so no route can be added
  without it. The routes are also hidden from `/docs`.
- **Request id:** the client forwards `X-Request-ID`, so one id follows a job across
  API → worker → API.
- **Proxy:** the client ignores `HTTP(S)_PROXY`, so internal traffic never goes through a
  corporate proxy.
- **Startup checks:** in staging/prod, startup fails if `INTERNAL_SECRET_KEY` is a default value or
  equals `AUTH_JWT_SECRET_KEY`.
- **Production:** `/internal` is still served on the API's public port (it answers 401 without a
  token). Block `/internal` at your reverse proxy or load balancer as a second layer.
- **Adding an endpoint:** add the route to `app/api/internal/router.py`. It needs no auth code of
  its own.

### Calling external APIs

Use the shared clients in `app/core/http_client.py` for every third-party call:

```python
from app.core.http_client import AsyncHttpClient, HttpClient

# in a service (async)
async with AsyncHttpClient("acme", base_url="https://api.acme.com",
                           headers={"Authorization": f"Bearer {key}"}) as acme:
    item = (await acme.get("/v1/items/42")).json()

# in a Celery task (sync)
with HttpClient("acme", base_url="https://api.acme.com") as acme:
    acme.post("/v1/orders", json=payload, headers={"Idempotency-Key": order_id}, idempotent=True)
```

- **Timeouts:** always on. The defaults are 10 s overall and 5 s to connect (`HTTP_CLIENT_*`), or
  pass `timeout=` per client.
- **Retries:** with exponential backoff and jitter, only where repeating can't do the work twice:
  - GET, HEAD, OPTIONS, PUT and DELETE retry on connection errors, timeouts, 429 and 500/502/503/504.
  - POST and PATCH retry only if the request never reached the server, or on 429.
  - Pass `idempotent=True` when the provider deduplicates, for example with an idempotency key.
  - `Retry-After` is honoured. A failed certificate check is never retried.
- **Errors:** after the retries, failures raise
  - `ExternalServiceError` (502 `upstream_error`) for a 4xx reply. `upstream_status` and
    `response` show what the provider said.
  - `ExternalServiceUnavailableError` (502 `upstream_unavailable`) when the provider is down or
    keeps failing.
  - `ExternalServiceTimeoutError` (504 `upstream_timeout`) when it doesn't answer in time.

  Raised in a request, they become the standard error response, and API clients never see the
  provider's error body. In a Celery task, put `ExternalServiceUnavailableError` in
  `autoretry_for`. Pass `raise_for_status=False` to handle statuses yourself (a 404, say).
- **Logging:** one line per call (plus one per retry) with provider, method, host + path, status,
  duration and attempts. Query strings, headers and bodies are never logged, and httpx's own
  logger (which prints full URLs) is set to WARNING.
- **Request id:** each call sends the current `X-Request-ID`.
- **Where to call from:** a service or a Celery task, never a router. Prefer a task for anything
  slow or unreliable: the worker retries, and the user doesn't wait.
- **One package per provider:** `app/integrations/<provider>/` with `settings.py`
  (`<PROVIDER>_*` env vars, API key as `SecretStr`), `schemas.py` and `client.py`.
- **Reuse clients:** each client has its own connection pool. For a provider called on many
  requests, create one in the app lifespan instead of per call.
- **Tests:** pass `transport=httpx.MockTransport(handler)` and `sleep=` (to skip real waits). See
  `tests/unit/core/test_http_client.py`. Tests never reach the internet.
- **Not for our own services:** worker → API calls use `InternalApiClient` (see Internal API).

### AI (any model)

`app/core/ai/` gives every project the same plumbing whatever model it picks. Feature code talks to
`LLMClient` and never imports a vendor SDK, so changing provider or model is an `.env` change.

**AI is for backend code only.** The template has no AI endpoints and no AI scope: users cannot
reach a model through the API. Developers call it from their own services and tasks, e.g. a quiz
app generating questions. To give clients AI later (a chatbot, say), add your own route with its
own scope, grant that scope only to the users who should have it, and limit it with
`AIRateLimiter`.

| `AI_PROVIDER` | Use |
|---|---|
| *(empty, default)* | AI is off: calls raise `AIDisabledError` (503 `ai_disabled` if inside a request) |
| `echo` | Replies with your last message. No key or network; for local development |
| `openai_compatible` | Any server with an OpenAI-style `/chat/completions`: OpenAI, Azure OpenAI, Ollama, vLLM, LM Studio, OpenRouter, Groq, Together, Mistral, DeepSeek, ... |
| `fake` | Scripted replies, for tests |
| `package.module:Factory` | Your own adapter, e.g. a vendor SDK (see `app/integrations/__init__.py`) |

```bash
# .env — examples
AI_PROVIDER=openai_compatible
AI_BASE_URL=https://api.openai.com/v1                 # or http://host.docker.internal:11434/v1 for Ollama
AI_API_KEY=sk-...
AI_MODEL=gpt-4o-mini
```

```python
from app.core.ai import LLMDep, LLMRequest, Message, render_prompt

# in a service (async); the shared client comes from the LLMDep dependency
response = await llm.generate(
    LLMRequest(system=render_prompt("summarize"), messages=[Message.user(text)]),
    feature="summaries", user_id=str(user.id),   # labels for the usage log line
)

# a validated Pydantic object instead of text
class Sentiment(BaseModel):
    label: Literal["positive", "neutral", "negative"]
    score: float

sentiment = await llm.generate_structured(LLMRequest(messages=[Message.user(review)]), Sentiment)

# example: a Q&A app generating multiple-choice questions
class Question(BaseModel):
    question: str
    options: list[str] = Field(min_length=4, max_length=4)
    answer_index: int = Field(ge=0, le=3)

class Quiz(BaseModel):
    questions: list[Question]

quiz = await llm.generate_structured(
    LLMRequest(messages=[Message.user(f"Write 5 questions about {topic}.")]),
    Quiz, feature="quiz",
)   # a validated Quiz; save it with your repository

# streaming: "text" events, then one "done" event with usage
async for event in llm.stream(request): ...

# in a Celery task: a new client per task (each task has its own event loop)
async with create_llm() as llm: ...
```

- **Request types** (`app/core/ai/types.py`): `LLMRequest` (messages, system, model, max_tokens,
  temperature, json_schema, tools, `provider_options`) and `LLMResponse` (text, tool_calls,
  finish_reason, model, usage). Anything a provider offers beyond these goes in
  `provider_options`, passed through unchanged. With `openai_compatible` it is merged into the JSON
  body, and a key set to `None` removes it, e.g. `{"max_tokens": None, "max_completion_tokens": 500}`.
- **Structured output:** `generate_structured()` sends the schema as an instruction and, with
  `openai_compatible`, as `response_format` (`AI_STRUCTURED_OUTPUT_MODE`: `json_schema`,
  `json_object` or `prompt` for servers without it). An invalid reply is sent back with the
  validation errors (`AI_STRUCTURED_OUTPUT_RETRIES`), then 502 `ai_invalid_output`.
- **Tools:** `Tool(name, description, ArgsModel, handler)` and `run_tool_loop(llm, request, tools)`
  (`app/core/ai/tools.py`). Arguments are validated before your handler runs. Build tools per
  request so each handler checks the current user's permissions; a tool must never do more than
  the user could through the API.
- **Prompts:** `app/prompts/<name>.txt`, rendered with `render_prompt("<name>", **values)`. Keep
  user input in user messages, never in the system prompt.
- **If you add an AI endpoint:** protect it with its own scope (not given to regular users by
  default), call `AIRateLimiter(redis, limit_per_minute=...).check(str(user.id))` (429
  `ai_rate_limited` with `Retry-After`), accept only `user` / `assistant` messages from clients,
  and choose the model and system prompt on the server.
- **Background:** the `ai.generate` task runs on the `ai` queue and retries when the provider is
  unavailable. For real features, write your own task that saves what you need.
- **Errors:** provider failures are the usual `upstream_error` / `upstream_unavailable` /
  `upstream_timeout`. `openai_compatible` uses `AsyncHttpClient`, so timeouts (`AI_TIMEOUT_SECONDS`),
  retries, proxy and TLS settings (`HTTP_CLIENT_*`) all apply.
- **Logging:** one line per call on `app.ai` with provider, model, feature, user id, input/output
  tokens, duration and finish reason, so token usage can be reported per user and per feature.
  Prompts and replies are never logged.
- **Tests:** use `LLMClient(FakeProvider(settings, replies=[...]), settings)`, or override `get_llm`
  with it in API tests; see `tests/unit/core/ai/`. Tests never call a real model.
- **Not included:** saving conversations (add a table in your module if you need history) and
  document search / embeddings (needs a vector store such as pgvector).

### Adding a module

1. Create `app/modules/<name>/` with the files shown in the structure above.
2. Import its models in `app/db/models.py`.
3. Include its router in `app/api/v1/router.py`.
4. Autogenerate a migration and review it before you commit.

## Docker networking

| Service | Networks | Published port |
|---|---|---|
| api | `public`, `internal` | `${API_PORT:-8000}` |
| migrate (one-shot) | `internal` | none |
| worker | `internal`, `egress` | none |
| mailpit (dev only) | `public`, `internal` | `${MAILPIT_UI_PORT:-8025}` (UI) |
| scheduler | `internal` | none |
| db | `internal` | none |
| redis | `internal` | none |

`internal` is created with `internal: true`, so its containers have no route to the internet.
`egress` is an ordinary network with no published ports: the worker can connect out (SMTP server,
third-party APIs), but nothing can connect in. The API reaches the internet through `public`. The
scheduler, db and redis stay internal-only.
Services reach each other by service name (`db:5432`, `redis:6379`). Startup order is enforced with
healthchecks: `db`/`redis` must be healthy and `migrate` must exit 0 before `api`, `worker` and
`scheduler` start. The API publishes jobs to Redis and the worker consumes them. The worker calls back into
the API over HTTP at `http://api:8000/internal/*` with a service token (see Internal API). The worker's healthcheck is `celery inspect ping`.

## Testing

- **Unit tests** (`tests/unit`) need nothing external.
- **Integration tests** (`tests/integration`) run in `docker-compose.test.yml` against a separate
  in-memory Postgres and Redis. Each test runs in a transaction that is rolled back, so tests stay
  independent. The integration fixtures refuse to run unless `APP_ENV=test`, so they can never
  drop your dev database.

## Quality gates: pre-commit and CI

**Pre-commit** (`.pre-commit-config.yaml`) runs on every `git commit`:

- **File hygiene:** trailing whitespace, final newline, LF line endings, valid YAML/TOML, merge
  markers, files over 500 KB, private keys.
- **Secrets:** a guard that refuses any `.env*` file except `.env.example`.
- **Locked dependencies:** `uv lock --check` fails if `pyproject.toml` and `uv.lock` disagree.
- **Code:** `ruff check --fix`, `ruff format` and `mypy` (strict). They run through `uv run`, so
  they use the versions in `uv.lock`, the same ones CI and your editor use.

The hooks need `uv` on your `PATH`, including when you commit from an IDE.

**CI** (`.github/workflows/ci.yml`) runs on pull requests and on pushes to `main`:

| Job | What it checks |
|---|---|
| Lint and type-check | `pre-commit run --all-files`, the same hooks as above |
| Unit tests | `pytest tests/unit` (no services) |
| Migrations and full suite | In the Docker test stack: migration upgrade → `alembic check` (models match migrations) → downgrade to base → upgrade. Then the full suite, which fails if coverage drops below 85% (`fail_under` in `pyproject.toml`) |
| Production image | The `prod` target builds and imports the app, and all three compose files are valid |

Docker layers are cached between runs. When several commits land quickly, CI cancels the runs for
older commits, so a "cancelled" run is not a failure.

`make ci` runs the same checks locally, except the prod image build.

### Dependency updates (Dependabot)

Dependabot (`.github/dependabot.yml`) checks weekly and opens a pull request for each update:

| What it watches | How updates arrive |
|---|---|
| Python packages (`uv`) | Minor and patch updates together in one `python-minor-patch` PR; each major update in its own PR |
| GitHub Actions in the CI workflow | One `actions` PR |
| Python base image in `docker/Dockerfile` | One PR per update |

The Postgres, Redis and Mailpit images in the compose files aren't watched; update their tags by
hand.

CI runs on every Dependabot PR. To handle them:

1. **Merge** when CI is green. Read the changelog first for anything that looks like a big jump.
2. **Merge one at a time** when several PRs change `pyproject.toml` / `uv.lock`. The others then
   show conflicts until Dependabot rebases them (usually a minute or two). Comment
   `@dependabot rebase` if one stays stuck.
3. **Don't close a PR you might want later.** Dependabot treats a closed PR as "skip this version"
   and won't propose it again.
4. **Update locally** after merging: `git pull`, then `docker compose up -d --build`.

Recommended repository setting: **Settings → General → Automatically delete head branches**, so
merged Dependabot branches don't pile up.

## Git workflow

`main` is protected: every change reaches it through a pull request with a green CI run. Work on
one branch per feature.

### Branch names

A type prefix, then a short kebab-case description:

| Prefix | For | Example |
|---|---|---|
| `feat/` | New functionality | `feat/orders-module` |
| `fix/` | Bug fixes | `fix/refresh-token-expiry` |
| `docs/` | Documentation only | `docs/deployment-guide` |
| `refactor/` | Restructuring with no change in behaviour | `refactor/user-service` |
| `chore/` | Tooling, config, dependencies | `chore/bump-postgres-17` |
| `ci/` | GitHub Actions changes | `ci/cache-pre-commit` |

Dependabot creates its own `dependabot/...` branches.

### Day to day

```bash
git switch main && git pull                # 1. start from the latest main
git switch -c feat/orders-module           # 2. one branch per feature
# 3. work and commit; the pre-commit hooks run on every commit
git push -u origin feat/orders-module      # 4. publish the branch
```

5. **Open a pull request** into `main`. After a push, GitHub shows a **Compare & pull request**
   button on the repository page, or go to
   `https://github.com/Pranav1772/FastAPI-Template/compare/main...<branch>?expand=1`.
6. **Wait for CI.** All four checks must pass: lint and type-check, unit tests, migrations and
   full suite, production image. Push more commits to the same branch to fix anything.
7. **Squash and merge.** The feature lands on `main` as a single commit titled after the PR, and
   GitHub deletes the remote branch.
8. **Clean up locally:**

   ```bash
   git switch main && git pull && git branch -d feat/orders-module
   ```

   `git branch -d` can refuse a squash-merged branch as "not fully merged". Once the PR shows
   **Merged**, delete it with `git branch -D` instead.

If `main` moves on while your PR is open, GitHub asks for the branch to be updated. Click **Update
branch** on the PR, or run `git switch feat/orders-module && git pull origin main` and push.

### Keep branches small

- **One concern per branch:** a feature, a fix or a refactor, not all three.
- **Short-lived:** merge within a few days. Long-running branches drift from `main` and conflict.
- **Migrations:** if a feature adds an Alembic migration and someone else's migration merges
  first, regenerate or re-parent yours before merging. CI's `alembic check` catches a broken
  migration chain.
- **Pre-merge check:** CI already runs `docker compose -f docker-compose.test.yml run --rm --build
  test`; run it locally before pushing to get faster feedback.

### Repository settings that enforce this

Configured in **Settings → Rules → Rulesets** (`protect-main`, targeting the default branch):

- **Deletions:** `main` can't be deleted.
- **Force pushes:** blocked.
- **Pull request required:** 0 approvals for a single maintainer. Raise it when the team grows,
  because GitHub doesn't let authors approve their own PRs.
- **Status checks:** the four CI jobs must pass, and the branch must be up to date with `main`.
- **Bypass list:** empty, so admins follow the same rules.

In **Settings → General → Pull Requests**, only squash merging is allowed, and head branches are
deleted automatically after merge.

## Behind a corporate proxy

If the Docker build fails with `invalid peer certificate: UnknownIssuer`, a TLS-inspecting proxy is
re-signing HTTPS traffic. Export its root CA as PEM into `docker/certs/<name>.crt` and rebuild. The
image installs every `*.crt` file in that folder. These files are gitignored because they are
specific to each machine.

If outbound calls from the app then fail with `CERTIFICATE_VERIFY_FAILED ... Missing Authority Key
Identifier`, the proxy's certificates break a rule that Python 3.13 enforces. Set
`HTTP_CLIENT_X509_STRICT=false` in that machine's `.env`. The certificate chain and hostname are
still verified; leave it `true` everywhere else. Check with `python -m app.cli http-check`.

## Roadmap

- [x] uv project, Docker, compose networks, health endpoints
- [x] `core/`: config, logging, exceptions, middleware
- [x] Database, Alembic, migrate service
- [x] Users module + unit/integration tests
- [x] OAuth2 password flow, JWT, scopes, refresh rotation
- [x] Celery worker + beat, queues, request-id propagation
- [x] `core/email_config.py`, notifications module, Mailpit
- [x] Internal router + service-to-service auth
- [x] pre-commit, CI workflow
