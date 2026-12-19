# LLM 품질 평가 플랫폼 - 개발용 명령 모음
# 공유 폴더 등에서 실행 권한(chmod +x)이 사라져도 동작하도록 스크립트는 항상 `bash` 로 호출한다.
.PHONY: help install dev dev-backend dev-frontend test test-backend test-frontend build run docker docker-down reset-db clean

SHELL := /bin/bash
VENV   := backend/.venv
# 가상환경이 있으면 그 파이썬을, 없으면 시스템 python3 를 쓴다.
PY     := $(if $(wildcard $(VENV)/bin/python),$(CURDIR)/$(VENV)/bin/python,python3)
PORT   ?= 8000

help:
	@echo "make install       백엔드 venv + 의존성, 프론트 npm 의존성 설치"
	@echo "make run           한 번에 설치/빌드/실행 (bash run.sh, PORT=$(PORT))"
	@echo "make dev           백엔드(:$(PORT), --reload) + 프론트 개발 서버(:5173) 동시 실행"
	@echo "make test          백엔드 pytest + 프론트 타입체크/빌드"
	@echo "make docker        docker compose up --build"
	@echo "make reset-db      데모 DB(backend/data/eval.db) 삭제 → 다음 실행 때 다시 생성"

$(VENV)/bin/python:
	python3 -m venv $(VENV) || { echo "venv 생성 실패: sudo apt install python3-venv 후 다시 시도하세요." >&2; exit 1; }

install: $(VENV)/bin/python
	$(VENV)/bin/python -m pip install --disable-pip-version-check -r backend/requirements.txt
	cd frontend && (npm ci --no-audit --no-fund || npm install --no-audit --no-fund)

dev: install
	@echo "백엔드 http://localhost:$(PORT) (reload) + 프론트 http://localhost:5173 (/api 는 백엔드로 프록시)"
	@trap 'kill 0' INT TERM EXIT; \
	$(VENV)/bin/python -m uvicorn app.main:app --app-dir backend --reload --reload-dir backend/app --port $(PORT) & \
	(cd frontend && npm run dev) & \
	wait

dev-backend:
	$(PY) -m uvicorn app.main:app --app-dir backend --reload --reload-dir backend/app --port $(PORT)

dev-frontend:
	cd frontend && npm run dev

test: test-backend test-frontend

test-backend:
	cd backend && $(PY) -m pytest -q

test-frontend:
	cd frontend && npm test && npm run build

build:
	cd frontend && npm run build

run:
	PORT=$(PORT) bash run.sh

docker:
	docker compose up --build

docker-down:
	docker compose down

reset-db:
	rm -f backend/data/eval.db backend/data/eval.db-wal backend/data/eval.db-shm
	@echo "DB 삭제 완료. 다음 실행 때 SEED_DEMO=true 면 데모 데이터가 다시 생성됩니다."

clean:
	rm -rf frontend/dist backend/.pytest_cache
