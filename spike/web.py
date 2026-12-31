from __future__ import annotations

import asyncio
import os
import re
import time
import uuid
from dataclasses import asdict, dataclass
from html import escape
from pathlib import Path

from aiohttp import web

from lib.infrastructure.logging import get_logger
from spike.app_check import (
    HEADER_NAME as APP_CHECK_HEADER,
    app_check_required,
    firebase_project_id,
    token_from_headers,
    verify_app_check_token,
)
from spike.auth import (
    AUTH_HEADER,
    auth_required,
    id_token_from_headers,
    verify_id_token,
)
from spike.email_report import email_reports_enabled, send_report_email
from spike.purge_auth_users import DEFAULT_RETENTION_DAYS, purge_auth_users_older_than
from spike.report_pdf import render_report_pdf
from spike.runtime import (
    SpikeStatus,
    check_dataroom_upload,
    check_pitch_deck_upload,
    normalize_review_kind,
    parse_skill_call,
    review_dataroom_upload,
    review_pitch_deck_upload,
    run_demo,
    run_skill,
    spike_status,
)

logger = get_logger(__name__)

DEFAULT_CORS_ORIGINS = (
    "https://review.sictic.ch",
    "https://review-deck-a3c26.web.app",
    "https://review-deck-a3c26.firebaseapp.com",
)
PROTECTED_API_PREFIXES = ("/api/review",)
PUBLIC_UI_ORIGIN = "https://review.sictic.ch"


@dataclass(frozen=True)
class DemoRequest:
    filename: str
    payload: bytes
    query: str

STATIC_DIR = Path(__file__).resolve().parent / "static"
STATIC_FILES = {
    "sictic-logo.svg": "image/svg+xml",
    "safe-swiss-cloud-logo.svg": "image/svg+xml",
    "review.js": "text/javascript",
}

PITCH_DECK_STEPS = (
    ("receive", "Receive the deck"),
    ("extract", "Extract the text"),
    ("review", "Review the deck"),
    ("report", "Prepare the report"),
)
DATAROOM_STEPS = (
    ("receive", "Receive the archive"),
    ("extract", "Extract the documents"),
    ("review", "Review the data room"),
    ("report", "Prepare the report"),
)
REVIEW_STEPS = PITCH_DECK_STEPS
WORKING_MESSAGE = "We're working on your deck."
DATAROOM_WORKING_MESSAGE = "We're working on your data room."


def _steps_for_kind(kind: str):
    return DATAROOM_STEPS if kind == "dataroom" else PITCH_DECK_STEPS


def _working_message_for_kind(kind: str) -> str:
    return DATAROOM_WORKING_MESSAGE if kind == "dataroom" else WORKING_MESSAGE

_STATUS_CLASS = {
    "Fine": "status-fine",
    "Sufficient": "status-sufficient",
    "Borderline": "status-borderline",
    "Critical": "status-critical",
    "Not Found": "status-missing",
}


def _inline(text: str) -> str:
    escaped = escape(text).replace(r"\|", "|")
    return re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", escaped)


def _split_row(line: str) -> list[str]:
    """Split a markdown row. A backslash keeps a literal pipe inside the cell."""
    inner = line.strip()
    if inner.startswith("|"):
        inner = inner[1:]
    if inner.endswith("|"):
        inner = inner[:-1]
    cells: list[str] = []
    current: list[str] = []
    escaped = False
    for char in inner:
        if escaped:
            current.append(char)
            escaped = False
            continue
        if char == "\\":
            escaped = True
            continue
        if char == "|":
            cells.append("".join(current).strip())
            current = []
            continue
        current.append(char)
    if escaped:
        current.append("\\")
    cells.append("".join(current).strip())
    return cells


