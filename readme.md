# Scitrace

Requires Python 3.12, PostgreSQL and Redis. The worker needs Linux, macOS or WSL.
The first account to register owns existing projects. Use HTTPS if exposed beyond localhost.

    pip install -r requirements-dev.txt
    # set the variables listed in .env.example in your shell
    alembic upgrade head
    uvicorn backend.app.main:app          # API docs at /docs
    python -m backend.app.worker          # in a second terminal
    python -m backend.app.scheduler       # in a third; one instance only
    python -m pytest

Analysis endpoints (request bodies are documented at /docs):

    GET      /api/v1/versions/{id}/profile | manifest | quality
    PUT      /api/v1/datasets/{id}/rules        # quality rules
    POST     /api/v1/versions/{id}/quality      # re-run checks (job)
    POST     /api/v1/versions/{id}/approve      # refused if a critical rule failed
    POST     /api/v1/versions/{id}/preprocess   # creates a derived version (job)
    POST     /api/v1/versions/{id}/compare      # {"reference_version_id": ...} (job)
    GET      /api/v1/comparisons/{job_id}       # report; add /export for Markdown

Lineage explorer (Node 20+), with the API on port 8000:

    cd frontend && npm install && npm run dev

Experiments (request body at /docs):

    POST /api/v1/versions/{id}/experiments        # train (job id = experiment id)
    POST /api/v1/experiments/{id}/reproduce
    GET  /api/v1/experiments/compare?ids=a&ids=b

Model files are Python pickles: only load ones your own Scitrace instance produced.

Docker: copy .env.example to .env, set POSTGRES_PASSWORD, then

    docker compose up --build -d      # open http://localhost:8080
    docker compose ps                 # health
    docker compose down               # stop; data is kept (never add -v)

Back up (stop writers first), then restore into an empty install:

    docker compose stop api worker scheduler
    docker compose exec -T db pg_dump -U scitrace -Fc scitrace > db.dump
    docker compose run --rm -T --no-deps api tar czf - -C /data . > artifacts.tgz
    docker compose start api worker scheduler
    # restore
    docker compose exec -T db pg_restore -U scitrace -d scitrace --clean --if-exists < db.dump
    docker compose run --rm -T --no-deps api tar xzf - -C /data < artifacts.tgz

Tests:

    python -m pytest                      # backend (set TEST_DATABASE_URL for PostgreSQL)
    cd frontend && npm ci && npm test && npm run build   # Node 22
    python scripts/acceptance.py          # 25-step workflow, Linux; see the file header
    python tests/e2e_explorer.py          # browser; needs API, worker and `npm run preview`

Known limitations: the Docker setup has not been run; no screens to rename or delete
projects, change drift thresholds or change passwords; no email or webhook alerts;
jobs stuck as "queued" are not detected.
