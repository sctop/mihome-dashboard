from __future__ import annotations

import argparse
import asyncio
import getpass
import sys


from app.core.security import hash_password
from app.db.models import AppSetting, utcnow
from app.db.session import AsyncSessionLocal


async def _reset_password(new_password: str | None) -> None:
    if not new_password:
        pw1 = getpass.getpass("Enter new admin password (min 8 chars): ")
        pw2 = getpass.getpass("Confirm new admin password: ")
        if pw1 != pw2:
            print("Error: passwords do not match.", file=sys.stderr)
            sys.exit(1)
        new_password = pw1

    if len(new_password) < 8:
        print("Error: password must be at least 8 characters.", file=sys.stderr)
        sys.exit(1)

    async with AsyncSessionLocal() as session:
        setting = await session.get(AppSetting, "admin_auth")
        version = 1
        if setting and isinstance(setting.value_json, dict):
            version = int(setting.value_json.get("token_version", 1)) + 1
            setting.value_json = {
                "password_hash": hash_password(new_password),
                "setup_completed": True,
                "token_version": version,
                "updated_at": utcnow().isoformat(),
            }
        else:
            session.add(
                AppSetting(
                    key="admin_auth",
                    value_json={
                        "password_hash": hash_password(new_password),
                        "setup_completed": True,
                        "token_version": version,
                        "updated_at": utcnow().isoformat(),
                    },
                )
            )
        await session.commit()
    print("Admin password updated successfully. All previous sessions have been invalidated.")


def main() -> None:
    parser = argparse.ArgumentParser(description="MiHome Dashboard CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    reset_p = sub.add_parser("reset-password", help="Reset WebUI admin password")
    reset_p.add_argument("--password", default=None, help="New password (omit to prompt securely)")

    args = parser.parse_args()
    if args.command == "reset-password":
        asyncio.run(_reset_password(args.password))


if __name__ == "__main__":
    main()