def _table(lines: list[str]) -> str:
    rows = [_split_row(line) for line in lines]
    if len(rows) < 2:
        return ""
    header, _separator, body = rows[0], rows[1], rows[2:]
    head = "".join(f"<th>{_inline(cell)}</th>" for cell in header)
    body_html = []
    for cells in body:
        rendered = []
        for index, cell in enumerate(cells):
            status_class = _STATUS_CLASS.get(cell, "")
            tag = "th" if index == 0 else "td"
            if status_class:
                rendered.append(
                    f'<{tag}><span class="status-pill {status_class}">'
                    f"{_inline(cell)}</span></{tag}>"
                )
            else:
                rendered.append(f"<{tag}>{_inline(cell)}</{tag}>")
        body_html.append("<tr>" + "".join(rendered) + "</tr>")
    return (
        '<div class="table-wrap"><table><thead><tr>'
        + head
        + "</tr></thead><tbody>"
        + "".join(body_html)
        + "</tbody></table></div>"
    )


def render_report(markdown: str) -> str:
    """Render the pitch-deck report. The report is headings, lists, and one table."""
    blocks: list[str] = []
    paragraph: list[str] = []
    list_items: list[str] = []
    table: list[str] = []

    def flush_paragraph() -> None:
        if paragraph:
            blocks.append(f"<p>{_inline(' '.join(paragraph))}</p>")
            paragraph.clear()

    def flush_list() -> None:
        if list_items:
            items = "".join(f"<li>{_inline(item)}</li>" for item in list_items)
            blocks.append(f"<ul>{items}</ul>")
            list_items.clear()

    def flush_table() -> None:
        if table:
            blocks.append(_table(table))
            table.clear()

    for raw in markdown.splitlines():
        line = raw.rstrip()
        if line.startswith("|"):
            flush_paragraph()
            flush_list()
            table.append(line)
            continue
        flush_table()
        if not line.strip():
            flush_paragraph()
            flush_list()
            continue
        heading = re.match(r"^(#{1,3})\s+(.+)$", line)
        if heading:
            flush_paragraph()
            flush_list()
            level = len(heading.group(1))
            blocks.append(f"<h{level}>{_inline(heading.group(2))}</h{level}>")
            continue
        bullet = re.match(r"^[-*]\s+(.+)$", line)
        if bullet:
            flush_paragraph()
            list_items.append(bullet.group(1))
            continue
        flush_list()
        paragraph.append(line.strip())
    flush_paragraph()
    flush_list()
    flush_table()
    return "\n".join(blocks)


