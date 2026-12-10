# ADR-007: Accounts, roles and project membership

- **Status:** Accepted (supersedes the X-Role header of v0.2)
- **Date:** 2026-12-10
- **Deciders:** Abderrahmane Benfatah, Omar Ramadhan
- **Related requirements:** FR-12 (role-based access)

## Context and problem

In v0.2 the role was a toggle in the interface, sent as an `X-Role` header. Anyone could act as anyone, and every run was visible to everyone. The instructor asked for sign-up, sign-in and sign-out with two roles, Engineer and Reviewer. Each user sees only their own interface. The engineer who adds an SRS adds a reviewer to the project by username, and the reviewer then reviews it from their own interface.

## Decision

- **Accounts:** `users` table with a unique username (case-insensitive), a role chosen at sign-up (`engineer` or `reviewer`) and a password hash. Hashing uses **scrypt** from Python's `hashlib`, with a random 16-byte salt per user. The cost parameters are stored in each hash, so they can be raised later. No new dependency (RULES.md).
- **Sessions:** a random 256-bit token in an HttpOnly, SameSite=Lax cookie. It is Secure over HTTPS and lasts 7 days. The `sessions` table stores only the token's SHA-256, so a leaked database cannot be used to sign in. Sign-out deletes the server-side session.
- **Projects:** a run is a project owned by the engineer who created it (`runs.owner_id`). Reviewers are attached in `run_reviewers`. Engineers list their own runs; reviewers list the runs they are attached to. Every run endpoint answers 404 to anyone else, so a project's existence is not revealed.
- **Assignment:** the engineer gives reviewer usernames when creating the project, or later from the Team panel. An unknown name answers 404; an engineer account answers 422. Both are checked before any agent is called.
- **Decisions** record the reviewer's username next to the role and stay append-only (FR-09).
- **Migration:** a v0.2 database gets the new columns on start-up. Its old runs have no owner and are visible to nobody.

## Consequences

- **Positive:** real separation of duties: the engineer cannot decide findings, and the reviewer cannot start reviews. Each user has a private workspace, and decisions are attributable to a person.
- **Accepted downside:** no password reset, e-mail verification or rate limiting, and anyone with the URL can sign up. A person who needs both roles uses two accounts. These are acceptable for a course project and are listed in the README limitations.
- **Rejected:** a third-party auth provider (OAuth) or an auth library. Either adds a dependency and external set-up for the graders, and the standard library covers what is needed.

## Y-statement

In the context of a shared, hosted ReqGuard, facing the need for private projects and separate engineer and reviewer duties, we decided on username/password accounts with one role each, cookie sessions and per-project reviewer membership, built on the standard library, accepting the lack of password reset and rate limiting.
