#!/usr/bin/env bash
set -euo pipefail

# Read-only SIH demo readiness checks. This script never starts services, pulls
# models/images, uploads a document, or sends data beyond localhost.

project_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
failed=0

pass() { printf 'PASS  %s\n' "$1"; }
fail() { printf 'FAIL  %s\n' "$1" >&2; failed=1; }

require_command() {
  local command_name="$1"
  if command -v "$command_name" >/dev/null 2>&1; then
    pass "${command_name} is available"
  else
    fail "${command_name} is not available"
  fi
}

require_model() {
  local model_name="$1"
  if ollama list 2>/dev/null | awk 'NR > 1 { print $1 }' | awk -v name="$model_name" '$0 == name { found = 1 } END { exit !found }'; then
    pass "Ollama model ${model_name} is installed"
  else
    fail "Ollama model ${model_name} is missing; run: ollama pull ${model_name}"
  fi
}

printf 'SIH demo preflight: %s\n' "$project_root"
require_command ollama
require_command docker
require_command curl

if [[ -x "$project_root/.venv/bin/python" ]]; then
  pass "project virtual environment exists"
else
  fail "project virtual environment is missing; see SETUP.md"
fi

if [[ -x "$project_root/data/ocr/macos_document_helper" ]]; then
  pass "local macOS PDF helper is built"
else
  fail "macOS PDF helper is missing; run: bash scripts/build_macos_vision_ocr.sh"
fi

if command -v ollama >/dev/null 2>&1; then
  if ollama list >/dev/null 2>&1; then
    pass "local Ollama daemon responds"
    require_model "qwen3.5:9b"
    require_model "qwen3-embedding:0.6b"
    require_model "qwen2.5-coder:7b"
  else
    fail "local Ollama daemon is unavailable; start Ollama Desktop or run: ollama serve"
  fi
fi

if command -v docker >/dev/null 2>&1; then
  if docker info >/dev/null 2>&1; then
    pass "Docker Desktop responds"
    if docker image inspect sih-python-sandbox:local >/dev/null 2>&1; then
      pass "local sandbox image exists"
    else
      fail "sandbox image is missing; run the build command in SIH_DEMO_RUNBOOK.md"
    fi
    if docker compose -f "$project_root/docker-compose.yml" ps --status running -q qdrant | awk 'NF { found = 1 } END { exit !found }'; then
      pass "local Qdrant container is running"
    else
      fail "Qdrant is not running; run: docker compose up -d qdrant"
    fi
  else
    fail "Docker Desktop is unavailable"
  fi
fi

if curl --fail --silent --show-error http://127.0.0.1:8000/api/v1/health >/dev/null 2>&1; then
  pass "FastAPI health endpoint responds on port 8000"
else
  fail "FastAPI is not responding on port 8000"
fi

if curl --fail --silent --show-error http://127.0.0.1:5173/ >/dev/null 2>&1; then
  pass "Vite frontend responds on port 5173"
else
  fail "Vite frontend is not responding on port 5173"
fi

if [[ "$failed" -ne 0 ]]; then
  printf '\nPreflight did not pass. Fix only the failed local dependency, then rerun this script.\n' >&2
  exit 1
fi

printf '\nAll local demo prerequisites passed. This verifies readiness, not host-wide zero egress.\n'
