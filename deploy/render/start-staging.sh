#!/bin/bash
set -eu
umask 077
readarray -t stage_pins < /app/staging.pins
stage_dir=$(mktemp -d /tmp/teams-release.XXXXXXXX)
python -m scripts.stage_capsule unpack --capsule /app/staging.sealed --out "$stage_dir/verified" \
    --digest "${stage_pins[0]}" --manifest "${stage_pins[1]}"
unset PPT_STAGE_CAPSULE_KEY PPT_STAGE_UPLOAD_TOKEN
export PPT_STAGE_SEALED_SHA256="${stage_pins[0]}"
export PPT_STUDIO_EVIDENCE_MANIFEST="$stage_dir/verified/release/search.sqlite"
export PPT_STUDIO_EVIDENCE_CATALOGUE="$stage_dir/verified/release/verified.csv"
export PPT_STUDIO_REUSE_COVERAGE="$stage_dir/verified/release/coverage.json"
export PPT_STUDIO_SEMANTIC_MODEL="$stage_dir/verified/semantic.json"
export PPT_AGENT_PILOT_BUNDLE="$stage_dir/verified/pilot"
python -m scripts.restore_phase_cards
exec bash /app/deploy/render/start-native.sh
