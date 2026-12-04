#!/bin/bash
set -eu
export PUBLIC_ORIGIN="$(cat /app/teams-origin)"
export PPT_STUDIO_ENABLE_OPENAI=0
unset DATABASE_URL
# The Python evaluation route reads the server secret only after operator activation.
# The static front door never receives it.
for input in "$PPT_STUDIO_EVIDENCE_MANIFEST" "$PPT_STUDIO_EVIDENCE_CATALOGUE" "$PPT_STUDIO_REUSE_COVERAGE" "$PPT_STUDIO_SEMANTIC_MODEL"; do
  test -s "$input" || { echo "Missing release input: $input" >&2; exit 1; }
done
mkdir -p "$PPT_STUDIO_ORIGINALS_DIR" "$PPT_STUDIO_ORIGINAL_CACHE"
# This role has no routes at the public front door. Avoid printing a local launch password.
export PPT_STUDIO_ADMIN_PASSWORD="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
python -m scripts.serve_studio --render-teams --port 8768 &
engine=$!
env -u OPENAI_API_KEY -u PPT_AGENT_EVALUATION_TOKEN -u PPT_AGENT_PERSONAL_PASSWORD -u PPT_LEADERSHIP_PASSWORD node deploy/render/server.mjs &
web=$!
stop_children() {
  trap - EXIT
  kill "$engine" "$web" 2>/dev/null || true
  wait "$engine" 2>/dev/null || true
  wait "$web" 2>/dev/null || true
}
trap stop_children EXIT
trap 'exit 143' TERM INT
wait -n "$engine" "$web"
