#!/bin/sh
set -eu
if [ "${TTS_PROVIDER:-piper}" = piper ]; then
  python -m app.voices "${PIPER_VOICE_FR:-fr_FR-siwis-medium}" "${PIPER_VOICE_EN:-en_US-ljspeech-medium}" "${PIPER_VOICE_AR:-ar_JO-kareem-medium}" "${PIPER_CHARACTER_FR:-}" "${PIPER_CHARACTER_EN:-}" "${PIPER_CHARACTER_AR:-}"
fi
exec rq worker studio --url "${REDIS_URL}" --with-scheduler
