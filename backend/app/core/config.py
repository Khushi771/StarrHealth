import os

from pydantic import BaseModel, Field, HttpUrl, SecretStr


def database_settings() -> dict[str, str]:
    return {
        "host": os.getenv("POSTGRES_HOST", "localhost"),
        "database": os.environ["POSTGRES_DB"],
        "user": os.environ["POSTGRES_USER"],
        "password": os.environ["POSTGRES_PASSWORD"],
    }


class SoapSettings(BaseModel):
    endpoint_url: HttpUrl
    username: str = ""
    password: SecretStr = SecretStr("")
    timeout_seconds: float = Field(default=12, gt=0, allow_inf_nan=False)
    max_attempts: int = Field(default=3, ge=1, le=10)
    backoff_seconds: float = Field(default=0.5, ge=0, allow_inf_nan=False)

    @classmethod
    def from_env(cls) -> "SoapSettings":
        values = {}
        for field in cls.model_fields:
            key = f"SOAP_{field.upper()}"
            if key in os.environ:
                values[field] = os.environ[key]
        return cls.model_validate(values)
