"""The secret that SIGNS login tokens, kept apart from the machine API key.

⚠ Until review 2026-11-14 (L2) one value did both jobs: `fastapi.key` signed every
JWT AND was the `X-API-Key` the normalizer sends to /import-csv. So anything holding
the machine key (the normalizer box, its .env) could mint itself an admin token.

Now the signer is `FASTAPI_JWT_SECRET` (env) or `fastapi.jwt_secret` (env.yaml). Unset,
it FALLS BACK to `fastapi.key`, so an api deployed before the secret is set keeps
working; main.py's startup check then reports the shared secret on every boot until
`scripts/rotate-jwt-secret.sh --apply` sets it (and re-mints the app's FAPI_KEY).
The machine key is still `fastapi.key`, compared only through `modules/apikey`.
"""
import os


def secret(fastapi_cfg) -> str:
    cfg = fastapi_cfg or {}
    return (os.getenv("FASTAPI_JWT_SECRET") or cfg.get("jwt_secret") or cfg.get("key") or "").strip()


def is_split(fastapi_cfg) -> bool:
    """True when login tokens are signed with something other than the machine key."""
    cfg = fastapi_cfg or {}
    s = secret(cfg)
    return bool(s) and s != (cfg.get("key") or "").strip()
