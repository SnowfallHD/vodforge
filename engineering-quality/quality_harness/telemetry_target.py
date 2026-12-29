"""Local receiver source and the independently pinned QA readback target."""

import hashlib
import os
from pathlib import Path

# Pin the exact preview identifier independently of the receiver checkout.
PREVIEW_DATABASE_ID_SHA256 = (
    "e07396df96aa6e794629e520d491d5f9f75c91e04a023d82bee9475876ca0f28"
)
PREVIEW_WORKER = "vodforge-preview"
PREVIEW_DATABASE_NAME = "vodforge_preview"
PREVIEW_REPOSITORY = "SnowfallHD/vodforge"

# Only these source scenarios execute code from a separate checkout.
RECEIVER_SCENARIOS = frozenset(
    {
        "unit_static.telemetry_backend_suite",
        "unit_static.telemetry_local_contract",
        "unit_static.telemetry_presentation_contract",
    }
)


def is_preview_database(value: object) -> bool:
    """Accept only the independently reviewed preview binding."""
    return (
        isinstance(value, str)
        and value.isascii()
        and hashlib.sha256(value.encode("ascii")).hexdigest()
        == PREVIEW_DATABASE_ID_SHA256
    )


def receiver_checkout() -> Path:
    """Never infer permission to run another project's code from its location."""
    site = Path(os.environ.get("VODFORGE_SITE_REPO", ""))
    if not site.is_absolute() or not (site / "src/lib/product-telemetry.ts").is_file():
        raise ValueError(
            "Set VODFORGE_SITE_REPO to the absolute path of a trusted receiver "
            "checkout with its validator and dependencies. See engineering-quality/README.md."
        )
    return site.resolve()
