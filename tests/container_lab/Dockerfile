# Disposable Linux lab for Task Trace's harness integrations.
# Nothing here touches the host: tools, their configs and Task Trace data live in the container.
FROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates curl git python3 unzip xz-utils procps jq sqlite3 \
    && curl -fsSL https://deb.nodesource.com/setup_22.x | bash - \
    && apt-get install -y --no-install-recommends nodejs \
    && rm -rf /var/lib/apt/lists/*
# CLIs published on npm (versions are recorded in the report).
RUN npm install -g --no-fund --no-audit \
      @openai/codex @google/gemini-cli @qwen-code/qwen-code @iflow-ai/iflow-cli \
      @tencent-ai/codebuddy-code opencode-ai @kilocode/cli cline @github/copilot \
      @sourcegraph/amp @jetbrains/junie-cli droid || true
# Tools with their own installers; a failure is recorded, not fatal.
RUN for i in 1 2 3; do (curl -fsSL https://cursor.com/install | bash) > /opt/install-cursor.log 2>&1 && break; done || true
RUN (curl -fsSL https://cli.devin.ai/install.sh | bash) > /opt/install-devin.log 2>&1 || true
RUN (curl -fsSL https://cli.kiro.dev/install | bash) > /opt/install-kiro.log 2>&1 || true
ENV PATH="/root/.local/bin:/root/.devin/bin:${PATH}"
WORKDIR /lab
