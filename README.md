# LLM 품질 평가 플랫폼 (LLM Eval Platform)

프롬프트 버전별로 LLM 답변을 **데이터셋 단위로 자동 실행·채점**하고, 결과를 **대시보드에서 비교**하는 평가 플랫폼입니다.
"프롬프트를 고쳤더니 정말 좋아졌나?"라는 질문에 감이 아니라 **숫자와 근거(케이스별 점수·사유)** 로 답하는 것이 목표입니다.

> API 키가 없어도 바로 체험할 수 있도록 **mock 프로바이더(결정적 시뮬레이터)** 와 **mock 휴리스틱 심사자**를 내장했습니다.
> mock 모드의 답변과 점수는 **실제 모델 출력이 아닌 시뮬레이션**입니다. 실제 평가는 OpenAI 호환(OpenAI·Ollama·vLLM) 또는 Anthropic 키를 설정해 사용하세요.

---

## 주요 기능

- **프롬프트 버전 관리** — 시스템 프롬프트 + `{{변수}}` 템플릿, 버전별 메모, 버전 간 비교
- **데이터셋 관리** — 케이스(입력·기대 출력·must_include/must_not_include·태그) CRUD, JSONL/CSV 가져오기·내보내기
- **비동기 평가 실행** — asyncio 세마포어 기반 동시성 제어, 지수 백오프 재시도, 실행 중 취소, 재실행(rerun)
- **10종 채점기** — 규칙 기반(정확 일치·포함·정규식·JSON·길이·유사도·ROUGE-L) + 루브릭 기반 **LLM-as-a-Judge**
- **가중 종합 점수 & 통과 판정** — 채점기별 가중치·임계값·필수(required) 여부 설정
- **재현성** — 실행 시점의 프롬프트·케이스 내용을 **스냅샷**으로 저장해 이후 원본이 바뀌어도 결과 해석이 유지됨
- **비용·지연 추적** — 토큰 사용량, 모델 단가(`MODEL_PRICING_JSON`) 기반 비용, p50/p95 지연
- **대시보드** — 실행 추이, 실행 간 비교(케이스 단위 승/패/무), 태그별 성능, 실패 케이스 드릴다운, CSV 내보내기
- **데모 데이터 자동 시드** — 한국어 샘플 프롬프트 3종 × 2버전, 데이터셋 3종(총 28케이스)

---

## 아키텍처

```mermaid
flowchart LR
  UI[React 대시보드<br/>Vite · TS · recharts] -->|REST /api| API[FastAPI]
  API --> SVC[서비스 계층<br/>프롬프트 · 데이터셋 · 실행]
  SVC --> EXE[비동기 Run Executor<br/>asyncio.Semaphore · 재시도 · 취소]
  EXE --> PRV[Provider 계층]
  PRV --> MOCK[mock<br/>결정적 시뮬레이터]
  PRV --> OAI[OpenAI 호환<br/>OpenAI · Ollama · vLLM]
  PRV --> ANT[Anthropic<br/>공식 SDK]
  EXE --> SCR[Scorer 계층]
  SCR --> RULE[규칙 기반 9종]
  SCR --> JUDGE[LLM-as-Judge<br/>루브릭 · mock 휴리스틱]
  JUDGE --> PRV
  SVC --> DB[(SQLite / PostgreSQL<br/>DATABASE_URL)]
  EXE --> DB
```

```
[브라우저] ──HTTP──> [FastAPI :8000]
                       ├─ /            → frontend/dist (정적 파일)
                       ├─ /docs        → OpenAPI 문서
                       └─ /api/*       → 라우터
                                         │
                     ┌───────────────────┴────────────────────┐
                     │ Run Executor (백그라운드 asyncio 태스크) │
                     │  - MAX_PARALLEL_RUNS : 동시 실행 수       │
                     │  - RUN_CONCURRENCY   : 실행당 동시 호출 수 │
                     │  - MAX_RETRIES + 지수 백오프(지터 포함)    │
                     │  - cancel 플래그로 안전한 중단            │
                     └───────┬───────────────────────┬──────────┘
                             │                       │
                     Provider 계층             Scorer 계층
                  mock / openai / ollama /   rule-based 9종 +
                  anthropic                   llm_judge
                             │                       │
                             └──────► SQLAlchemy ◄───┘
                                   (프롬프트·케이스 스냅샷,
                                    결과·점수·토큰·비용·지연)
```

