"""Provision the fixed synthetic demonstration on an empty dedicated database."""

import sys
from datetime import date

from argon2 import PasswordHasher
from sqlalchemy import func, select

from app.config import get_settings
from app.database import get_session_factory
from app.models import Account, Period, Profile, SymptomObservation


def main() -> None:
    settings = get_settings()
    if not settings.sakhi_demo_mode:
        raise RuntimeError("demo mode required")
    password = sys.stdin.read()
    if not 15 <= len(password) <= 128:
        raise ValueError("invalid demo password length")
    with get_session_factory()() as session:
        if session.scalar(select(func.count()).select_from(Account)):
            raise RuntimeError("synthetic database must have no accounts")
        account = Account(
            email="demo@example.test", password_hash=PasswordHasher().hash(password)
        )
        account.profile = Profile(display_name="Demo", timezone="UTC", locale="en")
        session.add(account)
        session.flush()
        for start, end in [
            ((2020, 1, 1), (2020, 1, 5)),
            ((2020, 1, 29), (2020, 2, 2)),
            ((2020, 2, 26), (2020, 3, 1)),
        ]:
            session.add(
                Period(
                    account_id=account.id,
                    start_date=date(*start),
                    end_date=date(*end),
                    timezone="UTC",
                )
            )
        session.add(
            SymptomObservation(
                account_id=account.id,
                date=date(2020, 2, 27),
                timezone="UTC",
                kind="cramps",
                severity=3,
            )
        )
        session.commit()
    print("Fixed synthetic account and records provisioned")


if __name__ == "__main__":
    main()
