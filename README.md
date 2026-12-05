# NBA Trade Machine

NBA 두 팀의 선수를 선택해 가상 트레이드를 검증하고, 샐러리캡과 전력 변화를 계산하는 FastAPI 웹앱입니다. 결과는 SQLite에 저장하며 ChatKHU 게이트웨이를 통해 단장(GM) 관점의 평가를 생성합니다.

## 프로젝트 개요 및 주요 기능

- 선수 소속, 중복 선택, 양 팀 선수 선택 여부와 서버 정책에 따른 샐러리캡 검증
- 트레이드 후 팀별 연봉과 초과액, 득점·리바운드·어시스트 변화를 계산
- ChatKHU LLM의 한국어 단장 평가와 실패 시 규칙 기반 폴백
- 트레이드 기록과 LLM 호출·실패·검증 탈락·폴백 횟수의 SQLite 영구 저장
- 팀·트레이드·운영 지표·health API와 두 팀 선수 선택용 단일 HTML UI

## 프로젝트 구조 및 기술 스택

```text
app/
  trade.py       # 트레이드 검증과 로스터 갱신
  stats.py       # 팀 스탯 합계와 변화량
  llm.py         # ChatKHU 호출, JSON 검증, 재시도, 폴백, 메트릭
  db.py          # SQLite 초기화·시드·트레이드·메트릭 저장
  main.py        # FastAPI 앱, API, HTML UI
tests/
  test_trade.py  # 트레이드 규칙
  test_stats.py  # 스탯 계산
  test_llm.py    # LLM 응답·폴백·메트릭
  test_api.py    # SQLite와 API 엔드포인트
Dockerfile
compose.yml
.github/workflows/ci.yml
```

Python 3.11, FastAPI, Uvicorn, SQLite, 표준 라이브러리 `urllib.request`, pytest, Docker, GitHub Actions를 사용합니다.

## 실행 방법

### 로컬 Python 실행

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt -r requirements-dev.txt
$env:DB_PATH = "data/trades.db"
$env:APP_VERSION = "dev"
uvicorn app.main:app --reload
```

서버는 <http://127.0.0.1:8000>에서 실행되며 API 문서는 `/docs`에서 확인할 수 있습니다.

### 환경 변수

`.env.example`을 참고해 실행 환경에 변수를 설정합니다. 실제 API 키는 파일, 코드, 테스트, 로그, README에 기록하지 않습니다.

```text
FACTCHAT_API_KEY=<실행 환경에서만 설정>
FACTCHAT_BASE_URL=https://factchat-cloud.mindlogic.ai/v1/gateway
FACTCHAT_MODEL=gpt-5.6-luna
APP_VERSION=dev
DB_PATH=data/trades.db
```

로컬 Python 실행에서는 셸 환경 변수로 설정하고, Docker Compose에서는 호스트 환경 변수 또는 로컬 `.env`를 사용합니다. API 키가 없으면 실제 LLM 호출 없이 규칙 기반 평가를 사용합니다.

### Docker Compose 실행

```powershell
docker compose up --build
```

Compose는 `nba-trade-data:/data` named volume을 `/data`에 마운트하고 애플리케이션은 `/data/trades.db`를 사용합니다. 컨테이너를 다시 만들어도 SQLite 트레이드 기록과 운영 지표가 유지됩니다.

## API

- `GET /api/teams`: 기본 NBA 6개 팀과 선수 목록
- `POST /api/trades`: 트레이드 검증, 연봉·스탯 변화 계산, GM 평가 생성 및 저장
- `GET /api/trades`: 저장된 트레이드 기록
- `GET /api/metrics`: LLM 호출·실패·검증 탈락·폴백 집계
- `GET /health`: `status`, `db`, `llm_configured`, `version` 상태
- `GET /`: 트레이드 실행과 최근 기록을 확인하는 HTML UI

## CI/CD 파이프라인 및 배포 구조

`.github/workflows/ci.yml`은 `main` push와 pull request에서 실행됩니다.

1. `test`: Python 3.11과 의존성을 설치하고 API 키 없이 전체 pytest를 실행합니다.
2. `build`: `test` 성공 후 실행됩니다. pull request에서는 Docker 이미지만 빌드하고, `main` push에서는 Docker Hub에 커밋 SHA와 `latest` 태그를 push합니다.
3. `deploy`: `main` push에서 self-hosted Windows PowerShell 러너로 실행됩니다. 이전 이미지(`PREV_IMAGE`)를 기록하고 새 이미지를 pull한 뒤 Compose로 교체합니다.

pull·시작·health 검증 중 하나라도 실패하면 이전 이미지로 자동 롤백하고 롤백 후 health 상태도 확인합니다. 테스트가 실패하면 `build`와 `deploy`는 `needs` 조건에 의해 실행되지 않습니다.

## LLM 연동 및 신뢰성 설계

- FactChat 기본 게이트웨이: `https://factchat-cloud.mindlogic.ai/v1/gateway`
- 기본 모델: `gpt-5.6-luna`
- `LLMClient`는 테스트에서 `post` 함수를 주입할 수 있고, 기본 실행에서는 표준 라이브러리 HTTP 클라이언트를 사용합니다.
- 요청에 한국어 NBA GM 평가와 JSON 응답 형식을 명시합니다.
- `summary`, `team_a_evaluation`, `team_b_evaluation`, `risks`, `confidence`, `trade_player_ids`의 키·자료형·범위·선수 명단을 검증합니다.
- JSON 파싱 실패는 정확히 한 번 재시도하며 네트워크·타임아웃·스키마·선수 명단 검증 실패와 API 키 부재 시 규칙 기반 폴백을 사용합니다.
- 일반 JSON, `choices[0].message.content` 형태의 Chat Completions 응답, JSON 코드블록 응답을 처리합니다.
- LLM 메트릭은 요청 단위 delta를 lock으로 안전하게 소비하고 SQLite에 누적합니다.

