#!/usr/bin/env python3
import base64
import os
import sys
import time

import requests
from nacl.public import PublicKey, SealedBox
try:
    from canva_token_handoff import seal_access_tokens
except ModuleNotFoundError:  # Support imports from the repository root in unit tests.
    from scripts.canva_token_handoff import seal_access_tokens


def req(name):
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"Missing {name}")
    return value


def github_headers(token):
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def get_github_public_key(repo, headers):
    response = requests.get(
        f"https://api.github.com/repos/{repo}/actions/secrets/public-key",
        headers=headers,
        timeout=60,
    )
    if not response.ok:
        if response.status_code in (401, 403):
            raise RuntimeError(
                f"GitHub public-key lookup failed ({response.status_code}). "
                "REPO_SECRETS_TOKEN is invalid/expired or lacks access to this repository's "
                "Actions secrets. Replace it with a fine-grained GitHub token scoped to "
                "rahul4128/long-video with repository Secrets: read and write permission. "
                "This check runs BEFORE Canva's single-use refresh token is consumed, so "
                "the stored CANVA_REFRESH_TOKEN remains safe to retry after the GitHub token is fixed."
            )
        raise RuntimeError(
            f"GitHub public-key lookup failed ({response.status_code}): "
            f"{response.text[:1000]}"
        )

    payload = response.json()
    encoded_key = payload.get("key", "")
    key_id = payload.get("key_id", "")
    if not encoded_key or not key_id:
        raise RuntimeError("GitHub public-key response is missing key or key_id.")

    try:
        raw_key = base64.b64decode(encoded_key, validate=True)
    except Exception as exc:
        raise RuntimeError("GitHub public key is not valid base64.") from exc

    if len(raw_key) != 32:
        raise RuntimeError(
            f"GitHub public key decoded to {len(raw_key)} bytes; expected exactly 32."
        )

    return raw_key, key_id


class RefreshTokenPersistenceError(RuntimeError):
    """Canva rotated a token but GitHub could not safely store the replacement."""


def save_refresh_token(repo, github_token, new_refresh, secret_name):
    headers = github_headers(github_token)
    last_error = None

    # The Canva refresh token is single-use. Once Canva returns a new token,
    # never call Canva again while retrying the GitHub secret update.
    for attempt in range(1, 4):
        try:
            raw_key, key_id = get_github_public_key(repo, headers)
            encrypted = SealedBox(PublicKey(raw_key)).encrypt(new_refresh.encode())
            encrypted_value = base64.b64encode(encrypted).decode()

            response = requests.put(
                f"https://api.github.com/repos/{repo}/actions/secrets/{secret_name}",
                headers=headers,
                json={
                    "encrypted_value": encrypted_value,
                    "key_id": key_id,
                },
                timeout=60,
            )

            if response.ok:
                return

            last_error = (
                f"GitHub secret update failed ({response.status_code}): "
                f"{response.text[:1000]}"
            )
        except Exception as exc:
            last_error = str(exc)

        if attempt < 3:
            time.sleep(2 * attempt)

    raise RefreshTokenPersistenceError(last_error or "GitHub secret update failed.")


def _refresh_account(number, github_token, repo):
    suffix = "" if number == 1 else "_2"
    client_id_name = f"CANVA_CLIENT_ID{suffix}"
    client_secret_name = f"CANVA_CLIENT_SECRET{suffix}"
    refresh_name = f"CANVA_REFRESH_TOKEN{suffix}"
    client_id = os.environ.get(client_id_name, "").strip()
    client_secret = os.environ.get(client_secret_name, "").strip()
    refresh_token = os.environ.get(refresh_name, "").strip()

    if not any((client_id, client_secret, refresh_token)):
        print(f"Canva account {number}: not configured; skipping.")
        return None
    if not all((client_id, client_secret, refresh_token)):
        print(f"Canva account {number}: incomplete credentials; skipping.")
        return None

    response = requests.post(
        "https://api.canva.com/rest/v1/oauth/token",
        auth=(client_id, client_secret),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        data={"grant_type": "refresh_token", "refresh_token": refresh_token},
        timeout=60,
    )
    if not response.ok:
        if response.status_code == 400:
            try:
                error = response.json()
            except ValueError:
                error = {}
            if error.get("error") == "invalid_grant":
                description = error.get("error_description", "Invalid refresh token")
                raise RuntimeError(
                    f"{refresh_name} was rejected with invalid_grant: {description}. "
                    f"Re-authorize Canva account {number} with its matching client "
                    "credentials and replace that account's refresh-token secret."
                )
        raise RuntimeError(
            f"Canva account {number} refresh failed ({response.status_code}): "
            f"{response.text[:700]}"
        )

    data = response.json()
    access = data.get("access_token")
    new_refresh = data.get("refresh_token")
    if not access or not new_refresh:
        raise RefreshTokenPersistenceError(
            f"Canva account {number} did not return both access and refresh tokens "
            "after refresh; the new refresh-token state cannot be safely persisted."
        )

    print(f"::add-mask::{access}")
    print(f"Canva account {number}: refresh succeeded; saving its rotated refresh token.")
    # If this writeback fails, abort immediately: Canva has consumed the old
    # refresh token, so trying to continue would conceal a broken credential.
    save_refresh_token(repo, github_token, new_refresh, refresh_name)
    return access


def main():
    github_token = req("REPO_SECRETS_TOKEN")
    repo = req("GITHUB_REPOSITORY")

    # Validate GitHub encryption before consuming either single-use Canva token.
    get_github_public_key(repo, github_headers(github_token))

    access_tokens = {}
    account_errors = []
    for number, env_name in ((1, "CANVA_ACCESS_TOKEN"), (2, "CANVA_ACCESS_TOKEN_2")):
        try:
            access = _refresh_account(number, github_token, repo)
            if access:
                access_tokens[env_name] = access
        except RefreshTokenPersistenceError:
            raise
        except Exception as exc:
            # Account 1 is preferred, but an independent account can take over.
            account_errors.append(f"account {number}: {exc}")
            print(f"::warning::Canva account {number} unavailable: {exc}")

    if not access_tokens:
        details = "; ".join(account_errors) or "No Canva account credentials configured."
        raise RuntimeError(f"No Canva account could be authenticated. {details}")

    handoff = os.environ.get("CANVA_TOKEN_TRANSFER_FILE", "").strip()
    if handoff:
        # Only short-lived access tokens are encrypted into this run's artifact.
        seal_access_tokens(access_tokens, handoff, secret=github_token)

    with open(os.environ["GITHUB_ENV"], "a", encoding="utf-8") as env_file:
        for name, access in access_tokens.items():
            print(f"::add-mask::{access}")
            env_file.write(f"{name}={access}\n")

    print(
        "Canva authentication completed. "
        f"{len(access_tokens)} account(s) ready; refresh tokens saved to matching secrets."
    )


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
