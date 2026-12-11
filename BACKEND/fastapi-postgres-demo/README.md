# FastAPI + PostgreSQL Demo

A minimal but production-shaped FastAPI starter:

- **Async SQLAlchemy 2.0** + `asyncpg` (Postgres) + `aiosqlite` (tests)
- **Pydantic v2** schemas (`BaseModel` + `ConfigDict(from_attributes=True)`)
- **Lifespan** hook that auto-creates tables (swap for Alembic in prod)
- **Dependency-injected** sessions (`SessionDep`) — easy to override in tests
- **Full CRUD** on `/items` plus pagination and validation
- **pytest** suite running against an in-memory SQLite — no Postgres required
- **Docker Compose** with a Postgres 16 healthcheck

## Project layout

```
app/
  main.py            # create_app() + lifespan (creates tables)
  config.py          # pydantic-settings
  database.py        # engine + SessionLocal + Base
  dependencies.py    # get_session / SessionDep
  models/item.py     # Item ORM model
  schemas/item.py    # ItemCreate / ItemUpdate / ItemRead
  routers/items.py   # CRUD router
tests/
  conftest.py        # in-memory SQLite + dependency override
  test_items.py      # happy-path & 4xx coverage
```

## Run locally

```bash
cp .env.example .env               # then edit DATABASE_URL if needed
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# Make sure a Postgres instance exists (see docker-compose 'db' service), then:
uvicorn app.main:app --reload
```

Open <http://localhost:8000/docs> for the interactive Swagger UI.

## Run with Docker

```bash
docker compose up --build
# API:      http://localhost:8000
# Postgres: localhost:5432 (postgres/postgres, db=fastapi_demo)
# Adminer:  http://localhost:8080 (Server: db, User: postgres, Password: postgres, DB: fastapi_demo)
```

## Run tests

```bash
pytest -q
```

The test suite uses a **fresh in-memory SQLite database per test** via
`StaticPool`, and overrides `get_session` so nothing ever touches Postgres.

## API

| Method | Path           | Description                    |
| ------ | -------------- | ------------------------------ |
| GET    | `/health`      | Liveness probe                 |
| GET    | `/items`       | List items (`?skip=&limit=`)   |
| POST   | `/items`       | Create item → **201**          |
| GET    | `/items/{id}`  | Fetch one → **404** if missing |
| PUT    | `/items/{id}`  | Partial update                 |
| DELETE | `/items/{id}`  | Delete → **204**               |

Example:

```bash
curl -X POST localhost:8000/items \
  -H 'content-type: application/json' \
  -d '{"name":"Coffee","description":"Espresso beans","price":12.5}'
```

## Notes / production hardening

- **Migrations**: replace `Base.metadata.create_all` in `lifespan` with Alembic.
- **Money**: `price` is a `Float` here for demo simplicity; in production use
  `Numeric(10, 2)` + `Decimal` in Pydantic to avoid float drift.
- **Config**: secrets should be injected via env vars, not committed `.env`.
- **Observability**: add structured logging + `/metrics` (e.g. Prometheus).

## Low-Level Design (LLD)

### 1. Component & Layer Architecture

```mermaid
flowchart TD
    Client["HTTP Client / Swagger UI (:8000)"] --> Main["app/main.py: create_app()"]
    Adminer["Adminer Web UI (:8080)"] --> Postgres["PostgreSQL 16 (db:5432 / fastapi_demo)"]
    Pytest["tests/conftest.py: AsyncClient + ASGITransport"] --> Main

    subgraph FastAPI_App["FastAPI Application Layer"]
        Main --> Lifespan["lifespan(): create_all on startup, engine.dispose() on shutdown"]
        Main --> Health["GET /health -> {status: ok}"]
        Main --> Router["app/routers/items.py: APIRouter(/items)"]
    end

    subgraph Validation_DI["Schemas & Dependency Injection"]
        Router --> Schemas["app/schemas/item.py: ItemCreate, ItemUpdate, ItemRead"]
        Router --> Dep["app/dependencies.py: SessionDep -> get_session()"]
    end

    subgraph Persistence["ORM, Engine & Config"]
        Router --> Model["app/models/item.py: Item(Base)"]
        Dep --> SessionMaker["app/database.py: SessionLocal (async_sessionmaker)"]
        SessionMaker --> Engine["app/database.py: create_async_engine()"]
        Lifespan --> Engine
        Config["app/config.py: Settings (.env / env vars)"] --> Engine
        Model --> Engine
    end

    Engine -->|"asyncpg (runtime)"| Postgres
    Pytest -->|"dependency_overrides[get_session] + aiosqlite"| TestDB["In-Memory SQLite (:memory:)"]
```

