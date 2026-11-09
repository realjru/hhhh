#!/bin/sh
# Disposable lab: ./run.sh shell | ./run.sh install | ./run.sh report | ./run.sh destroy
# The lab container keeps its state between steps; destroy removes the container and image.
set -e
cd "$(dirname "$0")"
ROOT="$(cd ../.. && pwd)"
NAME=tasktrace-lab
start() {
  docker image inspect $NAME >/dev/null 2>&1 || docker build -t $NAME .
  if ! docker ps -a --format '{{.Names}}' | grep -qx $NAME; then
    # The DeepSeek key comes from the host environment; it is never written into the image.
    docker run -d --name $NAME \
      -e TASK_TRACE_DATA_DIR=/lab/data -e TASK_TRACE_SCRIPTED_AS_INTERACTIVE=1 -e PYTHONDONTWRITEBYTECODE=1 \
      -e DEEPSEEK_API_KEY="${DEEPSEEK_API_KEY:-}" \
      -v "$ROOT/plugins/task-trace:/opt/task-trace:ro" -v "$PWD:/lab/bin:ro" \
      $NAME sleep infinity >/dev/null
  fi
}
case "$1" in
  shell) start; docker exec -it $NAME bash ;;
  destroy) docker rm -f $NAME >/dev/null 2>&1 || true; docker rmi -f $NAME >/dev/null 2>&1 || true; echo removed ;;
  *) start; docker exec $NAME python3 /lab/bin/lab.py "${1:-report}" ;;
esac