### 실행 흐름
1. `POST /api/runs` — 프롬프트 버전 × 데이터셋 × 모델 × 채점기 설정으로 실행 생성 (프롬프트·케이스 스냅샷 저장)
2. Executor가 케이스별로 템플릿 렌더링 → 모델 호출(재시도·타임아웃) → 채점기 실행 → 결과 저장
3. 진행률은 `GET /api/runs/{id}`로 폴링, 취소는 `POST /api/runs/{id}/cancel`
4. 완료 후 요약 지표(평균 점수·통과율·지연·비용) 집계, 대시보드/비교 화면에서 분석

---

## 기술 스택과 선택 이유

| 영역 | 선택 | 이유 |
|---|---|---|
| API | **FastAPI** | 비동기 네이티브(동시 LLM 호출에 적합), Pydantic 검증, 자동 OpenAPI 문서 |
| ORM/DB | **SQLAlchemy** + SQLite(기본) / PostgreSQL | 설치 없이 바로 실행, `DATABASE_URL`만 바꾸면 운영 DB로 전환 |
| 동시성 | **asyncio** 세마포어 | 별도 큐/워커 없이 단일 프로세스에서 레이트리밋을 고려한 병렬 호출 |
| LLM 연동 | OpenAI 호환 HTTP, **Anthropic 공식 SDK** | 하나의 인터페이스로 클라우드·로컬(Ollama/vLLM) 모델을 동일하게 평가 |
| 프론트엔드 | **React + Vite + TypeScript + recharts** | 빠른 빌드, 타입 안정성, 차트 구성 용이 |
| 배포 | `run.sh` / Docker multi-stage | 한 줄 실행, 프론트 빌드 결과를 백엔드가 그대로 서빙 |

---

## 빠른 시작

필요한 것: **Python 3.11 이상**(venv 모듈 포함), **Node.js 18 이상 + npm**(웹 UI 빌드용, 없으면 API만 실행). API 키는 필요 없습니다. 키가 없으면 mock 프로바이더와 mock 심사위원으로 모든 기능이 동작합니다.

### 1) 한 줄 실행 (권장)
```bash
bash run.sh
# → http://localhost:8000       (대시보드)
# → http://localhost:8000/docs  (API 문서)
```
`run.sh`가 하는 일:

1. 포트가 비어 있는지 먼저 확인합니다 (사용 중이면 설치 전에 바로 알려 줍니다).
2. `backend/.venv` 가상환경을 만들고 `backend/requirements.txt`를 설치합니다. `requirements.txt`가 바뀌지 않았으면 다음 실행부터는 설치를 건너뜁니다.
3. Node.js가 있으면 `npm ci`로 프론트 의존성을 설치하고(`package-lock.json`이 바뀌었을 때만) `frontend/dist`로 빌드합니다. Node.js가 없거나 빌드가 실패하면 경고만 남기고 API와 `/docs`로 계속 실행합니다.
4. uvicorn으로 백엔드를 띄우고, 백엔드가 `frontend/dist`를 같은 주소에서 함께 서빙합니다. 처음 뜰 때 빈 DB면 데모 데이터(프롬프트 3개·6버전, 데이터셋 3개·28케이스, 완료된 실행 18개)를 자동으로 만듭니다.

