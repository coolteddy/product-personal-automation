"""Obtain Tesla user tokens and save them privately for local or OCI setup."""

import argparse
import json
import os
import re
import secrets
import webbrowser
from datetime import UTC, datetime, timedelta
from getpass import getpass
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request, urlopen

REDIRECT = "http://localhost:8765/callback"
AUDIENCE = "https://fleet-api.prd.eu.vn.cloud.tesla.com"
TOKEN_URL = "https://fleet-auth.prd.vn.cloud.tesla.com/oauth2/v3/token"
SCOPES = "openid offline_access vehicle_device_data vehicle_location"


class AuthorizationError(Exception):
    """Report a safe authorisation error without exposing credentials."""


def callback_code(callback: str, state: str) -> str:
    """Validate the redirect and random state before accepting its code."""
    parsed = urlsplit(callback)
    if (parsed.scheme, parsed.netloc, parsed.path) != ("http", "localhost:8765", "/callback"):
        raise AuthorizationError("Callback does not match the registered localhost address.")
    params = parse_qs(parsed.query)
    if params.get("state") != [state] or len(params.get("code", [])) != 1:
        raise AuthorizationError("Callback does not contain a valid code for this attempt.")
    return params["code"][0]


def exchange_code(client_id: str, secret: str, code: str) -> dict:
    """Exchange a user-approved code without printing requests or response bodies."""
    data = urlencode({
        "grant_type": "authorization_code", "client_id": client_id,
        "client_secret": secret, "code": code,
        "audience": AUDIENCE, "redirect_uri": REDIRECT,
    }).encode()
    request = Request(TOKEN_URL, data=data,
                      headers={"Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urlopen(request, timeout=15) as response:
            result = json.load(response)
    except (OSError, ValueError):
        raise AuthorizationError("Tesla token exchange failed; credentials were not saved.") from None
    if not isinstance(result, dict):
        raise AuthorizationError("Tesla returned an invalid token response.")
    return result


def credential_values(client_id: str, vin: str, response: dict, now: datetime) -> dict[str, str]:
    """Validate both tokens and calculate expiry from Tesla's expires_in value."""
    if not re.fullmatch(r"[A-Za-z0-9_-]+", client_id):
        raise AuthorizationError("A valid Tesla Client ID is required.")
    if not re.fullmatch(r"[A-HJ-NPR-Z0-9]{17}", vin):
        raise AuthorizationError("A valid Tesla VIN is required.")
    values = {"TESLA_CLIENT_ID": client_id, "TESLA_VIN": vin}
    for key, field in (("TESLA_ACCESS_TOKEN", "access_token"),
                       ("TESLA_REFRESH_TOKEN", "refresh_token")):
        token = response.get(field)
        if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9._~+/=-]+", token):
            raise AuthorizationError("Tesla must return both tokens; authorise with offline_access.")
        values[key] = token
    lifetime = response.get("expires_in")
    if type(lifetime) is not int or lifetime <= 0:
        raise AuthorizationError("Tesla returned an invalid token lifetime.")
    try:
        expires = now + timedelta(seconds=lifetime)
    except OverflowError:
        raise AuthorizationError("Tesla returned an invalid token lifetime.") from None
    values["TESLA_TOKEN_EXPIRES_AT"] = expires.astimezone(UTC).isoformat()
    return values


def save_env(path: Path, values: dict[str, str]) -> None:
    """Atomically replace Tesla settings in an existing env file with mode 0600."""
    if path.is_symlink() or not path.is_file():
        raise AuthorizationError("Choose an existing regular .env file.")
    temporary = None
    try:
        lines = path.read_text().splitlines()
        lines = [line for line in lines if line.partition("=")[0].strip() not in values]
        lines.extend(f"{key}={value}" for key, value in values.items())
        with NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as draft:
            temporary = Path(draft.name)
            draft.write("\n".join(lines) + "\n")
            draft.flush()
            os.fsync(draft.fileno())
        temporary.replace(path)
    except OSError:
        raise AuthorizationError("Could not update the env file.") from None
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


def main() -> None:
    """Run browser consent and save credentials without requesting vehicle data."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save-env", type=Path, required=True,
                        help="Existing private env file to update.")
    args = parser.parse_args()
    if args.save_env.is_symlink() or not args.save_env.is_file():
        raise AuthorizationError("Choose an existing regular .env file.")
    client_id = input("Tesla Client ID: ").strip()
    secret = getpass("Tesla Client Secret: ").strip()
    vin = input("Tesla VIN: ").strip().upper()
    if not secret or not re.fullmatch(r"[A-Za-z0-9_-]+", client_id):
        raise AuthorizationError("A Client ID and Client Secret are required.")
    if not re.fullmatch(r"[A-HJ-NPR-Z0-9]{17}", vin):
        raise AuthorizationError("A valid Tesla VIN is required.")
    state = secrets.token_urlsafe(32)
    query = urlencode({
        "client_id": client_id, "redirect_uri": REDIRECT, "response_type": "code",
        "scope": SCOPES, "state": state,
        "require_requested_scopes": "true", "prompt_missing_scopes": "true",
    })
    url = "https://auth.tesla.com/oauth2/v3/authorize?" + query
    print("Approve Vehicle Information and Vehicle Location in your browser.")
    if not webbrowser.open(url):
        print(url)
    print("The localhost page may show a connection error. Copy its full URL.")
    callback = getpass("Paste the localhost callback URL: ").strip()
    code = callback_code(callback, state)
    # Start the expiry clock before the request, so network time is not added.
    now = datetime.now(UTC)
    response = exchange_code(client_id, secret, code)
    values = credential_values(client_id, vin, response, now)
    save_env(args.save_env, values)
    print("Saved Tesla credentials privately. No vehicle request was sent.")
    print("Access token expires (UTC):", values["TESLA_TOKEN_EXPIRES_AT"])
    print("Use an app release with automatic refresh support to renew these tokens during monitoring.")


if __name__ == "__main__":
    try:
        main()
    except AuthorizationError as error:
        raise SystemExit(str(error)) from None
    except (EOFError, KeyboardInterrupt):
        raise SystemExit("Authorisation cancelled.") from None
