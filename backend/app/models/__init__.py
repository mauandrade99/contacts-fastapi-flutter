"""Modelos ORM.

Importados aqui para que `Base.metadata` esteja completo quando o Alembic
gerar/aplicar migrations e quando os testes criarem o schema.
"""

from app.models.contact import Contact
from app.models.password_reset_token import PasswordResetToken
from app.models.user import User

__all__ = ["Contact", "PasswordResetToken", "User"]