자주 쓰는 옵션:
```bash
PORT=8080 bash run.sh             # 다른 포트 (.env 의 PORT 도 읽음)
SKIP_FRONTEND=1 bash run.sh       # 프론트 빌드 생략 (API와 /docs만)
PYTHON=python3.12 bash run.sh     # 가상환경에 쓸 파이썬 지정
```
> 공유 폴더나 압축 해제 과정에서 실행 권한이 사라질 수 있으므로 `./run.sh` 대신 항상 `bash run.sh`로 실행하는 것을 권장합니다. `make run`도 같은 스크립트를 호출합니다.

첫 실행은 의존성 설치 때문에 30초~1분 정도 걸리고, 두 번째부터는 프론트 빌드만 다시 하므로 몇 초면 뜹니다. 종료는 `Ctrl+C`입니다.

### 2) Docker
```bash
cp .env.example .env      # 선택 (API 키 등을 넣을 때)
docker compose up --build
# → http://localhost:8000
```
- 2단계 빌드: `node:22-alpine`에서 프론트를 빌드하고, `python:3.12-slim` 런타임 이미지에 백엔드와 `frontend/dist`만 담습니다 (pytest 등 테스트 도구는 넣지 않음).
- 컨테이너는 비루트 사용자(`app`, uid 10001)로 실행되고, `/api/health`를 확인하는 헬스체크가 들어 있습니다.
- DB는 named volume `eval-data`의 `/data/eval.db`에 저장되어 컨테이너를 다시 만들어도 유지됩니다.
- 호스트 포트를 바꾸려면 `.env`에 `PORT=8080`을 넣습니다 (컨테이너 내부 포트는 8000 고정).
- `env_file`의 `required: false` 문법 때문에 **Docker Compose v2.24 이상**이 필요합니다.

#### Docker로 확인하는 방법
1. 이미지 빌드와 실행: `docker compose up --build -d`
2. 상태 확인: `docker compose ps` → `STATUS`가 `Up ... (healthy)`가 될 때까지 기다립니다 (최대 약 30초).
3. API 확인: `curl http://localhost:8000/api/health` → `{"status":"ok"}`
4. 데모 데이터 확인: `curl http://localhost:8000/api/dashboard` → `counts.runs`가 18
5. 브라우저에서 http://localhost:8000 을 열어 대시보드가 보이는지 확인합니다.
6. 로그 보기: `docker compose logs -f app`
7. 정리: `docker compose down` (DB까지 지우려면 `docker compose down -v`)

컨테이너 안에서 호스트의 Ollama에 붙으려면 `.env`에 `OLLAMA_BASE_URL=http://host.docker.internal:11434/v1`을 넣습니다 (Linux에서는 compose에 `extra_hosts: ["host.docker.internal:host-gateway"]`가 추가로 필요).

### 3) 개발 모드
```bash
make install   # backend/.venv + pip 의존성, frontend npm 의존성
make dev       # 백엔드 uvicorn --reload (:8000) + Vite 개발 서버 (:5173, /api 를 :8000 으로 프록시)
```
개발 중에는 http://localhost:5173 을 엽니다. Vite 프록시가 `:8000`을 바라보므로 `make dev`는 기본 포트 8000으로 실행하세요. 백엔드나 프론트만 따로 띄우려면 `make dev-backend`, `make dev-frontend`를 씁니다. `make help`는 자주 쓰는 명령만 보여 주고, 나머지(`test-backend`, `test-frontend`, `dev-backend`, `dev-frontend`, `build`, `docker-down`, `clean` 등)는 `Makefile`에 있습니다.

### 실제 모델 사용
`.env`(또는 셸 환경 변수)에 키를 넣고 다시 실행하면, 새 실행 화면의 프로바이더 목록에서 해당 프로바이더가 활성화됩니다.
```bash
cp .env.example .env
# .env 에서 필요한 값만 채웁니다
OPENAI_API_KEY=sk-...
ANTHROPIC_API_KEY=...
OLLAMA_BASE_URL=http://localhost:11434/v1     # ollama serve 실행 중일 때
JUDGE_PROVIDER=openai                         # 심사위원을 실제 모델로
JUDGE_MODEL=gpt-4o-mini
```
OpenAI의 o-시리즈·gpt-5 계열 모델은 자동으로 `max_completion_tokens`를 쓰고 temperature를 보내지 않습니다.

