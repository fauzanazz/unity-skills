#!/usr/bin/env bash
# Kimodo's stock server defaults to bfloat16; V100 needs fp16 instead.
set -euo pipefail
KIMODO_DIR="${KIMODO_DIR:-$HOME/kimodo}"
PYTHON="${PYTHON:-$KIMODO_DIR/.venv/bin/python}"
TEXT_ENCODERS_DIR="${KIMODO_TEXT_ENCODERS_DIR:-$HOME/.cache/kimodo/text_encoders}"
if [ -f "$TEXT_ENCODERS_DIR/McGill-NLP/LLM2Vec-Meta-Llama-3-8B-Instruct-mntp/config.json" ] \
  && [ -f "$TEXT_ENCODERS_DIR/McGill-NLP/LLM2Vec-Meta-Llama-3-8B-Instruct-mntp-supervised/adapter_config.json" ]; then
  export TEXT_ENCODERS_DIR
fi
exec "$PYTHON" -c '
from kimodo.scripts import run_text_encoder_server as server
server.TEXT_ENCODER_PRESETS["llm2vec"]["kwargs"]["dtype"] = "float16"
server.main()
'
