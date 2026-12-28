"""Synthetic tests for bounded context construction."""

from datetime import UTC, date, datetime
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest

from app.ai_context import assemble_context


@pytest.mark.parametrize("product_type", [None, "other"])
def test_legacy_ambiguous_product_count_fails_closed(product_type: str | None) -> None:
    record = SimpleNamespace(
        account_id=uuid4(),
        id=uuid4(),
        revision=1,
        date=date(2024, 1, 1),
        timezone="UTC",
        product_type=product_type,
        product_change_count=0,
    )
    session = Mock()
    session.scalars.side_effect = [[], [record]]
    with pytest.raises(ValueError, match="unsupported observation"):
        assemble_context(
            session,
            record.account_id,
            include_cycles=False,
            include_observations=True,
            as_of_utc=datetime(2024, 1, 2, tzinfo=UTC),
        )
