"""Clients for third-party APIs, one package per provider.

    app/integrations/<provider>/
        settings.py   # <PROVIDER>_* env vars (base URL, API key as SecretStr)
        schemas.py    # Pydantic models for the provider's requests and responses
        client.py     # wraps HttpClient / AsyncHttpClient from app.core.http_client

Call providers from services or Celery tasks, never from routers. Prefer
Celery tasks for anything slow or unreliable: the worker retries, the user
does not wait.
"""