#### 실제 키로 확인하는 방법

1. 프로젝트 루트의 `.env` 에 키를 넣습니다 (`cp .env.example .env` 후 수정).
   - OpenAI: `OPENAI_API_KEY=sk-...` (호환 서버라면 `OPENAI_BASE_URL` 도 지정)
   - Anthropic: `ANTHROPIC_API_KEY=sk-ant-...`
2. 서버를 재시작합니다 (설정은 기동 시 한 번 읽습니다).
3. `GET /api/meta` 또는 UI 모델 선택 목록에서 해당 프로바이더가 `configured: true` 인지 확인합니다.
4. 새 실행을 만들 때 모델을 `openai / gpt-4o-mini` 또는 `anthropic / claude-haiku-5-5` 로 고르고,
   채점기에 `llm_judge` 를 넣었다면 심사위원도 같은 프로바이더로 지정합니다 (기본은 mock).
5. 확인할 것:
   - 결과 답변이 mock 형태가 아닌 실제 모델 문장인지
   - 케이스별 입력/출력 토큰과 비용(USD)이 0이 아닌지 (단가표에 없는 모델은 비용 0 → `MODEL_PRICING_JSON` 으로 추가)
   - `llm_judge` 사유가 `[openai] 4/5점 — ...` 처럼 실제 심사위원 근거로 나오는지
   - 실패 시 케이스 오류 메시지에 `HTTP 401`(키 오류), `HTTP 429`(한도, 자동 재시도) 등이 표시됩니다.

---

## 환경 변수

모든 값은 선택 사항이며, 프로젝트 루트의 `.env`나 셸 환경 변수로 지정합니다 (셸 환경 변수가 우선). `.env`는 백엔드가 직접 읽고, `run.sh`는 그중 `PORT`/`HOST`만 참고합니다. 예시는 `.env.example`에 있습니다.

| 변수 | 기본값 | 설명 |
|---|---|---|
| `PORT` | `8000` | `run.sh` 실행 포트, Docker에서는 호스트 쪽 포트 |
| `HOST` | `0.0.0.0` | `run.sh`가 바인딩할 주소 (로컬에서만 열려면 `127.0.0.1`) |
| `LOG_LEVEL` | `INFO` | 백엔드 로그 레벨 |
| `DATABASE_URL` | `backend/data/eval.db` (SQLite, 절대 경로로 해석) | SQLAlchemy URL. Docker에서는 `sqlite:////data/eval.db`로 고정. PostgreSQL을 쓰려면 드라이버를 별도 설치 (예: `postgresql+psycopg://user:pw@host/db`) |
| `SEED_DEMO` | `true` | 빈 DB로 처음 뜰 때 샘플 프롬프트·데이터셋·데모 실행을 생성. `false`면 빈 상태로 시작 |
| `RUN_CONCURRENCY` | `4` | 실행 1건 안에서 동시에 처리하는 케이스 수 (1~64) |
| `MAX_PARALLEL_RUNS` | `3` | 동시에 진행되는 실행 수 (1~32) |
| `REQUEST_TIMEOUT_S` | `60` | 모델 호출 타임아웃(초) |
| `MAX_RETRIES` | `3` | 실패 시 재시도 횟수 (0~10, 지수 백오프) |
| `MOCK_LATENCY_SCALE` | `1.0` | mock 응답 지연 배율 (0이면 즉시 응답) |
| `OPENAI_API_KEY` | – | OpenAI 키 |
| `OPENAI_BASE_URL` | `https://api.openai.com/v1` | OpenAI 호환 엔드포인트(vLLM 등) |
| `OLLAMA_BASE_URL` | `http://localhost:11434/v1` | Ollama OpenAI 호환 엔드포인트 |
| `ANTHROPIC_API_KEY` | – | Anthropic 키 |
| `ANTHROPIC_BASE_URL` | – | Anthropic 엔드포인트 재정의(선택) |
| `DEFAULT_OPENAI_MODEL` | `gpt-4o-mini` | OpenAI 기본 모델 |
| `DEFAULT_ANTHROPIC_MODEL` | `claude-sonnet-5-5` | Anthropic 기본 모델 |
| `JUDGE_PROVIDER` | `mock` | LLM-as-Judge 기본 프로바이더 (`mock`/`openai`/`ollama`/`anthropic`) |
| `JUDGE_MODEL` | `mock-judge` | 기본 심사 모델 |
| `MODEL_PRICING_JSON` | – | 모델 단가 재정의. 예: `{"gpt-4o-mini": [0.15, 0.6]}` ([입력, 출력] USD/1M 토큰) |
| `CORS_ORIGINS` | `["http://localhost:5173","http://127.0.0.1:5173"]` | 허용 오리진. `.env`에는 쉼표 목록(`http://a.test,http://b.test`)이나 JSON 배열로 적습니다 (웹 UI를 같은 주소에서 서빙할 때는 설정 불필요) |

