# Grupo Sazón — AI candidate screening agent

Monorepo: a Python API (`api/`, uv workspace) and a React web app (`web/`, pnpm workspace).
Architecture and design decisions: [docs/architecture.md](docs/architecture.md).

## Prerequisites

The toolchain is pinned in [`.prototools`](.prototools) (Python 3.14, Node 26, pnpm 12, uv 0.13).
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

To try the recruiter dashboard with realistic data, add the demo screenings and candidates. About sixty applicants go through the real screening flow, with scripted stand-ins for the LLM, so no API key is needed. It runs once per database:

```bash
pnpm seed
```

Voice is optional. To let applicants speak their answers and listen to Sofía's, download the speech models (about 900 MB, once; they go in `models/`, which git ignores):

```bash
pnpm models:fetch
```

The API turns voice on when it finds them. A mic button appears in the chat and each of Sofía's messages gets a Listen button. Set `SAZON_VOICE=false` to keep the models out of memory.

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
api/     FastAPI + SQLModel + PydanticAI + DBOS, hexagonal + DDD (see docs/architecture.md §3.7)
web/     React 19 + TypeScript 7 + Vite 8 + Tailwind 4 + TanStack Query
```
