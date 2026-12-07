"""`hermes ui`: a local HTTP server with one page and a small JSON API (S9, proposal 0001).

Layer: uses `pipeline` only. Every request needs the token (header `X-Hermes-Token`, or
`?token=` where a browser can't set a header: the page itself and the event stream), except
`/healthz` and the page's built JS and CSS under `/assets/` (ADR 0011), and a POST
from another website's page is refused by its `Origin`. One run at a time: two runs would race
on the tree and the tags.
"""

from __future__ import annotations

import hmac
import json
import re
import secrets
import threading
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from urllib.parse import parse_qs, urlsplit

from hermes.pipeline import ALL, ConfigError, FileRecords, RunContext, run_pipeline, views
from hermes.pipeline.batch import run_all, step_names
from hermes.pipeline.build import UnknownComponent, pipeline_steps

MIN_TOKEN = 20
_KEEPALIVE = 15.0  # seconds; proxies close an event stream that stays silent too long


class Busy(Exception):
    pass


class ApiError(Exception):
    def __init__(self, status: HTTPStatus, message: str):
        super().__init__(message)
        self.status = status


class LiveRun:
    """A run this server started: its events so far, so a reloaded page can catch up."""

    def __init__(self, component: str, dry_run: bool = False):
        now = datetime.now(timezone.utc)
        self.id = f"{now:%Y%m%dT%H%M%S%fZ}-{secrets.token_hex(4)}"
        self.component = component
        self.dry_run = dry_run
        self.events: list[tuple[str, dict]] = []
        self.result: dict | None = None
        self._changed = threading.Condition()

    @property
    def done(self) -> bool:
        return self.result is not None

    def add(self, kind: str, data: dict) -> None:
        with self._changed:
            self.events.append((kind, data))
            self._changed.notify_all()

    def finish(self, result: dict) -> None:
        with self._changed:
            self.result = result
            self.events.append(("done", result))
            self._changed.notify_all()

    def wait(self, seen: int, timeout: float) -> list[tuple[str, dict]]:
        with self._changed:
            if len(self.events) == seen and not self.done:
                self._changed.wait(timeout)
            return self.events[seen:]

    def json(self) -> dict:
        steps: dict[str, dict] = {}
        for kind, data in list(self.events):
            if kind == "step":
                steps[data["name"]] = data
        return {
            "id": self.id,
            "component": self.component,
            "dry_run": self.dry_run,
            "state": "done" if self.done else "running",
            "steps": list(steps.values()),
            "result": self.result,
        }