---

## 채점기 (Scorers)

모든 채점기는 `0.0 ~ 1.0` 점수와 사유(reason)를 반환합니다. 기대 출력이 없는 등 적용 불가 시 **skipped** 처리됩니다.

| 타입 | 측정 내용 | 기본 임계값 |
|---|---|---|
| `exact_match` | 기대 출력과 정확히 일치(공백·대소문자 정규화 옵션) | 1.0 |
| `contains` | `must_include`(또는 params.values) 항목 포함 비율 | 1.0 |
| `not_contains` | `must_not_include` 금지어가 하나도 없는지 | 1.0 |
| `regex` | 정규식 패턴 매칭 여부 | 1.0 |
| `json_valid` | 출력이 유효한 JSON인지(코드블록 제거 후 파싱) | 1.0 |
| `json_match` | 기대 JSON과 키별 값 일치 비율 | 0.75 |
| `length` | 글자 수가 `min_chars`~`max_chars` 범위 안인지 | 1.0 |
| `similarity` | 기대 출력과의 문자 n-gram 기반 유사도 | 0.5 |
| `rouge_l` | 최장 공통 부분열 기반 ROUGE-L F1 | 0.3 |
| `llm_judge` | 루브릭에 따른 LLM 심사(0~10 → 0~1 정규화, 근거 포함). 키 없으면 mock 휴리스틱 | 0.6 |

### 종합 점수와 통과 규칙
- **overall** = skipped가 아닌 채점기 점수의 **가중 평균** (`Σ wᵢ·sᵢ / Σ wᵢ`)
- 케이스 **통과** 조건: `overall ≥ pass_threshold` **그리고** `required: true`인 채점기가 하나도 실패(점수 < 임계값)하지 않음
- 예) 연락처 추출에서 `json_valid`는 required → JSON이 깨지면 다른 점수와 무관하게 실패

---

## 데이터셋 가져오기 형식

### JSONL (한 줄에 케이스 하나)
```json
{"inputs": {"question": "환불은 언제 되나요?"}, "expected_output": "3~5영업일 내 환불됩니다.", "criteria": {"must_include": ["영업일"], "must_not_include": []}, "tags": ["환불"]}
```

### CSV
| 컬럼 | 설명 |
|---|---|
| (입력 컬럼들) | 템플릿 변수명과 같은 이름의 컬럼 → `inputs` |
| `expected_output` | 기대 출력 |
| `tags` | 쉼표(`,`) 구분 |
| `must_include` | 파이프(`|`) 구분 |

