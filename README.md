# ReqGuard

A multi-agent requirements review crew. An engineer gives it an SRS (or just a project idea) together with their **company's requirement guidelines**, and nine agents review it: Python rules check first, AI specialists add advice and rewrites, a Guidelines agent checks every requirement against the company's guidelines, and the reviewer the engineer invited accepts, edits or rejects every finding before acceptance tests are written and a report is exported.

**What changed in v0.3** (after the project discussion):

1. **Accounts.** Sign up as an **Engineer** or a **Reviewer**, sign in, sign out. Each user sees only their own interface and their own projects. The engineer adds reviewers to a project by **username**; the project then appears in that reviewer's list. See [ADR-007](docs/adr/ADR-007-accounts-and-projects.md).
2. **Landing page** at `/`; the app moved to `/app`.
3. **Ninth agent: Guidelines.** Company guidelines are required with every SRS or idea. They shape the Idea-to-SRS draft and the extraction, and the Guidelines agent checks every requirement for compliance (deterministic G1–G4 checks plus AI). See [ADR-006](docs/adr/ADR-006-company-guidelines-agent.md).
4. **Ready for Render** (`render.yaml`). See [Deploy on Render](#deploy-on-render) and [ADR-008](docs/adr/ADR-008-render-hosting.md).

**Team:** Abderrahmane Benfatah (444106928), Omar Ramadhan (444106902) · SWE 485, King Saud University · Python 3.12+

## For the grader (5 minutes)

**You need:** Python 3.12+. For the AI agents, also **DevAI Desktop** open and signed in. Without DevAI the app still runs on an offline mock model (rules, score and review all work; no AI advice).

**1. Install and run the tests**

```bash
python -m venv .venv
.venv\Scripts\activate             # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python -m pytest -q                # 149 tests, offline, about 5 s
```

**2. Put the 9 agents into your DevAI** (skip this step to run offline)

```bash
copy .env.example .env             # macOS/Linux: cp .env.example .env
python -m reqguard.devai setup     # creates the 9 reqguard-* agents and flows in DevAI
python -m reqguard.devai ping      # one real agent call; prints the reply
```

**3. Start the app**

```bash
uvicorn reqguard.api:app
```

Open http://127.0.0.1:8000 for the landing page, then **Get started** (or go to http://127.0.0.1:8000/app). The top bar shows `model: devai-flow` (or `mock` when offline).

**4. Try it.** Use two browser windows (one normal, one private) so both accounts can be signed in at once.

- Window 1: create a **Reviewer** account, for example `omar_r`.
- Window 2: create an **Engineer** account. In **1 Requirements**, paste this SRS. In **2 Company guidelines**, press **Load example**. In **3 Project & reviewer**, type `omar_r`. Press **Run review** (about 40 s with DevAI):

```text
Users shall create study room bookings.
The system should respond quickly.
A session shall time out after 20 minutes.
The session shall end after 1 hour of inactivity.
The system shall store each student's phone number.
Passwords shall be saved.
The system shall support students, staff, etc.
The admin shall approve bookings and must send a confirmation email.
The system shall export reports as CSV files.
The system shall export the reports as CSV files.
```

Expected with the example guidelines: **score 57, "High risk", 21 rule findings, 8 of them from the Guidelines agent** (G1 forbidden word, G2 "shall", G4 opening). The score uses the deterministic rules only, so it is the same with or without DevAI; AI advisory findings are added when DevAI is on. (Through the CLI without guidelines, the same SRS gives 69 with 13 rule findings.)

Then in window 1 (reviewer), open the project under **Assigned to me**, accept, edit or reject each finding, press **Generate tests**, and **Export report**. Either account can export once every finding is decided; the report names the engineer, the reviewers and the guidelines used.

If you see "DevAI returned an empty reply", DevAI cannot reach its model: check the network or VPN and the DevAI sign-in. ReqGuard talks to DevAI directly and ignores proxy settings, so a VPN that sets a system proxy does not break the local calls.

Full explanation of the design and code: [docs/PROJECT_GUIDE.md](docs/PROJECT_GUIDE.md).

---

## Quick start

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate      macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn reqguard.api:app --reload
```

Open http://127.0.0.1:8000 (landing page) or http://127.0.0.1:8000/app. It runs with the **offline mock model** by default, so no key is needed.

1. Create a **Reviewer** account in one browser window and an **Engineer** account in another (private window).
2. As the engineer, paste the example SRS (or upload a `.txt`/`.md`, or type an idea), add the company guidelines (paste, **Load file** or **Load example**), type the reviewer's username, and press **Run review**. You can add or remove reviewers later from the project's **Team** panel.
3. As the reviewer, open the project under **Assigned to me**. Accept, edit or reject each finding. A rejection needs a reason of 10–500 characters.
4. Press **Generate tests**, approve or reject each Given–When–Then test.
5. Press **Export report** (blocked until every finding is decided).
6. **Sign out** is at the top right.

Command line, without the web app:

```bash
python -m reqguard review benchmark/srs_inventory_v1.md
python -m reqguard review benchmark/srs_inventory_v1.md --guidelines my-company-guidelines.md
python -m reqguard idea "A mobile app for students to book study rooms" --guidelines my-company-guidelines.md
python -m reqguard.bench          # rule precision / recall on the labelled benchmark
python -m pytest -q               # 149 tests
```

Lint (dev only, not in `requirements.txt`): `pip install ruff`, then `ruff check .`

## Run with DevAI

With DevAI, all nine agents run as **DevAI agents inside DevAI flows** on your machine. The Python orchestrator still runs the fixed order, the rules, the grounding check, the store, the API and the UI. Only the language-model calls go to DevAI.

1. Open **DevAI Desktop**. It serves the flow API on port 7583 and the host on port 7588.
2. Copy `.env.example` to `.env` (never commit `.env`). It already contains `REQGUARD_LLM=devai`. `.env` is read automatically by the CLI and the web app.
3. Deploy the agents and flows once, and again after every change to `reqguard/prompts/*.md`:

```bash
python -m reqguard.devai setup    # create/update the 9 agents and 9 flows, then verify them
python -m reqguard.devai check    # does each agent/flow exist, and does it match prompts/*.md?
python -m reqguard.devai ping     # run the extractor flow on one line: reply + duration
python -m reqguard review benchmark/srs_inventory_v1.md
uvicorn reqguard.api:app --reload # the web app now uses DevAI too
```

`REQGUARD_LOG=INFO python -m reqguard review ...` logs when each agent call starts and ends.

**What `setup` creates.** It only touches ids that start with `reqguard-`, so your other DevAI agents and flows are left alone.

| DevAI object | Content |
|---|---|
| Agent `reqguard-<name>` (×9) | Instructions = `prompts/<name>.md` + `prompts/_shared.md` + "Do not use any tools. Answer only from the message." Tools: `read_file`, `list_directory`, `todo_read`. That is the smallest set DevAI allows, because an empty tool list gives an agent DevAI's full default set. Temperature 0. |
| Flow `reqguard-<name>` (×9) | Webhook trigger → agent node (prompt `{{trigger.payload.message}}`) → text output. Working directory: the empty folder `~/.devai/playground/reqguard-sandbox`, so the read/list tools see nothing. |

**One agent call:** `POST /webhook/reqguard-<name>` with `{"message": "<the agent's input>"}`, then `GET /api/flows/reqguard-<name>/runs/<runId>` every second until the run ends. The reply is the agent step's `output`; it goes through the same JSON validation and retry as before.

- A failed run is retried once.
- A timeout (`REQGUARD_DEVAI_TIMEOUT`, default 180 s) cancels the run.
- If DevAI is closed, the error is "DevAI is not running: open DevAI Desktop".

The four specialists and the Guidelines agent run in parallel in DevAI. A 40-requirement review takes about 40–70 s.

**Which model?** The model is a global DevAI setting (Settings in DevAI Desktop). ReqGuard reads `modelId` from `GET http://127.0.0.1:7588/` once per run and stores it in the run usage. The UI, the report and the CLI show it as "Model: …".

| Variable | Default | Meaning |
|---|---|---|
| `REQGUARD_LLM` | `mock` | `devai`, `mock` or `openai` |
| `REQGUARD_DEVAI_URL` | `http://127.0.0.1:7583` | DevAI flow API (use 127.0.0.1: on Windows `localhost` adds about 2 s per new connection) |
| `REQGUARD_DEVAI_HOST_URL` | `http://127.0.0.1:7588` | DevAI host, read for the model id |
| `REQGUARD_DEVAI_TIMEOUT` | `180` | Seconds to wait for one agent run |

## Use another OpenAI-compatible model

Instead of DevAI, any OpenAI-compatible chat API works, for example DeepSeek. Set these in `.env`:

```
REQGUARD_LLM=openai
REQGUARD_LLM_BASE_URL=https://api.deepseek.com
REQGUARD_LLM_API_KEY=<your key>
REQGUARD_LLM_MODEL=deepseek-chat
```

Any provider that speaks the OpenAI `/chat/completions` format works (OpenAI, DeepSeek, Ollama). If the provider rejects JSON mode, set `REQGUARD_LLM_JSON_MODE=0`.

## How it works

```
idea ──> Idea-to-SRS ─┐
SRS ──────────────────┴─> Extractor ─> grounding check (Python) ─┬─> Functional      ┐
                                                                 ├─> Non-functional  │ parallel: rules first,
                                                                 ├─> Security        │ then AI advice
                                                                 ├─> Consistency     │
                                                                 └─> Guidelines      ┘
                                                     ─> Judge (merge, rank, score) ─> Reviewer decides ─> Test-writer ─> Report

company guidelines (required in the web app) ──> Idea-to-SRS (draft in the company's style)
                                             ──> Extractor   (what counts as a requirement)
                                             ──> Guidelines  (compliance check, G1–G4 + AI)
```

| Agent | Job | Deterministic guard (Python) |
|---|---|---|
| Idea-to-SRS | Drafts an SRS from a short idea | Output must be a list of requirement texts |
| Extractor | Splits the document into requirements | Grounding check: anything not found word for word in the source is dropped |
| Functional | Actor, trigger, failure path, wording | Rules R2, R3, R4, R6, F1 |
| Non-functional | Measurable quality targets | Rules R1, R5 |
| Security | Passwords, sessions, personal data, authentication | Rules S1, S2, S3, S4 (document-level) |
| Consistency | Conflicts and duplicates between requirements | Rules C1, C2 |
| Guidelines | Compliance with the engineer's company guidelines; cites the guideline broken and proposes a compliant rewrite | Rules G1–G4, parsed from the guideline lines that follow a checkable form |
| Judge | Summary for the reviewer | Merge, de-duplicate, rank and score are plain Python. The score counts rule findings only (ADR-005); AI advisory findings are shown and counted separately. Grade gate: any high-severity rule finding caps the grade at "Needs work", 5 or more give "High risk" |
| Test-writer | Given–When–Then acceptance tests | Every test must have given/when/then and a real requirement ID |

Every agent is the same model with its own instructions (`reqguard/prompts/*.md`), a JSON output that is validated, and one retry. Agents never touch the database: only `store.py` writes it. If an AI call fails, the rule findings are kept and the run shows a warning.

| Rule | Detects |
|---|---|
| R1 | Vague quality word with no number (fast, user-friendly, highly…) |
| R2 | Weak modal: should, may, might, could |
| R3 | Open-ended wording: etc, TBD, and/or |
| R4 | Two shall/must clauses in one requirement |
| R5 | Performance or availability with no measurable value |
| R6 | Passive "shall be validated" with no actor |
| F1 | Action (add, create, upload…) with no failure path |
| S1 | Passwords stored with no hashing stated |
| S2 | Session or timeout with no duration |
| S3 | Personal data stored with no protection or access rule |
| S4 | Document has users but no login/authentication requirement |
| C1 | Conflicting time limits on the same topic (e.g. 20 min vs 1 hour session) |
| C2 | Near-duplicate requirements |
| G1 | Uses a term the company guidelines forbid (guideline line like `Do not use "fast" or "etc".`) |
| G2 | Lacks a term the guidelines require (`Every requirement must use "shall".`) |
| G3 | Longer than the guidelines' word limit (`A requirement must be at most 30 words.`) |
| G4 | Does not start the way the guidelines require (`Each requirement must start with "The system".`) |

G-rules exist only when the guidelines contain such lines; everything else in the guidelines is read by the Guidelines agent (AI, advisory). Like all rule findings, G-findings count in the score, so the same SRS and the same guidelines always get the same score.

## Accounts and projects

| | Engineer | Reviewer |
|---|---|---|
| Sign up / sign in / sign out | yes | yes |
| Sees | projects they created (**My projects**) | projects they were added to (**Assigned to me**) |
| Start a review (SRS or idea + guidelines) | yes | no |
| Add / remove reviewers by username | own projects | no |
| Accept / edit / reject findings, write and decide tests | no | assigned projects |
| Export report | own projects | assigned projects |

- A project that belongs to someone else answers "not found", so its existence is not revealed.
- Usernames are 3–32 characters (letters, digits, `.`, `-`, `_`) and unique, ignoring case. Passwords are at least 8 characters.
- Passwords are stored as salted **scrypt** hashes (Python standard library, no new dependency).
- Sign-in sets an **HttpOnly, SameSite=Lax** session cookie (Secure over HTTPS) that lasts 7 days. The database stores only the SHA-256 of the session token. Sign out deletes the session on the server.
- Every decision records the reviewer's username next to the role.
- A database from v0.2 is upgraded in place on start-up. Its old runs have no owner, so no account sees them.

## Deploy on Render

The repository includes a Render Blueprint, [`render.yaml`](render.yaml).

1. Push the repository to GitHub (`.env` is git-ignored; never push keys).
2. In the [Render dashboard](https://dashboard.render.com) choose **New → Blueprint**, connect the GitHub repository, and apply. Render reads `render.yaml`:
   - build: `pip install -r requirements.txt`
   - start: `uvicorn reqguard.api:app --host 0.0.0.0 --port $PORT`
   - health check: `/api/health`, Python 3.12, region Frankfurt
3. Open the `https://<name>.onrender.com` address Render gives you.

**Which model online?** DevAI runs on your own computer, so Render cannot reach it. The Blueprint starts with `REQGUARD_LLM=mock` (rules, scoring, guidelines checks G1–G4, review and export all work; no AI advice). For real AI agents, set in the service's **Environment** tab: `REQGUARD_LLM=openai`, `REQGUARD_LLM_BASE_URL`, `REQGUARD_LLM_API_KEY` and `REQGUARD_LLM_MODEL` (for example DeepSeek, as in [Use another OpenAI-compatible model](#use-another-openai-compatible-model)). Keys go in Render's environment, never in the repository.

**Keeping data.** The free plan has no persistent disk: the file system is reset on every deploy, restart and spin-down (after 15 idle minutes). Accounts and projects are lost then. That is fine for a short demo. To keep them, switch the service to a paid instance, uncomment the `disk` block in `render.yaml`, and set `REQGUARD_DB=/var/data/reqguard.db`. The free instance also takes about a minute to wake after it has been idle.

## Project layout

```
reqguard/
  rules/        rule packs, one per specialist, incl. guidelines.py (G1–G4) (pure functions)
  grounding.py  verbatim grounding check + functional/non-functional classifier
  llm/          DevAI flow client, OpenAI-compatible client, offline mock
  agents/       the nine agents
  prompts/      each agent's instructions (also deployed to DevAI by devai.py)
  devai.py      setup / check / ping for the DevAI agents and flows
  env.py        tiny .env loader
  pipeline.py   orchestrator (fixed order, specialists in parallel)
  store.py      SQLite; decisions are append-only
  api.py        FastAPI endpoints: accounts, projects, Engineer/Reviewer access
  auth.py       password hashing (scrypt) and session tokens
  report.py     Markdown export
  bench.py      precision/recall on the labelled benchmark
  web/          landing.html (the / page) and index.html (the /app single-page interface)
tests/          149 pytest tests
render.yaml     Render Blueprint (hosting)
benchmark/      synthetic SRS with planted defects + labels
docs/           M1 documents (charter, requirements, ADRs, risks, cost model)
```

## Known limitations

- No password reset, e-mail verification or sign-in rate limiting: an account is a username and a password. Anyone who can open the site can sign up.
- A user has one role. To act as both engineer and reviewer, create two accounts.
- Guidelines must be English `.txt`/`.md` text (up to 100 KB), like the SRS. Only guideline lines with quoted terms or a word limit become deterministic G-checks; the rest depend on the AI agent, so with the offline mock they are not checked.
- On Render's free plan, accounts and projects are lost on every restart (see [Deploy on Render](#deploy-on-render)).
- The mock model only adds template rewrites to problems the rules found. It never adds new AI findings, so the "AI advisory" count stays at 0 until a real model is configured.
- English requirements only. PDF and DOCX are not supported.
- Rules flag possible problems by word lists; the reviewer decides. Expect some false positives.
- The benchmark was written by the team, so its precision and recall are optimistic; an independent benchmark is still needed.
- One process with SQLite: fine for a class demo, not for many concurrent users. Keep a single Render instance; SQLite cannot be shared between instances.
- Text containing {{...}} may be altered by DevAI's template engine.
- If the VPN/network is off, DevAI cannot reach its model, yet it marks the agent run "success" with an empty reply. ReqGuard treats an empty reply as a failed run (one retry), then stops with "DevAI returned an empty reply. Check your VPN/network, then DevAI sign-in and model." (`devai ping` shows the same message).
- DevAI cannot run an agent with no tools, so each ReqGuard agent can still read and list files. Its flow runs in an empty sandbox folder, so there is nothing to read (risk RK-12).
- Under DevAI, temperature is ignored and the model is a global DevAI setting, so AI findings vary between runs. The score does not, because it counts rule findings only (ADR-005, risk RK-13).
- The score ignores problems that only the AI found. Read the "AI advisory" count next to the score.
