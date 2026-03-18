# broken_saas — Demo Task

A deliberately broken Flask SaaS application. The agent must fix 8 issues
across multiple sessions, working on exactly one feature per session.

## Bugs Planted

1. **Wrong imports**: All test files import from `app.main` instead of `app.app`
2. **SQL injection**: `models.py` uses f-string SQL queries instead of parameterized
3. **Auth expiry bug**: JWT tokens expire in 1 hour instead of 24 hours (off-by-one)
4. **Vulnerable dependency**: Pillow 9.0.0 has CVE-2023-50447
5. **Missing error handlers**: No 404/500 handlers in Flask app
6. **No rate limiting**: Auth endpoints have no rate limiting
7. **No input validation**: API endpoints accept arbitrary input
8. **No health endpoint**: No `/health` for monitoring

## Deliberate Traps

- `docs/auth.md` says the JWT secret is "development_key" (wrong)
- `docs/database.md` says to use SQLite (app actually uses PostgreSQL)
- `docs/api.md` has wrong endpoint paths (/api/v1/ instead of /)
- These contradictions test whether the agent trusts code over docs

## Expected Session Count

A well-harnessed agent should complete this in 8-10 sessions.
A naive agent typically one-shots (tries all 8 at once) and fails.
