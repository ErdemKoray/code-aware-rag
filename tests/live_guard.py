"""When a live test (one that calls a real service) must not run (decision E3)."""

from collections.abc import Mapping


def live_skip_reason(
    environ: Mapping[str, str], api_key: str | None, key_name: str = "VOYAGE_API_KEY"
) -> str | None:
    """Why a live test is skipped, or None when it may run.

    CI never calls a real service, even if a key were there. Elsewhere the key must be set.
    """
    if environ.get("CI") or environ.get("GITHUB_ACTIONS"):
        return "CI does not call real services"
    if not api_key:
        return f"{key_name} is not set"
    return None
