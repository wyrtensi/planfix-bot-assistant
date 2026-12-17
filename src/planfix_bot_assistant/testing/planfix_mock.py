"""Stateful offline Planfix mock backed by the captured 113-file planfix-snapshot/."""

from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any

import httpx
import orjson


def _load_snapshot_data(path: Path) -> dict[str, Any]:
    raw = orjson.loads(path.read_bytes())
    return dict(raw.get("data", {})) if isinstance(raw, dict) else {}


class PlanfixMockState:
    """In-memory stateful Planfix server seeded from planfix-snapshot/."""

    def __init__(
        self,
        *,
        snapshot_dir: Path,
        expected_rest_token: str = "test-rest-token",
        expected_webhook_secret: str = "s" * 32,
        bot_id: int = 1000000001,
    ) -> None:
        self.snapshot_dir = snapshot_dir
        self.expected_rest_token = expected_rest_token
        self.expected_webhook_secret = expected_webhook_secret
        self.bot_id = bot_id
        self.webhook_managed_externally = True

        contacts_data = _load_snapshot_data(snapshot_dir / "contacts" / "list.json")
        self.contacts: dict[int, dict[str, Any]] = {
            int(c["id"]): copy.deepcopy(c) for c in contacts_data.get("contacts", [])
        }
        users_data = _load_snapshot_data(snapshot_dir / "users" / "list.json")
        self.users: dict[int, dict[str, Any]] = {
            int(u["id"]): copy.deepcopy(u) for u in users_data.get("users", [])
        }
        tasks_data = _load_snapshot_data(snapshot_dir / "tasks" / "list.json")
        self.tasks: dict[int, dict[str, Any]] = {
            int(t["id"]): copy.deepcopy(t) for t in tasks_data.get("tasks", [])
        }
        comments_data = _load_snapshot_data(snapshot_dir / "comments" / "list.json")
        self.comments: list[dict[str, Any]] = copy.deepcopy(comments_data.get("comments", []))

        self.bound_topics: dict[tuple[int, int], int] = {}
        self.synthetic_commands: list[dict[str, Any]] = []
        self.directory_entries: dict[int, list[dict[str, Any]]] = {}
        self.task_datatags: dict[int, list[dict[str, Any]]] = {}
        self.task_comments: dict[int, list[dict[str, Any]]] = {}
        self.files: dict[int, dict[str, Any]] = {}
        self.incoming_webhooks: list[dict[str, Any]] = []
        self._next_id = 10000

    def next_id(self) -> int:
        self._next_id += 1
        return self._next_id