class Ui:
    """What the HTTP handler calls; holds the runs this server started."""

    def __init__(self, git, *, token: str, read_only: bool = False):
        self.git = git
        self.token = token
        self.read_only = read_only
        self.runs: dict[str, LiveRun] = {}
        self._lock = threading.Lock()
        self._active: LiveRun | None = None

    def records(self) -> FileRecords:
        return FileRecords(self.git.git_dir() / "hermes" / "runs")

    def status(self) -> dict:
        body, warnings = views.repo_status(self.git)
        page = views.web_url(self.git.remote_url("origin"))
        return {**body, "repository": self.git.top.name,
                "repository_url": page, "commit_url": views.commit_url(page),
                "read_only": self.read_only, "warnings": warnings}

    def _steps(self, component: object):
        if not isinstance(component, str) or not component:
            raise ApiError(HTTPStatus.BAD_REQUEST, "give a component: {\"component\": \"<name>\"}")
        try:
            return pipeline_steps(self.git, component)
        except UnknownComponent as error:
            raise ApiError(HTTPStatus.NOT_FOUND, str(error)) from None
        except ConfigError as error:
            raise ApiError(HTTPStatus.BAD_REQUEST, str(error)) from None

    def preview_all(self) -> dict:
        try:
            runs = run_all(self.git, apply=False)
        except ConfigError as error:
            raise ApiError(HTTPStatus.BAD_REQUEST, str(error)) from None
        return self._all_result(runs, apply=False)

    def _all_result(self, runs, *, apply: bool) -> dict:
        result = views.all_json(runs, apply=apply)
        result["component"] = "all"
        result["message"] = views.all_message(result, apply=apply)
        warnings: list[str] = []
        for run, shown in zip(runs, result["runs"]):
            if run.report is None:
                continue
            shown["message"] = views.run_message(shown["outcome"], shown["tag"], run.head, run.report)
            shown["changelog"] = run.ctx.changelog
            warnings += [w for w in views.run_warnings(run.report) if w not in warnings]
        result["warnings"] = warnings
        return result

    def preview(self, component: object) -> dict:
        steps = self._steps(component)
        ctx = RunContext(component=component, head=self.git.head())
        report = run_pipeline(steps, ctx, apply=False)
        return self._result(component, report, ctx, apply=False)

    def _result(self, component, report, ctx, *, apply: bool) -> dict:
        head = self.git.short(self.git.head())
        result = views.run_json(component, report, ctx, apply=apply, head=head)
        result["message"] = views.run_message(result["outcome"], result["tag"], head, report)
        result["warnings"] = views.run_warnings(report)
        # Whatever the plan worked out, also when a later step failed: None only when it stopped.
        result["changelog"] = ctx.changelog
        return result

    def start(self, component: object, rerun: object = None, *, all_components: bool = False,
              dry_run: bool = False) -> LiveRun:
        # A dry run writes nothing, so a read-only server allows it.
        if self.read_only and not dry_run:
            raise ApiError(HTTPStatus.FORBIDDEN, "this server is read-only (--read-only): previews only")
        if rerun is None:
            rerun = []
        if not isinstance(rerun, list) or not all(isinstance(n, str) for n in rerun):
            raise ApiError(HTTPStatus.BAD_REQUEST, "rerun must be a list of step names")
        with self._lock:
            if self._active is not None and not self._active.done:
                raise ApiError(HTTPStatus.CONFLICT,
                               f"run {self._active.id} ({self._active.component}) is still running")
            if all_components:
                try:
                    names = step_names(self.git)
                except ConfigError as error:
                    raise ApiError(HTTPStatus.BAD_REQUEST, str(error)) from None
                steps, component = None, "all"
            else:
                steps = self._steps(component)
                names = {s.name for s in steps}
            unknown = sorted(set(rerun) - names - {"all"})
            if unknown:
                raise ApiError(HTTPStatus.BAD_REQUEST, f"rerun: no step named {', '.join(unknown)}")
            run = LiveRun(component, dry_run)
            self.runs[run.id] = run
            self._active = run
        target = self._execute_all if all_components else self._execute
        threading.Thread(target=target, args=(run, steps, rerun), daemon=True).start()
        return run

    def _execute_all(self, run: LiveRun, _steps, rerun: list[str]) -> None:
        try:
            runs = run_all(
                self.git, apply=not run.dry_run, rerun=rerun,
                on_start=lambda component: run.add("component", {"component": component}),
                on_step=lambda component, record: run.add("step", {"component": component,
                                                                    **views.step_json(record)}),
            )
            result = self._all_result(runs, apply=not run.dry_run)
        except Exception as error:  # the run must always finish, or the page waits forever
            result = {"component": "all", "outcome": "failed", "runs": [],
                      "message": f"hermes failed: {error}", "warnings": []}
        result["dry_run"] = run.dry_run
        run.finish(result)

    def _execute(self, run: LiveRun, steps, rerun: list[str]) -> None:
        try:
            apply = not run.dry_run
            ctx = RunContext(component=run.component, head=self.git.head())
            report = run_pipeline(
                steps, ctx, apply=apply, records=self.records() if apply else None,
                rerun=ALL if "all" in rerun else frozenset(rerun),
                on_step=lambda record: run.add("step", views.step_json(record)),
            )
            result = self._result(run.component, report, ctx, apply=apply)
        except Exception as error:  # the run must always finish, or the page waits forever
            result = {"component": run.component, "outcome": "failed", "tag": None, "head": None,
                      "point_of_no_return": None, "failed_step": None, "steps": [],
                      "message": f"hermes failed: {error}", "warnings": [], "changelog": None}
        result["dry_run"] = run.dry_run
        run.finish(result)

    def retry(self, run_id: str) -> LiveRun:
        earlier = self.run(run_id)
        if earlier.component == "all":
            return self.start(None, all_components=True, dry_run=earlier.dry_run)
        return self.start(earlier.component, dry_run=earlier.dry_run)

    def run(self, run_id: str) -> LiveRun:
        run = self.runs.get(run_id)
        if run is None:
            raise ApiError(HTTPStatus.NOT_FOUND, f"no run {run_id} on this server")
        return run

    def history(self) -> dict:
        return {"runs": [
            {"id": a.id, "component": a.component, "tag": a.tag, "status": a.status,
             "started": a.started, "passed": list(a.passed)}
            for a in self.records().history()
        ]}


def _page() -> bytes:
    return resources.files("hermes.ui").joinpath("static/index.html").read_bytes()


# The page's built JS and CSS (ADR 0011): one flat folder, file names from Vite.
_ASSET = re.compile(r"/assets/([A-Za-z0-9_-][A-Za-z0-9._-]*)")
_ASSET_TYPES = {".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8"}


def _asset(name: str) -> tuple[bytes, str] | None:
    content_type = _ASSET_TYPES.get(name[name.rfind("."):]) if "." in name else None
    file = resources.files("hermes.ui").joinpath("static", "assets", name)
    if content_type is None or not file.is_file():
        return None
    return file.read_bytes(), content_type


