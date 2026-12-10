"""HTTP API and web pages. Run with:  uvicorn reqguard.api:app --reload

Pages:  /  landing page    /app  the ReqGuard app (sign-in, projects, reviews)

Access control (FR-12, ADR-007): every /api call except health and sign-up/sign-in needs a
signed-in account (session cookie). Each account has one role, chosen at sign-up:
  engineer -> create projects (SRS or idea + company guidelines), assign reviewers, export
  reviewer -> see only the projects they are assigned to, decide findings, write and decide tests
A user can only see projects they own or are assigned to; any other project is "not found".
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from . import auth
from .env import load_env
from .llm import LLMError
from .pipeline import MAX_DOCUMENT_BYTES, MAX_GUIDELINES_BYTES, Orchestrator, PipelineError
from .report import build_report
from .rules.guidelines import parse as parse_guidelines
from .store import Store

WEB = Path(__file__).resolve().parent / "web"
ROLES = auth.ROLES
ALLOWED_EXTENSIONS = (".txt", ".md")
MAX_REVIEWERS = 10
GUIDELINES_REQUIRED = "Add your company's requirement guidelines: paste them or load a .txt/.md file."


class Credentials(BaseModel):
    username: str = Field(max_length=64)
    password: str = Field(max_length=256)


class SignUp(Credentials):
    role: Literal["engineer", "reviewer"]


class NewRun(BaseModel):
    title: str | None = Field(default=None, max_length=120)
    text: str | None = Field(default=None, max_length=MAX_DOCUMENT_BYTES)
    idea: str | None = Field(default=None, max_length=2000)
    guidelines: str | None = Field(default=None, max_length=MAX_GUIDELINES_BYTES)
    reviewers: list[str] = Field(default_factory=list, max_length=MAX_REVIEWERS)


class ReviewerIn(BaseModel):
    username: str = Field(max_length=64)


class Decision(BaseModel):
    decision: Literal["accept", "edit", "reject"]
    reason: str | None = Field(default=None, max_length=500)
    new_text: str | None = Field(default=None, max_length=2000)


def create_app(store: Store | None = None, orchestrator: Orchestrator | None = None) -> FastAPI:
    app = FastAPI(title="ReqGuard", version="0.3.0")
    app.state.store = store
    app.state.orchestrator = orchestrator

    def get_store() -> Store:
        if app.state.store is None:
            app.state.store = Store()
        return app.state.store

    def get_orchestrator() -> Orchestrator:
        if app.state.orchestrator is None:
            try:
                app.state.orchestrator = Orchestrator()
            except LLMError as exc:
                raise HTTPException(500, str(exc)) from exc
        return app.state.orchestrator

    # ---------- sessions ----------
    def current_user(request: Request, s: Store = Depends(get_store)) -> dict:
        token = request.cookies.get(auth.SESSION_COOKIE)
        user = s.session_user(auth.token_hash(token)) if token else None
        if user is None:
            raise HTTPException(401, "Please sign in.")
        return user

    def require(*allowed: str):
        def check(user: dict = Depends(current_user)) -> dict:
            if user["role"] not in allowed:
                raise HTTPException(403, f"A {user['role']} account cannot do this. Allowed: {', '.join(allowed)}.")
            return user
        return check

    def start_session(request: Request, response: Response, s: Store, user: dict) -> dict:
        token = auth.new_token()
        s.create_session(user["id"], auth.token_hash(token), auth.SESSION_DAYS)
        response.set_cookie(auth.SESSION_COOKIE, token, max_age=auth.SESSION_DAYS * 86400, httponly=True,
                            samesite="lax", secure=_secure_cookies(request), path="/")
        return {"username": user["username"], "role": user["role"]}

    # ---------- helpers ----------
    def load(run_id: int, s: Store, user: dict) -> dict:
        run = s.get_run(run_id)
        if run is None or not s.can_access(run_id, user):
            raise HTTPException(404, f"Project {run_id} not found.")   # same answer: no existence leak
        return _with_checks(run)

    def reviewer_account(s: Store, username: str) -> dict:
        name = username.strip().lstrip("@")
        account = s.find_user(name) if name else None
        if account is None:
            raise HTTPException(404, f"No account is called {name!r}. Ask the reviewer for their exact username.")
        if account["role"] != "reviewer":
            raise HTTPException(422, f"{account['username']} is an engineer account; only reviewer accounts "
                                     "can be assigned to review.")
        return account

    def start(s: Store, o: Orchestrator, user: dict, title: str | None, reviewers: list[str], **kwargs) -> dict:
        if not _clean(kwargs.get("guidelines")):
            raise HTTPException(422, GUIDELINES_REQUIRED)
        accounts = {a["id"]: a for a in (reviewer_account(s, n) for n in reviewers if n.strip())}  # fail fast
        try:
            result = o.review(**kwargs)
        except PipelineError as exc:
            raise HTTPException(422, str(exc)) from exc
        run_id = s.save_run(result, owner_id=user["id"], title=_clean(title) or _title_from(result.source_text))
        for account_id in accounts:
            s.add_reviewer(run_id, account_id)
        return _with_checks(s.get_run(run_id))

    # ---------- pages ----------
    @app.get("/", include_in_schema=False)
    def landing() -> FileResponse:
        return FileResponse(WEB / "landing.html")

    @app.get("/app", include_in_schema=False)
    def web_app() -> FileResponse:
        return FileResponse(WEB / "index.html")

    @app.get("/api/health")
    def health(o: Orchestrator = Depends(get_orchestrator)) -> dict:
        return {"status": "ok", "llm": o.llm.name}

    # ---------- accounts ----------
    @app.post("/api/auth/signup")
    def signup(body: SignUp, request: Request, response: Response, s: Store = Depends(get_store)) -> dict:
        username = body.username.strip()
        problem = auth.username_problem(username) or auth.password_problem(body.password)
        if problem:
            raise HTTPException(422, problem)
        user = s.create_user(username, auth.hash_password(body.password), body.role)
        if user is None:
            raise HTTPException(409, f"The username {username!r} is taken. Choose another one.")
        return start_session(request, response, s, user)

    @app.post("/api/auth/login")
    def login(body: Credentials, request: Request, response: Response, s: Store = Depends(get_store)) -> dict:
        account = s.find_user(body.username.strip())
        if account is None:
            auth.burn_time(body.password)
            raise HTTPException(401, "Wrong username or password.")
        if not auth.verify_password(body.password, account["password_hash"]):
            raise HTTPException(401, "Wrong username or password.")
        return start_session(request, response, s, account)

    @app.post("/api/auth/logout")
    def logout(request: Request, response: Response, s: Store = Depends(get_store)) -> dict:
        token = request.cookies.get(auth.SESSION_COOKIE)
        if token:
            s.delete_session(auth.token_hash(token))
        response.delete_cookie(auth.SESSION_COOKIE, path="/", httponly=True, samesite="lax",
                               secure=_secure_cookies(request))
        return {"status": "signed out"}

    @app.get("/api/auth/me")
    def me(user: dict = Depends(current_user)) -> dict:
        return {"username": user["username"], "role": user["role"]}

    # ---------- projects ----------
    @app.post("/api/runs")
    def create_run(body: NewRun, user: dict = Depends(require("engineer")),
                   s: Store = Depends(get_store), o: Orchestrator = Depends(get_orchestrator)) -> dict:
        return start(s, o, user, body.title, body.reviewers, text=body.text, idea=body.idea,
                     guidelines=body.guidelines)

    @app.post("/api/runs/upload")
    async def upload_run(file: UploadFile = File(...), guidelines: str = Form(default=""),
                         title: str = Form(default=""), reviewers: str = Form(default=""),
                         user: dict = Depends(require("engineer")),
                         s: Store = Depends(get_store), o: Orchestrator = Depends(get_orchestrator)) -> dict:
        name = (file.filename or "").lower()
        if not name.endswith(ALLOWED_EXTENSIONS):
            raise HTTPException(415, "Only .txt or .md files up to 200 KB are accepted.")
        data = await file.read(MAX_DOCUMENT_BYTES + 1)
        if len(data) > MAX_DOCUMENT_BYTES:
            raise HTTPException(413, "Only .txt or .md files up to 200 KB are accepted.")
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise HTTPException(415, "The file must be UTF-8 text.") from exc
        if len(guidelines.encode("utf-8")) > MAX_GUIDELINES_BYTES:
            raise HTTPException(413, "The company guidelines must be at most 100 KB.")
        names = [n for n in reviewers.replace(";", ",").split(",") if n.strip()][:MAX_REVIEWERS]
        # A review takes up to a minute with a real model: run it off the event loop so other
        # users' requests are not blocked meanwhile.
        return await run_in_threadpool(start, s, o, user, title or Path(file.filename or "").stem, names,
                                       text=text, guidelines=guidelines)

    @app.get("/api/runs")
    def list_runs(user: dict = Depends(current_user), s: Store = Depends(get_store)) -> list[dict]:
        return s.list_runs(user)

    @app.get("/api/runs/{run_id}")
    def get_run(run_id: int, user: dict = Depends(current_user), s: Store = Depends(get_store)) -> dict:
        return load(run_id, s, user)

    @app.post("/api/runs/{run_id}/reviewers")
    def add_reviewer(run_id: int, body: ReviewerIn, user: dict = Depends(require("engineer")),
                     s: Store = Depends(get_store)) -> dict:
        run = load(run_id, s, user)
        if len(run["reviewers"]) >= MAX_REVIEWERS:
            raise HTTPException(422, f"A project can have at most {MAX_REVIEWERS} reviewers.")
        s.add_reviewer(run_id, reviewer_account(s, body.username)["id"])
        return load(run_id, s, user)

    @app.delete("/api/runs/{run_id}/reviewers/{username}")
    def remove_reviewer(run_id: int, username: str, user: dict = Depends(require("engineer")),
                        s: Store = Depends(get_store)) -> dict:
        load(run_id, s, user)
        account = s.find_user(username)
        if account is not None:
            s.remove_reviewer(run_id, account["id"])
        return load(run_id, s, user)

    @app.post("/api/runs/{run_id}/findings/{finding_id}/decision")
    def decide_finding(run_id: int, finding_id: str, body: Decision, user: dict = Depends(require("reviewer")),
                       s: Store = Depends(get_store)) -> dict:
        run = load(run_id, s, user)
        if not any(f["id"] == finding_id for f in run["findings"]):
            raise HTTPException(404, f"Finding {finding_id} not found in project {run_id}.")
        _check_decision(body)
        s.add_decision(run_id, "finding", finding_id, body.decision, _clean(body.reason), _clean(body.new_text),
                       user["role"], user["username"])
        return load(run_id, s, user)

    @app.post("/api/runs/{run_id}/tests")
    def generate_tests(run_id: int, user: dict = Depends(require("reviewer")), s: Store = Depends(get_store),
                       o: Orchestrator = Depends(get_orchestrator)) -> dict:
        run = load(run_id, s, user)
        covered = {t["req_id"] for t in run["tests"]}
        ready = [{"id": q["id"], "text": q["final_text"]} for q in run["requirements"]
                 if q["open_findings"] == 0 and q["id"] not in covered]
        if not ready:
            raise HTTPException(409, "No requirement is ready: decide all of a requirement's findings first.")
        try:
            tests, usage = o.write_tests(ready)
        except PipelineError as exc:
            raise HTTPException(502, str(exc)) from exc
        s.save_tests(run_id, tests, usage)
        return load(run_id, s, user)

    @app.post("/api/runs/{run_id}/tests/{test_id}/decision")
    def decide_test(run_id: int, test_id: str, body: Decision, user: dict = Depends(require("reviewer")),
                    s: Store = Depends(get_store)) -> dict:
        run = load(run_id, s, user)
        if not any(t["id"] == test_id for t in run["tests"]):
            raise HTTPException(404, f"Test {test_id} not found in project {run_id}.")
        _check_decision(body)
        s.add_decision(run_id, "test", test_id, body.decision, _clean(body.reason), _clean(body.new_text),
                       user["role"], user["username"])
        return load(run_id, s, user)

    @app.get("/api/runs/{run_id}/report.md", response_class=PlainTextResponse)
    def report(run_id: int, user: dict = Depends(current_user), s: Store = Depends(get_store)) -> str:
        run = load(run_id, s, user)
        if run["open_findings"]:
            raise HTTPException(409, f"Export blocked: {run['open_findings']} findings are still undecided.")
        return build_report(run)

    return app


def _secure_cookies(request: Request) -> bool:
    """Secure cookies over HTTPS (Render serves HTTPS; uvicorn reads X-Forwarded-Proto).

    REQGUARD_SECURE_COOKIES=1 / 0 forces the setting.
    """
    forced = os.getenv("REQGUARD_SECURE_COOKIES", "").strip()
    if forced in ("0", "1"):
        return forced == "1"
    return request.url.scheme == "https"


def _with_checks(run: dict) -> dict:
    """Add the guideline lines that ReqGuard turned into automatic checks (shown in the UI)."""
    run["guideline_checks"] = [{"rule_id": g.rule_id, "line": g.line, "text": g.describe()}
                               for g in parse_guidelines(run.get("guidelines") or "")]
    return run


def _title_from(source_text: str) -> str:
    for line in source_text.splitlines():
        line = line.strip().lstrip("#").strip()
        if line:
            return line[:80]
    return "Untitled project"


def _clean(value: str | None) -> str | None:
    value = (value or "").strip()
    return value or None


def _check_decision(body: Decision) -> None:
    reason = _clean(body.reason)
    if body.decision == "reject" and (reason is None or not 10 <= len(reason) <= 500):
        raise HTTPException(422, "A rejection needs a reason of 10 to 500 characters.")
    if body.decision == "edit" and not _clean(body.new_text):
        raise HTTPException(422, "An edit needs the new text.")


load_env()   # .env is read before the first request creates the model client
app = create_app()
