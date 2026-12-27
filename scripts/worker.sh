#!/bin/sh
set -eu
if [ "${TTS_PROVIDER:-piper}" = piper ]; then
  for voice in "${PIPER_VOICE_FR:-fr_FR-siwis-medium}" "${PIPER_VOICE_EN:-en_US-ljspeech-medium}" "${PIPER_VOICE_AR:-}" "${PIPER_CHARACTER_FR:-}" "${PIPER_CHARACTER_EN:-}" "${PIPER_CHARACTER_AR:-}"; do
    [ -n "$voice" ] || continue
    if [ ! -s "/models/$voice.onnx" ] || [ ! -s "/models/$voice.onnx.json" ]; then
      timeout 900 python -m piper_tts.download_voices --data-dir /models "$voice"
    fi
  done
fi
exec rq worker studio --url "${REDIS_URL}" --with-scheduler
