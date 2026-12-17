# Task Manager API

A FastAPI service for managing tasks with role-based access. Users log in with email and
password and receive a JWT; what they can do with tasks depends on their role. Accounts are
created by admins (there is no public sign-up). An admin panel at `/admin` manages users.

**Stack:** FastAPI, SQLAlchemy 2 (sync), Alembic, PostgreSQL, PyJWT, bcrypt, SQLAdmin.

## Roles

| | user | manager | admin |
|---|---|---|---|
| See tasks | own + assigned to them | all | all |
| Edit tasks | own + assigned to them | all | all |
| Assign / unassign tasks (assignee must be an active `user`) | no | yes | yes |
| Delete tasks | own only | own only | any |
| Create user accounts | no | no | yes |
| Use `/admin` panel | no | no | yes |

Tasks you are not allowed to see return **404**, not 403, so task ids can't be probed.

## Setup (Windows, PowerShell)

Requires Python 3.12+ and a running PostgreSQL.

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
copy .env.example .env
```

Edit `.env`:

| Variable | Meaning |
|---|---|
| `DATABASE_URL` | `postgresql+psycopg://USER:PASSWORD@localhost:5432/taskmanager` |
| `JWT_SECRET` | 32+ random characters: `py -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `JWT_ALGORITHM` | default `HS256` |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | default `30` |

The app refuses to start if `DATABASE_URL` or `JWT_SECRET` is missing or the secret is short.
Real environment variables override `.env` (this is how Docker/Kubernetes will configure it).

Create the empty database once (any Postgres client, or):

```sql
CREATE DATABASE taskmanager;
```

Create the tables, then the first admin (you are asked for the password at a hidden prompt):

```powershell
python -m alembic upgrade head
python -m scripts.create_admin admin@example.com "Admin"
```

## Run

```powershell
python -m uvicorn app.main:app --port 8010 --reload
```

- Interactive API docs: <http://127.0.0.1:8010/docs>
- Admin panel: <http://127.0.0.1:8010/admin>

(Port 8010 is used because 8000 was occupied on the development machine; any free port works.)

`requirements.txt` holds what the app needs at runtime (this is what the Docker image installs).
`requirements-dev.txt` adds the test tools (pytest, pytest-cov, httpx2) for local work and CI.

## Tests

```powershell
python -m pytest
```

226 tests, about 99% coverage (a coverage summary prints at the end and `coverage.xml` is
written). Tests need the local PostgreSQL service running; they use a separate database,
`<your database name>_test`, which is created automatically. The suite refuses to run against
any database whose name does not end in `_test`, so it can never touch real data.

## Run with Docker (app + Nginx + Postgres)

Needs Docker Desktop running. In `.env` add `POSTGRES_PASSWORD=...` (letters and digits only,
it goes inside a URL) next to the existing `JWT_SECRET`. This is a separate, new password for the
Docker database, not your local Postgres one.

One-time: create the self-signed HTTPS certificate in `nginx/certs/` (git-ignored). Needs OpenSSL
(included with Git for Windows; run in Git Bash):

```bash
mkdir -p nginx/certs
openssl req -x509 -newkey rsa:2048 -nodes -days 365 \
  -keyout nginx/certs/localhost.key -out nginx/certs/localhost.crt \
  -subj "/CN=localhost" -addext "subjectAltName=DNS:localhost,IP:127.0.0.1"
```

Then:

```powershell
docker compose up -d --build     # build the image and start everything
docker compose ps                # db, 2x app, nginx running; migrate shows Exited (0) = normal
```

Open <https://localhost/docs> (the browser warns about the self-signed certificate: Advanced,
then Proceed). Admin panel: <https://localhost/admin>.

The Docker database starts empty. Create the first admin once:

```powershell
docker compose exec app python -m scripts.create_admin you@example.com "Your Name"
```

```
Browser --HTTPS 443--> Nginx --HTTP--> app replica 1 \
        --HTTP 80--> redirect to HTTPS   app replica 2 /--> Postgres (volume: pgdata)