```csv
question,expected_output,tags,must_include
비밀번호를 잊었어요,비밀번호 찾기에서 재설정하세요,"계정,보안",비밀번호 찾기|이메일
```

---

## API 개요

전체 스키마는 `/docs`(Swagger UI)에서 확인할 수 있습니다.

| 메서드 | 경로 | 설명 |
|---|---|---|
| GET | `/api/health` | 헬스체크 (`{"status":"ok"}`) |
| GET | `/api/meta` | 사용 가능한 프로바이더·모델·채점기 목록과 기본값 |
| GET | `/api/dashboard` | 요약 지표, 최근 실행, 점수 추이 |
| GET/POST | `/api/prompts` | 프롬프트 목록/생성 |
| GET/PATCH/DELETE | `/api/prompts/{id}` | 프롬프트 조회(버전 목록 포함)/수정/삭제 |
| POST | `/api/prompts/{id}/versions` | 새 버전 생성 |
| GET | `/api/prompt-versions/{id}` | 버전 하나 조회 |
| GET/POST | `/api/datasets` | 데이터셋 목록/생성 |
| GET/PATCH/DELETE | `/api/datasets/{id}` | 데이터셋 조회(케이스 목록 포함)/수정/삭제 |
| POST | `/api/datasets/{id}/cases` | 케이스 추가 |
| PUT/DELETE | `/api/cases/{id}` | 케이스 수정/삭제 |
| POST | `/api/datasets/{id}/import` | JSONL/CSV 파일 가져오기 |
| GET | `/api/datasets/{id}/export` | JSONL 내보내기 |
| GET/POST | `/api/runs` | 실행 목록/새 실행 생성(백그라운드 시작) |
| GET/DELETE | `/api/runs/{id}` | 실행 상세(진행률·요약)/삭제 |
| GET | `/api/runs/{id}/results` | 케이스별 결과(필터: 통과/실패·태그) |
| POST | `/api/runs/{id}/cancel` | 실행 취소 |
| POST | `/api/runs/{id}/rerun` | 같은 설정으로 재실행 |
| GET | `/api/runs/{id}/export.csv` | 결과 CSV 다운로드 |
| GET | `/api/compare?run_ids=1,2` | 여러 실행 비교(지표·채점기별·케이스별 승패) |

---

## 테스트 & 빌드

```bash
make test            # 백엔드 pytest + 프론트 타입 검사/프로덕션 빌드를 한 번에
make test-backend    # cd backend && pytest -q  (mock 프로바이더, 네트워크 불필요)
make test-frontend   # cd frontend && npm test && npm run build  (vitest 109개 + tsc --noEmit + vite build)
```
`make` 명령은 `backend/.venv`가 있으면 그 파이썬을, 없으면 시스템 `python3`를 씁니다. 처음이라면 `make install` 또는 `bash run.sh`를 한 번 실행해 의존성을 설치하세요.

---

## 문제 해결

