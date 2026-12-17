"""One-time command to create the first admin (there is no API for this on purpose).

Usage:  py -m scripts.create_admin admin@example.com "Full Name"
The password is typed at a hidden prompt, so it never lands in shell history.
"""
import argparse
import getpass
import sys

from pydantic import ValidationError
from sqlalchemy import select

from app.core.security import hash_password
from app.db import SessionLocal
from app.models.user import Role, User
from app.schemas.user import UserRegister


def main() -> int:
    parser = argparse.ArgumentParser(description="Create an admin user")
    parser.add_argument("email")
    parser.add_argument("full_name")
    args = parser.parse_args()

    password = getpass.getpass("Password: ")
    if password != getpass.getpass("Repeat password: "):
        print("Passwords do not match.", file=sys.stderr)
        return 1
    try:  # reuse the API's validation rules so admins follow the same ones
        data = UserRegister(email=args.email, full_name=args.full_name, password=password)
    except ValidationError as e:
        print(e, file=sys.stderr)
        return 1

    with SessionLocal() as db:
        if db.scalar(select(User).where(User.email == data.email)):
            print("A user with that email already exists.", file=sys.stderr)
            return 1
        db.add(User(email=data.email, full_name=data.full_name,
                    hashed_password=hash_password(data.password), role=Role.ADMIN))
        db.commit()
    print(f"Admin {data.email} created.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
