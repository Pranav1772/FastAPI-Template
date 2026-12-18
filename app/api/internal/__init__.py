"""Internal API: called by other services (worker, scheduler) over the internal
Docker network, never by end users.

Protection, in layers:
1. Every route requires a service token (app/core/internal_auth.py) whose
   caller is listed in INTERNAL_ALLOWED_CALLERS.
2. Routes are left out of the OpenAPI schema.
3. In production the reverse proxy / load balancer must not forward /internal.
"""
