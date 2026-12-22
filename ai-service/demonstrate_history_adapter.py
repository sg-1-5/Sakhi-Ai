"""Offline multi-page Sprint 4C adapter examples using invented records only."""

import json
from datetime import date, timedelta
from uuid import UUID

from app.history_adapter import SyntheticCycleHistoryPage, adapt_synthetic_pages


def record(index: int, start: date, end: date | None = None) -> dict:
    return {
        "id": UUID(int=index + 1),
        "start_date": start,
        "end_date": end,
        "timezone": "Asia/Kolkata",
        "source": "manual",
        "revision": 1,
    }


def page(*items: dict, cursor: str | None = None) -> SyntheticCycleHistoryPage:
    return SyntheticCycleHistoryPage(
        provenance="synthetic_fixture", items=tuple(items), next_cursor=cursor
    )


def demonstrate() -> list[dict]:
    rows = [record(i, date(2025, 1, 1) + timedelta(days=i * 28)) for i in range(14)]
    newest = list(reversed(rows))
    scenarios = {
        "multi_page_capped_at_12": [
            page(*newest[:5], cursor="synthetic-next"),
            page(*newest[5:10], cursor="synthetic-next-2"),
            page(*newest[10:]),
        ],
        "empty": [page()],
        "duplicate_repeat": [page(newest[0]), page(newest[0], newest[1])],
        "invalid_order": [page(rows[0], rows[1])],
    }
    reports = []
    for name, pages in scenarios.items():
        result = adapt_synthetic_pages(pages, as_of=date(2026, 1, 1))
        reports.append(
            {
                "scenario": name,
                "status": result.status,
                "selected_count": result.selected_count,
                "duplicate_count": result.duplicate_count,
                "issues": [issue.code for issue in result.issues],
                "interval_count": (
                    len(result.analytics.intervals_days) if result.analytics else None
                ),
            }
        )
    return reports


if __name__ == "__main__":
    print(json.dumps(demonstrate(), indent=2))
