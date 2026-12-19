"""Built-in providers. Importing this package registers them:

openai_compatible   any server with an OpenAI-style /chat/completions API
echo                replies with the last user message (no network)
fake                scripted replies for tests (no network)
"""

from app.core.ai.providers.local import EchoProvider, FakeProvider
from app.core.ai.providers.openai_compatible import OpenAICompatibleProvider

__all__ = ["EchoProvider", "FakeProvider", "OpenAICompatibleProvider"]