def render_page(*, error: str = "", report: str = "", filename: str = "") -> str:
    error_html = f'<p class="error" role="alert">{escape(error)}</p>' if error else ""
    report_html = ""
    if report:
        label = escape(filename) if filename else "your deck"
        report_html = (
            f'<section class="report"><h2>Review of {label}</h2>'
            f"{render_report(report)}</section>"
        )
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Check your pitch deck · SICTIC</title>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Figtree:wght@400;600&family=Montserrat:wght@600;700&display=swap" rel="stylesheet">
  <style>
    :root {{
      --red: #bc2132;
      --ink: #212529;
      --muted: #607382;
      --line: #d2d6dc;
      --paper: #f6f6f6;
      --card: #fff;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: Figtree, Helvetica, Arial, sans-serif;
      color: var(--ink);
      background: var(--paper);
      line-height: 1.5;
    }}
    a {{ color: var(--red); }}
    header {{
      background: var(--card);
      border-bottom: 4px solid var(--red);
    }}
    .bar {{
      padding: 0.9rem 1.25rem;
      display: flex;
      align-items: center;
    }}
    .brand img {{ height: 36px; width: auto; display: block; }}
    main {{
      padding: 2rem 1.25rem 3rem;
    }}
    h1, h2, h3 {{
      font-family: Montserrat, Figtree, Helvetica, Arial, sans-serif;
      line-height: 1.2;
    }}
    h1 {{ font-size: 2rem; margin: 0 0 0.75rem; }}
    .lead {{ font-size: 1.05rem; max-width: 40rem; }}
    .card {{
      background: var(--card);
      border: 1px solid var(--line);
      padding: 1.25rem;
      margin-top: 1.5rem;
    }}
    label {{ display: block; font-weight: 600; margin-bottom: 0.35rem; }}
    input[type=file] {{ display: block; width: 100%; }}
    .hint {{ color: var(--muted); margin: 0.4rem 0 1rem; }}
    button {{
      background: var(--red);
      color: #fff;
      border: 0;
      font: 600 1rem/1 Figtree, Helvetica, Arial, sans-serif;
      padding: 0.85rem 1.2rem;
      cursor: pointer;
    }}
    button:hover {{ background: #a41c2b; }}
    button:disabled {{
      background: #607382;
      cursor: not-allowed;
    }}
    .working {{
      margin-top: 1.25rem;
      padding-top: 1rem;
      border-top: 1px solid var(--line);
    }}
    .steps {{
      list-style: none;
      margin: 0.75rem 0 0;
      padding: 0;
    }}
    .steps li {{
      padding: 0.35rem 0 0.35rem 0.8rem;
      border-left: 3px solid var(--line);
      color: var(--muted);
    }}
    .steps li.current {{
      border-left-color: var(--red);
      color: var(--ink);
      font-weight: 600;
    }}
    .steps li.done {{
      border-left-color: #0b6e4f;
      color: #0b6e4f;
    }}
    .elapsed {{ color: var(--muted); margin: 0.4rem 0 0; }}
    .error {{ color: var(--red); font-weight: 600; }}
    .report {{ margin-top: 2rem; }}
    .report h2 {{ margin-top: 0; }}
    .table-wrap {{ background: var(--card); border: 1px solid var(--line); }}
    table {{ border-collapse: collapse; width: 100%; table-layout: fixed; font-size: 0.92rem; }}
    th, td {{
      text-align: left;
      vertical-align: top;
      padding: 0.55rem 0.7rem;
      border-bottom: 1px solid var(--line);
      overflow-wrap: anywhere;
    }}
    th:first-child, td:first-child {{ width: 3.2rem; }}
    th:nth-child(2), td:nth-child(2) {{ width: 14%; }}
    th:nth-child(3), td:nth-child(3) {{ width: 7.2rem; }}
    th:nth-child(4), td:nth-child(4) {{ width: 34%; }}
    th:nth-child(5), td:nth-child(5) {{ width: 16%; }}
    thead th {{ background: #f6f6f6; }}
    .status-pill {{
      display: inline-block;
      padding: 0.2rem 0.55rem;
      border-radius: 999px;
      font-size: 0.82rem;
      font-weight: 600;
      line-height: 1.3;
      white-space: nowrap;
    }}
    .status-fine {{ color: #0b6e4f; background: #e8f6f0; }}
    .status-sufficient {{ color: #0070ad; background: #e8f3fa; }}
    .status-borderline {{ color: #b85f00; background: #fff1e0; }}
    .status-critical {{ color: var(--red); background: #fdecee; }}
    .status-missing {{ color: var(--muted); background: #eef1f4; }}
    footer {{
      background: var(--card);
      border-top: 1px solid var(--line);
    }}
    .sponsor {{
      padding: 1.25rem;
      display: flex;
      align-items: center;
      gap: 0.9rem;
      color: var(--muted);
    }}
    .sponsor-logo {{
      background: #4b5563;
      padding: 0.45rem 0.7rem;
      line-height: 0;
    }}
    .sponsor-logo img {{ height: 32px; width: auto; display: block; }}
    @media (max-width: 640px) {{
      h1 {{ font-size: 1.6rem; }}
      button {{ width: 100%; }}
      .sponsor {{ align-items: flex-start; flex-direction: column; }}
    }}
  </style>
</head>
<body>
  <header>
    <div class="bar">
      <a class="brand" href="https://www.sictic.ch/">
        <img src="/static/sictic-logo.svg" alt="SICTIC">
      </a>
    </div>
  </header>
  <main>
    <h1>Check your pitch deck</h1>
    <p class="lead">Upload the deck you would send to SICTIC. The review reads it against the jury criteria and the investment criteria published for startups that want to pitch at an Investor Day. This is a document check. It is not a jury decision, and it does not submit an application.</p>
    <p><a href="https://www.sictic.ch/startups/">Read the criteria on sictic.ch</a></p>
    <form class="card" method="post" action="/review" enctype="multipart/form-data">
      {error_html}
      <label for="deck">Pitch deck</label>
      <input id="deck" name="deck" type="file" accept=".pdf,.ppt,.pptx,application/pdf,application/vnd.ms-powerpoint,application/vnd.openxmlformats-officedocument.presentationml.presentation" required>
      <p class="hint">PDF or PowerPoint. The review uses the text in the file. A long deck can take 15-20 minutes.</p>
      <button type="submit">Review this deck</button>
      <div id="working" class="working" hidden>
        <p id="working-message">{WORKING_MESSAGE}</p>
        <p id="elapsed" class="elapsed">Elapsed 0:00</p>
        <ol class="steps">
          <li data-step="receive">1. Receive the deck</li>
          <li data-step="extract">2. Extract the text</li>
          <li data-step="review">3. Review the deck</li>
          <li data-step="report">4. Prepare the report</li>
        </ol>
      </div>
    </form>
    <div id="report">{report_html}</div>
  </main>
  <footer>
    <div class="sponsor">
      <span>Hosting sponsored by Safe Swiss Cloud</span>
      <a class="sponsor-logo" href="https://safeswisscloud.com/">
        <img src="/static/safe-swiss-cloud-logo.svg" alt="Safe Swiss Cloud">
      </a>
    </div>
  </footer>
  <script src="/static/review.js"></script>
</body>
</html>
"""


def parse_demo_request(post) -> DemoRequest:
    query = str(post.get("query") or "").strip()
    markdown = str(post.get("markdown") or "")
    upload = post.get("file")
    filename = "note.md"
    payload = b""
    file_obj = getattr(upload, "file", None)
    if file_obj is not None:
        data = file_obj.read()
        if data:
            name = Path(getattr(upload, "filename", "") or "").name
            filename = name or "upload.bin"
            payload = data
    if not payload:
        payload = markdown.encode("utf-8")
        filename = "note.md"
    if not payload.strip() or not query:
        raise ValueError("Query and markdown (or a file) are required.")
    return DemoRequest(filename=filename, payload=payload, query=query)


def parse_json_demo(body: object) -> DemoRequest:
    if not isinstance(body, dict):
        raise ValueError("JSON object required.")
    query = str(body.get("query") or "").strip()
    markdown = str(body.get("markdown") or "")
    if not markdown.strip() or not query:
        raise ValueError("Query and markdown are required.")
    return DemoRequest(filename="note.md", payload=markdown.encode("utf-8"), query=query)


def parse_json_skill(body: object):
    if not isinstance(body, dict):
        raise ValueError("JSON object required.")
    return parse_skill_call(
        skill=str(body.get("skill") or ""),
        args=str(body.get("args") or ""),
    )


def demo_result_payload(result) -> dict:
    return {
        "dataset_name": result.dataset_name,
        "hits": [asdict(hit) for hit in result.hits],
    }


def _health_payload(status: SpikeStatus) -> dict:
    ok = bool(status.parser) and bool(status.store)
    return {
        "ok": ok,
        "parser": status.parser,
        "store": status.store,
        "llama_cloud_key": status.llama_cloud_key,
        "firebase_credentials": status.firebase_credentials,
    }


def serve_ui_enabled() -> bool:
    """Local HTML UI on this host. Off by default; public UI is Firebase Hosting."""
    value = (os.environ.get("SPIKE_SERVE_UI") or "").strip().lower()
    return value in {"1", "true", "yes", "on"}


def _is_local_ui_path(path: str) -> bool:
    if path == "/":
        return True
    if path.startswith("/static/"):
        return True
    if path == "/review" or path.startswith("/review/"):
        return True
    if path == "/demo":
        return True
    return False


async def handle_index(_request: web.Request) -> web.Response:
    return web.Response(text=render_page(), content_type="text/html")


async def handle_static(request: web.Request) -> web.Response:
    name = request.match_info["name"]
    content_type = STATIC_FILES.get(name)
    path = STATIC_DIR / name
    if content_type is None or not path.is_file():
        raise web.HTTPNotFound()
    return web.Response(body=path.read_bytes(), content_type=content_type)


class ReviewJob:
    def __init__(
        self,
        job_id: str,
        filename: str,
        recipient_email: str = "",
        *,
        email_requested: bool = False,
        review_kind: str = "pitch_deck",
    ) -> None:
        self.id = job_id
        self.filename = filename
        self.recipient_email = recipient_email
        self.email_requested = email_requested
        self.review_kind = review_kind
        self.step = "receive"
        self.started = time.monotonic()
        self.done = False
        self.error = ""
        self.report = ""
        self.status = 200
        self.email_sent = False
        self.email_error = ""
        self.pdf_bytes = b""
        self.pdf_error = ""


_jobs: dict[str, ReviewJob] = {}


def _truthy_form_flag(post, name: str) -> bool:
    raw = post.get(name)
    if raw is None:
        return False
    if hasattr(raw, "file"):
        return False
    text = str(raw).strip().lower()
    return text in {"1", "true", "yes", "on"}


def _build_report_artifacts(job: ReviewJob) -> None:
    report_html = render_report(job.report)
    kicker = (
        "SICTIC data-room review"
        if job.review_kind == "dataroom"
        else "SICTIC pitch deck review"
    )
    try:
        job.pdf_bytes = render_report_pdf(
            deck_filename=job.filename,
            report_body_html=report_html,
            kicker=kicker,
        )
    except Exception as error:
        job.pdf_error = str(error)
        logger.exception("Failed to build PDF for review %s", job.id)

    if not job.email_requested:
        return
    if not email_reports_enabled():
        job.email_error = "Email delivery is not enabled on this host."
        return
    if not job.recipient_email:
        job.email_error = "No signed-in email address was available."
        return
    try:
        subject_prefix = (
            "SICTIC data-room review"
            if job.review_kind == "dataroom"
            else "SICTIC pitch deck review"
        )
        send_report_email(
            to_email=job.recipient_email,
            deck_filename=job.filename,
            report_markdown=job.report,
            report_html=report_html,
            pdf_bytes=job.pdf_bytes or None,
            subject=f"{subject_prefix}: {job.filename}",
            review_kind=job.review_kind,
        )
        job.email_sent = True
    except Exception as error:
        job.email_error = str(error)
        logger.exception(
            "Failed to email review %s to %s",
            job.id,
            job.recipient_email,
        )


def _job_status(job: ReviewJob) -> dict:
    step_defs = _steps_for_kind(job.review_kind)
    keys = [key for key, _label in step_defs]
    if job.done and not job.error:
        index = len(keys)
    else:
        index = keys.index(job.step) if job.step in keys else 0
    steps = []
    for position, (key, label) in enumerate(step_defs):
        if job.done and not job.error:
            state = "done"
        elif position < index:
            state = "done"
        elif position == index:
            state = "current"
        else:
            state = "waiting"
        steps.append({"id": key, "label": label, "state": state})
    body = {
        "job_id": job.id,
        "message": _working_message_for_kind(job.review_kind),
        "review_kind": job.review_kind,
        "step": "report" if job.done and not job.error else job.step,
        "steps": steps,
        "elapsed_seconds": max(0, int(time.monotonic() - job.started)),
        "done": job.done,
        "error": job.error,
    }
    if job.done and not job.error:
        label = escape(job.filename)
        body["report_html"] = (
            f'<section class="report" data-deck="{label}">'
            f"<h2>Review of {label}</h2>"
            f"{render_report(job.report)}</section>"
        )
        body["deck_filename"] = job.filename
        body["email_requested"] = job.email_requested
        if job.email_requested or job.email_sent or job.email_error:
            body["email_sent"] = job.email_sent
            if job.email_error:
                body["email_error"] = job.email_error
        body["pdf_ready"] = bool(job.pdf_bytes)
    return body


def _prune_jobs() -> None:
    cutoff = time.monotonic() - 7200
    for key, job in list(_jobs.items()):
        if job.started < cutoff:
            del _jobs[key]


def _upload_file(post, *, field: str = "deck") -> tuple[str, bytes]:
    upload = post.get(field)
    if upload is None and field != "deck":
        upload = post.get("deck")
    filename = Path(getattr(upload, "filename", "") or "").name
    file_obj = getattr(upload, "file", None)
    payload = file_obj.read() if file_obj is not None else b""
    return filename, payload


def _review_kind_from_post(post) -> str:
    raw = post.get("review_kind")
    if hasattr(raw, "file"):
        raw = None
    return normalize_review_kind(None if raw is None else str(raw))


async def _finish_job(job: ReviewJob, filename: str, payload: bytes) -> None:
    def on_progress(step: str) -> None:
        job.step = step

    runner = (
        review_dataroom_upload
        if job.review_kind == "dataroom"
        else review_pitch_deck_upload
    )
    try:
        job.report = await runner(
            filename=filename,
            payload=payload,
            on_progress=on_progress,
        )
        job.step = "report"
        job.done = True
        await asyncio.to_thread(_build_report_artifacts, job)
    except ValueError as error:
        job.error = str(error)
        job.status = 400
        job.done = True
    except Exception as error:
        logger.exception("%s review failed.", job.review_kind)
        job.error = str(error)
        job.status = 500
        job.done = True


async def handle_review_start(request: web.Request) -> web.Response:
    post = await request.post()
    try:
        kind = _review_kind_from_post(post)
    except ValueError as error:
        return web.json_response({"error": str(error)}, status=400)
    field = "dataroom" if kind == "dataroom" else "deck"
    filename, payload = _upload_file(post, field=field)
    if not filename or not payload:
        message = (
            "Choose a ZIP archive of the data room."
            if kind == "dataroom"
            else "Choose a PDF or PowerPoint pitch deck."
        )
        return web.json_response({"error": message}, status=400)
    try:
        if kind == "dataroom":
            check_dataroom_upload(filename, payload)
        else:
            check_pitch_deck_upload(filename, payload)
    except ValueError as error:
        return web.json_response({"error": str(error)}, status=400)
    _prune_jobs()
    claims = request.get("firebase_claims") or {}
    recipient = str(claims.get("email") or "").strip()
    email_requested = _truthy_form_flag(post, "email_results")
    job = ReviewJob(
        uuid.uuid4().hex,
        filename,
        recipient_email=recipient,
        email_requested=email_requested,
        review_kind=kind,
    )
    _jobs[job.id] = job
    asyncio.create_task(_finish_job(job, filename, payload))
    return web.json_response(_job_status(job))


async def handle_review_status(request: web.Request) -> web.Response:
    job = _jobs.get(request.match_info["job_id"])
    if job is None:
        return web.json_response({"error": "That review is no longer available."}, status=404)
    return web.json_response(_job_status(job))


async def handle_review_pdf(request: web.Request) -> web.Response:
    job = _jobs.get(request.match_info["job_id"])
    if job is None:
        return web.json_response({"error": "That review is no longer available."}, status=404)
    if not job.done or job.error:
        return web.json_response({"error": "The review PDF is not ready yet."}, status=409)
    if not job.pdf_bytes:
        detail = job.pdf_error or "The review PDF could not be generated."
        return web.json_response({"error": detail}, status=503)
    safe = "".join(
        char if char.isalnum() or char in "._-" else "_"
        for char in Path(job.filename).stem
    ).strip("._") or "pitch-deck"
    filename = f"{safe}-sictic-review.pdf"
    return web.Response(
        body=job.pdf_bytes,
        content_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
        },
    )


async def handle_review(request: web.Request) -> web.Response:
    post = await request.post()
    filename, payload = _upload_file(post)
    if not filename or not payload:
        return web.Response(
            text=render_page(error="Choose a PDF or PowerPoint pitch deck."),
            content_type="text/html",
            status=400,
        )
    try:
        report = await review_pitch_deck_upload(filename=filename, payload=payload)
    except ValueError as error:
        return web.Response(
            text=render_page(error=str(error), filename=filename),
            content_type="text/html",
            status=400,
        )
    except Exception as error:
        logger.exception("Pitch deck review failed.")
        return web.Response(
            text=render_page(error=str(error), filename=filename),
            content_type="text/html",
            status=500,
        )
    return web.Response(
        text=render_page(report=report, filename=filename),
        content_type="text/html",
    )


async def handle_demo(request: web.Request) -> web.Response:
    try:
        demo = parse_demo_request(await request.post())
    except ValueError as error:
        return web.Response(text=str(error), status=400)
    try:
        result = await run_demo(
            filename=demo.filename,
            payload=demo.payload,
            query=demo.query,
        )
    except Exception as error:
        logger.exception("Demo failed.")
        return web.json_response({"error": str(error)}, status=500)
    return web.json_response(demo_result_payload(result))


async def handle_healthz(_request: web.Request) -> web.Response:
    try:
        status = spike_status()
    except Exception:
        logger.exception("Health status failed.")
        return web.json_response(
            {
                "ok": False,
                "parser": "",
                "store": "",
                "llama_cloud_key": False,
                "firebase_credentials": False,
            }
        )
    return web.json_response(_health_payload(status))


async def handle_api_status(_request: web.Request) -> web.Response:
    return web.json_response(asdict(spike_status()))


async def handle_api_demo(request: web.Request) -> web.Response:
    try:
        body = await request.json()
        demo = parse_json_demo(body)
    except ValueError as error:
        return web.json_response({"error": str(error)}, status=400)
    except Exception:
        return web.json_response({"error": "JSON object required."}, status=400)
    try:
        result = await run_demo(
            filename=demo.filename,
            payload=demo.payload,
            query=demo.query,
        )
    except Exception as error:
        logger.exception("Demo failed.")
        return web.json_response({"error": str(error)}, status=500)
    return web.json_response(demo_result_payload(result))


async def handle_api_skill(request: web.Request) -> web.Response:
    from skills.harness.harness import HarnessUsageError

    try:
        body = await request.json()
        call = parse_json_skill(body)
    except ValueError as error:
        return web.json_response({"error": str(error)}, status=400)
    except Exception:
        return web.json_response({"error": "JSON object required."}, status=400)
    try:
        result = await run_skill(call)
    except (HarnessUsageError, ValueError) as error:
        return web.json_response({"error": str(error)}, status=400)
    except Exception as error:
        logger.exception("Skill failed.")
        return web.json_response({"error": str(error)}, status=500)
    return web.json_response(asdict(result))


async def handle_api_review_start(request: web.Request) -> web.Response:
    """REST alias for the upload job. Same body and response as /review/start."""
    return await handle_review_start(request)


async def handle_api_review_status(request: web.Request) -> web.Response:
    """REST alias for the job status poll."""
    return await handle_review_status(request)


async def handle_api_review_pdf(request: web.Request) -> web.Response:
    """Download the generated PDF for a finished review job."""
    return await handle_review_pdf(request)


def _admin_token() -> str:
    return (os.environ.get("SPIKE_ADMIN_TOKEN") or "").strip()


def _require_admin(request: web.Request) -> web.Response | None:
    expected = _admin_token()
    if not expected:
        return web.json_response(
            {"error": "SPIKE_ADMIN_TOKEN is not configured."},
            status=503,
        )
    provided = (request.headers.get("X-Spike-Admin-Token") or "").strip()
    if provided != expected:
        return web.json_response({"error": "Admin token is invalid."}, status=401)
    return None


async def handle_api_purge_auth_users(request: web.Request) -> web.Response:
    """Delete Firebase Auth profiles older than the retention window."""
    denied = _require_admin(request)
    if denied is not None:
        return denied
    dry_run = False
    days = DEFAULT_RETENTION_DAYS
    if request.can_read_body:
        try:
            body = await request.json()
        except Exception:
            body = {}
        if isinstance(body, dict):
            dry_run = bool(body.get("dry_run"))
            if body.get("days") is not None:
                try:
                    days = int(body["days"])
                except (TypeError, ValueError):
                    return web.json_response({"error": "days must be an integer."}, status=400)
    try:
        result = await asyncio.to_thread(
            purge_auth_users_older_than,
            days=days,
            dry_run=dry_run,
        )
    except ValueError as error:
        return web.json_response({"error": str(error)}, status=400)
    except Exception as error:
        logger.exception("Auth user purge failed.")
        return web.json_response({"error": str(error)}, status=500)
    return web.json_response(
        {
            "retention_days": result.retention_days,
            "scanned": result.scanned,
            "deleted": result.deleted,
            "dry_run": result.dry_run,
            "deleted_emails": list(result.deleted_emails),
        }
    )


ROUTES = (
    web.get("/", handle_index),
    web.get("/static/{name}", handle_static),
    web.post("/review", handle_review),
    web.post("/review/start", handle_review_start),
    web.get("/review/status/{job_id}", handle_review_status),
    web.post("/demo", handle_demo),
    web.get("/healthz", handle_healthz),
    web.get("/api/status", handle_api_status),
    web.post("/api/demo", handle_api_demo),
    web.post("/api/skill", handle_api_skill),
    web.post("/api/review", handle_api_review_start),
    web.get("/api/review/{job_id}", handle_api_review_status),
    web.get("/api/review/{job_id}/pdf", handle_api_review_pdf),
    web.post("/api/admin/purge-auth-users", handle_api_purge_auth_users),
)


def cors_origins() -> frozenset[str]:
    configured = (os.environ.get("SPIKE_CORS_ORIGINS") or "").strip()
    if configured:
        return frozenset(part.strip() for part in configured.split(",") if part.strip())
    return frozenset(DEFAULT_CORS_ORIGINS)


def _apply_cors(request: web.Request, response: web.StreamResponse) -> web.StreamResponse:
    origin = request.headers.get("Origin", "").strip()
    if origin and origin in cors_origins():
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Vary"] = "Origin"
        response.headers["Access-Control-Allow-Headers"] = (
            f"Content-Type, {APP_CHECK_HEADER}, {AUTH_HEADER}"
        )
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
    return response


@web.middleware
async def cors_middleware(request: web.Request, handler):
    if request.method == "OPTIONS" and request.path.startswith("/api/"):
        response = web.Response(status=204)
        return _apply_cors(request, response)
    try:
        response = await handler(request)
    except web.HTTPException as error:
        # Body-limit and other HTTP errors must still carry CORS headers.
        # Without them the browser reports a misleading CORS failure.
        _apply_cors(request, error)
        raise
    return _apply_cors(request, response)


@web.middleware
async def local_ui_middleware(request: web.Request, handler):
    """Hide the on-host HTML UI unless SPIKE_SERVE_UI is enabled."""
    if serve_ui_enabled() or not _is_local_ui_path(request.path):
        return await handler(request)
    if request.path == "/":
        return web.json_response(
            {
                "service": "sictic-review-api",
                "ui": PUBLIC_UI_ORIGIN,
                "error": "The HTML UI is not served on this host. Use the public site.",
            },
            status=404,
        )
    raise web.HTTPNotFound()


def _path_requires_api_auth(path: str) -> bool:
    return any(path == prefix or path.startswith(prefix + "/") for prefix in PROTECTED_API_PREFIXES)


@web.middleware
async def app_check_middleware(request: web.Request, handler):
    if request.method == "OPTIONS":
        return await handler(request)
    if not _path_requires_api_auth(request.path):
        return await handler(request)
    if not app_check_required():
        return await handler(request)
    token = token_from_headers(request.headers)
    try:
        verify_app_check_token(token, project_id=firebase_project_id())
    except ValueError as error:
        return _apply_cors(
            request,
            web.json_response({"error": str(error)}, status=401),
        )
    return await handler(request)


@web.middleware
async def auth_middleware(request: web.Request, handler):
    if request.method == "OPTIONS":
        return await handler(request)
    if not _path_requires_api_auth(request.path):
        return await handler(request)
    if not auth_required():
        return await handler(request)
    token = id_token_from_headers(request.headers)
    try:
        request["firebase_claims"] = verify_id_token(
            token,
            project_id=firebase_project_id(),
        )
    except ValueError as error:
        return _apply_cors(
            request,
            web.json_response({"error": str(error)}, status=401),
        )
    return await handler(request)


def create_app() -> web.Application:
    # Allow data-room ZIPs up to MAX_DATAROOM_BYTES plus multipart overhead.
    from spike.runtime import MAX_DATAROOM_BYTES

    app = web.Application(
        client_max_size=MAX_DATAROOM_BYTES + (8 * 1024 * 1024),
        middlewares=(
            cors_middleware,
            local_ui_middleware,
            app_check_middleware,
            auth_middleware,
        ),
    )
    app.add_routes(ROUTES)
    return app


def main() -> None:
    port = int(os.environ.get("PORT") or "8080")
    web.run_app(create_app(), host="0.0.0.0", port=port)


if __name__ == "__main__":
    main()
