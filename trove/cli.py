"""Small operational CLI: `trove serve`, `trove scan`, `trove create-user`."""

from __future__ import annotations

import argparse
import asyncio
import getpass
import sys


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="trove")
    sub = parser.add_subparsers(dest="command", required=True)

    serve = sub.add_parser("serve", help="Run the HTTP server")
    serve.add_argument("--host", default="0.0.0.0")  # noqa: S104 - containers bind all
    serve.add_argument("--port", type=int, default=8080)

    sub.add_parser("scan", help="Scan every enabled library and exit")

    sub.add_parser("keygen", help="Print a new credential encryption key")
    sub.add_parser(
        "rotate-credentials",
        help="Re-encrypt every stored credential with the first key in TROVE_ENCRYPTION_KEYS",
    )

    create = sub.add_parser("create-user", help="Create an account")
    create.add_argument("username")
    create.add_argument("--email")
    create.add_argument("--admin", action="store_true")

    reset = sub.add_parser(
        "reset-password", help="Set a new password for an account (e.g. a locked-out admin)"
    )
    reset.add_argument("username")
    reset.add_argument("--make-admin", action="store_true", help="Also make the account an admin")

    args = parser.parse_args(argv)

    if args.command == "serve":
        import uvicorn

        uvicorn.run("trove.main:app", host=args.host, port=args.port, log_config=None)
        return 0
    if args.command == "scan":
        return asyncio.run(_scan())
    if args.command == "keygen":
        from trove.crypto import generate_key

        print(generate_key())
        return 0
    if args.command == "rotate-credentials":
        return asyncio.run(_rotate_credentials())
    if args.command == "create-user":
        password = getpass.getpass("Password: ")
        if password != getpass.getpass("Confirm: "):
            print("Passwords do not match", file=sys.stderr)
            return 1
        return asyncio.run(_create_user(args.username, password, args.email, args.admin))
    if args.command == "reset-password":
        password = getpass.getpass("New password: ")
        if password != getpass.getpass("Confirm: "):
            print("Passwords do not match", file=sys.stderr)
            return 1
        if len(password) < 8:
            print("Use at least 8 characters", file=sys.stderr)
            return 1
        return asyncio.run(_reset_password(args.username, password, args.make_admin))
    return 1


async def _scan() -> int:
    from trove.api.v1.libraries import scan_all_enabled

    await scan_all_enabled()
    return 0


async def _rotate_credentials() -> int:
    """Re-encrypt every stored credential under the current primary key.

    Works at the SQL level rather than through the ORM on purpose: loading a row
    decrypts it leniently (a bad key yields None so the app stays usable), which
    is the wrong behaviour for a rotation tool. Here we want to see, and report,
    exactly which values could not be read.

    Safe to run repeatedly, and safe to run while the old key is still listed.
    """
    from sqlalchemy import text

    from trove.config import get_settings
    from trove.crypto import CredentialDecryptionError, decrypt, encrypt
    from trove.db import session_scope

    if not get_settings().encryption_key_list:
        print(
            "No TROVE_ENCRYPTION_KEYS set — Trove is using the key file in the "
            "data directory, so there is nothing to rotate to.\n"
            "To move to managed keys: generate one with `trove keygen`, set "
            "TROVE_ENCRYPTION_KEYS=<new>,<contents of the key file>, restart, "
            "then run this again.",
            file=sys.stderr,
        )
        return 1

    targets = (
        ("provider_connections", "credentials"),
        ("user_integrations", "access_token"),
    )
    rotated = skipped = failed = 0

    async with session_scope() as session:
        for table, column in targets:
            rows = (
                await session.execute(text(f"SELECT id, {column} FROM {table}"))
            ).all()
            for row_id, raw in rows:
                if not raw:
                    continue
                try:
                    plain = decrypt(raw)
                except CredentialDecryptionError:
                    failed += 1
                    print(f"  {table}#{row_id}: cannot decrypt", file=sys.stderr)
                    continue
                fresh = encrypt(plain)
                if fresh == raw:  # only possible for legacy plaintext
                    skipped += 1
                    continue
                await session.execute(
                    text(f"UPDATE {table} SET {column} = :v WHERE id = :i"),
                    {"v": fresh, "i": row_id},
                )
                rotated += 1

    print(f"Re-encrypted {rotated} credential(s)." + (f" Skipped {skipped}." if skipped else ""))
    if failed:
        print(
            f"{failed} could not be decrypted with any configured key. Add the "
            "previous key to TROVE_ENCRYPTION_KEYS and run this again, or "
            "reconnect those integrations.",
            file=sys.stderr,
        )
        return 1
    return 0


async def _create_user(username: str, password: str, email: str | None, admin: bool) -> int:
    from sqlalchemy import func, select

    from trove.db import session_scope
    from trove.models import User
    from trove.security import hash_password

    async with session_scope() as session:
        existing = await session.scalar(
            select(User).where(func.lower(User.username) == username.lower())
        )
        if existing is not None:
            print(f"User {username!r} already exists", file=sys.stderr)
            return 1
        session.add(
            User(
                username=username,
                email=email,
                display_name=username,
                password_hash=hash_password(password),
                is_admin=admin,
            )
        )
    print(f"Created {'admin' if admin else 'user'} {username!r}")
    return 0


async def _reset_password(username: str, password: str, make_admin: bool) -> int:
    from sqlalchemy import func, select

    from trove.db import session_scope
    from trove.models import User
    from trove.security import hash_password

    async with session_scope() as session:
        user = await session.scalar(
            select(User).where(func.lower(User.username) == username.lower())
        )
        if user is None:
            names = (await session.execute(select(User.username))).scalars().all()
            print(
                f"No user {username!r}. Existing users: {', '.join(names) or 'none'}",
                file=sys.stderr,
            )
            return 1
        user.password_hash = hash_password(password)
        user.is_active = True
        if make_admin:
            user.is_admin = True
    print(f"Password reset for {username!r}" + (" (now an admin)" if make_admin else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
