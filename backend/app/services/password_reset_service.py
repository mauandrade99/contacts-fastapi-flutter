"""Regras de negocio da recuperacao de senha.

Producer do fluxo assincrono: a API grava o hash do codigo no PostgreSQL e
publica um evento no SQS. Ela NAO envia e-mail - quem faz isso e o
`worker.email_worker`, consumindo a fila. Ver docs/aws-async-password-recovery.md.
"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import AppError, TooManyRequestsError
from app.core.logging import get_correlation_id, get_logger
from app.core.rate_limit import SlidingWindowRateLimiter, password_reset_rate_limiter
from app.core.security import (
    generate_reset_code,
    hash_password,
    hash_reset_code,
    verify_reset_code,
)
from app.database.base import as_utc, utcnow
from app.events.schemas import PasswordResetRequestedEvent
from app.integrations.aws.sqs import SqsClient
from app.models.password_reset_token import PasswordResetToken
from app.repositories.password_reset_repository import PasswordResetRepository
from app.repositories.user_repository import UserRepository
from app.schemas.auth import ForgotPasswordRequest, ResetPasswordRequest

logger = get_logger(__name__)


class InvalidResetCodeError(AppError):
    """Codigo ausente, errado, expirado, ja usado ou com tentativas esgotadas.

    Um unico erro para todos esses casos, de proposito: mensagens distintas
    virariam um oraculo - "este e-mail existe e tem um codigo pendente". O
    motivo real vai para o log, nao para o cliente.
    """

    status_code = 400
    code = "invalid_reset_code"
    message = "Codigo invalido ou expirado. Solicite um novo codigo."


class PasswordResetService:
    def __init__(
        self,
        session: AsyncSession,
        *,
        queue: SqsClient | None = None,
        rate_limiter: SlidingWindowRateLimiter | None = None,
    ) -> None:
        self._users = UserRepository(session)
        self._tokens = PasswordResetRepository(session)
        self._queue = queue
        self._rate_limiter = rate_limiter or password_reset_rate_limiter

    # --- forgot-password ---------------------------------------------------

    async def request_reset(
        self, payload: ForgotPasswordRequest, *, client_ip: str | None = None
    ) -> None:
        """Emite um codigo e publica o evento, se o usuario existir.

        Nunca sinaliza ao chamador se o e-mail existe: o endpoint responde a
        mesma coisa em todos os caminhos, exceto no estouro do limite por IP
        (429), que nao depende do e-mail informado e portanto nao vaza nada.
        """
        email = payload.email.strip().lower()
        window_seconds = settings.password_reset_rate_limit_window_minutes * 60

        # 1) Limite por IP: protege contra varredura de e-mails a partir de um
        #    unico cliente. Responde 429 - nao revela nada sobre o e-mail.
        if client_ip and not self._rate_limiter.hit(
            f"forgot-password:ip:{client_ip}",
            limit=settings.password_reset_max_requests_per_ip,
            window_seconds=window_seconds,
        ):
            logger.warning("password_reset_rate_limited", extra={"scope": "ip"})
            raise TooManyRequestsError()

        # 2) Limite por e-mail: aqui NAO respondemos 429. Um 429 apenas para
        #    e-mails cadastrados seria exatamente o oraculo que o item 12 pede
        #    para evitar. Seguimos com a resposta neutra e nao publicamos nada.
        if not self._rate_limiter.hit(
            f"forgot-password:email:{email}",
            limit=settings.password_reset_max_requests_per_email,
            window_seconds=window_seconds,
        ):
            logger.warning("password_reset_rate_limited", extra={"scope": "email"})
            return

        user = await self._users.get_by_email(email)
        if user is None or not user.active:
            # Sem evento, sem token, sem e-mail - mas a resposta e identica.
            logger.info(
                "password_reset_requested_ignored",
                extra={"reason": "unknown_or_inactive_user"},
            )
            return

        # 3) Limite duravel, no banco: sobrevive a restart e vale para todas as
        #    tasks (o limitador em memoria e por processo).
        since = utcnow() - timedelta(
            minutes=settings.password_reset_rate_limit_window_minutes
        )
        recent = await self._tokens.count_created_since(user.id, since)
        if recent >= settings.password_reset_max_requests_per_email:
            logger.warning(
                "password_reset_rate_limited",
                extra={"scope": "user_db", "user_id": user.id, "recent": recent},
            )
            return

        # 4) Invalida codigos anteriores: so o pedido mais recente vale (item 11).
        invalidated = await self._tokens.invalidate_active_for_user(user.id)

        code = generate_reset_code()
        expires_at = utcnow() + timedelta(minutes=settings.password_reset_expire_minutes)

        token = await self._tokens.create(
            PasswordResetToken(
                user_id=user.id,
                # Somente o HMAC vai para o banco.
                token_hash=hash_reset_code(code, user_id=user.id),
                expires_at=expires_at,
            )
        )
        logger.info(
            "password_reset_requested",
            extra={
                "user_id": user.id,
                "token_id": token.id,
                "previous_invalidated": invalidated,
                "expires_in_minutes": settings.password_reset_expire_minutes,
            },
        )

        event = PasswordResetRequestedEvent(
            correlation_id=get_correlation_id(),
            user_id=user.id,
            email=user.email,
            user_name=user.name,
            reset_code=code,
            expires_at=expires_at,
            expires_in_minutes=settings.password_reset_expire_minutes,
        )

        # 5) Publica e responde, sem esperar o SES. Se o SQS falhar o token
        #    continua valido no banco mas o e-mail nunca sairia - por isso
        #    propagamos o erro (500) em vez de fingir sucesso.
        await self._queue_client().publish_event_async(event)

    def _queue_client(self) -> SqsClient:
        if self._queue is not None:
            return self._queue
        from app.integrations.aws.sqs import get_email_queue_client

        return get_email_queue_client()

    # --- reset-password ----------------------------------------------------

    async def reset_password(self, payload: ResetPasswordRequest) -> None:
        """Valida o codigo e troca a senha. Erros sempre com a mesma mensagem."""
        email = payload.email.strip().lower()
        user = await self._users.get_by_email(email)

        if user is None or not user.active:
            logger.warning(
                "password_reset_failed", extra={"reason": "unknown_or_inactive_user"}
            )
            raise InvalidResetCodeError()

        token = await self._tokens.get_active_for_user(user.id)
        if token is None:
            logger.warning(
                "password_reset_failed",
                extra={"reason": "no_active_token", "user_id": user.id},
            )
            raise InvalidResetCodeError()

        if as_utc(token.expires_at) <= utcnow():
            logger.warning(
                "password_reset_failed",
                extra={"reason": "expired", "user_id": user.id, "token_id": token.id},
            )
            raise InvalidResetCodeError()

        if token.attempt_count >= settings.password_reset_max_attempts:
            logger.warning(
                "password_reset_failed",
                extra={
                    "reason": "max_attempts_exceeded",
                    "user_id": user.id,
                    "token_id": token.id,
                    "attempt_count": token.attempt_count,
                },
            )
            raise InvalidResetCodeError()

        # A tentativa e contabilizada ANTES da comparacao, e ja commitada: sem
        # isso um atacante poderia abortar a conexao apos cada palpite errado e
        # nunca gastar tentativas.
        token = await self._tokens.register_attempt(token)

        if not verify_reset_code(payload.code.strip(), token.token_hash, user_id=user.id):
            logger.warning(
                "password_reset_failed",
                extra={
                    "reason": "code_mismatch",
                    "user_id": user.id,
                    "token_id": token.id,
                    "attempt_count": token.attempt_count,
                },
            )
            raise InvalidResetCodeError()

        # Mesmo mecanismo de hashing do login/cadastro (bcrypt). Nao existe um
        # segundo padrao de hashing na aplicacao.
        user.password_hash = hash_password(payload.new_password)
        await self._users.save(user)

        # Uso unico: mesmo dentro do prazo, este codigo nao serve mais.
        await self._tokens.mark_used(token)
        await self._tokens.invalidate_active_for_user(user.id)

        logger.info(
            "password_reset_completed",
            extra={"user_id": user.id, "token_id": token.id},
        )
