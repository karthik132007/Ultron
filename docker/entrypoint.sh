#!/bin/sh
set -eu

cd /app
if [ -x /opt/chrome-for-testing/chrome ]; then
    export ULTRON_BROWSER_DEFAULT_EXECUTABLE="${ULTRON_BROWSER_DEFAULT_EXECUTABLE:-/opt/chrome-for-testing/chrome}"
fi
python scripts/init.py

if [ "$#" -eq 0 ]; then
    set -- api
fi

mode="$1"
shift

case "$mode" in
    api)
        exec uvicorn ultron.backend.app:app \
            --host "${ULTRON_API_HOST:-0.0.0.0}" \
            --port "${ULTRON_API_PORT:-8000}" \
            "$@"
        ;;
    run)
        exec python -m ultron.agent.main_loop
        ;;
    *)
        set -- "$mode" "$@"
        exec "$@"
        ;;
esac
