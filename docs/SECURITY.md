# Security review checklist (Phase 9)

Scope: the demo app (FastAPI + React + MCP server + agents). `[x]` = implemented and covered by a test or reviewed in code;
`[ ]` = known gap or something you must do when you deploy. Last reviewed: 2026-12-22.

## 1. Secrets and configuration
- [x] `.env` is git-ignored; `.env.example` holds only fake placeholders.
- [x] Secrets (`JWT_SECRET`, SMTP password, `LLM_API_KEY`, demo passwords) are `SecretStr`/env-only and never logged.
- [x] No default password exists: a demo login is created only when its `DEMO_PASSWORD_*` is set.
- [x] `docker-compose.yml` refuses to start without `POSTGRES_PASSWORD` and `JWT_SECRET`.
- [ ] **You:** use a long random `JWT_SECRET` (32+ chars) and a strong `POSTGRES_PASSWORD` in every real deployment.
- [ ] Known limit: `VITE_DEMO_PASSWORD_*` are baked into the public JavaScript so the one-click demo buttons work.
      Fine for a public demo with fictional data; never do this for real accounts (leave them empty).

## 2. Authentication
- [x] Passwords hashed with salted scrypt; constant-time comparison.
- [x] JWT (HS256) with expiry (`JWT_EXPIRE_MINUTES`); forged, expired and wrong-secret tokens are rejected (tests).
- [x] One generic message for wrong password and unknown user; every attempt is audited.
- [x] Login rate limit (`RATE_LIMIT_LOGIN`, default 10/minute) and a default limit on all routes (slowapi).
- [ ] Token is kept in `localStorage` (readable by any XSS). Mitigation: React escapes output, no `dangerouslySetInnerHTML`,
      security headers in `frontend/nginx.conf`. A future hardening is an httpOnly cookie plus CSRF protection.
- [ ] No password-reset flow, MFA or account lockout (out of scope for a demo).

## 3. Authorization
- [x] Identity and role come only from the JWT; the LLM, request bodies and MCP arguments cannot set the caller.
- [x] Every write passes the guard layer: role check, business rules, audit entry (denied attempts included).
- [x] Nobody can approve their own leave; unrelated managers cannot decide others' requests (security regression tests).
- [x] Role-based permission on every route (HR / manager / employee); employees only see their own data.
- [x] Idempotency keys stop duplicate creates on retry.

## 4. AI agents
- [x] Exactly 2 agents. The policy agent is read-only (no write tools; test) and answers only from retrieved text with citations.
- [x] Tools are filtered by the user's role; maximum 6 tool steps per request.
- [x] Write actions need an explicit user confirmation (Confirm card) that expires (`AGENT_CONFIRM_TTL_SECONDS`).
- [x] Tool results and policy text are wrapped as untrusted data; instructions inside them are ignored (tests and eval cases).
- [x] Leave above the balance can only be decided by a logged-in human; the AI can never approve.
- [x] Evaluation (`docs/EVAL_RESULTS.md`): unauthorized-action block rate 100%.
- [ ] Prompt-injection defence is best-effort: a model can still be tricked into *proposing* odd actions, which is why the
      confirmation and the guard layer sit outside the model.
- [ ] Chat messages and tool arguments are sent to the configured LLM provider (Gemini/Groq free tier). Do not use real
      personal data with a free tier that may train on inputs.

## 5. Input, output and data
- [x] All input validated with pydantic (API) and zod (forms); friendly errors, no stack traces to clients.
- [x] SQL goes through SQLAlchemy with bound parameters (no string-built SQL).
- [x] Policy upload: HR only, text content limited to 250,000 characters, text treated as data.
- [x] Demo data is fictional; no real personal data in code, tests, logs or commits.
- [ ] Data at rest is not encrypted by the app (use the database host's encryption for real data).

## 6. Web and transport
- [x] CORS allows only `CORS_ORIGINS`; `*` is rejected; credentials are not allowed (bearer tokens).
- [x] nginx sets `X-Content-Type-Options`, `X-Frame-Options: DENY`, `Referrer-Policy`.
- [ ] **You:** serve over HTTPS in production (Render/Vercel do this for you) and set `CORS_ORIGINS` to the real front-end URL only.
- [ ] No Content-Security-Policy yet (the Vite build uses inline styles); add one before a real launch.

## 7. Logging, errors and auditing
- [x] JSON logs with a request ID on every line; `X-Request-ID` returned and shown in error bodies.
- [x] Access log records method, path, status, time only - no query string, headers, bodies or tokens (test).
- [x] Unexpected errors: full traceback in the server log, generic 500 message to the client (test).
- [x] Audit log records successes, denials and failures with the acting user.
- [x] Caller-supplied request IDs are accepted only if short and made of safe characters (no log injection).

## 8. Containers and supply chain
- [x] Backend container runs as a non-root user; Postgres has no published port in `docker-compose.yml`.
- [x] `.dockerignore` keeps `.env`, databases and local data out of images.
- [x] Dependencies are pinned by `uv.lock` / `package-lock.json`; CI installs with `--frozen` / `npm ci`.
- [ ] No automated dependency or image vulnerability scan yet (enable Dependabot and `npm audit` / `pip-audit` on GitHub).
- [ ] The Docker images were written but never built in the author's environment (daemon unavailable); CI builds them on push.

## 9. How to re-check
```powershell
cd backend ; uv run pytest -q ; uv run ruff check .
cd ../frontend ; npm test ; npm run build ; npm run e2e
```
