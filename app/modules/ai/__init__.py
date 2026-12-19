"""AI background jobs built on app.core.ai. There are no AI HTTP endpoints.

tasks.py   ai.generate: run a generation on the worker (queue: ai)

AI is for backend code only. A feature that needs a model calls the LLMClient
from its own service or task. To expose AI to clients later (e.g. a chatbot),
add your own route with its own scope, granted only to the users who need it,
and an AIRateLimiter check.
"""
