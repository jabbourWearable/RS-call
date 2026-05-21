#!/usr/bin/env bash
# Container entrypoint — runs migrations once, then supervises uvicorn + arq.
#
# We need TWO processes in the same container:
#   * uvicorn (FastAPI API)
#   * arq    (durable job worker — transcribe/summarize/inbound)
#
# The worker is the only publisher of live SSE events (see app/worker.py).
# Without it, browser push-notifications stay silent and post-call summaries
# never land. Both processes share one image, one env, one restart unit.
set -e

# Run Alembic once before starting either process so they boot against the
# expected schema. Don't run it from both — only the API needs to.
alembic upgrade head

# Start arq in the background.
arq app.worker.WorkerSettings &
WORKER_PID=$!

# Start uvicorn in the background.
uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1 &
UVICORN_PID=$!

# Forward SIGTERM/SIGINT to both children so ECS / Docker can stop cleanly.
trap 'echo "[start] received signal, stopping children"; kill -TERM "$WORKER_PID" "$UVICORN_PID" 2>/dev/null || true' INT TERM

# wait -n returns as soon as the first child exits. If either dies we
# propagate the non-zero status so the orchestrator restarts the whole task —
# we never want one half of the pair running alone.
wait -n
EXIT_CODE=$?

echo "[start] one process exited (status=$EXIT_CODE) — terminating the other"
kill -TERM "$WORKER_PID" "$UVICORN_PID" 2>/dev/null || true
wait || true

exit "$EXIT_CODE"
