# FILE: apps/api/src/fidp_api/db/usage.py
"""Per-user LLM usage: record calls and aggregate them by day and model."""

from datetime import UTC, date, datetime, time

from fidp_contracts.llm import LlmCallRecord, UsageRecord, UsageSummary
from fidp_contracts.settings import LlmProvider
from sqlalchemy import select
from sqlalchemy.orm import Session

from .mapping import llm_call_to_row
from .models import LlmCallRow


def record_call(s: Session, call: LlmCallRecord) -> None:
    s.add(llm_call_to_row(call))


def usage_summary(s: Session, user_id: str, from_day: date, to_day: date) -> UsageSummary:
    lo = datetime.combine(from_day, time.min, tzinfo=UTC)
    hi = datetime.combine(to_day, time.max, tzinfo=UTC)
    rows = (
        s.execute(
            select(LlmCallRow).where(
                LlmCallRow.user_id == user_id,
                LlmCallRow.started_at >= lo,
                LlmCallRow.started_at <= hi,
            )
        )
        .scalars()
        .all()
    )
    agg: dict[tuple[date, str, str], UsageRecord] = {}
    for r in rows:
        k = (r.started_at.date(), r.provider, r.model)
        u = agg.setdefault(
            k,
            UsageRecord(day=k[0], user_id=user_id, provider=LlmProvider(r.provider), model=r.model),
        )
        u.calls += 1
        u.errors += r.status == "error"
        u.tokens_in += r.tokens_in
        u.tokens_out += r.tokens_out
        u.cost_usd = round(u.cost_usd + (r.cost_usd or 0.0), 6)
    recs = sorted(agg.values(), key=lambda u: (u.day, u.model))
    return UsageSummary(
        from_day=from_day,
        to_day=to_day,
        total_calls=sum(u.calls for u in recs),
        total_tokens=sum(u.tokens_in + u.tokens_out for u in recs),
        total_cost_usd=round(sum(u.cost_usd for u in recs), 6),
        by_day_model=recs,
    )
