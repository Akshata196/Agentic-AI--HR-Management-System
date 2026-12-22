#!/bin/sh
# Create the tables, optionally load the fictional demo data, then start the server.
set -e
python - <<'PY'
from hrms.database import init_db
init_db()
PY
if [ "${SEED_DEMO_DATA:-true}" = "true" ]; then
  python -m hrms.seed
fi
exec "$@"
