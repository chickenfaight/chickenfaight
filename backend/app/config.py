import base64
import binascii
import os
from dataclasses import dataclass
from urllib.parse import urlparse

from dotenv import load_dotenv


load_dotenv()


def required_environment_variable(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


def encryption_keys(value: str | None) -> tuple[bytes, ...]:
    """Comma-separated base64 32-byte keys (`openssl rand -base64 32`)."""
    keys = []
    for part in (value or "").split(","):
        if not part.strip():
            continue
        try:
            key = base64.b64decode(part.strip(), validate=True)
        except binascii.Error as exc:
            raise RuntimeError("BYOK_ENCRYPTION_KEYS must be comma-separated base64 keys") from exc
        if len(key) != 32:
            raise RuntimeError("Each BYOK_ENCRYPTION_KEYS key must be 32 bytes (openssl rand -base64 32)")
        keys.append(key)
    return tuple(keys)


def admin_tags(value: str | None) -> frozenset[str]:
    """Comma-separated tags, stored lowercase so checks ignore case like tag uniqueness."""
    # Local import: app.services pulls in more than config should load at module import.
    from app.services.tags import TAG_PATTERN

    tags = [part.strip() for part in (value or "").split(",") if part.strip()]
    for tag in tags:
        if not TAG_PATTERN.fullmatch(tag):
            # A malformed entry could never match an account, so it would silently grant nobody.
            raise RuntimeError(f"ADMIN_TAGS entry is not a valid tag: {tag!r}")
    return frozenset(tag.lower() for tag in tags)


def with_psycopg_driver(database_url: str) -> str:
    # append driver name (psycopg) to URL protocol if not already exists
    if database_url.startswith("postgresql://"):
        return database_url.replace("postgresql://", "postgresql+psycopg://", 1)
    return database_url


# Free on OpenRouter and supports response schemas (needed by the judge).
DEFAULT_OPENROUTER_MODEL = "nvidia/nemotron-3.5-super-vl:free"


@dataclass(frozen=True)
class Settings:
    database_url: str
    test_database_url: str | None
    google_client_id: str
    google_client_secret: str
    session_secret: str
    # Signs BILC access JWTs (HS256); see PROTOCOL.md, "REST — BILC".
    bilc_jwt_secret: str
    # Older BILC clients are refused on connect (close 4426 `BILC_OUTDATED`).
    bilc_min_supported_version: str
    # Where the latest BILC release is read from (GitHub's release JSON).
    bilc_releases_url: str
    frontend_url: str
    secure_cookies: bool
    # "development" lets startup reset an unrecoverable local database.
    app_env: str
    inference_base_url: str
    inference_api_key: str
    # Judge model ID as the provider names it; argument models come from the database.
    inference_judge_model: str

    match_result_directory: str = "~/.local/share/chickenfaight/results"
    # AES-256-GCM keys for players' saved endpoint API keys (BYOK); the first encrypts, every one
    # decrypts, so keys can be rotated. Empty: saving endpoints is turned off (503 `BYOK_UNAVAILABLE`).
    byok_encryption_keys: tuple[bytes, ...] = ()
    # Lets saved endpoints use plain http and private, loopback, and link-local addresses. Development
    # only: on a server it would let players reach the server's own network.
    byok_allow_private_networks: bool = False
    # Lowercase tags that may use the admin routes (PROTOCOL.md, "REST — admin"). Empty: no admins.
    admin_tags: frozenset[str] = frozenset()

    @property
    def inference_is_openrouter(self) -> bool:
        """Whether to send OpenRouter-only request options (other providers may reject them)."""
        return urlparse(self.inference_base_url).hostname == "openrouter.ai"

    @classmethod
    def from_environment(cls) -> Settings:
        test_database_url = os.getenv("TEST_POSTGRES_URL")

        return cls(
            match_result_directory=os.getenv("MATCH_RESULT_DIRECTORY", "~/.local/share/chickenfaight/results"),
            byok_encryption_keys=encryption_keys(os.getenv("BYOK_ENCRYPTION_KEYS")),
            byok_allow_private_networks=os.getenv("BYOK_ALLOW_PRIVATE_NETWORKS", "false").lower() == "true",
            admin_tags=admin_tags(os.getenv("ADMIN_TAGS")),
            database_url=with_psycopg_driver(required_environment_variable("POSTGRES_URL")),
            test_database_url=with_psycopg_driver(test_database_url) if test_database_url else None,
            google_client_id=required_environment_variable("GOOGLE_CLIENT_ID"),
            google_client_secret=required_environment_variable("GOOGLE_CLIENT_SECRET"),
            session_secret=required_environment_variable("SESSION_SECRET"),
            bilc_jwt_secret=required_environment_variable("BILC_JWT_SECRET"),
            bilc_min_supported_version=os.getenv("BILC_MIN_SUPPORTED_VERSION", "0.1.0"),
            bilc_releases_url=os.getenv(
                "BILC_RELEASES_URL",
                "https://api.github.com/repos/chickenfaight/chickenfaight/releases/latest",
            ),
            frontend_url=os.getenv("FRONTEND_URL", "http://localhost:3000"),
            secure_cookies=os.getenv("SECURE_COOKIES", "false").lower() == "true",
            app_env=os.getenv("APP_ENV", "production"),
            inference_base_url=required_environment_variable("INFERENCE_BASE_URL"),
            inference_api_key=required_environment_variable("INFERENCE_API_KEY"),
            inference_judge_model=os.getenv("INFERENCE_JUDGE_MODEL", DEFAULT_OPENROUTER_MODEL),
        )


settings = Settings.from_environment()
