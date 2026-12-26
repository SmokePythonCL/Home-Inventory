"""Server-side maintenance: python -m app.cli disable-2fa <usuario>"""

import argparse
import sys

from app.auth import end_sessions
from app.database import get_connection, init_db
from app.services import totp


def disable_2fa(username: str) -> int:
    init_db()
    db = get_connection()
    try:
        row = db.execute("SELECT id FROM users WHERE lower(username) = lower(?)", (username.strip(),)).fetchone()
        if not row:
            print(f"No existe el usuario «{username}»", file=sys.stderr)
            return 1
        totp.disable(db, row["id"])
        end_sessions(db, row["id"])
        db.commit()
    finally:
        db.close()
    print(f"Segundo factor desactivado para «{username}». Sus sesiones se cerraron.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="app.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("disable-2fa", help="Quita el segundo factor de un usuario").add_argument("username")
    args = parser.parse_args()
    return disable_2fa(args.username)


if __name__ == "__main__":
    sys.exit(main())
