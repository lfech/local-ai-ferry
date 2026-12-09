"""Install the Ferry login policy at the pinned Open WebUI authentication entry points."""

from pathlib import Path
import shutil
import sys


def patch(path, changes):
    source = path.read_text()
    for before, after in changes:
        if source.count(before) != 1:
            raise SystemExit(f"Unsupported Open WebUI authentication source in {path.name}: {before.strip()}")
        source = source.replace(before, after)
    compile(source, str(path), "exec")
    path.write_text(source)


def apply(utils):
    shutil.copyfile(Path(__file__).with_name("ferry_login.py"), utils / "ferry_login.py")
    shutil.copyfile(Path(__file__).with_name("inference_identity.py"), utils / "inference_identity.py")
    patch(utils.parent / "routers/ollama.py", [
        ("from open_webui.utils.headers import get_headers_and_cookies\n",
         "from open_webui.utils.headers import get_headers_and_cookies\n"
         "from open_webui.utils.inference_catalogue import DIRECT_MODELS, direct_listing, direct_request\n"
         "from open_webui.utils.inference_identity import ORIGIN as FERRY_INFERENCE_ORIGIN, forwarded_headers\n"),
        ("    \"\"\"Persist updated Ollama connection settings.\"\"\"\n",
         "    \"\"\"Persist updated Ollama connection settings.\"\"\"\n"
         "    if FERRY_INFERENCE_ORIGIN or DIRECT_MODELS is not None:\n"
         "        raise HTTPException(403, 'Ferry manages this Ollama connection.')\n"),
        ("headers, cookies = await get_headers_and_cookies(request, url, key, config, user=user)\n\n"
         "        async with session.get(\n            url,\n            headers=headers,\n            cookies=cookies,\n",
         "headers, cookies = await get_headers_and_cookies(request, url, key, config, user=user)\n"
         "        direct_request(url, 'GET')\n"
         "        headers, gateway = forwarded_headers(headers, url, 'GET', request, user)\n\n"
         "        async with session.get(\n            url,\n            headers=headers,\n"
         "            cookies=None if gateway else cookies,\n            allow_redirects=not gateway and DIRECT_MODELS is None,\n"),
        ("headers, cookies = await get_headers_and_cookies(request, url, key, api_config, metadata, user=user)\n\n"
         "        r = await session.request(\n            method,\n            url,\n            data=payload,\n"
         "            headers=headers,\n            cookies=cookies,\n",
         "headers, cookies = await get_headers_and_cookies(request, url, key, api_config, metadata, user=user)\n"
         "        try:\n            payload = direct_request(url, method, payload)\n"
         "        except ValueError as exc:\n            raise HTTPException(403, str(exc)) from exc\n"
         "        headers, gateway = forwarded_headers(headers, url, method, request, user)\n\n"
         "        r = await session.request(\n            method,\n            url,\n            data=payload,\n"
         "            headers=headers,\n            cookies=None if gateway else cookies,\n"
         "            allow_redirects=not gateway and DIRECT_MODELS is None,\n"),
        ("        ) as r:\n            return await r.json(loads=JSONCodec.loads)\n",
         "        ) as r:\n            return direct_listing(url, await r.json(loads=JSONCodec.loads))\n"),
        ("                return await r.json(loads=JSONCodec.loads)\n            except Exception:\n",
         "                return direct_listing(url, await r.json(loads=JSONCodec.loads))\n            except Exception:\n"),
        ("    \"\"\"Download a GGUF model from HuggingFace or GitHub and register it with Ollama.\"\"\"\n",
         "    \"\"\"Download a GGUF model from HuggingFace or GitHub and register it with Ollama.\"\"\"\n"
         "    if DIRECT_MODELS is not None:\n        raise HTTPException(403, 'Manage Ollama models with loaf commands.')\n"),
        ("    \"\"\"Upload a local model file, push it as a blob, and create the model in Ollama.\"\"\"\n",
         "    \"\"\"Upload a local model file, push it as a blob, and create the model in Ollama.\"\"\"\n"
         "    if DIRECT_MODELS is not None:\n        raise HTTPException(403, 'Manage Ollama models with loaf commands.')\n"),
    ])
    # Bind the native model grants to each request to the vLLM router.
    patch(utils.parent / "routers/openai.py", [
        ("from open_webui.utils.headers import bearer_auth_header, get_headers_and_cookies, include_user_info_headers\n",
         "from open_webui.utils.headers import bearer_auth_header, get_headers_and_cookies, include_user_info_headers\n"
         "from open_webui.utils.inference_identity import vllm_forwarded_headers, vllm_routing_models\n"),
        ("    return await send_get_request(request, f'{url}/models', key, user=user, config=config)\n",
         "    response = await send_get_request(request, f'{url}/models', key, user=user, config=config)\n"
         "    return vllm_routing_models(url, response)\n"),
        ("                    async with session.get(\n                        f'{url}/models',\n"
         "                        headers=headers,\n                        cookies=cookies,\n",
         "                    listing_url = f'{url}/models'\n"
         "                    headers, gateway = await vllm_forwarded_headers(\n"
         "                        headers, listing_url, 'GET', request, user, api_config, get_filtered_models)\n"
         "                    async with session.get(\n                        listing_url,\n"
         "                        headers=headers,\n                        cookies=None if gateway else cookies,\n"
         "                        allow_redirects=not gateway,\n"),
        ("            async with session.get(\n                url,\n                headers=headers,\n"
         "                cookies=cookies,\n                ssl=AIOHTTP_CLIENT_SESSION_SSL,\n            ) as response:\n"
         "                return await response.json(loads=JSONCodec.loads)\n",
         "            headers, gateway = await vllm_forwarded_headers(\n"
         "                headers, url, 'GET', request, user, config, get_filtered_models)\n"
         "            async with session.get(\n                url,\n                headers=headers,\n"
         "                cookies=None if gateway else cookies,\n                allow_redirects=not gateway,\n"
         "                ssl=AIOHTTP_CLIENT_SESSION_SSL,\n            ) as response:\n"
         "                return await response.json(loads=JSONCodec.loads)\n"),
        ("        r = await session.request(\n            method='POST',\n            url=request_url,\n"
         "            data=payload,\n            headers=headers,\n            cookies=cookies,\n",
         "        headers, gateway = await vllm_forwarded_headers(\n"
         "            headers, request_url, 'POST', request, user, api_config, get_filtered_models, payload)\n"
         "        r = await session.request(\n            method='POST',\n            url=request_url,\n"
         "            data=payload,\n            headers=headers,\n            cookies=None if gateway else cookies,\n"
         "            allow_redirects=not gateway,\n"),
    ])
    patch(utils / "oauth.py", [
        ("from datetime import datetime, timedelta\n",
         "from datetime import datetime, timedelta\nfrom open_webui.utils import ferry_login\n"),
        ("    async def get_user_role(self, user, user_data, *, token_claims: dict | None = None):\n",
         "    async def get_user_role(self, user, user_data, *, token_claims: dict | None = None):\n"
         "        if ferry_login.ISSUER:\n"
         "            role = ferry_login.webui_role(user_data)\n"
         "            if role is None:\n"
         "                raise HTTPException(403, 'The Ferry user grant is required.')\n"
         "            return role\n"),
        ("                    if await Users.get_num_users(db=db) == 1:\n",
         "                    if not ferry_login.ISSUER and await Users.get_num_users(db=db) == 1:\n"),
    ])
    patch(utils / "auth.py", [
        ("from datetime import datetime, timedelta\n",
         "from datetime import datetime, timedelta\nfrom open_webui.utils import ferry_login\n"),
        ("    auth = await get_auth(decoded.get('id', ''))\n",
         "    if ferry_login.ISSUER:\n"
         "        from open_webui.models.oauth_sessions import OAuthSessions\n\n"
         "        user = await Users.get_user_by_id(decoded.get('id', ''))\n"
         "        if user is None or not ferry_login.valid_session(decoded, user.role):\n"
         "            return False\n"
         "        session = await OAuthSessions.get_session_by_id_and_user_id(decoded['loaf_oauth_session'], user.id)\n"
         "        subject = (user.oauth or {}).get('oidc', {}).get('sub')\n"
         "        if not await ferry_login.has_current_role(session, subject, user.role):\n"
         "            return False\n"
         "    auth = await get_auth(decoded.get('id', ''))\n"),
        ("async def get_current_user_by_api_key(request, api_key: str):\n",
         "async def get_current_user_by_api_key(request, api_key: str):\n"
         "    if ferry_login.ISSUER:\n"
         "        raise HTTPException(403, 'Use Ferry sign-in to access Open WebUI.')\n"),
        ("        request, user, db, response, set_cookie=set_cookie, source=source, auth=current\n",
         "        request, user, db, response, set_cookie=set_cookie, source=source, auth=current,\n"
         "        oauth_session_id=oauth_session_id,\n"),
        ("    auth_time=None,\n):\n    \"\"\"Issue a completed human session",
         "    auth_time=None,\n    oauth_session_id=None,\n):\n    \"\"\"Issue a completed human session"),
        ("    current = await get_auth(user.id)\n    if current.session_stamp != auth.session_stamp:\n",
         "    if ferry_login.ISSUER and (source != 'oauth' or not oauth_session_id):\n"
         "        raise HTTPException(403, 'Use Ferry sign-in to access Open WebUI.')\n"
         "    current = await get_auth(user.id)\n    if current.session_stamp != auth.session_stamp:\n"),
        ("    expires_delta = parse_duration(await Config.get('auth.jwt_expiry'))\n",
         "    expires_delta = (timedelta(seconds=ferry_login.SESSION_SECONDS) if ferry_login.ISSUER\n"
         "                     else parse_duration(await Config.get('auth.jwt_expiry')))\n"),
        ("            'auth_method': source,\n",
         "            'auth_method': source,\n"
         "            **({'loaf_issuer': ferry_login.ISSUER, 'loaf_webui_role': user.role,\n"
         "                'loaf_oauth_session': oauth_session_id}\n"
         "               if ferry_login.ISSUER else {}),\n"),
    ])
    patch(utils.parent / "routers/mfa.py", [
        ("        auth_time=challenge.auth_time,\n",
         "        auth_time=challenge.auth_time,\n        oauth_session_id=challenge.oauth_session_id,\n"),
    ])


if __name__ == "__main__":
    apply(Path(sys.argv[1]))
