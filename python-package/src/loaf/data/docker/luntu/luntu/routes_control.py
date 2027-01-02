"""The account of the page and the Control Center, whose requests go to the command guard (CTL-2, CTL-10)."""

import json
from urllib.parse import quote

from aiohttp import web

from . import control
from .common import ApiError, fail
from .handlers import Handlers, route


# The method and path at the guard, also the path below /api, and whether the request has a body.
PROXIES = (
    ("GET", "/permissions", False),
    ("GET", "/accounts", False),
    ("POST", "/accounts/{id}", True),
    ("DELETE", "/accounts/{id}", False),
    ("GET", "/system/summary", False),
    ("POST", "/system/commands/preview", True),
    ("POST", "/system/commands", True),
    ("GET", "/system/commands", False),
    ("GET", "/system/commands/{id}", False),
    ("GET", "/system/audit", False),
    ("GET", "/system/overview", False),
    ("GET", "/system/config", False),
    ("GET", "/system/config/file", False),
    ("POST", "/system/config/check", True),
    ("GET", "/system/images", False),
    ("GET", "/system/images/leftovers", False),
    ("POST", "/system/images/digest", True),
    ("POST", "/system/images/pins/keep", True),
    ("GET", "/system/volumes", False),
    ("GET", "/system/secrets", False),
    ("GET", "/system/models", False),
    ("GET", "/system/exports", False),
    ("GET", "/system/backups", False),
    ("GET", "/system/backups/parts", False),
    ("GET", "/system/backups/locks", False),
    ("GET", "/system/backups/inspect", False),
)


async def proxy_json(request):
    raw = await request.read()
    if not raw:
        return {}
    try:
        return json.loads(raw)
    except ValueError:
        fail("the body is not JSON")


class ControlRoutes(Handlers):
    """The signed-in account, and the Control Center's requests that the command guard answers."""

    def routes(self) -> list[web.RouteDef]:
        return super().routes() + [web.route(method, "/api" + path, self.proxy(method, path, with_body))
                                   for method, path, with_body in PROXIES]

    async def guard_proxy(self, request, method: str, path: str, *, with_body: bool = False):
        payload = await proxy_json(request) if with_body else None
        try:
            status, answer = await self.command_guard.call(
                method, path, account=request["account"], body=payload, query=request.query_string or None)
        except control.GuardUnavailable as exc:
            raise ApiError(str(exc), 502) from exc
        if status == 204:
            return web.Response(status=204)
        if not isinstance(answer, (dict, list)):
            answer = {"error": f"the command guard answered {status}"}
        if status == 200 and path.startswith("/accounts"):
            if method == "DELETE":
                self.luntu.withdraw_waiting(path.rsplit("/", 1)[-1], "the account was deleted before this step could start")
            for entry in answer if isinstance(answer, list) else [answer]:
                if isinstance(entry, dict) and isinstance(entry.get("id"), str) and "permissions" in entry:
                    self.luntu.check_waiting(entry["id"], entry["permissions"], entry.get("blocked"))
        return web.json_response(answer, status=status)

    def proxy(self, method: str, path: str, with_body: bool):
        async def handler(request):
            target = path.format(**{key: quote(value, safe="") for key, value in request.match_info.items()})
            return await self.guard_proxy(request, method, target, with_body=with_body)
        return handler

    @route.get("/api/me")
    async def me(self, request):
        try:
            status, answer = await self.command_guard.call("GET", "/me", account=request["account"])
        except control.GuardUnavailable as exc:
            raise ApiError(str(exc), 502) from exc
        if status != 200:
            if status >= 500:
                raise ApiError(f"the command guard answered {status}", 502)
            return web.json_response(
                answer if isinstance(answer, dict) else {"error": f"the command guard answered {status}"}, status=status)
        if not isinstance(answer, dict):
            raise ApiError("the command guard answered an invalid account", 502)
        if answer.get("blocked"):
            raise ApiError("this account is blocked", 403)
        return web.json_response({
            "account": answer.get("account") or answer.get("id") or request["account"],
            "name": answer.get("name"),
            "permissions": answer.get("permissions") if isinstance(answer.get("permissions"), list) else [],
            "role": answer.get("role"),
            "secrets": answer.get("secrets") if isinstance(answer.get("secrets"), dict) else None,
            "pins": answer.get("pins") if isinstance(answer.get("pins"), dict) else None,
        })
