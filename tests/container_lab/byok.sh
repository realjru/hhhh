#!/bin/sh
# One real turn in a tool, with DeepSeek as the model and no vendor login, inside the lab container.
#
#   DEEPSEEK_API_KEY=sk-… sh byok.sh <tool> ["prompt"]
#   tools: copilot | codebuddy | junie | gemini
#
# The key is passed into the container for this command only; the tools' own config files in the
# container may hold it (the container is disposable). Then `sh run.sh report` shows what Task Trace
# recorded. Gemini CLI has no custom-model option: it goes through a LiteLLM proxy that speaks the
# Gemini API (GOOGLE_GEMINI_BASE_URL).
set -eu
TOOL="${1:?usage: sh byok.sh <tool> [prompt]}"
PROMPT="${2:-Create notes.md with three tips for naming variables, then show its first line.}"
: "${DEEPSEEK_API_KEY:?set DEEPSEEK_API_KEY}"
NAME=tasktrace-lab
DIR="/lab/proj/$TOOL-$(date +%H%M%S)"
in_lab() { docker exec -i -e DEEPSEEK_API_KEY="$DEEPSEEK_API_KEY" -w "$DIR" "$@"; }
docker exec $NAME mkdir -p "$DIR"
BASE=https://api.deepseek.com/v1
MODEL=deepseek-chat

case "$TOOL" in
  copilot)
    # BYOK with no GitHub login; Task Trace's preToolUse hook allows its own update command.
    in_lab -e COPILOT_OFFLINE=true -e COPILOT_PROVIDER_TYPE=openai -e COPILOT_PROVIDER_BASE_URL=$BASE \
      -e COPILOT_MODEL=$MODEL $NAME sh -c 'COPILOT_PROVIDER_API_KEY=$DEEPSEEK_API_KEY copilot -p "$0" --allow-all-tools' "$PROMPT" ;;
  codebuddy)
    in_lab -e CODEBUDDY_BASE_URL=$BASE -e CODEBUDDY_MODEL=$MODEL $NAME \
      sh -c 'CODEBUDDY_API_KEY=$DEEPSEEK_API_KEY codebuddy -y -p "$0"' "$PROMPT" ;;
  junie)
    in_lab $NAME python3 -c 'import json, os, pathlib
p = pathlib.Path.home() / ".junie/models"; p.mkdir(parents=True, exist_ok=True)
json.dump({"id": "deepseek-chat", "baseUrl": "https://api.deepseek.com/chat/completions",
           "apiType": "OpenAICompletion", "apiKey": os.environ["DEEPSEEK_API_KEY"]}, open(p / "deepseek.json", "w"))'
    in_lab $NAME junie --skip-update-check --model custom:deepseek "$PROMPT" ;;
  gemini)
    # A LiteLLM proxy translates the Gemini API to DeepSeek; every model name the CLI asks for maps to DeepSeek.
    in_lab $NAME sh -c '
      [ -x /opt/litellm/bin/litellm ] || { apt-get update -qq && apt-get install -y -qq python3-venv >/dev/null &&
        python3 -m venv /opt/litellm && /opt/litellm/bin/pip install -q "litellm[proxy]"; }
      [ -f /lab/litellm.key ] || python3 -c "import secrets; print(\"sk-lab-\" + secrets.token_hex(12))" > /lab/litellm.key
      { echo "model_list:"
        for m in gemini-2.5-pro gemini-2.5-flash gemini-2.5-flash-lite gemini-3-pro-preview gemini-3-flash-preview \
                 gemini-3.1-pro-preview gemini-3.1-flash-lite gemini-3.1-flash-lite-preview; do
          printf "  - model_name: %s\n    litellm_params:\n      model: deepseek/deepseek-chat\n      api_key: os.environ/DEEPSEEK_API_KEY\n" $m
        done
        printf "general_settings:\n  master_key: %s\n" "$(cat /lab/litellm.key)"; } > /lab/litellm.yaml
      curl -s -m 2 localhost:4000/health/liveliness >/dev/null 2>&1 ||
        { nohup /opt/litellm/bin/litellm --config /lab/litellm.yaml --port 4000 > /lab/litellm.log 2>&1 &
          for i in $(seq 1 60); do curl -s -m 2 localhost:4000/health/liveliness >/dev/null 2>&1 && break; sleep 2; done; }
      python3 -c "import json, pathlib
p = pathlib.Path.home() / \".gemini/settings.json\"; d = json.loads(p.read_text()) if p.exists() else {}
d.setdefault(\"security\", {}).setdefault(\"auth\", {})[\"selectedType\"] = \"gemini-api-key\"; p.write_text(json.dumps(d, indent=2))"'
    in_lab -e GOOGLE_GEMINI_BASE_URL=http://localhost:4000 -e GEMINI_CLI_TRUST_WORKSPACE=true $NAME \
      sh -c 'GEMINI_API_KEY=$(cat /lab/litellm.key) gemini -m gemini-2.5-flash --yolo -p "$0"' "$PROMPT" ;;
  *) echo "unknown tool: $TOOL" >&2; exit 2 ;;
esac
echo "--- ran in $DIR; see: sh run.sh report"