class _Handler(BaseHTTPRequestHandler):
    ui: Ui  # set on the subclass `serve` makes
    server_version = "hermes"

    def log_message(self, format, *args):  # noqa: A002 - stdlib's name
        pass  # stdout carries the URL; a request log would bury it

    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def _dispatch(self, method: str) -> None:
        url = urlsplit(self.path)
        try:
            if method == "GET" and url.path == "/healthz":
                return self._send(HTTPStatus.OK, b"ok\n", "text/plain; charset=utf-8")
            asset = _ASSET.fullmatch(url.path) if method == "GET" else None
            if asset:
                # <script> and <link> can't send the token header, and these files hold the
                # page's code only, no repository data; everything they call needs the token.
                found = _asset(asset[1])
                if found is None:
                    raise ApiError(HTTPStatus.NOT_FOUND, f"no file {url.path}")
                return self._send(HTTPStatus.OK, *found)
            self._check_token(parse_qs(url.query))
            if method == "POST":
                self._check_origin()
            self._route(method, url.path)
        except ApiError as error:
            self._json(error.status, {"error": str(error)})
        except (BrokenPipeError, ConnectionResetError):
            pass  # the browser went away
        except Exception as error:  # keep serving; say what broke
            self._json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"hermes failed: {error}"})

    def _check_token(self, query: dict) -> None:
        given = self.headers.get("X-Hermes-Token") or (query.get("token") or [""])[0]
        if not hmac.compare_digest(given.encode(), self.ui.token.encode()):
            raise ApiError(HTTPStatus.UNAUTHORIZED, "missing or wrong token: open the URL hermes ui printed")

    def _check_origin(self) -> None:
        # A browser always sends Origin on a POST; another site's page must not start a release.
        origin = self.headers.get("Origin")
        if origin is not None and urlsplit(origin).netloc != self.headers.get("Host"):
            raise ApiError(HTTPStatus.FORBIDDEN, f"origin {origin} may not use this server")

    def _route(self, method: str, path: str) -> None:
        ui = self.ui
        parts = [p for p in path.split("/") if p]
        if method == "GET" and path == "/":
            return self._send(HTTPStatus.OK, _page(), "text/html; charset=utf-8")
        if parts[:1] != ["api"]:
            raise ApiError(HTTPStatus.NOT_FOUND, f"no page {path}")
        route = (method, *parts[1:])
        if route == ("GET", "status"):
            return self._json(HTTPStatus.OK, ui.status())
        if route == ("POST", "preview"):
            body = self._body()
            if self._all(body):
                return self._json(HTTPStatus.OK, ui.preview_all())
            return self._json(HTTPStatus.OK, ui.preview(body.get("component")))
        if route == ("GET", "runs"):
            return self._json(HTTPStatus.OK, ui.history())
        if route == ("POST", "runs"):
            body = self._body()
            run = ui.start(body.get("component"), body.get("rerun"), all_components=self._all(body),
                           dry_run=self._flag(body, "dry_run"))
            return self._json(HTTPStatus.ACCEPTED, {"id": run.id, "component": run.component})
        if len(route) == 3 and route[:2] == ("GET", "runs"):
            return self._json(HTTPStatus.OK, ui.run(route[2]).json())
        if len(route) == 4 and route[:2] == ("GET", "runs") and route[3] == "events":
            return self._events(ui.run(route[2]))
        if len(route) == 4 and route[:2] == ("POST", "runs") and route[3] == "retry":
            run = ui.retry(route[2])
            return self._json(HTTPStatus.ACCEPTED, {"id": run.id, "component": run.component})
        raise ApiError(HTTPStatus.NOT_FOUND, f"no API {method} {path}")

    @staticmethod
    def _flag(body: dict, key: str) -> bool:
        value = body.get(key, False)
        if not isinstance(value, bool):
            raise ApiError(HTTPStatus.BAD_REQUEST, f"`{key}` must be true or false")
        return value

    @staticmethod
    def _all(body: dict) -> bool:
        """`{"all": true}` is "Release all"; it names no component."""
        value = body.get("all", False)
        if not isinstance(value, bool):
            raise ApiError(HTTPStatus.BAD_REQUEST, "`all` must be true or false")
        if value and "component" in body:
            raise ApiError(HTTPStatus.BAD_REQUEST, "give a component or `all`, not both")
        return value

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(length) or b"null")
        except ValueError:
            body = None
        if not isinstance(body, dict):
            raise ApiError(HTTPStatus.BAD_REQUEST, "send a JSON object")
        return body

    def _events(self, run: LiveRun) -> None:
        """Server-sent events: every event so far, then each new one, until the run is done."""
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        seen = 0
        while True:
            new = run.wait(seen, _KEEPALIVE)
            if not new:
                self.wfile.write(b": still running\n\n")
            for kind, data in new:
                self.wfile.write(f"event: {kind}\ndata: {json.dumps(data)}\n\n".encode())
            self.wfile.flush()
            seen += len(new)
            if new and new[-1][0] == "done":
                return

    def _json(self, status: HTTPStatus, body: dict) -> None:
        self._send(status, json.dumps(body).encode(), "application/json")

    def _send(self, status: HTTPStatus, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)


def make_server(ui: Ui, host: str, port: int) -> ThreadingHTTPServer:
    handler = type("Handler", (_Handler,), {"ui": ui})
    server = ThreadingHTTPServer((host, port), handler)
    server.daemon_threads = True
    return server


def new_token() -> str:
    return secrets.token_urlsafe(24)
