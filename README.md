# Grupo Sazón — AI candidate screening agent

Monorepo: a Python API (`api/`, uv workspace) and a React web app (`web/`, pnpm workspace).
Architecture and design decisions: [APPROACH.md](APPROACH.md).

## Prerequisites

The toolchain is pinned in [`.prototools`](.prototools) (Python 3.15, Node 26, pnpm 12, uv 0.13).
With [proto](https://moonrepo.dev/proto) installed:

```bash
proto install
```

## Setup

```bash
uv sync
```

```bash
pnpm install
```

```bash
cp .env.example .env
```

Then add the API key for the provider in `SAZON_LLM_MODEL`.

```bash
pnpm db:migrate
```

## Develop

Run the API (http://localhost:8000) and the web app (http://localhost:5173) together:

```bash
pnpm dev
```

After changing an API endpoint, regenerate the web app's typed client (Orval → TanStack Query hooks):

```bash
pnpm gen:api-types
```

## Checks

Lint (Biome, ruff, import-linter architecture contracts), type checks (ty, TypeScript 7) and tests (pytest, Vitest):

```bash
pnpm check
```

After pulling new migrations, update the local database (Alembic; the SQLite files live at the repository root):

```bash
pnpm db:migrate
```

## Layout

```
api/     FastAPI + SQLModel + PydanticAI + DBOS, hexagonal + DDD (see APPROACH.md §3.7)
web/     React 19 + TypeScript 7 + Vite 8 + Tailwind 4 + TanStack Query
```
