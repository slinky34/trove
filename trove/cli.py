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

    create = sub.add_parser("create-user", help="Create an account")
    create.add_argument("username")
    create.add_argument("--email")
    create.add_argument("--admin", action="store_true")

    args = parser.parse_args(argv)

    if args.command == "serve":
        import uvicorn

        uvicorn.run("trove.main:app", host=args.host, port=args.port, log_config=None)
        return 0
    if args.command == "scan":
        return asyncio.run(_scan())
    if args.command == "create-user":
        password = getpass.getpass("Password: ")
        if password != getpass.getpass("Confirm: "):
            print("Passwords do not match", file=sys.stderr)
            return 1
        return asyncio.run(_create_user(args.username, password, args.email, args.admin))
    return 1


async def _scan() -> int:
    from trove.api.v1.libraries import scan_all_enabled

    await scan_all_enabled()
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


if __name__ == "__main__":
    raise SystemExit(main())
