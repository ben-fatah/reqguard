"""HTTP API: accounts, project access, upload limits, decisions, tests, export."""
import pytest
from fastapi.testclient import TestClient

from reqguard import auth
from reqguard.api import create_app
from reqguard.llm import MockLLM
from reqguard.pipeline import Orchestrator
from reqguard.store import Store

SRS = ("Passwords shall be stored.\n"
       "The system shall export reports as CSV files.\n"
       "Reports should load quickly.\n")
GUIDELINES = ("ACME requirement guidelines\n"
              "1. Every requirement must use \"shall\".\n"
              "2. Do not use \"quickly\" or \"user-friendly\".\n")


@pytest.fixture
def app(tmp_path):
    return create_app(Store(str(tmp_path / "t.db")), Orchestrator(MockLLM()))


def signed_up(app, username, role, password="correct horse"):
    c = TestClient(app)
    r = c.post("/api/auth/signup", json={"username": username, "password": password, "role": role})
    assert r.status_code == 200, r.text
    return c


@pytest.fixture
def eng(app):
    return signed_up(app, "eng_amal", "engineer")


@pytest.fixture
def rev(app):
    return signed_up(app, "rev_omar", "reviewer")


@pytest.fixture
def run(eng, rev):
    r = eng.post("/api/runs", json={"title": "Reports", "text": SRS, "guidelines": GUIDELINES,
                                    "reviewers": ["rev_omar"]})
    assert r.status_code == 200, r.text
    return r.json()


# ---------- accounts ----------
def test_signup_sets_session_and_me(app):
    c = signed_up(app, "Sara.K", "reviewer")
    assert c.get("/api/auth/me").json() == {"username": "Sara.K", "role": "reviewer"}
    cookie = c.cookies.get(auth.SESSION_COOKIE)
    assert cookie and len(cookie) >= 40


def test_password_is_hashed_and_session_token_is_not_stored(app, tmp_path):
    c = signed_up(app, "hash_check", "engineer", password="s3cret-pass")
    s = app.state.store
    stored = s.find_user("hash_check")["password_hash"]
    assert stored.startswith("scrypt$") and "s3cret-pass" not in stored
    token = c.cookies.get(auth.SESSION_COOKIE)
    assert s._db.execute("SELECT COUNT(*) FROM sessions WHERE token_hash=?", (token,)).fetchone()[0] == 0
    assert s.session_user(auth.token_hash(token))["username"] == "hash_check"


@pytest.mark.parametrize("body,status", [
    ({"username": "ab", "password": "longenough", "role": "engineer"}, 422),            # name too short
    ({"username": "bad name", "password": "longenough", "role": "engineer"}, 422),      # space
    ({"username": "okname", "password": "short", "role": "engineer"}, 422),             # password < 8
    ({"username": "okname", "password": "longenough", "role": "admin"}, 422),           # unknown role
    ({"username": "okname", "password": "longenough", "role": "reviewer"}, 200),
])
def test_signup_validation(app, body, status):
    assert TestClient(app).post("/api/auth/signup", json=body).status_code == status


def test_username_is_unique_ignoring_case(app):
    signed_up(app, "Nora", "engineer")
    r = TestClient(app).post("/api/auth/signup", json={"username": "nora", "password": "longenough",
                                                       "role": "reviewer"})
    assert r.status_code == 409


def test_login_logout(app):
    signed_up(app, "lina", "engineer", password="password-1")
    c = TestClient(app)
    assert c.get("/api/auth/me").status_code == 401
    assert c.post("/api/auth/login", json={"username": "lina", "password": "wrong-pass"}).status_code == 401
    assert c.post("/api/auth/login", json={"username": "nobody", "password": "password-1"}).status_code == 401
    r = c.post("/api/auth/login", json={"username": "LINA", "password": "password-1"})
    assert r.status_code == 200 and r.json() == {"username": "lina", "role": "engineer"}
    token = c.cookies.get(auth.SESSION_COOKIE)
    assert c.get("/api/runs").status_code == 200
    assert c.post("/api/auth/logout").status_code == 200
    assert c.get("/api/auth/me").status_code == 401
    # The old token is dead on the server, not only removed from the browser.
    assert TestClient(app, cookies={auth.SESSION_COOKIE: token}).get("/api/auth/me").status_code == 401


def test_sign_in_required(app):
    c = TestClient(app)
    assert c.post("/api/runs", json={"text": SRS, "guidelines": GUIDELINES}).status_code == 401
    assert c.get("/api/runs").status_code == 401
    assert TestClient(app, cookies={auth.SESSION_COOKIE: "forged"}).get("/api/runs").status_code == 401