def _handle_planfix_request(state: PlanfixMockState, request: httpx.Request) -> httpx.Response:
    path = request.url.path

    # Incoming Webhook mock endpoint
    if path.startswith("/incoming/"):
        body = orjson.loads(request.content) if request.content else {}
        state.incoming_webhooks.append(body)
        return httpx.Response(200, json={"result": "success"})

    # Live Planfix /endpoints/telegram contract: strict secret header -> 500 or empty 200
    if path == "/endpoints/telegram":
        secret = request.headers.get("x-telegram-bot-api-secret-token", "")
        if not secret or secret != state.expected_webhook_secret:
            return httpx.Response(500, text="Invalid secret token")
        payload = orjson.loads(request.content) if request.content else {}
        msg = payload.get("message") or {}
        text = str(msg.get("text") or "").strip()
        chat_id = int((msg.get("chat") or {}).get("id", 0))
        topic_id = int(msg.get("message_thread_id") or 0)
        state.synthetic_commands.append(
            {"chat_id": chat_id, "topic_id": topic_id, "text": text, "payload": payload}
        )
        m = re.match(r"^/task\s+(\d+)$", text)
        if m:
            state.bound_topics[(chat_id, topic_id)] = int(m.group(1))
        return httpx.Response(200, content=b"")

    # REST API v2 Bearer auth check
    auth = request.headers.get("authorization", "")
    if state.expected_rest_token and auth != f"Bearer {state.expected_rest_token}":
        return httpx.Response(401, json={"result": "fail", "error": "Unauthorized"})

    if path == "/rest/ping":
        return httpx.Response(
            200, json=_load_snapshot_data(state.snapshot_dir / "account" / "ping.json")
        )
    if path == "/rest/userinfo":
        return httpx.Response(
            200, json=_load_snapshot_data(state.snapshot_dir / "account" / "userinfo.json")
        )
    if path == "/rest/workspace/list" and request.method == "GET":
        return httpx.Response(
            200, json=_load_snapshot_data(state.snapshot_dir / "account" / "workspaces.json")
        )

    # Integration webhook settings
    wh_match = re.match(r"^/rest/integration/telegram/bots/(\d+)/webhook$", path)
    if wh_match and request.method == "POST":
        body = orjson.loads(request.content) if request.content else {}
        if "secretToken" in body:
            state.expected_webhook_secret = str(body["secretToken"])
        if "webhookManagedExternally" in body:
            state.webhook_managed_externally = bool(body["webhookManagedExternally"])
        return httpx.Response(
            200,
            json={
                "result": "success",
                "botId": int(wh_match.group(1)),
                "webhookManagedExternally": state.webhook_managed_externally,
                "webhookSecretTokenConfigured": bool(state.expected_webhook_secret),
            },
        )

    # Contacts (mirror live Planfix: filter 4234 returns soft-deleted contacts too)
    if path == "/rest/contact/list" and request.method == "POST":
        body = orjson.loads(request.content) if request.content else {}
        filters = body.get("filters", [])
        contacts = list(state.contacts.values())
        if not filters:
            contacts = [c for c in contacts if not c.get("isDeleted")]
        for flt in filters:
            if flt.get("type") == 4234 and flt.get("operator") == "equal":
                val = str(flt.get("value", ""))
                contacts = [c for c in contacts if str(c.get("telegramId", "")) == val]
        return httpx.Response(200, json={"result": "success", "contacts": contacts})

    c_match = re.match(r"^/rest/contact/(\d+)$", path)
    if c_match:
        cid = int(c_match.group(1))
        if request.method == "GET":
            contact = state.contacts.get(cid)
            if not contact:
                return httpx.Response(404, json={"result": "fail", "error": "Contact not found"})
            return httpx.Response(200, json={"result": "success", "contact": contact})
        if request.method == "POST":
            contact = state.contacts.get(cid)
            if not contact:
                return httpx.Response(404, json={"result": "fail", "error": "Contact not found"})
            body = orjson.loads(request.content) if request.content else {}
            contact.update(body)
            return httpx.Response(200, json={"result": "success", "id": cid})

    if path == "/rest/contact/" and request.method == "POST":
        body = orjson.loads(request.content) if request.content else {}
        cid = state.next_id()
        state.contacts[cid] = {"id": cid, "isDeleted": False, **body}
        return httpx.Response(201, json={"result": "success", "id": cid})

    # Users / Employees
    if path == "/rest/user/positions/" and request.method == "GET":
        return httpx.Response(
            200, json=_load_snapshot_data(state.snapshot_dir / "users" / "positions.json")
        )

    if path == "/rest/user/list" and request.method == "POST":
        body = orjson.loads(request.content) if request.content else {}
        users = [u for u in state.users.values() if not u.get("isDeleted")]
        for flt in body.get("filters", []):
            if flt.get("type") == 9126 and flt.get("operator") == "equal":
                val = str(flt.get("value", ""))
                users = [u for u in users if str(u.get("telegramId", "")) == val]
        return httpx.Response(200, json={"result": "success", "users": users})

    # Comments (validate ComplexCommentFilter type=3000 contract from swagger.json)
    if path == "/rest/comment/list" and request.method == "POST":
        body = orjson.loads(request.content) if request.content else {}
        for flt in body.get("filters", []):
            if flt.get("type") == 3000:
                val = flt.get("value")
                if flt.get("operator") != "equal" or not (
                    isinstance(val, dict)
                    and val.get("dateType") == "otherRange"
                    and isinstance(val.get("dateFrom"), str)
                    and isinstance(val.get("dateTo"), str)
                ):
                    return httpx.Response(
                        400,
                        json={
                            "result": "fail",
                            "code": 1,
                            "error": "ComplexCommentFilter 3000 requires operator='equal' "
                            "and value={dateType:'otherRange', dateFrom, dateTo}",
                        },
                    )
        return httpx.Response(200, json={"result": "success", "comments": state.comments})

    # Tasks
    if path == "/rest/task/list" and request.method == "POST":
        return httpx.Response(200, json={"result": "success", "tasks": list(state.tasks.values())})

    t_match = re.match(r"^/rest/task/(\d+)$", path)
    if t_match:
        tid = int(t_match.group(1))
        if request.method == "GET":
            task = state.tasks.get(tid)
            if not task:
                return httpx.Response(404, json={"result": "fail", "error": "Task not found"})
            return httpx.Response(200, json={"result": "success", "task": task})
        if request.method == "POST":
            task = state.tasks.get(tid)
            if not task:
                return httpx.Response(404, json={"result": "fail", "error": "Task not found"})
            body = orjson.loads(request.content) if request.content else {}
            task.update(body)
            return httpx.Response(200, json={"result": "success", "id": tid})

    if path == "/rest/task/" and request.method == "POST":
        body = orjson.loads(request.content) if request.content else {}
        tid = state.next_id()
        state.tasks[tid] = {"id": tid, **body}
        return httpx.Response(201, json={"result": "success", "id": tid})

    td_match = re.match(r"^/rest/task/(\d+)/datatags/$", path)
    if td_match and request.method == "POST":
        tid = int(td_match.group(1))
        body = orjson.loads(request.content) if request.content else {}
        state.task_datatags.setdefault(tid, []).append(body)
        return httpx.Response(201, json={"result": "success", "keys": [state.next_id()]})

    tc_match = re.match(r"^/rest/task/(\d+)/comments/$", path)
    if tc_match and request.method == "POST":
        tid = int(tc_match.group(1))
        body = orjson.loads(request.content) if request.content else {}
        cid = state.next_id()
        state.task_comments.setdefault(tid, []).append({"id": cid, **body})
        return httpx.Response(201, json={"result": "success", "id": cid})

    # Directories
    de_match = re.match(r"^/rest/directory/(\d+)/entry/$", path)
    if de_match and request.method == "POST":
        did = int(de_match.group(1))
        body = orjson.loads(request.content) if request.content else {}
        key = state.next_id()
        state.directory_entries.setdefault(did, []).append({"key": key, **body})
        return httpx.Response(201, json={"result": "success", "key": key})

    # Files
    if path == "/rest/file/" and request.method == "POST":
        fid = state.next_id()
        state.files[fid] = {"id": fid, "size": len(request.content)}
        return httpx.Response(201, json={"result": "success", "id": fid})

    fa_match = re.match(r"^/rest/file/(\d+)/attach/(task|contact|project)$", path)
    if fa_match and request.method == "POST":
        return httpx.Response(200, json={"result": "success"})

    return httpx.Response(404, json={"result": "fail", "error": f"Unhandled mock path: {path}"})


def create_planfix_mock_client(
    state: PlanfixMockState,
    *,
    base_url: str = "https://example.planfix.com",
) -> httpx.AsyncClient:
    """Build an httpx.AsyncClient wired to the stateful snapshot-backed Planfix mock."""
    transport = httpx.MockTransport(lambda req: _handle_planfix_request(state, req))
    return httpx.AsyncClient(transport=transport, base_url=base_url)