| 증상 | 원인과 해결 |
|---|---|
| `포트 8000 가 이미 사용 중입니다` | 다른 프로세스가 포트를 쓰고 있습니다. `PORT=8001 bash run.sh`로 다른 포트를 쓰거나, 점유한 프로세스를 확인해 종료하세요 (`lsof -i :8000` 또는 `ss -ltnp \| grep 8000`). Docker는 `.env`에 `PORT=8001`. |
| `가상환경을 만들 수 없습니다 (venv/ensurepip 모듈 없음)` | Debian/Ubuntu의 기본 파이썬에는 venv 모듈이 빠져 있을 수 있습니다. `sudo apt install python3-venv`(버전별 패키지면 `python3.12-venv` 등) 후 다시 실행하거나, 다른 파이썬을 `PYTHON=/경로/python3 bash run.sh`로 지정하세요. 실패한 `backend/.venv`는 스크립트가 지우므로 그대로 다시 실행하면 됩니다. |
| `Python 3.11 이상이 필요합니다` | `python3 --version`을 확인하고 3.11+ 파이썬을 `PYTHON=`으로 지정하세요. |
| `Node.js/npm 이 없어 프론트 빌드를 생략합니다` | 백엔드는 그대로 뜹니다. API(`/api/...`)와 문서(`/docs`)는 정상이고, `/`에는 "프론트엔드 빌드가 없습니다" 안내 JSON이 나옵니다. 웹 UI가 필요하면 Node.js 18+를 설치하고 다시 `bash run.sh`. |
| 프론트 빌드 실패 | 이전에 빌드된 `frontend/dist`가 있으면 그것으로, 없으면 API만으로 계속 실행합니다. 의존성이 꼬였다면 `rm -rf frontend/node_modules` 후 다시 실행하세요. |
| `pip install` 실패 | 네트워크/프록시 문제가 대부분입니다. 사내 미러를 쓰면 `PIP_INDEX_URL`을 지정하세요. 의존성을 강제로 다시 설치하려면 `rm -rf backend/.venv`. |
| 데모 데이터를 처음 상태로 되돌리고 싶음 | 서버를 멈추고 `make reset-db`(= `rm -f backend/data/eval.db*`) 후 다시 실행하면 데모 데이터가 새로 생성됩니다. Docker는 `docker compose down -v`. |
| 데모 데이터 없이 빈 상태로 시작하고 싶음 | `.env`에 `SEED_DEMO=false`를 넣고 빈 DB로 실행합니다 (이미 데이터가 있는 DB에는 영향 없음). |
| 시작 시 `cors_origins` / `Value error, Expecting value` | `.env`의 `CORS_ORIGINS`가 `[`로 시작하는데 올바른 JSON 배열이 아닌 경우입니다. `CORS_ORIGINS=["http://localhost:5173"]`처럼 고치거나, 쉼표 목록(`http://a.test,http://b.test`)으로 적거나, 줄을 지우세요. |
| 실제 모델이 목록에서 비활성 | 해당 프로바이더의 키(`OPENAI_API_KEY` 등)가 비어 있습니다. `.env`에 넣고 서버를 다시 시작하세요. Ollama는 `ollama serve`가 떠 있어야 합니다. |
| `make dev`에서 `/api` 요청이 실패 | Vite 프록시는 `:8000`으로 고정되어 있습니다. `PORT`를 바꾸지 말고 실행하거나, 백엔드가 뜰 때까지 몇 초 기다린 뒤 새로고침하세요. |

---

## 프로젝트 구조

```
llm-eval-platform/
├── backend/
│   ├── app/                     # FastAPI 애플리케이션 (entry: app.main:app)
│   │   ├── main.py              # 앱 생성, 라우터 등록, 정적 파일 서빙, 시드
│   │   ├── config.py            # 환경 변수 설정
│   │   ├── db.py / models.py    # DB 세션, ORM 모델
│   │   ├── api/                 # prompts, datasets, runs, compare, dashboard, meta
│   │   ├── providers/           # base, mock, openai_compat, anthropic_provider, registry
│   │   ├── scoring/             # base, rules(규칙 기반), judge(LLM-as-Judge), registry
│   │   └── services/            # executor, aggregation, pricing, seed, serializers, importer, templating
│   ├── sample_data/             # 데모 프롬프트·데이터셋 (prompts.json, datasets.json, datasets/*.jsonl)
│   ├── tests/                   # pytest (scoring, aggregation, executor, api)
│   ├── pytest.ini
│   └── requirements.txt
├── frontend/                    # React + Vite + TS + recharts
│   └── src/
│       ├── App.tsx / main.tsx / api.ts / utils.ts / styles.css
│       ├── components/ui.tsx
│       └── pages/               # Dashboard, Prompts, PromptDetail, Datasets, DatasetDetail,
│                                # Runs, RunDetail, NewRun, Compare
├── run.sh                       # 한 줄 실행 스크립트
├── Makefile
├── Dockerfile / docker-compose.yml
└── .env.example
```

