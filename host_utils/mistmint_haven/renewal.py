"""Mistmint-specific authentication adapter for the shared token renewal manager."""
import os
import base64
import json
from http.cookies import SimpleCookie

import requests

from novel_mappings import HOSTING_SITE_DATA
from host_utils.token_renewal import renew_registered_secret

BASE = "https://api.mistminthaven.com"
HOST = "Mistmint Haven"

def expiry(value):
    try:
        if "mistmint_token=" in value:
            c = SimpleCookie(); c.load(value)
            value = c["mistmint_token"].value
        part = value.split(".")[1]
        return int(json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))["exp"])
    except Exception:
        return None

def _acquire_cookie():
    email, pw = (os.getenv(k) for k in ("MISTMINT_EMAIL", "MISTMINT_PW"))
    if not email or not pw:
        raise ValueError("missing login configuration")
    with requests.Session() as s:
        s.headers.update({"Origin": "https://www.mistminthaven.com", "Referer": "https://www.mistminthaven.com/"})
        response = s.post(BASE + "/auth/login", json={"email": email, "password": pw}, timeout=20, allow_redirects=False)
        if response.status_code != 200:
            raise ValueError("login rejected")
        token = s.cookies.get("mistmint_token")
        if not token:
            raise ValueError("no cookie")
        # Verify access to the existing translator-only endpoint, not merely /auth/me HTTP 200.
        me = s.get(BASE + "/auth/me", timeout=20, allow_redirects=False)
        probe = s.get(BASE + "/api/comments/trans/all-comments", timeout=20, allow_redirects=False)
        if me.status_code != 200 or probe.status_code != 200:
            raise ValueError("validation failed")
        identity = me.json()
        if not isinstance(identity, dict) or email.casefold() not in json.dumps(identity).casefold():
            raise ValueError("identity not verified")
        data = probe.json()
        if not isinstance(data, (dict, list)) or (isinstance(data, dict) and (data.get("error") or data.get("success") is False)):
            raise ValueError("translator validation failed")
        token = s.cookies.get("mistmint_token")
    if not token:
        raise ValueError("no validated cookie")
    return "mistmint_token=" + token


def renew():
    secret_name = str(HOSTING_SITE_DATA.get(HOST, {}).get("token_secret") or "").strip()
    return renew_registered_secret(HOST, secret_name, _acquire_cookie, expiry)
