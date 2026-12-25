# FastAPI Google Drive Submission Monitor

🌐 **Language / 언어 선택**: [🇺🇸 English](#-english-documentation) | [🇰🇷 한국어](#-한국어-문서-korean-documentation)

---

## 🇺🇸 English Documentation

A real-time web dashboard built with **FastAPI**, **WebSockets**, and the **Google Drive API** to monitor presentation and document submissions across up to 12 teams. It automatically inspects submitted files (Google Slides, Google Docs, PDF, PPTX, HWP, HWPX) for completion/closing keywords, tracks presentation progress, supports manual overrides and team notes, exports reports to Excel (`.xlsx`), and monitors host server resources in real time.

> **Language & Localization Note**: This system's web interface (`templates/login.html`, `templates/admin_dashboard.html`), status labels (e.g., `제출 완료`, `중복 제출`, `확인 필요`, `미제출 / 미완성`, `발표: 대기` / `발표: 완료`), and timestamps (`KST` / `Asia/Seoul`) are built in **Korean**.
> **Development**: This system was developed in collaboration with **Google Antigravity** (AI coding agent).

### Table of Contents

- [Screenshots (Local Execution)](#screenshots-local-execution)
- [Key Features](#key-features)
- [Local Environment & Tested Versions](#local-environment--tested-versions)
- [Project Structure](#project-structure)
- [Quick Start (Local Setup)](#quick-start-local-setup)
- [Running Tests](#running-tests)
- [API Endpoints](#api-endpoints)
- [Production Deployment](#production-deployment)

---

## Screenshots (Local Execution)

All screenshots below were captured from a live local execution on `http://127.0.0.1:8000` using Uvicorn + FastAPI.

### 1. Admin Login (`/login`)
Dark-themed glassmorphic login screen with session cookie authentication (`session_id_dashboard`), password visibility toggle, and "Remember Me" (`로그인 상태 유지`, 30-day cookie) support.

![Login Page](docs/screenshots/01-login.png)

### 2. Real-Time Submission Dashboard (`/`)
Displays the active target folder (`test_folder`), auto-refresh countdown timer, 4 summary KPI cards (*Submitted*, *Duplicate*, *Needs Check*, *Not Submitted / Incomplete*), and a 12-team status grid with topic labels, file inspection status, presentation completion toggles (`발표: 대기` / `발표: 완료`), inline comments, and direct Google Drive links.

![Main Dashboard](docs/screenshots/02-dashboard.png)

### 3. System Settings Modal
Tabbed configuration modal allowing administrators to switch target Google Drive folders, configure up to 12 teams (team name, root folder ID, member name, presentation topic), change the admin password, export Excel reports, view usage instructions, and inspect server health.

![Settings Modal](docs/screenshots/03-settings-modal.png)

### 4. Real-Time Server Resource Monitor
Built-in system telemetry panel powered by `psutil` (`/server-status`), displaying live CPU usage & core count, RAM usage, disk utilization, server local time (KST), system uptime, active process PID/memory, and WebSocket connection counts.

![Server Status](docs/screenshots/04-server-status.png)

---

## Key Features

- **12-Team Google Drive Monitoring**: Recursively scans each team's configured Google Drive root folder ID (`drive.readonly` scope) using a `ThreadPoolExecutor` (`max_workers=12`) with a 30-second socket timeout.
- **Automated Document & Closing-Slide Inspection**:
  - Supports **Google Slides**, **Google Docs**, **PDF** (`PyMuPDF` / `fitz`), **HWP** (`olefile`), **HWPX** (`zipfile` + XML), and **PPTX**.
  - Inspects the last page/slide or trailing text for closing keywords to classify submissions (*Submitted*, *Duplicate*, *Needs Check*, *Not Submitted / Incomplete*), and caches results in `slide_check_cache.json`.
- **Real-Time WebSocket Sync (`/ws`)**: Broadcasts live scan states, cooldown timers, and dashboard updates to all connected clients without full page reloads.
- **Smart TTL Caching & Cooldowns**:
  - Active folder TTL: `60s` | Inactive folder TTL: `600s` | Folder list TTL: `60s` | Manual refresh cooldown: `60s`.
  - Persists runtime state in `dashboard_cache.json`, `folder_state.json`, and `comments.json`.
- **Admin Controls & Workflow Tools**:
  - Manual status overrides (`/override-status`), file selection when multiple files exist (`/select-file`), presentation status toggles (`/toggle-presentation`), and per-team comments (`/save-comment`).
  - One-click **Excel (`.xlsx`) export** (`/export-data`) generated with `openpyxl`.
- **Session Authentication & Security**:
  - Salted SHA-256 password hashing, HTTP-only session cookies, and `/change-password` endpoint.

---

## Local Environment & Tested Versions

This repository was verified and run locally on the following system and package versions:

| Component | Version / Detail |
| :--- | :--- |
| **Operating System** | Windows (`Microsoft Windows NT 10.0.26200.0`) |
| **Python** | `3.13.9` |
| **Git** | `2.56.1.windows.2` |
| **FastAPI** | `0.141.1` |
| **Uvicorn** | `0.52.4` |
| **Starlette** | `1.6.0` |
| **Pydantic** | `2.13.4` |
| **Jinja2** | `3.1.6` |
| **google-api-python-client** | `2.198.0` |
| **google-auth** | `2.55.1` |
| **PyMuPDF (`fitz`)** | `2.0` |
| **openpyxl** | `3.1.5` |
| **olefile** | `0.47` |
| **psutil** | `7.2.2` |
| **python-multipart** | `0.0.32` |
| **httpx** | `0.28.1` |
| **pytest** | `9.1.1` |

---

## Project Structure

```text
fastapi-gdrive-monitor/
├── main.py                        # FastAPI application, Google Drive scanner, WebSocket manager, routes
├── folder_config.json             # Active folder, team configurations (12 teams), and admin auth hash/salt
├── requirements.txt               # Core utility dependencies (psutil, openpyxl)
├── .env.example                   # Sample environment variables (HOST, PORT, RELOAD)
├── templates/
│   ├── login.html                 # Admin login page template
│   └── admin_dashboard.html       # Main dashboard & settings modal template
├── deploy/
│   ├── NGINX_DEPLOY.md            # Bilingual Ubuntu Nginx reverse proxy deployment guide
│   └── nginx/
│       └── cdoeroom.cloud.conf    # Nginx virtual host & SSL redirection config
├── tests/
│   ├── test_persistence.py        # Persistence & config fallback tests
│   └── test_verifications.py      # Verification & inspection logic tests
└── docs/
    └── screenshots/               # Local execution screenshots used in documentation
```

---

## Quick Start (Local Setup)

### 1. Clone the Repository
```bash
git clone https://github.com/downloades/fastapi-gdrive-monitor.git
cd fastapi-gdrive-monitor
```

### 2. Create a Virtual Environment & Install Dependencies
```bash
python -m venv .venv
# Windows (PowerShell)
.\.venv\Scripts\Activate.ps1
# Linux / macOS
# source .venv/bin/activate

pip install fastapi uvicorn[standard] jinja2 python-multipart websockets \
    google-api-python-client google-auth pymupdf openpyxl olefile psutil httpx pytest
```

### 3. Configure Environment & Google Drive Credentials
1. Copy `.env.example` to `.env` and adjust `HOST` / `PORT` as needed (for local development, port `8000` is recommended):
   ```env
   HOST=127.0.0.1
   PORT=8000
   RELOAD=false
   ```
2. Place your Google Cloud **Service Account JSON key** as `credentials.json` in the project root directory (gitignored).
   - Enable the **Google Drive API** in Google Cloud Console.
   - Share your target Google Drive folders with the Service Account's `client_email`.
   - *(Note: The UI and login still work without `credentials.json`, but team cards will display `credentials.json 파일이 없습니다.` until the key is provided.)*

### 4. Start the Local Server
```bash
python -m uvicorn main:app --host 127.0.0.1 --port 8000 --ws websockets
```
Open your browser and navigate to:
- **Login Page**: `http://127.0.0.1:8000/login`
- **Dashboard**: `http://127.0.0.1:8000/`

> **Default Admin Credentials** (defined in `main.py` when initializing a fresh config):
> - **Username**: `admin`
> - **Initial Password**: `whgudwns1201` *(Change this immediately after logging in via **Settings → 계정 설정** / `/change-password`.)*

---

## Running Tests

Run the automated test suite with `pytest`:

```bash
pytest -q
```
Expected result: `5 passed` (covers persistence fallback paths and verification logic).

---

## API Endpoints

| Method | Path | Auth Required | Description |
| :--- | :--- | :---: | :--- |
| `GET` | `/login` | No | Renders the admin login page |
| `POST` | `/login` | No | Authenticates `admin` and sets `session_id_dashboard` cookie |
| `GET`/`POST` | `/logout` | Yes | Clears session and redirects to `/login` |
| `GET` | `/` | Yes | Renders the main 12-team submission dashboard |
| `WS` | `/ws` | Session | Real-time WebSocket stream for scan updates and timers |
| `POST` | `/refresh` | Yes | Triggers manual Google Drive scan (subject to 60s cooldown) |
| `POST` | `/save-settings` | Yes | Updates active folder, team configs, and auto-refresh settings |
| `POST` | `/select-file` | Yes | Selects a specific file when a team has duplicate submissions |
| `POST` | `/override-status` | Yes | Manually overrides a team's submission status |
| `POST` | `/toggle-presentation` | Yes | Toggles presentation status (`대기` / `완료`) |
| `POST` | `/save-comment` | Yes | Saves a per-team memo/comment |
| `POST` | `/change-password` | Yes | Updates the admin password hash and salt |
| `GET` | `/export-data` | Yes | Downloads an `.xlsx` summary report of team submissions |
| `GET` | `/server-status` | Yes | Returns live CPU, RAM, disk, uptime, and WebSocket metrics |

---

## Production Deployment

For deploying behind **Nginx** with HTTPS on an **Ubuntu Server**, see the step-by-step guide in [deploy/NGINX_DEPLOY.md](deploy/NGINX_DEPLOY.md).

---
---

# 🇰🇷 한국어 문서 (Korean Documentation)

🌐 **Language / 언어 선택**: [🇺🇸 English](#-english-documentation) | [🇰🇷 한국어](#-한국어-문서-korean-documentation)

**FastAPI**, **WebSockets**, **Google Drive API**를 기반으로 최대 12개 팀의 발표 자료 및 과제 제출 현황을 실시간으로 모니터링하는 웹 대시보드입니다. 제출된 파일(Google Slides, Google Docs, PDF, PPTX, HWP, HWPX)의 마지막 페이지/슬라이드를 자동으로 분석하여 마무리 키워드 포함 여부를 판별하며, 발표 진행 상태 관리, 수동 상태 변경, 팀별 메모, 엑셀(`.xlsx`) 내보내기, 서버 리소스 실시간 모니터링 기능을 제공합니다.

> **UI 및 시스템 언어 안내**: 본 시스템의 웹 인터페이스(`templates/login.html`, `templates/admin_dashboard.html`), 상태 배지(`제출 완료`, `중복 제출`, `확인 필요`, `미제출 / 미완성`, `발표: 대기` / `발표: 완료`), 안내 메시지 및 시간대(`KST` / `Asia/Seoul`)는 **한국어**를 기본으로 제작되었습니다.
> **개발 환경**: 본 시스템은 **Google Antigravity**(AI 코딩 에이전트)와의 협업으로 개발되었습니다.

### 목차

- [실행 화면 (로컬 실행 스크린샷)](#실행-화면-로컬-실행-스크린샷)
- [주요 기능](#주요-기능)
- [로컬 테스트 환경 및 패키지 버전](#로컬-테스트-환경-및-패키지-버전)
- [프로젝트 구조](#프로젝트-구조)
- [로컬 실행 방법 (단계별 가이드)](#로컬-실행-방법-단계별-가이드)
- [테스트 실행](#테스트-실행)
- [API 엔드포인트 요약](#api-엔드포인트-요약)
- [운영 서버 배포](#운영-서버-배포)

---

## 실행 화면 (로컬 실행 스크린샷)

아래 스크린샷은 모두 로컬 환경(`http://127.0.0.1:8000`)에서 Uvicorn + FastAPI 서버를 직접 구동하여 촬영한 실제 화면입니다.

### 1. 관리자 로그인 화면 (`/login`)
세션 쿠키 인증(`session_id_dashboard`), 비밀번호 표시 토글, "로그인 상태 유지"(30일 쿠키 유지) 기능을 지원하는 다크 테마 로그인 페이지입니다.

![로그인 화면](docs/screenshots/01-login.png)

### 2. 실시간 제출 현황 대시보드 (`/`)
현재 감시 중인 발표 폴더(`test_folder`), 자동 갱신 카운트다운 타이머, 4개의 요약 카드(*제출 완료*, *중복 제출*, *확인 필요*, *미제출 / 미완성*), 그리고 12개 팀의 주제, 파일 검사 결과, 발표 완료 토글(`발표: 대기` / `발표: 완료`), 메모, 구글 드라이브 바로가기 링크를 한눈에 보여줍니다.

![메인 대시보드](docs/screenshots/02-dashboard.png)

### 3. 시스템 설정 모달
발표 자료 폴더 전환, 최대 12개 팀 설정(팀명, 상위 폴더 ID, 팀원명, 발표 주제), 관리자 비밀번호 변경, 데이터 엑셀 내보내기, 이용 방법 안내, 서버 상태 확인 탭을 제공하는 통합 설정 모달입니다.

![시스템 설정 모달](docs/screenshots/03-settings-modal.png)

### 4. 실시간 서버 리소스 상태 패널
`psutil` 기반의 `/server-status` API를 통해 CPU 사용률 및 코어 수, RAM 사용량, 디스크 사용률, 서버 현재 시간(KST), 서버 업타임, 프로세스 PID/메모리, WebSocket 연결 수를 실시간으로 표시합니다.

![서버 상태 패널](docs/screenshots/04-server-status.png)

---

## 주요 기능

- **최대 12개 팀 Google Drive 실시간 감시**: `ThreadPoolExecutor`(`max_workers=12`)와 30초 소켓 타임아웃을 적용해 각 팀의 루트 폴더(`drive.readonly` 권한)를 병렬로 스캔합니다.
- **다양한 문서 포맷 자동 검사**:
  - **Google Slides**, **Google Docs**, **PDF**(`PyMuPDF`/`fitz`), **HWP**(`olefile`), **HWPX**(`zipfile` + XML), **PPTX** 파일을 지원합니다.
  - 마지막 슬라이드/페이지 또는 문서 말미의 텍스트를 분석해 마무리 키워드 여부를 확인하고, 결과를 `slide_check_cache.json`에 캐싱합니다.
- **WebSocket 실시간 동기화 (`/ws`)**: 새로고침 없이도 스캔 진행 상태, 쿨다운 타이머, 팀별 제출 상태를 연결된 모든 클라이언트에 즉시 브로드캐스트합니다.
- **TTL 캐시 및 쿨다운 제어**:
  - 활성 폴더 TTL `60초` / 비활성 폴더 TTL `600초` / 폴더 목록 TTL `60초` / 강제 새로고침 쿨다운 `60초`를 적용해 Google Drive API 할당량을 보호합니다.
  - 런타임 상태는 `dashboard_cache.json`, `folder_state.json`, `comments.json`에 자동 저장됩니다.
- **관리자 편의 기능**:
  - 수동 상태 오버라이드(`/override-status`), 중복 파일 중 대표 파일 선택(`/select-file`), 발표 상태 토글(`/toggle-presentation`), 팀별 메모 저장(`/save-comment`)
  - `openpyxl`을 이용한 원클릭 **엑셀(`.xlsx`) 보고서 다운로드**(`/export-data`)
- **보안 및 인증**:
  - Salt가 적용된 SHA-256 비밀번호 해싱, `HttpOnly` 세션 쿠키, 관리자 비밀번호 변경(`/change-password`) 기능 제공

---

## 로컬 테스트 환경 및 패키지 버전

본 프로젝트는 아래 환경과 정확한 패키지 버전에서 실행 및 테스트가 검증되었습니다.

| 구성 요소 | 버전 / 상세 정보 |
| :--- | :--- |
| **운영체제 (OS)** | Windows (`Microsoft Windows NT 10.0.26200.0`) |
| **Python** | `3.13.9` |
| **Git** | `2.56.1.windows.2` |
| **FastAPI** | `0.141.1` |
| **Uvicorn** | `0.52.4` |
| **Starlette** | `1.6.0` |
| **Pydantic** | `2.13.4` |
| **Jinja2** | `3.1.6` |
| **google-api-python-client** | `2.198.0` |
| **google-auth** | `2.55.1` |
| **PyMuPDF (`fitz`)** | `2.0` |
| **openpyxl** | `3.1.5` |
| **olefile** | `0.47` |
| **psutil** | `7.2.2` |
| **python-multipart** | `0.0.32` |
| **httpx** | `0.28.1` |
| **pytest** | `9.1.1` |

---

## 프로젝트 구조

```text
fastapi-gdrive-monitor/
├── main.py                        # FastAPI 서버, Google Drive 스캐너, WebSocket 매니저, 라우트 정의
├── folder_config.json             # 활성 폴더, 12개 팀 설정, 관리자 비밀번호 해시/솔트 저장
├── requirements.txt               # 기본 유틸리티 의존성 (psutil, openpyxl)
├── .env.example                   # 환경 변수 예시 (HOST, PORT, RELOAD)
├── templates/
│   ├── login.html                 # 관리자 로그인 페이지 템플릿
│   └── admin_dashboard.html       # 메인 대시보드 및 시스템 설정 모달 템플릿
├── deploy/
│   ├── NGINX_DEPLOY.md            # 우분투 Nginx 리버스 프록시 배포 가이드 (영문/한국어)
│   └── nginx/
│       └── cdoeroom.cloud.conf    # Nginx 도메인 및 HTTPS 리다이렉션 설정 파일
├── tests/
│   ├── test_persistence.py        # 설정 및 데이터 영속성 폴백 테스트
│   └── test_verifications.py      # 문서 검증 로직 테스트
└── docs/
    └── screenshots/               # 문서용 로컬 실행 스크린샷
```

---

## 로컬 실행 방법 (단계별 가이드)

### 1. 저장소 클론
```bash
git clone https://github.com/downloades/fastapi-gdrive-monitor.git
cd fastapi-gdrive-monitor
```

### 2. 가상환경 생성 및 필수 패키지 설치
```bash
python -m venv .venv
# Windows (PowerShell)
.\.venv\Scripts\Activate.ps1
# Linux / macOS
# source .venv/bin/activate

pip install fastapi uvicorn[standard] jinja2 python-multipart websockets \
    google-api-python-client google-auth pymupdf openpyxl olefile psutil httpx pytest
```

### 3. 환경 변수 및 Google Drive 서비스 계정 설정
1. `.env.example`을 복사해 `.env` 파일을 생성하고 로컬 포트 등을 설정합니다:
   ```env
   HOST=127.0.0.1
   PORT=8000
   RELOAD=false
   ```
2. Google Cloud Console에서 **Google Drive API**를 활성화하고 **서비스 계정(Service Account) JSON 키**를 발급받아 프로젝트 루트에 `credentials.json` 이름으로 저장합니다(`.gitignore`에 포함됨).
3. 감시할 Google Drive 폴더에 서비스 계정의 `client_email`을 **뷰어(읽기 권한)**로 공유합니다.
   - *(참고: `credentials.json`이 없어도 웹 UI 로그인 및 대시보드 확인은 가능하며, 팀 카드에 `credentials.json 파일이 없습니다.` 안내가 표시됩니다.)*

### 4. 로컬 서버 실행
```bash
python -m uvicorn main:app --host 127.0.0.1 --port 8000 --ws websockets
```
브라우저에서 아래 주소로 접속합니다:
- **로그인 페이지**: `http://127.0.0.1:8000/login`
- **대시보드**: `http://127.0.0.1:8000/`

> **초기 관리자 계정 정보** (`main.py` 기본 설정값):
> - **아이디**: `admin`
> - **초기 비밀번호**: `whgudwns1201` *(로그인 후 **설정 → 계정 설정** 또는 `/change-password`에서 반드시 변경하세요.)*

---

## 테스트 실행

`pytest`를 실행하여 자동화 테스트를 검증할 수 있습니다:

```bash
pytest -q
```
정상 실행 시 `5 passed`가 출력됩니다.

---

## API 엔드포인트 요약

| 메서드 | 경로 | 인증 필요 | 설명 |
| :--- | :--- | :---: | :--- |
| `GET` | `/login` | 아니오 | 관리자 로그인 페이지 렌더링 |
| `POST` | `/login` | 아니오 | `admin` 로그인 검증 및 `session_id_dashboard` 쿠키 발급 |
| `GET`/`POST` | `/logout` | 예 | 세션 삭제 후 `/login`으로 리다이렉트 |
| `GET` | `/` | 예 | 12개 팀 제출 현황 메인 대시보드 렌더링 |
| `WS` | `/ws` | 세션 | 실시간 스캔 상태 및 타이머 동기화 WebSocket |
| `POST` | `/refresh` | 예 | 수동 Google Drive 즉시 스캔 요청 (60초 쿨다운 적용) |
| `POST` | `/save-settings` | 예 | 활성 폴더, 팀 설정, 자동 갱신 주기 저장 |
| `POST` | `/select-file` | 예 | 중복 제출 시 대표 파일 수동 선택 |
| `POST` | `/override-status` | 예 | 팀별 제출 상태 수동 오버라이드 |
| `POST` | `/toggle-presentation` | 예 | 팀별 발표 상태 토글 (`대기` / `완료`) |
| `POST` | `/save-comment` | 예 | 팀별 메모/코멘트 저장 |
| `POST` | `/change-password` | 예 | 관리자 비밀번호 해시 및 솔트 변경 |
| `GET` | `/export-data` | 예 | 팀별 제출 현황 엑셀(`.xlsx`) 파일 다운로드 |
| `GET` | `/server-status` | 예 | CPU, RAM, 디스크, 업타임, WebSocket 연결 수 반환 |

---

## 운영 서버 배포

Ubuntu 서버에서 **Nginx** 리버스 프록시 및 HTTPS 설정을 적용하는 상세 방법은 [deploy/NGINX_DEPLOY.md](deploy/NGINX_DEPLOY.md) 문서를 참고하세요.