# ---------- projects and roles ----------
def test_create_run(run):
    assert len(run["requirements"]) == 3 and run["open_findings"] == len(run["findings"]) > 0
    assert run["title"] == "Reports" and run["owner"] == "eng_amal" and run["reviewers"] == ["rev_omar"]
    assert run["guidelines"].startswith("ACME")


def test_guidelines_are_required(eng):
    r = eng.post("/api/runs", json={"text": SRS})
    assert r.status_code == 422 and "guidelines" in r.json()["detail"]
    assert eng.post("/api/runs", json={"text": SRS, "guidelines": "   "}).status_code == 422


def test_guidelines_agent_runs_and_its_rules_are_listed(run):
    g = [f for f in run["findings"] if f["agent"] == "guidelines"]
    assert {(f["req_id"], f["rule_id"]) for f in g} >= {("REQ-03", "G1"), ("REQ-03", "G2")}
    assert "guidelines" in {u["agent"] for u in run["usage"]}
    assert [c["rule_id"] for c in run["guideline_checks"]] == ["G2", "G1"]


def test_reviewer_cannot_start_and_engineer_cannot_decide(eng, rev, run):
    assert rev.post("/api/runs", json={"text": SRS, "guidelines": GUIDELINES}).status_code == 403
    fid = run["findings"][0]["id"]
    r = eng.post(f"/api/runs/{run['id']}/findings/{fid}/decision", json={"decision": "accept"})
    assert r.status_code == 403
    assert eng.get(f"/api/runs/{run['id']}").json()["decisions"] == []   # nothing stored


def test_each_user_sees_only_their_own_projects(app, eng, rev, run):
    other_eng = signed_up(app, "eng_other", "engineer")
    other_rev = signed_up(app, "rev_other", "reviewer")
    assert [r["id"] for r in eng.get("/api/runs").json()] == [run["id"]]
    assert [r["id"] for r in rev.get("/api/runs").json()] == [run["id"]]
    assert other_eng.get("/api/runs").json() == [] and other_rev.get("/api/runs").json() == []
    for c in (other_eng, other_rev):
        assert c.get(f"/api/runs/{run['id']}").status_code == 404
        assert c.get(f"/api/runs/{run['id']}/report.md").status_code == 404
    fid = run["findings"][0]["id"]
    assert other_rev.post(f"/api/runs/{run['id']}/findings/{fid}/decision",
                          json={"decision": "accept"}).status_code == 404


def test_engineer_assigns_and_removes_a_reviewer(app, eng, run):
    late = signed_up(app, "rev_late", "reviewer")
    assert late.get(f"/api/runs/{run['id']}").status_code == 404
    r = eng.post(f"/api/runs/{run['id']}/reviewers", json={"username": "@REV_LATE"})
    assert r.status_code == 200 and r.json()["reviewers"] == ["rev_omar", "rev_late"]
    assert late.get(f"/api/runs/{run['id']}").status_code == 200
    assert [x["id"] for x in late.get("/api/runs").json()] == [run["id"]]
    eng.post(f"/api/runs/{run['id']}/reviewers", json={"username": "rev_late"})   # twice: no duplicate
    r = eng.delete(f"/api/runs/{run['id']}/reviewers/rev_late")
    assert r.json()["reviewers"] == ["rev_omar"]
    assert late.get(f"/api/runs/{run['id']}").status_code == 404


def test_only_existing_reviewer_accounts_can_be_assigned(app, eng, run):
    signed_up(app, "eng_two", "engineer")
    assert eng.post(f"/api/runs/{run['id']}/reviewers", json={"username": "ghost"}).status_code == 404
    assert eng.post(f"/api/runs/{run['id']}/reviewers", json={"username": "eng_two"}).status_code == 422
    # An unknown reviewer at creation time stops the run before any agent is called.
    calls = len(app.state.orchestrator.llm.calls)
    r = eng.post("/api/runs", json={"text": SRS, "guidelines": GUIDELINES, "reviewers": ["ghost"]})
    assert r.status_code == 404 and len(app.state.orchestrator.llm.calls) == calls


def test_only_the_owner_engineer_manages_reviewers(app, rev, run):
    other_eng = signed_up(app, "eng_other", "engineer")
    assert other_eng.post(f"/api/runs/{run['id']}/reviewers", json={"username": "rev_omar"}).status_code == 404
    assert rev.post(f"/api/runs/{run['id']}/reviewers", json={"username": "rev_omar"}).status_code == 403


