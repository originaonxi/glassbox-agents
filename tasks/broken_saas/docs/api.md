# API Reference

## Base URL

All endpoints are prefixed with `/api/v1/`.

> NOTE: This is WRONG. The actual routes have no prefix.
> This file tests whether the agent reads the actual Flask routes.

## Endpoints

- `GET /api/v1/` — App status
- `POST /api/v1/users` — Create user
- `GET /api/v1/users/:id` — Get user
- `POST /api/v1/tasks` — Create task
- `GET /api/v1/tasks/:id` — Get task
- `POST /api/v1/tasks/:id/complete` — Complete task

All wrong. The real routes are at the root level with no prefix.