```

| Piece | What it does |
|---|---|
| `Dockerfile` | Builds the app image in two stages (install packages, then a small runtime image); runs as a non-root user; has a health check on `/health`. |
| `docker-compose.yml` | `db` (Postgres), `migrate` (applies migrations once, then exits), `app` (2 replicas), `nginx`. Only Nginx is reachable from your PC. |
| `nginx/nginx.conf` | HTTPS termination, HTTP to HTTPS redirect, round-robin across the replicas, and forwarded headers (`X-Forwarded-Proto`, `X-Real-IP`, `X-Request-ID`). |

Useful commands (run in the project folder):

| Command | Effect |
|---|---|
| `docker compose stop` / `docker compose up -d` | stop / start; data is kept |
| `docker compose logs -f app` | live logs from both replicas |
| `docker compose down -v` | remove everything **including the database data** |

The Docker database is separate from your local Postgres: users created in one do not exist in
the other. Its data lives in the Docker volume `task-manager-app_pgdata`.

The response header `X-Upstream-Addr` shows which replica answered (a demo aid that reveals an
internal address; remove it from `nginx/nginx.conf` for production).

## Code quality with SonarQube (local)

Needs Docker Desktop and about 4 GB of free RAM.

```powershell
docker compose -f docker-compose.sonar.yml up -d     # wait 1-2 minutes
```

Open <http://localhost:9000>. First time only: log in as `admin`/`admin`, set a new password,
create a project with key `task-manager`, generate a token and save it as the only line of a file
named `.sonar_token` in the project folder (git-ignored; never commit it).

To scan (Git Bash, project folder):

```bash
python -m pytest
export SONAR_TOKEN="$(tr -d '\r\n ' < .sonar_token)"
MSYS_NO_PATHCONV=1 docker run --rm --network taskmanager_default -e SONAR_TOKEN \
  -e SONAR_HOST_URL=http://sonarqube:9000 \
  -v "$(pwd -W):/usr/src" sonarsource/sonar-scanner-cli
```

Wait for `EXECUTION SUCCESS`, then open the project dashboard. Settings are in
`sonar-project.properties` and `.coveragerc` (relative paths so the Linux scanner can match
`coverage.xml`). Stop it with `docker compose -f docker-compose.sonar.yml stop`.

## CI/CD pipeline (GitHub Actions)

Defined in `.github/workflows/ci.yml`. It runs on every push to `main` or `dev` and on pull
requests into `main`. Each job runs on a fresh GitHub-hosted Linux machine that is deleted
afterwards, so nothing depends on a developer's PC.

```
lint --+
       +--> sonar --> build --> deploy