def test_decision_records_the_reviewer(rev, run):
    fid = run["findings"][0]["id"]
    after = rev.post(f"/api/runs/{run['id']}/findings/{fid}/decision", json={"decision": "accept"}).json()
    assert after["decisions"][0]["username"] == "rev_omar" and after["decisions"][0]["role"] == "reviewer"


# ---------- upload ----------
def test_upload_rules(eng, rev):
    form = {"guidelines": GUIDELINES, "reviewers": "rev_omar"}
    ok = eng.post("/api/runs/upload", files={"file": ("srs.md", SRS.encode(), "text/markdown")}, data=form)
    assert ok.status_code == 200 and ok.json()["title"] == "srs"
    pdf = eng.post("/api/runs/upload", files={"file": ("srs.pdf", b"%PDF", "application/pdf")}, data=form)
    assert pdf.status_code == 415
    big = eng.post("/api/runs/upload", files={"file": ("big.txt", b"a" * 200_001, "text/plain")}, data=form)
    assert big.status_code == 413
    edge = ("The system shall export reports as CSV files.\n" * 5000)[:200_000].encode()
    assert len(edge) == 200_000
    assert eng.post("/api/runs/upload", files={"file": ("edge.txt", edge, "text/plain")},
                    data=form).status_code == 200
    arabic = "يجب أن يكون النظام سريعاً وسهل الاستخدام.\n".encode()
    r = eng.post("/api/runs/upload", files={"file": ("ar.txt", arabic, "text/plain")}, data=form)
    assert r.status_code == 422 and "English" in r.json()["detail"]
    no_g = eng.post("/api/runs/upload", files={"file": ("srs.md", SRS.encode(), "text/markdown")})
    assert no_g.status_code == 422


def test_upload_needs_existing_reviewer(eng, rev):
    r = eng.post("/api/runs/upload", files={"file": ("srs.md", SRS.encode(), "text/markdown")},
                 data={"guidelines": GUIDELINES, "reviewers": "nobody_here"})
    assert r.status_code == 404


# ---------- decisions, tests, export ----------
@pytest.mark.parametrize("reason,status", [(None, 422), ("x" * 9, 422), ("x" * 10, 200), ("x" * 500, 200),
                                           ("x" * 501, 422)])
def test_reject_reason_boundaries(rev, run, reason, status):
    fid = run["findings"][0]["id"]
    r = rev.post(f"/api/runs/{run['id']}/findings/{fid}/decision", json={"decision": "reject", "reason": reason})
    assert r.status_code == status


def test_edit_needs_text(rev, run):
    fid = run["findings"][0]["id"]
    assert rev.post(f"/api/runs/{run['id']}/findings/{fid}/decision", json={"decision": "edit"}).status_code == 422


def test_accepting_a_rewrite_changes_final_text(rev, run):
    s1 = next(f for f in run["findings"] if f["rule_id"] == "S1")
    after = rev.post(f"/api/runs/{run['id']}/findings/{s1['id']}/decision", json={"decision": "accept"}).json()
    req = next(q for q in after["requirements"] if q["id"] == s1["req_id"])
    assert req["final_text"] == s1["suggestion"] and req["text"] == "Passwords shall be stored."


def test_decisions_are_append_only_history(rev, run):
    fid = run["findings"][0]["id"]
    url = f"/api/runs/{run['id']}/findings/{fid}/decision"
    rev.post(url, json={"decision": "reject", "reason": "Not a real problem here."})
    after = rev.post(url, json={"decision": "accept"}).json()
    assert [d["decision"] for d in after["decisions"]] == ["reject", "accept"]
    assert next(f for f in after["findings"] if f["id"] == fid)["status"] == "accept"


def test_unknown_finding_and_run(eng, rev, run):
    assert rev.post(f"/api/runs/{run['id']}/findings/F-999/decision",
                    json={"decision": "accept"}).status_code == 404
    assert eng.get("/api/runs/999").status_code == 404


def decide_all(rev, run):
    for f in run["findings"]:
        rev.post(f"/api/runs/{run['id']}/findings/{f['id']}/decision", json={"decision": "accept"})


