# syntax=docker/dockerfile:1
# LLM 품질 평가 플랫폼 - 단일 컨테이너 이미지 (프론트 빌드 결과를 FastAPI 가 함께 서빙)

# ---- 1단계: 프론트엔드 빌드 ----
FROM node:22-alpine AS frontend
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json* ./
RUN if [ -f package-lock.json ]; then npm ci --no-audit --no-fund; else npm install --no-audit --no-fund; fi
COPY frontend/ ./
RUN npm run build

# ---- 2단계: 백엔드 런타임 ----
FROM python:3.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PORT=8000 \
    DATABASE_URL=sqlite:////data/eval.db
WORKDIR /app

# 런타임 의존성만 설치 (pytest 등 테스트 도구 제외)
COPY backend/requirements.txt backend/requirements.txt
RUN grep -viE '^(pytest|pytest-asyncio)([<>=~ ]|$)' backend/requirements.txt > /tmp/requirements.runtime.txt \
 && pip install -r /tmp/requirements.runtime.txt \
 && rm /tmp/requirements.runtime.txt

# 앱 코드 + 빌드된 프론트. 설정의 PROJECT_DIR(/app) 기준으로 /app/frontend/dist 를 자동 서빙한다.
COPY backend/ backend/
COPY --from=frontend /app/frontend/dist frontend/dist

# 비루트 사용자 + 데이터 디렉터리 (named volume 이 처음 마운트될 때 이 소유권을 물려받는다)
RUN useradd --create-home --uid 10001 app \
 && mkdir -p /data \
 && chown -R app:app /data
USER app
VOLUME ["/data"]

EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import os,urllib.request,sys; urllib.request.urlopen('http://127.0.0.1:%s/api/health' % os.environ.get('PORT','8000'), timeout=4); sys.exit(0)" || exit 1

CMD ["sh", "-c", "exec uvicorn app.main:app --app-dir /app/backend --host 0.0.0.0 --port ${PORT:-8000}"]
