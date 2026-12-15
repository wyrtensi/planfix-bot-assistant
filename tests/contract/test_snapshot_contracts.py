from __future__ import annotations

import re
from pathlib import Path

import orjson

SNAPSHOT_DIR = Path(__file__).resolve().parents[2] / "planfix-snapshot"
_BOT_TOKEN_RE = re.compile(r"\b\d{6,15}:AA[A-Za-z0-9_-]{20,}\b")


def test_all_snapshot_json_files_parse_and_contain_no_secrets() -> None:
    json_files = sorted(SNAPSHOT_DIR.rglob("*.json"))
    assert len(json_files) >= 110

    for path in json_files:
        raw_bytes = path.read_bytes()
        parsed = orjson.loads(raw_bytes)
        assert isinstance(parsed, dict), f"Expected JSON object in {path}"
        text = raw_bytes.decode("utf-8", errors="ignore")
        assert not _BOT_TOKEN_RE.search(text), f"Bot token pattern found in {path}"


def test_openapi_swagger_contains_required_planfix_paths() -> None:
    swagger = orjson.loads((SNAPSHOT_DIR / "openapi" / "swagger.json").read_bytes())
    paths = swagger.get("paths", {})
    required = [
        "/integration/telegram/bots/{botId}/webhook",
        "/contact/list",
        "/contact/{id}",
        "/user/list",
        "/task/list",
        "/comment/list",
        "/file/",
        "/file/{id}/attach/task",
        "/directory/{id}/entry/",
    ]
    for endpoint in required:
        assert endpoint in paths, f"Missing OpenAPI path: {endpoint}"


def test_live_verified_contracts_match_architecture_assumptions() -> None:
    contracts = orjson.loads(
        (SNAPSHOT_DIR / "telegram-integration" / "live-verified-contracts.json").read_bytes()
    )
    behaviors = contracts["verified_behaviors"]
    assert behaviors["endpoints_telegram_auth"]["missing_or_wrong_secret_http_status"] == 500
    assert behaviors["endpoints_telegram_auth"]["valid_secret_http_status"] == 200
    assert behaviors["synthetic_task_binding"]["works_with_direct_tg_webhook_arch2"] is True
    assert behaviors["topic_isolation_and_sync"]["client_auto_contact_match_by_telegram_id"] is True
    defaults = behaviors["telegram_bot_admin_defaults_recommended"]
    assert defaults["is_anonymous"] is False
    assert defaults["can_delete_messages"] is False
    assert defaults["can_promote_members"] is False


def test_every_planfix_client_rest_call_matches_openapi_method_and_path() -> None:
    swagger = orjson.loads((SNAPSHOT_DIR / "openapi" / "swagger.json").read_bytes())
    paths = swagger["paths"]
    planfix_client_dir = (
        Path(__file__).resolve().parents[2]
        / "src"
        / "planfix_bot_assistant"
        / "clients"
        / "planfix"
    )
    pattern = re.compile(
        r'request_rest\(\s*"(GET|POST|PUT|DELETE)"\s*,\s*f?"(/[^"?]+)"',
        re.MULTILINE,
    )
    checked = 0
    mismatches: list[tuple[str, str, str, list[str]]] = []

    for py_file in sorted(planfix_client_dir.glob("*.py")):
        src = py_file.read_text(encoding="utf-8")
        for method, raw_path in pattern.findall(src):
            norm = re.sub(r"\{[^}]+\}", "{id}", raw_path)
            norm = norm.replace("/bots/{id}/webhook", "/bots/{botId}/webhook")
            norm = norm.replace("/customfield/{id}", "/customfield/task")
            checked += 1
            if norm not in paths or method.lower() not in paths[norm]:
                mismatches.append((py_file.name, method, norm, list(paths.get(norm, {}).keys())))

    assert checked >= 30
    assert mismatches == [], f"Planfix client OpenAPI mismatches: {mismatches}"


def test_repository_contains_no_local_paths_personal_emails_or_tokens() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    forbidden_ci = re.compile(
        r"([A-Za-z]:\\Users\\|[A-Za-z]:\\hub\\|/Users/[A-Za-z0-9_.-]+/|@gmail\.com\b)",
        re.IGNORECASE,
    )
    forbidden_cs = re.compile(
        r"("
        r"\b\d{6,15}:AA[A-Za-z0-9_-]{20,}\b"
        r"|\bAA[A-Za-z0-9_-]{28,}\b"
        r"|gh[pousr]_[A-Za-z0-9]{20,}"
        r"|eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"
        r")"
    )
    hits: list[str] = []
    for folder in ("src", "tests", "docs", "deploy", "scripts", "planfix-snapshot"):
        base = repo_root / folder
        if not base.exists():
            continue
        for path in sorted(base.rglob("*")):
            if (
                not path.is_file()
                or "__pycache__" in path.parts
                or path.suffix in (".pyc", ".pyo")
                or path.name == "swagger.json"
                or path == Path(__file__)
            ):
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            for rx in (forbidden_ci, forbidden_cs):
                match = rx.search(text)
                if match:
                    hits.append(f"{path.relative_to(repo_root)}: {match.group(0)}")
    assert hits == [], f"Sensitive local path, email, or token pattern found: {hits}"
