import base64
import os
import re
from dataclasses import dataclass
from functools import cache

from .gemini_constants import (
    CATEGORIES,
    DOCUMENT_TYPES,
    ELIGIBILITY_FIELDS,
    FIELDS,
    PAGE_PROMPT,
    PAGE_TEXT_FIELDS,
    PROMPT,
)


@dataclass(frozen=True)
class GeminiSettings:
    model: str
    timeout_seconds: int

    @classmethod
    def from_env(cls, env=None):
        env = os.environ if env is None else env
        model = env.get("GEMINI_MODEL")
        if not model or not model.strip():
            raise ValueError("GEMINI_MODEL is required")
        if not re.fullmatch(r"gemini-[a-zA-Z0-9._-]+", model):
            raise ValueError("Invalid GEMINI_MODEL")
        timeout = int(env.get("GEMINI_TIMEOUT_SECONDS", "90"))
        if timeout <= 0:
            raise ValueError("GEMINI_TIMEOUT_SECONDS must be positive")
        return cls(model, timeout)


@cache
def worker_settings() -> GeminiSettings:
    return GeminiSettings.from_env()


def obj(properties):
    return {"type": "OBJECT", "properties": properties, "required": list(properties)}


SCHEMA = obj(
    {
        **{
            field: {"type": "NUMBER" if field == "total_billed" else "STRING", "nullable": True}
            for field in FIELDS
        },
        "sources": obj({field: {"type": "INTEGER", "nullable": True} for field in FIELDS}),
        "lines": {
            "type": "ARRAY",
            "items": obj(
                {
                    "description": {"type": "STRING"},
                    "amount": {"type": "NUMBER", "nullable": True},
                    "page": {"type": "INTEGER"},
                }
            ),
        },
    }
)


def payload(images, *, prompt=PROMPT, schema=SCHEMA):
    parts = [{"text": prompt}]
    for image in images:
        parts.append(
            {"inlineData": {"mimeType": "image/png", "data": base64.b64encode(image).decode()}}
        )
    return {
        "contents": [{"parts": parts}],
        "generationConfig": {"responseMimeType": "application/json", "responseSchema": schema},
    }


def page_payload(images):
    page = obj(
        {
            "page_number": {"type": "INTEGER"},
            "document_type": {"type": "STRING", "enum": DOCUMENT_TYPES},
            "eligibility": obj(
                {
                    field: {
                        **obj({"value": {"type": "STRING"}, "quote": {"type": "STRING"}}),
                        "nullable": True,
                    }
                    for field in ELIGIBILITY_FIELDS
                }
            ),
            **{field: {"type": "STRING", "nullable": True} for field in PAGE_TEXT_FIELDS},
            **{field: {"type": "INTEGER", "nullable": True} for field in ("age", "days")},
            **{
                field: {"type": "NUMBER", "nullable": True}
                for field in ("total_billed", "daily_room_rent")
            },
        }
    )
    charge = obj(
        {
            "description": {"type": "STRING"},
            "category": {"type": "STRING", "enum": CATEGORIES},
            "amount": {"type": "NUMBER", "nullable": True},
            "page": {"type": "INTEGER"},
        }
    )
    schema = obj(
        {"pages": {"type": "ARRAY", "items": page}, "lines": {"type": "ARRAY", "items": charge}}
    )
    return payload(images, prompt=PAGE_PROMPT, schema=schema)
