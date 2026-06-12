from pydantic import field_validator
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # Twilio
    BASE_URL: str
    TWILIO_ACCOUNT_SID: str
    TWILIO_AUTH_TOKEN: str
    FROM_NUMBER: str

    # AWS
    AWS_ACCESS_KEY_ID: str
    AWS_SECRET_ACCESS_KEY: str
    AWS_REGION: str
    AWS_S3_BUCKET: str

    # Database
    DATABASE_URL: str

    # JWT
    SECRET_KEY: str
    REFRESH_SECRET_KEY: str
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7

    TWILIO_API_KEY: str
    TWILIO_API_SECRET: str
    TWILIO_TWIML_APP_SID: str
    
    # LLM
    GROQ_API_KEY: str = ""

    # Runtime environment — exactly "dev" or "prod". Controls Twilio signature/
    # account enforcement and the registration of the dev-only calls_test router.
    #
    # Defaults to the SAFE value ("prod") so an unset or empty ENV fails CLOSED:
    # dev-only surfaces stay unregistered and Twilio webhook verification stays
    # enforced unless the operator *explicitly* opts into "dev". Any other value
    # (a typo, "staging", "production", …) is rejected at startup rather than
    # silently disabling a security control. Read intent via `is_dev`/`is_prod`.
    ENV: str = "prod"

    # Subscription plans (feature 032-subscription-plan-tiers).
    # The single platform owner allowed to create organizations and change an
    # org's plan via the protected admin action. The authenticated user's email
    # must match this value exactly. Leave empty to disable plan management for
    # everyone.
    PLATFORM_ADMIN_EMAIL: str = ""

    # Every org's `owner` is an alias account you control, derived from
    # PLATFORM_ADMIN_EMAIL as local+<org-slug>@domain (e.g.
    # jaboordandan13+acme@gmail.com). This is the password for ALL such owner
    # accounts — set and rotate it yourself. Required to create organizations.
    PLATFORM_OWNER_PASSWORD: str = ""

    # Redis (feature 020-redis-integration, Phase 1)
    # DB 0 for pub/sub + transient app state; DB 1 for the arq job queue.
    REDIS_URL: str = "redis://localhost:6379/0"
    ARQ_REDIS_URL: str = "redis://localhost:6379/1"

    # Multi-process operation (feature 021-redis-cache-and-lock, Phase 3).
    # Number of application processes the operator intends to run. Drives the
    # config-time startup guard (refuse to boot if WORKERS>1 and Redis is
    # unreachable) and the runtime auto-pause policy in roll_service.
    # Default is single-process; operators set WORKERS=<N> explicitly when
    # switching to horizontal-scale operation.
    WORKERS: int = 1

    # Real-estate market comparables (feature 036-realestate-market-briefing).
    # Public Israeli govmap.gov.il deals API used to ground Real-Estate lead
    # briefings in recent nearby transactions. No secret — a public endpoint.
    # GOVMAP_TIMEOUT_SECONDS is the hard wall-clock ceiling for the whole
    # multi-request lookup (FR-017); on timeout the briefing degrades to a
    # non-market briefing. Same values in dev and prod.
    GOVMAP_BASE_URL: str = "https://www.govmap.gov.il/api"
    GOVMAP_TIMEOUT_SECONDS: float = 5.0
    GOVMAP_RADIUS_METERS: int = 100
    GOVMAP_MAX_DEALS: int = 40

    @field_validator("ENV", mode="before")
    @classmethod
    def _normalize_env(cls, v: object) -> str:
        """Force ENV to exactly "dev" or "prod".

        Unset / empty → "prod" (safe default, fail closed). Any other value is
        rejected so a misconfigured deploy refuses to start instead of silently
        falling into an ambiguous state that could disable a security control.
        """
        if v is None or str(v).strip() == "":
            return "prod"
        normalized = str(v).strip().lower()
        if normalized not in {"dev", "prod"}:
            raise ValueError(
                f"ENV must be 'dev' or 'prod' (got {v!r}); refusing to start to "
                "avoid an ambiguous environment that could disable security controls."
            )
        return normalized

    @property
    def is_dev(self) -> bool:
        """True only when explicitly running in development (ENV == 'dev')."""
        return self.ENV == "dev"

    @property
    def is_prod(self) -> bool:
        """True for production — the default whenever ENV is unset or empty."""
        return self.ENV == "prod"

    class Config:
        env_file = ".env"
        extra = "ignore"


settings = Settings()