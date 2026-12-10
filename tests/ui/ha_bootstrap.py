"""Onboard a fresh Home Assistant over HTTP and mint a browser session.

Everything happens against a throw-away container: the owner account and its
tokens exist only for the lifetime of the test run and are never written to
disk, logged or committed.
"""

from __future__ import annotations

import json
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass


@dataclass(frozen=True)
class Session:
    """Credentials of the throw-away owner, kept in memory only."""

    base_url: str
    client_id: str
    access_token: str
    refresh_token: str
    expires_in: int

    def frontend_tokens(self) -> str:
        """Return the ``hassTokens`` value the Home Assistant frontend reads."""

        return json.dumps(
            {
                "access_token": self.access_token,
                "token_type": "Bearer",
                "expires_in": self.expires_in,
                "hassUrl": self.base_url,
                "clientId": self.client_id,
                "expires": int(time.time() * 1000) + self.expires_in * 1000,
                "refresh_token": self.refresh_token,
            }
        )


def _request(
    url: str,
    *,
    method: str = "GET",
    payload: dict | None = None,
    token: str | None = None,
    form: dict | None = None,
    timeout: float = 10,
) -> tuple[int, object]:
    headers = {}
    data = None
    if payload is not None:
        data = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    if form is not None:
        data = urllib.parse.urlencode(form).encode()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read()
            return response.status, json.loads(body) if body else None
    except urllib.error.HTTPError as err:
        return err.code, None


def wait_until_ready(base_url: str, timeout: float = 240) -> None:
    """Block until the onboarding API answers (Home Assistant is serving)."""

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            status, _ = _request(f"{base_url}/api/onboarding", timeout=3)
        except (OSError, urllib.error.URLError, json.JSONDecodeError):
            status = 0
        if status == 200:
            return
        time.sleep(1)
    raise TimeoutError(f"Home Assistant at {base_url} was not ready after {timeout:.0f}s")


def onboard(base_url: str, language: str = "en") -> Session:
    """Create the owner, finish onboarding and return an in-memory session."""

    wait_until_ready(base_url)
    client_id = f"{base_url}/"
    password = secrets.token_urlsafe(24)
    status, body = _request(
        f"{base_url}/api/onboarding/users",
        method="POST",
        payload={
            "client_id": client_id,
            "name": "VentWise UI",
            "username": "ventwise-ui",
            "password": password,
            "language": language,
        },
    )
    if status != 200 or not isinstance(body, dict):
        raise RuntimeError(f"onboarding user creation failed with HTTP {status}")
    status, tokens = _request(
        f"{base_url}/auth/token",
        method="POST",
        form={
            "grant_type": "authorization_code",
            "code": body["auth_code"],
            "client_id": client_id,
        },
    )
    if status != 200 or not isinstance(tokens, dict):
        raise RuntimeError(f"token exchange failed with HTTP {status}")
    access = tokens["access_token"]
    for step in ("core_config", "analytics"):
        status, _ = _request(
            f"{base_url}/api/onboarding/{step}", method="POST", payload={}, token=access
        )
        if status not in (200, 403):  # 403: the step was already completed
            raise RuntimeError(f"onboarding step {step} failed with HTTP {status}")
    _request(
        f"{base_url}/api/onboarding/integration",
        method="POST",
        payload={"client_id": client_id, "redirect_uri": client_id},
        token=access,
    )
    return Session(
        base_url=base_url,
        client_id=client_id,
        access_token=access,
        refresh_token=tokens["refresh_token"],
        expires_in=int(tokens.get("expires_in", 1800)),
    )
