"""Optional Cloudflare Turnstile verification for upload routes."""

from typing import Annotated

import httpx
from fastapi import Header, Request

from app.api.errors import APIError


async def verify(token: str, secret: str) -> bool:
    """Verify one visitor token with Cloudflare when enabled."""
    async with httpx.AsyncClient(timeout=5) as client:
        response = await client.post(
            "https://challenges.cloudflare.com/turnstile/v0/siteverify",
            data={"secret": secret, "response": token},
        )
        response.raise_for_status()
        return response.json().get("success") is True


async def protect_upload(
    request: Request, x_turnstile_token: Annotated[str | None, Header()] = None,
) -> None:
    """Require a valid one-time token only when a secret is configured."""
    secret = request.app.state.settings.turnstile_secret.get_secret_value()
    if not secret:
        return
    try:
        if x_turnstile_token and len(x_turnstile_token) <= 2048 and await verify(
            x_turnstile_token, secret
        ):
            return
    except (httpx.HTTPError, ValueError):
        raise APIError(503, "verification_unavailable",
                       "Upload verification is unavailable. Try again shortly.") from None
    raise APIError(403, "verification_required", "Complete the upload security check and try again.")
