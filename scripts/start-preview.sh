#!/bin/sh
set -eu
TASK_TRACE_REPO=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
exec /usr/bin/python3 "$TASK_TRACE_REPO/plugins/task-trace/preview.py" --write-info "$TASK_TRACE_REPO/.runtime/preview.json" "$@"