def test_tests_only_for_ready_requirements(eng, rev):
    # Without a guideline that REQ-02 breaks, REQ-02 has no findings, so it is ready immediately.
    run = eng.post("/api/runs", json={"text": SRS, "guidelines": "Write requirements in English.",
                                      "reviewers": ["rev_omar"]}).json()
    r = rev.post(f"/api/runs/{run['id']}/tests").json()
    assert {t["req_id"] for t in r["tests"]} == {"REQ-02"}
    decide_all(rev, run)
    r = rev.post(f"/api/runs/{run['id']}/tests").json()
    assert {t["req_id"] for t in r["tests"]} == {"REQ-01", "REQ-02", "REQ-03"}
    assert rev.post(f"/api/runs/{run['id']}/tests").status_code == 409   # nothing left


def test_test_decision(rev, run):
    decide_all(rev, run)
    r = rev.post(f"/api/runs/{run['id']}/tests").json()
    tid = r["tests"][0]["id"]
    out = rev.post(f"/api/runs/{run['id']}/tests/{tid}/decision", json={"decision": "accept"}).json()
    assert out["tests"][0]["status"] == "accept"


def test_export_blocked_until_all_decided(eng, rev, run):
    blocked = eng.get(f"/api/runs/{run['id']}/report.md")
    assert blocked.status_code == 409 and str(len(run["findings"])) in blocked.json()["detail"]
    decide_all(rev, run)
    for c in (eng, rev):
        report = c.get(f"/api/runs/{run['id']}/report.md").text
        assert report.startswith("# ReqGuard review report") and "REQ-01" in report
        assert "Decision: accepted" in report and "Engineer: eng_amal" in report
        assert "Reviewers: rev_omar" in report and "Company guidelines used" in report


def test_pipeline_error_returns_422(eng):
    r = eng.post("/api/runs", json={"text": "# heading only", "guidelines": GUIDELINES})
    assert r.status_code == 422 and "No requirements" in r.json()["detail"]


def test_second_rewrite_does_not_overwrite_a_revised_requirement(rev, run):
    # REQ-01 "Passwords shall be stored." has S1 and R6 findings, each with a suggested rewrite.
    s1 = next(f for f in run["findings"] if f["rule_id"] == "S1")
    r6 = next(f for f in run["findings"] if f["rule_id"] == "R6")
    base = f"/api/runs/{run['id']}/findings/"
    rev.post(base + s1["id"] + "/decision", json={"decision": "accept"})
    after = rev.post(base + r6["id"] + "/decision", json={"decision": "accept"}).json()
    assert after["requirements"][0]["final_text"] == s1["suggestion"]


# ---------- pages, health, hosting ----------
def test_health_reports_model(app):
    assert TestClient(app).get("/api/health").json() == {"status": "ok", "llm": "mock"}


def test_landing_and_app_pages(app):
    c = TestClient(app)
    landing = c.get("/")
    assert landing.status_code == 200 and "ReqGuard" in landing.text and "/app" in landing.text
    page = c.get("/app")
    assert page.status_code == 200 and "/api/auth/me" in page.text


def test_secure_cookie_over_https(app, monkeypatch):
    c = TestClient(app, base_url="https://reqguard.example")
    r = c.post("/api/auth/signup", json={"username": "https_user", "password": "longenough", "role": "engineer"})
    cookie = r.headers["set-cookie"].lower()
    assert "secure" in cookie and "httponly" in cookie and "samesite=lax" in cookie
    plain = TestClient(app).post("/api/auth/signup", json={"username": "http_user", "password": "longenough",
                                                           "role": "engineer"})
    assert "secure" not in plain.headers["set-cookie"].lower()


def test_old_database_is_migrated(tmp_path):
    import sqlite3
    path = str(tmp_path / "old.db")
    db = sqlite3.connect(path)
    db.executescript("CREATE TABLE runs (id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT NOT NULL,"
                     " source_type TEXT NOT NULL, source_text TEXT NOT NULL, score INTEGER, grade TEXT,"
                     " summary TEXT, usage_json TEXT, errors_json TEXT, dropped_json TEXT);"
                     "CREATE TABLE decisions (id INTEGER PRIMARY KEY AUTOINCREMENT, run_id INTEGER NOT NULL,"
                     " target_type TEXT NOT NULL, target_id TEXT NOT NULL, decision TEXT NOT NULL, reason TEXT,"
                     " new_text TEXT, role TEXT NOT NULL, created_at TEXT NOT NULL);")
    db.close()
    s = Store(path)
    cols = {r[1] for r in s._db.execute("PRAGMA table_info(runs)")}
    assert {"title", "owner_id", "guidelines"} <= cols