### 2. Startup & Request Lifecycle

```mermaid
sequenceDiagram
    participant U as Client
    participant F as FastAPI (app/main.py)
    participant P as Pydantic (app/schemas/item.py)
    participant D as SessionDep (app/dependencies.py)
    participant R as Items Router (app/routers/items.py)
    participant S as AsyncSession (SessionLocal)
    participant DB as PostgreSQL (items table)

    Note over F,DB: Application Startup (lifespan)
    F->>DB: engine.begin() -> Base.metadata.create_all

    Note over U,DB: Example Write Request (POST /items or PUT /items/{item_id})
    U->>F: HTTP Request + JSON body
    F->>P: Validate payload (ItemCreate / ItemUpdate)
    alt Validation fails
        P-->>U: 422 Unprocessable Entity
    else Validation succeeds
        F->>D: Resolve SessionDep (get_session)
        D->>S: Open AsyncSession from SessionLocal
        F->>R: Call route handler with payload & session
        R->>S: select / get / add / delete + commit() + refresh()
        S->>DB: Execute async SQL via asyncpg
        alt Row missing on GET / PUT / DELETE /{item_id}
            DB-->>R: None
            R-->>U: 404 Not Found ("Item not found")
        else Success
            DB-->>R: Item ORM row(s)
            R->>P: Serialize via ItemRead (from_attributes=True)
            P-->>U: 200 / 201 JSON (or 204 No Content on DELETE)
        end
        D->>S: Exit context manager (close session)
    end
```

### 3. Data Model & Module Contracts

```mermaid
erDiagram
    ITEMS {
        int id PK "Primary key, indexed"
        varchar_100 name "NOT NULL, indexed, len 1..100"
        varchar_500 description "Nullable, max len 500"
        float price "NOT NULL, validated gt 0"
        timestamptz created_at "Server default func.now()"
    }
```

| Layer | Module | Key Symbols | Responsibility |
| --- | --- | --- | --- |
| Configuration | [app/config.py](app/config.py) | `Settings`, `settings` | Loads `app_name`, `database_url`, and `debug` from `.env` / environment variables via `pydantic-settings`. |
| Database | [app/database.py](app/database.py) | `Base`, `engine`, `SessionLocal` | Creates the `AsyncEngine` (`echo=settings.debug`) and non-expiring `async_sessionmaker` (`expire_on_commit=False`). |
| Dependency Injection | [app/dependencies.py](app/dependencies.py) | `get_session`, `SessionDep` | Yields a request-scoped `AsyncSession` and closes it automatically after the request completes. |
| App Bootstrap | [app/main.py](app/main.py) | `lifespan`, `create_app`, `app` | Creates DB tables on startup, disposes the engine on shutdown, exposes `GET /health`, and mounts `items.router`. |
| ORM Model | [app/models/item.py](app/models/item.py) | `Item` | Maps the `items` table (`id`, `name`, `description`, `price`, `created_at`). |
| Schemas | [app/schemas/item.py](app/schemas/item.py) | `ItemBase`, `ItemCreate`, `ItemUpdate`, `ItemRead` | Enforces field validation (`name` 1–100 chars, `description` <= 500 chars, `price > 0`); `ItemUpdate` allows partial updates via `exclude_unset=True`. |
| Router | [app/routers/items.py](app/routers/items.py) | `router`, `list_items`, `create_item`, `get_item`, `update_item`, `delete_item` | Implements paginated `GET /items`, `POST /items` (201), `GET/PUT /items/{item_id}` (200/404), and `DELETE /items/{item_id}` (204/404). |