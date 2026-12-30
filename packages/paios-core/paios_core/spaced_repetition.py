"""SM-2 Spaced Repetition scheduler aligned with PAIOS 16-Database-Schema.md.

Maps directly to `revision_items` and `flashcards` fields:
- easiness_factor (DECIMAL(4,2), default 2.50, floor 1.30)
- interval_days (INT, default 0)
- repetitions (INT, default 0)
- next_review_date (DATE)
- last_review_date (DATE)
- last_quality (SMALLINT, 0..5)
- review_count (INT, default 0)
- status ('new' | 'learning' | 'review' | 'relearning')
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Iterable, Sequence

MIN_EASINESS_FACTOR = 1.30
DEFAULT_EASINESS_FACTOR = 2.50
VALID_STATUSES = frozenset({"new", "learning", "review", "relearning"})


@dataclass(frozen=True)
class ReviewState:
    """Current spaced-repetition scheduling state of a revision item or flashcard."""

    easiness_factor: float = DEFAULT_EASINESS_FACTOR
    interval_days: int = 0
    repetitions: int = 0
    next_review_date: date | None = None
    last_review_date: date | None = None
    last_quality: int | None = None
    review_count: int = 0
    status: str = "new"

    def __post_init__(self) -> None:
        if self.easiness_factor < MIN_EASINESS_FACTOR:
            raise ValueError(f"easiness_factor must be >= {MIN_EASINESS_FACTOR}")
        if self.interval_days < 0:
            raise ValueError("interval_days must be >= 0")
        if self.repetitions < 0:
            raise ValueError("repetitions must be >= 0")
        if self.review_count < 0:
            raise ValueError("review_count must be >= 0")
        if self.last_quality is not None and not (0 <= self.last_quality <= 5):
            raise ValueError("last_quality must be between 0 and 5")
        if self.status not in VALID_STATUSES:
            raise ValueError(f"status must be one of {sorted(VALID_STATUSES)}")


@dataclass(frozen=True)
class ReviewResult:
    """Outcome of applying a single SM-2 review rating."""

    state: ReviewState
    quality: int
    was_lapse: bool

    @property
    def easiness_factor(self) -> float:
        return self.state.easiness_factor

    @property
    def interval_days(self) -> int:
        return self.state.interval_days

    @property
    def repetitions(self) -> int:
        return self.state.repetitions

    @property
    def next_review_date(self) -> date:
        assert self.state.next_review_date is not None
        return self.state.next_review_date

    @property
    def status(self) -> str:
        return self.state.status


def schedule_review(
    state: ReviewState,
    quality: int,
    *,
    review_date: date | None = None,
) -> ReviewResult:
    """Compute the next SM-2 ReviewState given a recall quality rating (0..5).

    Quality scale:
        5 - Perfect response with no hesitation
        4 - Correct response after brief hesitation
        3 - Correct response recalled with serious difficulty
        2 - Incorrect response; correct answer seemed easy to recall
        1 - Incorrect response; correct answer remembered after seeing it
        0 - Complete blackout
    """
    if not isinstance(quality, int) or isinstance(quality, bool) or not (0 <= quality <= 5):
        raise ValueError("quality must be an integer between 0 and 5")

    today = review_date or date.today()
    was_lapse = quality < 3

    if was_lapse:
        new_repetitions = 0
        new_interval = 1
        new_status = "relearning" if state.review_count > 0 else "learning"
    else:
        new_repetitions = state.repetitions + 1
        if new_repetitions == 1:
            new_interval = 1
            new_status = "learning"
        elif new_repetitions == 2:
            new_interval = 6
            new_status = "review"
        else:
            base_interval = max(1, state.interval_days)
            new_interval = max(1, round(base_interval * state.easiness_factor))
            new_status = "review"

    ef_delta = 0.1 - (5 - quality) * (0.08 + (5 - quality) * 0.02)
    new_ef = round(max(MIN_EASINESS_FACTOR, state.easiness_factor + ef_delta), 2)

    next_state = ReviewState(
        easiness_factor=new_ef,
        interval_days=new_interval,
        repetitions=new_repetitions,
        next_review_date=today + timedelta(days=new_interval),
        last_review_date=today,
        last_quality=quality,
        review_count=state.review_count + 1,
        status=new_status,
    )
    return ReviewResult(state=next_state, quality=quality, was_lapse=was_lapse)


def due_items(
    items: Iterable[tuple[str, ReviewState]],
    *,
    as_of: date | None = None,
    limit: int | None = None,
) -> Sequence[tuple[str, ReviewState]]:
    """Return items due on or before `as_of`, ordered by most overdue then new items."""
    if limit is not None and limit < 0:
        raise ValueError("limit must be >= 0")

    cutoff = as_of or date.today()
    overdue: list[tuple[int, str, ReviewState]] = []

    for item_id, state in items:
        if state.next_review_date is None:
            overdue.append((1, item_id, state))
        elif state.next_review_date <= cutoff:
            days_late = (cutoff - state.next_review_date).days
            overdue.append((-days_late, item_id, state))

    overdue.sort(key=lambda entry: (entry[0], entry[1]))
    ordered = [(item_id, state) for _, item_id, state in overdue]
    return ordered[:limit] if limit is not None else ordered
