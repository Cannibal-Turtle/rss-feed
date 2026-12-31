"""Shared orchestration for optional host token renewal adapters.

Adapters acquire and validate their own credentials and return the secret value.
Only the shared manager updates repository secrets, process environment and alerts.
Register optional token_expiry(value) and renew_token() hooks in the host utilities.
"""
import os
import subprocess
import time

import requests

_attempted = set()


def renew_registered_secret(host, secret_name, acquire, expiry):
    """Return the new expiry on success; otherwise leave the manual warning path intact."""
    key = (host, secret_name)
    if key in _attempted:
        return None
    _attempted.add(key)

    pat, repo = (os.getenv(k) for k in ("PAT_GITHUB", "GITHUB_REPOSITORY"))
    if not all((secret_name, pat, repo)):
        print("[renewal] Missing configuration; manual warning retained")
        return None

    try:
        # Read access to this endpoint alone does not prove secret-write permission.
        headers = {"Authorization": "Bearer " + pat, "Accept": "application/vnd.github+json"}
        requests.get(
            f"https://api.github.com/repos/{repo}/actions/secrets/public-key",
            headers=headers, timeout=20,
        ).raise_for_status()
        old_exp = expiry(os.getenv(secret_name, "")) or 0
        value = acquire()
        exp = expiry(value)
        if not exp or exp <= max(int(time.time()) + 86400, old_exp):
            raise ValueError("replacement expiry insufficient")

        if os.getenv("GITHUB_ACTIONS") == "true":
            print("::add-mask::" + value, flush=True)
        # Send the secret on stdin, never on the command line or in logs.
        env = dict(os.environ, GH_TOKEN=pat)
        result = subprocess.run(
            ["gh", "secret", "set", secret_name, "--repo", repo],
            input=value, text=True, env=env, capture_output=True, timeout=30,
        )
        if result.returncode:
            raise ValueError("secret update failed")
        os.environ[secret_name] = value
    except Exception:
        print("[renewal] Failed; existing warning retained (no credentials logged)")
        return None

    try:
        requests.post(
            f"https://api.github.com/repos/{repo}/dispatches",
            headers=headers, json={
                "event_type": "token-renewed",
                "client_payload": {
                    "host": host, "token_secret_name": secret_name, "exp": exp,
                },
            }, timeout=15,
        ).raise_for_status()
    except Exception:
        print("[renewal] Secret updated, but success notification dispatch failed")
    return exp
