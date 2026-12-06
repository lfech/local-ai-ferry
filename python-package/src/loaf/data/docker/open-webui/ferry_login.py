"""Ferry's additive grants for its dedicated Open WebUI OIDC provider."""

import os
import time

ISSUER = os.environ.get("LOAF_WEBUI_LOGIN_ISSUER", "")
SESSION_SECONDS = 30 * 60


def webui_role(claims):
    roles = claims.get("roles")
    if not isinstance(roles, list) or "user" not in roles:
        return None
    return "admin" if "admin" in roles else "user"


def valid_session(claims, role):
    signed_in_at = claims.get("auth_time")
    return (
        claims.get("typ") == "session"
        and claims.get("auth_method") == "oauth"
        and claims.get("loaf_issuer") == ISSUER
        and isinstance(claims.get("loaf_oauth_session"), str)
        and role in ("user", "admin")
        and claims.get("loaf_webui_role") == role
        and type(signed_in_at) is int
        and 0 <= time.time() - signed_in_at < SESSION_SECONDS
    )


async def has_current_role(session, subject, role):
    import aiohttp

    if session is None or session.provider != "oidc" or not subject:
        return False
    access_token = session.token.get("access_token")
    if not isinstance(access_token, str) or not access_token:
        return False
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=3)) as client:
            async with client.get(ISSUER + "/oidc/userinfo", allow_redirects=False,
                                  headers={"Authorization": f"Bearer {access_token}"}) as response:
                if response.status != 200:
                    return False
                claims = await response.json()
    except (aiohttp.ClientError, OSError, ValueError, RecursionError):
        return False
    return isinstance(claims, dict) and claims.get("sub") == subject and webui_role(claims) == role