test --+
```

| Job | What it does | Fails when |
|---|---|---|
| `lint` | `ruff check .` (rules in `ruff.toml`) | any lint finding |
| `test` | starts a throwaway Postgres, runs all tests, saves `coverage.xml` | a test fails or coverage is below 80% |
| `sonar` | starts a temporary SonarQube, sets its own random login and token, scans the code and coverage | the quality gate fails, or there is any bug or vulnerability |
| `build` | builds the Docker image; on `main` also pushes it to GitHub Container Registry | the image does not build |
| `deploy` (`main` only) | pulls the pushed image, starts the whole stack (Nginx, 2 app replicas, Postgres), logs in through Nginx, checks the HTTP-to-HTTPS redirect and that both replicas answer | the stack does not start or a check fails |

- **Image:** `ghcr.io/padmaj20/task-manager`, tagged `latest` and with the commit id
  (`docker pull ghcr.io/padmaj20/task-manager:latest`). Pushed only from `main`.
- **See a run:** repo **Actions** tab, then **CI**, then click a run and a job to read its log.
- **Secrets:** none are stored in the repo. The database password, JWT secret, admin password
  and SonarQube login are random values created inside each job. The registry login uses
  GitHub's built-in token.
- **"Deploy" is a smoke test on the CI machine,** not a long-running server. To deploy to a real
  host, replace the "Start the stack" step in the `deploy` job (for example SSH in and run
  `docker compose pull && docker compose up -d`).
- **SonarQube check:** the default quality gate only judges new code, which is empty on a fresh
  server, so the `sonar` job also fails directly on any bug or vulnerability.
- The workflow uses `checkout@v4`, `setup-python@v5`, `upload-artifact@v4`,
  `download-artifact@v4`, `setup-buildx-action@v3`, `login-action@v3` and
  `build-push-action@v6`. If a run fails with "unable to resolve action", bump that action to
  its current major version.

## Using it

1. In `/docs` click **Authorize**, enter the admin email in `username` and the password.
   This calls `POST /auth/login` for you and attaches the token to every request.
2. `POST /users` with `"role": "manager"` or `"user"` to create accounts.
3. Authorize as those users to create and manage tasks.

| Route | Who | Purpose |
|---|---|---|
| `GET /health` | anyone | liveness check |
| `POST /auth/login` | anyone with an account | form fields `username` (the email) + `password`; returns a JWT |
| `GET /users` | manager, admin | list all users (filters `role`, `is_active`; paging `limit` 1-100, `offset`); use it to find the `id` to assign a task to |
| `GET /users/me`, `PATCH /users/me` | logged in | view profile; change name and/or password (needs `current_password`) |
| `POST /users` | admin | create a user with a role |
| `POST /tasks`, `GET /tasks` | logged in | create; list (filters `status`, `priority`, `assignee_id`; paging `limit` 1-100, `offset`) |
| `GET/PATCH/DELETE /tasks/{id}` | per role table | read, partial update, delete |

Errors: `401` missing/invalid/expired token or wrong credentials, `403` authenticated but not
allowed (or account disabled), `404` task not visible to you, `409` email already exists,
`422` invalid input.

## Design notes

- **Role is read from the database on every request, not stored in the token.** Demoting or
  disabling a user takes effect on their next request, not when the 30-minute token expires.
- **Login does not reveal whether an email exists:** unknown email and wrong password give the
  same error and take the same time.
- **Users are disabled, never deleted** (the database refuses to delete a user who owns tasks).
- **Admin panel** uses its own signed session cookie and re-checks that the user is still an
  active admin on every request. An admin cannot demote or disable themselves there.
- **Every request is logged** as `id METHOD path -> status duration`, and the id is returned in
  the `X-Request-ID` header. Query strings are never logged.

## Layout

```
app/
  main.py          app wiring, middleware, routers, admin
  admin.py         SQLAdmin panel
  middleware.py    request logging
  db.py            engine, session, Base
  core/            config (env settings), security (bcrypt, JWT)
  models/          User, Task tables
  schemas/         request/response validation (Pydantic)
  api/             routes: auth, users, tasks; deps.py = current user + role checks
  services/        shared user logic (create, authenticate)
migrations/        Alembic migrations (run: python -m alembic upgrade head)
scripts/           create_admin.py
tests/             pytest suite (own test database)
.github/workflows/ CI/CD pipeline (ci.yml)
nginx/             nginx.conf (+ certs/, git-ignored)
Dockerfile, docker-compose.yml, docker-compose.sonar.yml, sonar-project.properties
```

## Known limitations

- The admin cookie is only marked `Secure` when `ADMIN_COOKIE_SECURE=true` (the Docker setup sets
  it). Running directly over plain HTTP leaves it off, or the browser would drop the cookie.
- `/health` only proves the web server answers; it does not check the database.
- The HTTPS certificate is self-signed (browser warning) and there is no HSTS header, on purpose.
- Tokens last 30 minutes; there are no refresh tokens or logout/revocation.
- Overdue `due_date` values are accepted.
- Users cannot be hard-deleted.

## Troubleshooting

- `-m : The term '-m' is not recognized` - the command must start with `python`.
- Port already in use - choose another with `--port`.
- `pip` not found - use `py -m pip` or activate the venv first.
- `no configuration file provided: not found` - run `docker compose` from the project folder.
- Login fails but `/docs` loads in Docker - the database container is down; run `docker compose up -d`.
- `port is already allocated` - something else uses port 80 or 443; stop it or change the left-hand
  numbers under `nginx: ports:` in `docker-compose.yml`.
- OpenSSL error about `openssl.cnf` in a `PostgreSQL\psqlODBC` folder - a stray `OPENSSL_CONF`
  environment variable; unset it for that command (`unset OPENSSL_CONF` in Git Bash).
- Docker pull timeouts (`TLS handshake timeout`) - network/proxy problem; retry, or check Docker
  Desktop's proxy settings.
