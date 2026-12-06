"""Resolve authenticated research callers through Rauthy's current account state."""

import base64
from hashlib import sha256
from http import HTTPStatus
import json
import re
import ssl
import time
from urllib.error import HTTPError, URLError
from urllib.request import HTTPSHandler, HTTPRedirectHandler, ProxyHandler, Request, build_opener


CLIENT = "loaf-research"
BEARER = re.compile(r"Bearer ([A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)")


class Rejected(ValueError):
    def __init__(self, status: HTTPStatus, message: str):
        super().__init__(message)
        self.status = status


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class AccountAuth:
    def __init__(self, issuer: str, ca: str):
        self.issuer = issuer.rstrip("/") + "/"
        context = ssl.create_default_context(cafile=ca) if issuer.startswith("https://") else ssl.create_default_context()
        self.http = build_opener(ProxyHandler({}), NoRedirect(), HTTPSHandler(context=context))

    def owner(self, authorization: str) -> str:
        denied = Rejected(HTTPStatus.UNAUTHORIZED, "a current Ferry research access token is required")
        if len(authorization) > 8192 or not (bearer := BEARER.fullmatch(authorization)):
            raise denied
        data = bearer[1].split(".")[1]
        try:
            claims = json.loads(base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)))
        except (ValueError, RecursionError):
            raise denied from None

        if not isinstance(claims, dict):
            raise denied
        subject, audience, expiry = claims.get("sub"), claims.get("aud"), claims.get("exp")
        audiences = audience if isinstance(audience, list) else [audience]
        if (claims.get("iss") != self.issuer or claims.get("azp") != CLIENT or CLIENT not in audiences
                or claims.get("typ") != "Bearer" or type(expiry) is not int or expiry <= time.time()
                or not isinstance(subject, str) or not re.fullmatch(r"[A-Za-z0-9]{24}", subject)):
            raise denied

        # Rauthy verifies the signature, expiry, revocation and enabled state of this same token.
        # The roles and subject below come from the provider, never from the unverified payload.
        request = Request(self.issuer + "oidc/userinfo", headers={"Authorization": authorization})
        try:
            with self.http.open(request, timeout=3) as response:
                user = json.loads(response.read(16385))
        except HTTPError as error:
            error.close()
            if error.code in (400, 401, 403):
                raise denied from None
            raise Rejected(HTTPStatus.SERVICE_UNAVAILABLE, "Ferry login is unavailable") from None
        except (URLError, OSError, ValueError, RecursionError):
            raise Rejected(HTTPStatus.SERVICE_UNAVAILABLE, "Ferry login is unavailable") from None

        if not isinstance(user, dict) or user.get("sub") != subject:
            raise denied
        roles = user.get("roles")
        if not isinstance(roles, list) or "researcher" not in roles:
            raise Rejected(HTTPStatus.FORBIDDEN, "the researcher grant is required")
        return sha256(f"{self.issuer}\0{subject}".encode()).hexdigest()
