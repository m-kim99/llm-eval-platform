#!/usr/bin/env bash
# LLM 품질 평가 플랫폼 - 한 번에 설치하고 실행하는 스크립트
#
#   bash run.sh                      # http://localhost:8000
#   PORT=8200 bash run.sh            # 다른 포트
#   SKIP_FRONTEND=1 bash run.sh      # 프론트 빌드 생략 (API와 /docs만)
#   PYTHON=python3.12 bash run.sh    # 사용할 파이썬 지정
#
# 하는 일: backend/.venv 생성 → 백엔드 의존성 설치 → 프론트 빌드(frontend/dist) → uvicorn 실행.
# requirements.txt / package-lock.json 이 바뀌지 않았으면 설치 단계는 건너뛴다.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

log()  { printf '\033[1;34m[run]\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[run] 경고:\033[0m %s\n' "$*" >&2; }
die()  { printf '\033[1;31m[run] 오류:\033[0m %s\n' "$*" >&2; exit 1; }

# .env 에서 이 스크립트가 쓰는 값(PORT, HOST)만 읽는다.
# 나머지 설정은 백엔드(pydantic-settings)가 .env 를 직접 읽으므로 셸에서 source 하지 않는다
# (JSON 값 등이 셸 문법과 충돌하지 않도록).
env_value() {
  [ -f .env ] || return 0
  { grep -E "^[[:space:]]*$1=" .env || true; } | tail -n1 | cut -d= -f2- \
    | sed -e 's/[[:space:]]*$//' -e 's/^["'\'']//' -e 's/["'\'']$//'
}
PORT="${PORT:-$(env_value PORT)}"; PORT="${PORT:-8000}"
HOST="${HOST:-$(env_value HOST)}"; HOST="${HOST:-0.0.0.0}"

# ---------- 0. 포트 확인 (설치 전에 먼저) ----------
port_busy() {
  command -v python3 >/dev/null 2>&1 || return 1
  python3 - "$1" <<'PYCODE'
import socket, sys
s = socket.socket()
s.settimeout(0.5)
busy = s.connect_ex(("127.0.0.1", int(sys.argv[1]))) == 0
s.close()
sys.exit(0 if busy else 1)
PYCODE
}
if port_busy "$PORT"; then
  die "포트 $PORT 가 이미 사용 중입니다. 다른 포트로 실행하세요: PORT=8001 bash run.sh"
fi

# ---------- 1. 파이썬 / 가상환경 ----------
VENV="backend/.venv"
VPY="$VENV/bin/python"
PY="${PYTHON:-python3}"

if [ ! -x "$VPY" ] || ! "$VPY" -c 'import sys' >/dev/null 2>&1; then
  command -v "$PY" >/dev/null 2>&1 \
    || die "'$PY' 를 찾을 수 없습니다. Python 3.10 이상을 설치하거나 PYTHON=경로 로 지정하세요."
  "$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' \
    || die "Python 3.10 이상이 필요합니다 (현재: $("$PY" --version 2>&1))."
  log "가상환경 생성: $VENV ($("$PY" --version 2>&1))"
  rm -rf "$VENV"
  if ! "$PY" -m venv "$VENV" >/dev/null 2>&1; then
    rm -rf "$VENV"
    die "가상환경을 만들 수 없습니다 (venv/ensurepip 모듈 없음).
       Debian/Ubuntu: sudo apt install python3-venv   (버전별 패키지면 python3.12-venv 등)
       그 밖의 환경: python.org 또는 pyenv 로 설치한 파이썬을 PYTHON=... 으로 지정하세요."
  fi
fi

REQ="backend/requirements.txt"
STAMP="$VENV/.requirements.sha256"
REQ_HASH="$("$VPY" -c 'import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())' "$REQ")"
if [ ! -f "$STAMP" ] || [ "$(cat "$STAMP")" != "$REQ_HASH" ]; then
  log "백엔드 의존성 설치 ($REQ)"
  "$VPY" -m pip install -q --disable-pip-version-check --upgrade pip
  "$VPY" -m pip install -q --disable-pip-version-check -r "$REQ" \
    || die "백엔드 의존성 설치 실패. 네트워크/프록시(PIP_INDEX_URL 등)를 확인하세요."
  echo "$REQ_HASH" > "$STAMP"
else
  log "백엔드 의존성 최신 상태 (설치 생략)"
fi

# ---------- 2. 프론트엔드 빌드 ----------
if [ "${SKIP_FRONTEND:-0}" = "1" ]; then
  log "SKIP_FRONTEND=1 → 프론트 빌드 생략"
elif ! command -v npm >/dev/null 2>&1; then
  warn "Node.js/npm 이 없어 프론트 빌드를 생략합니다. API(/api)와 문서(/docs)는 그대로 동작합니다."
  if [ -f frontend/dist/index.html ]; then log "기존 frontend/dist 를 그대로 사용합니다."; fi
else
  # (if 조건 안에서는 set -e 가 꺼지므로 단계마다 실패를 직접 확인한다)
  if ! (
    cd frontend || exit 1
    DEPS_HASH="$(cat package.json package-lock.json 2>/dev/null | "$ROOT/$VPY" -c 'import hashlib,sys; print(hashlib.sha256(sys.stdin.buffer.read()).hexdigest())')"
    if [ ! -d node_modules ] || [ "$(cat node_modules/.deps.sha256 2>/dev/null || true)" != "$DEPS_HASH" ]; then
      log "프론트 의존성 설치 (npm)"
      if [ -f package-lock.json ]; then
        npm ci --no-audit --no-fund \
          || { warn "npm ci 실패 → npm install 로 재시도"; npm install --no-audit --no-fund; } \
          || exit 1
      else
        npm install --no-audit --no-fund || exit 1
      fi
      echo "$DEPS_HASH" > node_modules/.deps.sha256
    fi
    log "프론트 빌드 (frontend/dist)"
    npm run build || exit 1
  ); then
    if [ -f frontend/dist/index.html ]; then
      warn "프론트 빌드 실패 → 기존 frontend/dist 로 계속합니다."
    else
      warn "프론트 빌드 실패 → API(/api)와 문서(/docs)만 제공합니다."
    fi
  fi
fi

# ---------- 3. 실행 ----------
log "웹 UI:    http://localhost:${PORT}"
log "API 문서: http://localhost:${PORT}/docs   (종료: Ctrl+C)"
exec "$VPY" -m uvicorn app.main:app --app-dir backend --host "$HOST" --port "$PORT"
