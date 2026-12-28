"""Who may call the API: the gate's signed account, the guard's permissions and the record of changes for others."""

import json

from aiohttp import web

from loaf.actor import ACTOR_HEADER
from loaf.typed import present

from . import control, signing
from .backend import Luntu
from .common import ApiError, LOG, RunnerUnavailable


HEALTH_PATH = "/luntu/health"


class Access:
    """The middleware of the API."""

    def __init__(self, luntu: Luntu):
        self.luntu, self.command_guard = luntu, present(luntu.guard)

    @web.middleware
    async def authenticate(self, request, handler):
        if request.path == HEALTH_PATH:
            return web.json_response({"ok": True})

        def api_error(payload, status):
            return web.json_response(payload, status=status, headers={
                "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"})

        account = signing.verified_account(self.luntu.signing_key, request.headers)
        if account is None:
            return api_error({"error": "sign in again: the account header is missing or invalid"}, 401)
        request["account"] = account
        token = control.actor_token.set(request.headers.get(ACTOR_HEADER))
        try:
            # CTL-14: while an export replaces the volumes, nothing is read or written. The gate answers the status itself.
            if self.luntu.paused is not None and request.path.startswith("/api/"):
                return api_error({"error": "Luntu is paused while an export is restored.",
                                  "restoring": {"title": self.luntu.paused.get("title"),
                                                "progress": self.luntu.paused.get("progress")}}, 503)
            changes = request.path.startswith("/api/") and control.changes_research(request.method, request.path)
            if changes and self.luntu.read_only:
                return api_error({"error": "An export is being restored to the research data. Nothing changed. Try again when "
                                           "the restore has ended."}, 503)
            self.luntu.busy += 1
            self.luntu.changing += changes
            try:
                if request.path.startswith("/api/") and not control.local_permission_exempt(request.path):
                    status, me = await self.command_guard.call("GET", "/me", account=account)
                    if status != 200:
                        if status >= 500:
                            raise control.GuardUnavailable(f"the command guard answered {status}")
                        if status == 403:  # the guard refuses its own /me only to a blocked account
                            self.luntu.check_waiting(account, [], True)
                        error = me if isinstance(me, dict) else {"error": f"the command guard answered {status}"}
                        return api_error(error, status)
                    if not isinstance(me, dict):
                        raise control.GuardUnavailable("the command guard answered an invalid account")
                    self.luntu.check_waiting(account, me.get("permissions"), me.get("blocked"))
                    if me.get("blocked"):
                        return api_error({"error": "this account is blocked"}, 403)
                    required = control.research_permission(request.method, request.path)
                    if not control.allowed(me.get("permissions"), required):
                        missing = "r.view" if required == "read" else required
                        return api_error({"error": f'This account lacks the permission "{missing}".'}, 403)
                    request["me"] = me
                response = await handler(request)
                if (request.get("actor") and not control.reads_only(request.method, request.path)
                        and response.status < 400):
                    await self.record_on_behalf(request, response)
            except ApiError as exc:
                return web.json_response({"error": str(exc), **exc.extra}, status=exc.status)
            except RunnerUnavailable as exc:
                return web.json_response({"error": str(exc)}, status=502)
            except control.GuardUnavailable as exc:
                return web.json_response({"error": str(exc)}, status=502)
            except web.HTTPException as exc:
                if request.path.startswith("/api/"):
                    return web.json_response({"error": exc.reason}, status=exc.status)
                raise
            finally:
                self.luntu.busy -= 1
                self.luntu.changing -= changes
        finally:
            control.actor_token.reset(token)
        response.headers["X-Content-Type-Options"] = "nosniff"
        if request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    async def record_on_behalf(self, request, response) -> None:
        """Activity names the account that changed another account's research and that owner (Issue 33). The change has
        happened, so a guard that cannot record it is logged, not answered."""
        item = request.match_info.get("id")
        if item is None and isinstance(response, web.Response) and response.content_type == "application/json":
            try:
                answer = json.loads(response.body) if isinstance(response.body, (bytes, str)) else None
            except ValueError:
                answer = None
            item = answer.get("id") if isinstance(answer, dict) and isinstance(answer.get("id"), str) else None
        try:
            status, _ = await self.command_guard.call("POST", "/research/on-behalf", account=request["actor"], body={
                "owner": request["account"], "action": f"{request.method} {request.path}"[:200],
            "item": item[:80] if item else None})
        except control.GuardUnavailable:
            status = 502
        if status >= 400:
            LOG.warning("the command guard did not record a change of %s's research by %s (%s)",
                        request["account"], request["actor"], status)