---

## 샘플 데이터

| 프롬프트 | 데이터셋 | 케이스 | 채점기 |
|---|---|---|---|
| 고객지원 답변 (v1 기본 / v2 근거·간결·절차 명시) | 고객지원 FAQ | 12 | contains, not_contains(필수), similarity, llm_judge |
| 문서 요약 (v1 기본 / v2 길이·핵심 요소·사실성 규칙) | 뉴스 요약 | 8 | rouge_l, similarity, length, llm_judge |
| 정보 추출 (v1 형식 미지정 / v2 JSON만 출력) | 연락처 추출 | 8 | json_valid(필수), json_match |

v1 → v2 실행을 비교하면 프롬프트 개선 효과가 지표와 케이스 단위로 어떻게 드러나는지 확인할 수 있습니다.

---

## 검증 현황

확인한 것:
- 백엔드 pytest 123개 통과: 채점기 10종, 집계, 프로바이더(OpenAI 호환·Anthropic·mock 오류 매핑), 템플릿·가져오기, 실행 엔진(재시도·타임아웃·취소·동시성 제한), API 종단 테스트
- 가짜 OpenAI 호환 HTTP 서버를 띄워 실제 HTTP 경로로 실행 → 응답 수집 → LLM 심사 채점 → 토큰·비용 기록까지 확인 (OpenAI 키 인증, 503 재시도, 401 비재시도, Ollama 키 없는 호출 포함)
- 프론트엔드 vitest 109개 통과(포맷터·diff·API 클라이언트·공용 컴포넌트·대시보드/실행 상세/비교 화면), 타입 검사와 프로덕션 빌드 통과
- 실행 중인 서버에 대해 jsdom 으로 모든 화면 경로를 렌더링하고 결과 상세·필터·버전 비교·새 실행 생성까지 콘솔 오류 없이 동작 확인
- 깨끗한 복사본에서 `bash run.sh` 한 번으로 설치·빌드·서버 기동·데모 데이터 생성 확인, `make dev`·`make test` 동작 확인
- 컨테이너와 같은 경로 구성으로 uvicorn 을 띄워 헬스체크·웹 UI·API 응답을 확인하고 `docker compose config`로 compose 파일 검증
- (2026-12-19, macOS · Python 3.14 · Node 26) `docker compose up --build`로 이미지 빌드와 컨테이너 `healthy`, `/api/health`·`/api/dashboard`·`/`·`/docs` 응답, 재시작 후 데이터 유지 확인
- (같은 날) 실제 브라우저에서 대시보드·실행 상세·새 실행 화면이 콘솔 오류 없이 렌더링되는 것 확인
- Python 3.10 에서는 `datetime.UTC` 가 없어 서버가 시작되지 않습니다. 그래서 최소 버전이 3.11 입니다.

확인하지 못한 것과 확인 방법:
- **실제 OpenAI/Anthropic/Ollama 호출:** 이 환경에 키가 없습니다. 위 "실제 키로 확인하는 방법"을 따라 확인할 수 있습니다.
- **모바일 폭 화면:** 데스크톱 폭만 브라우저로 확인했습니다. `bash run.sh` 후 http://localhost:8000 을 모바일 폭(약 390px)으로 열어 확인해 보세요.

---

## 한계와 향후 과제
- mock 모드는 프롬프트의 지시어(근거·간결·JSON 형식 등)를 반영하는 **결정적 시뮬레이터**로, 실제 모델 품질을 의미하지 않습니다.
- LLM-as-Judge는 심사 모델의 편향이 있을 수 있으므로 규칙 기반 채점기와 함께 사용하는 것을 권장합니다.
- 향후: 사람 평가(human review) 라벨링, 통계적 유의성 검정, 멀티턴 대화 평가, 실행 스케줄링
