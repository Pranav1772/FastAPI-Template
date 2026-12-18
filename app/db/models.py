"""Model registry: import every module's models here so Alembic and the test
suite see the complete metadata. Add one line per new module."""

from app.modules.auth.models import RefreshToken
from app.modules.users.models import User

__all__ = ["RefreshToken", "User"]