## 서브에이전트 3종 리뷰 결과 및 반영 내역

세 관점의 읽기 전용 리뷰를 수행했습니다.

- **Security & Config**: SQL 파라미터 바인딩, 환경 변수 기반 API 키, `.gitignore`·`.dockerignore`를 확인했고 입력 타입 검증과 공백 API 키 판정을 보완했습니다.
- **Code Quality & Test**: 순수 도메인 로직과 테스트 구조는 양호했으며 `salary_cap` 무시와 tolerance 우회가 발견되었습니다.
- **DevOps & LLM Reliability**: `test → build → deploy` 차단 구조, SQLite volume, LLM 검증은 확인했고 pull/start 실패 시 롤백 범위와 메트릭 동시성이 지적되었습니다.

High 이슈 3건은 PR #14에서 수정·반영했습니다.

1. 실제 팀별 트레이드 후 연봉을 계산하고 샐러리캡 초과액을 반환하며, 서버 tolerance 상한과 중복·잘못된 payload 검증을 적용했습니다.
2. LLM 메트릭을 요청 단위 delta와 lock 기반 누적으로 처리해 동시 요청에서 초기화로 인한 유실을 막았습니다.
3. Docker pull·컨테이너 교체·health 검증 전체를 PowerShell try/catch로 감싸 실패 시 이전 이미지 롤백과 롤백 health 확인을 수행합니다.

Dockerfile의 비root 전환은 기존 `nba-trade-data` 영구 볼륨의 파일 권한 충돌을 피하기 위해 보류했습니다.

## 동작 및 파이프라인 증빙

웹앱 전체 실행 화면입니다.

![웹앱 전체 실행 화면](docs/images/app-main.png)

실제 LLM 평가가 사용되고 `used_fallback: false`인 응답입니다.

![LLM 응답](docs/images/llm-response.png)

LLM 호출·실패·검증 탈락·폴백 운영 지표입니다.

![LLM 운영 지표](docs/images/llm-metrics.png)

GitHub Actions의 `test → build → deploy` 전체 성공 화면입니다.

![CI/CD 전체 성공](docs/images/ci-cd-success.png)

테스트 실패로 `build`와 `deploy`가 차단된 화면입니다.

![CI 실패 차단](docs/images/ci-failure-blocked.png)

## 테스트

```powershell
python -m pytest -q
```

테스트는 실제 LLM이나 외부 네트워크를 호출하지 않으며 가짜 `post` 함수와 임시 SQLite 파일을 사용합니다.
