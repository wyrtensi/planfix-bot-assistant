"""Comment SLA analytics backed by Planfix global POST /rest/comment/list."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from planfix_bot_assistant.clients.planfix.client import PlanfixClient
from planfix_bot_assistant.models.api import SlaAnalyticsRequest
from planfix_bot_assistant.models.planfix import ComplexFilter

_ISO_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")


def _to_planfix_date(value: str) -> str:
    """Normalize YYYY-MM-DD to Planfix DD-MM-YYYY format."""
    m = _ISO_DATE_RE.match(value.strip())
    if m:
        return f"{m.group(3)}-{m.group(2)}-{m.group(1)}"
    return value.strip()


def _parse_comment_dt(item: dict[str, Any]) -> datetime | None:
    dt_obj = item.get("dateTime")
    if isinstance(dt_obj, dict):
        raw = dt_obj.get("dateTimeUtcSeconds") or dt_obj.get("datetime")
        if isinstance(raw, str) and raw:
            try:
                return datetime.fromisoformat(raw.replace("Z", "+00:00"))
            except ValueError:
                return None
    return None


def _is_contact_owner(item: dict[str, Any]) -> bool:
    owner = item.get("owner")
    if isinstance(owner, dict):
        owner_id = str(owner.get("id", ""))
        return owner_id.startswith("contact:")
    return False


class AnalyticsService:
    """Computes response-time SLA across client Chat tasks via ComplexCommentFilter 3000."""

    def __init__(self, planfix: PlanfixClient) -> None:
        self._pf = planfix

    async def compute_comment_sla(self, req: SlaAnalyticsRequest) -> dict[str, Any]:
        date_from = _to_planfix_date(req.date_from)
        date_to = _to_planfix_date(req.date_to)
        filters = [
            ComplexFilter(
                type=3000,
                operator="equal",
                value={
                    "dateType": "otherRange",
                    "dateFrom": date_from,
                    "dateTo": date_to,
                },
            ),
        ]
        all_comments: list[dict[str, Any]] = []
        offset = 0
        page_size = 100

        for _ in range(req.max_pages):
            res = await self._pf.tasks.list_comments(
                filters=filters,
                offset=offset,
                page_size=page_size,
            )
            batch = res.get("comments") or []
            if not isinstance(batch, list) or not batch:
                break
            all_comments.extend(batch)
            if len(batch) < page_size:
                break
            offset += page_size

        by_task: dict[int, list[tuple[datetime, bool]]] = {}
        for item in all_comments:
            if item.get("isHidden"):
                continue
            task = item.get("task")
            if not isinstance(task, dict) or "id" not in task:
                continue
            dt = _parse_comment_dt(item)
            if dt is None:
                continue
            by_task.setdefault(int(task["id"]), []).append((dt, _is_contact_owner(item)))

        response_minutes: list[float] = []
        breached_tasks: list[int] = []
        for task_id, timeline in by_task.items():
            timeline.sort(key=lambda pair: pair[0])
            waiting_since: datetime | None = None
            for dt, is_client in timeline:
                if is_client and waiting_since is None:
                    waiting_since = dt
                elif not is_client and waiting_since is not None:
                    delta_min = (dt - waiting_since).total_seconds() / 60.0
                    response_minutes.append(delta_min)
                    if delta_min > req.sla_minutes:
                        breached_tasks.append(task_id)
                    waiting_since = None

        avg_min = (
            round(sum(response_minutes) / len(response_minutes), 2) if response_minutes else 0.0
        )
        return {
            "date_from": date_from,
            "date_to": date_to,
            "total_comments": len(all_comments),
            "tasks_analyzed": len(by_task),
            "measured_replies": len(response_minutes),
            "avg_response_minutes": avg_min,
            "sla_minutes_threshold": req.sla_minutes,
            "breached_task_ids": sorted(set(breached_tasks)),
        }
