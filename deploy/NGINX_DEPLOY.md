# Nginx Deployment Guide for cdoeroom.cloud

This document provides step-by-step instructions to apply the Nginx reverse proxy configuration on your Ubuntu Server.

---

## 1. Verify Project Directory and Configuration File
Ensure you are in the project root directory and check that the Nginx configuration file is ready.

```bash
pwd
ls -la deploy/nginx/cdoeroom.cloud.conf
```

---

## 2. Remove Existing Broken Symlink (If any)
Clean up any corrupted or broken symlinks to prevent syntax check blocks:

```bash
sudo rm -f /etc/nginx/sites-enabled/cdoeroom.cloud
```

---

## 3. Copy Configuration File
Copy the configuration template from your project folder to Nginx's `sites-available` directory:

```bash
sudo cp deploy/nginx/cdoeroom.cloud.conf /etc/nginx/sites-available/cdoeroom.cloud
```

---

## 4. Deactivate Default Configuration
Disable Nginx's default site configuration to ensure your custom IP redirection works correctly:

```bash
sudo rm -f /etc/nginx/sites-enabled/default
```

---

## 5. Enable the New Configuration
Create a symbolic link to `sites-enabled` to activate your domain settings:

```bash
sudo ln -sfn /etc/nginx/sites-available/cdoeroom.cloud /etc/nginx/sites-enabled/cdoeroom.cloud
```

---

## 6. Test Nginx Syntax
Always run a syntax test before reload to avoid server crashes:

```bash
sudo nginx -t
```
*Expected Output:*
```text
nginx: the configuration file /etc/nginx/nginx.conf syntax is ok
nginx: configuration file /etc/nginx/nginx.conf test is successful
```

---

## 7. Reload Nginx Service
Apply the configuration updates:

```bash
sudo systemctl reload nginx
```

---

## 8. Verify FastAPI App (Uvicorn Port 8000)

Check if the FastAPI backend service is listening on port `8000`:

```bash
sudo ss -ltnp | grep 8000
```

If port `8000` is **NOT** open, start the app manually from the project root directory:

```bash
source .venv/bin/activate
python -m uvicorn main:app --host 0.0.0.0 --port 8000
```

---

## 9. Verification Tests

### Test Server IP Redirections (retains paths & queries)
Use `curl -I` to verify that Nginx intercepts raw IP requests and forces SSL domain redirections. Replace `YOUR_SERVER_IP` with your actual Ubuntu server IP address.

```bash
# Test root IP access
curl -I http://YOUR_SERVER_IP/

# Test admin path access via IP
curl -I http://YOUR_SERVER_IP/admin

# Test login path access via IP
curl -I http://YOUR_SERVER_IP/login
```

**Expected Location Headers:**
- For `http://YOUR_SERVER_IP/` $\rightarrow$ `Location: https://cdoeroom.cloud/`
- For `http://YOUR_SERVER_IP/admin` $\rightarrow$ `Location: https://cdoeroom.cloud/admin`
- For `http://YOUR_SERVER_IP/login` $\rightarrow$ `Location: https://cdoeroom.cloud/login`

---

### Test Domain-Level Operations
Verify HTTPS status and path normalization redirections (e.g. www subdomain admin routes forward to secure apex domain):

```bash
# Test secure apex admin
curl -I https://cdoeroom.cloud/admin

# Test secure www subdomain
curl -I https://www.cdoeroom.cloud/
```

---

## 10. Troubleshooting

* **`cp: cannot stat` error**: The configuration file `deploy/nginx/cdoeroom.cloud.conf` was not cloned or generated correctly. Ensure you ran the generation hooks and verify file existence using `ls -la deploy/nginx/`.
* **`nginx -t` error pointing to `sites-enabled/cdoeroom.cloud` (Cannot open file)**: This means Nginx is trying to read a broken symbolic link pointing to a deleted path. Run `sudo rm -f /etc/nginx/sites-enabled/cdoeroom.cloud` to clear it and link again.
* **`502 Bad Gateway` error on domain pages**: The reverse proxy is functioning, but the FastAPI backend application is offline. Verify uvicorn state using `sudo ss -ltnp | grep 8000` and start it up if needed.

---
---

# 🇰🇷 cdoeroom.cloud Nginx 배포 가이드 (한국어)

이 문서는 Ubuntu 서버에 Nginx 리버스 프록시 설정을 적용하는 단계별 안내서입니다.

---

## 1. 프로젝트 디렉터리 및 설정 파일 확인
프로젝트 루트 디렉터리에 있는지 확인하고 Nginx 설정 파일이 준비되어 있는지 점검합니다.

```bash
pwd
ls -la deploy/nginx/cdoeroom.cloud.conf
```

---

## 2. 기존 깨진 심볼릭 링크 제거 (해당 시)
구문 검사 오류를 방지하기 위해 손상되거나 깨진 심볼릭 링크를 정리합니다:

```bash
sudo rm -f /etc/nginx/sites-enabled/cdoeroom.cloud
```

---

## 3. 설정 파일 복사
프로젝트 폴더의 설정 템플릿을 Nginx의 `sites-available` 디렉터리로 복사합니다:

```bash
sudo cp deploy/nginx/cdoeroom.cloud.conf /etc/nginx/sites-available/cdoeroom.cloud
```

---

## 4. 기본 사이트 설정 비활성화
사용자 정의 IP 리다이렉션이 정상 작동하도록 Nginx 기본 사이트 설정을 비활성화합니다:

```bash
sudo rm -f /etc/nginx/sites-enabled/default
```

---

## 5. 새 설정 활성화
`sites-enabled`에 심볼릭 링크를 생성하여 도메인 설정을 활성화합니다:

```bash
sudo ln -sfn /etc/nginx/sites-available/cdoeroom.cloud /etc/nginx/sites-enabled/cdoeroom.cloud
```

---

## 6. Nginx 구문 검사
서버 중단을 방지하기 위해 재적용 전 반드시 구문 검사를 실행합니다:

```bash
sudo nginx -t
```
*예상 출력:*
```text
nginx: the configuration file /etc/nginx/nginx.conf syntax is ok
nginx: configuration file /etc/nginx/nginx.conf test is successful
```

---

## 7. Nginx 서비스 재시작(Reload)
변경된 설정을 반영합니다:

```bash
sudo systemctl reload nginx
```

---

## 8. FastAPI 앱 실행 확인 (Uvicorn 8000번 포트)

FastAPI 백엔드 서비스가 `8000`번 포트에서 대기 중인지 확인합니다:

```bash
sudo ss -ltnp | grep 8000
```

만약 `8000`번 포트가 열려 있지 **않다면**, 프로젝트 루트 디렉터리에서 수동으로 앱을 실행합니다:

```bash
source .venv/bin/activate
python -m uvicorn main:app --host 0.0.0.0 --port 8000
```

---

## 9. 동작 검증 테스트

### 서버 IP 리다이렉션 테스트 (경로 및 쿼리 유지)
`curl -I`를 사용하여 Nginx가 직접 IP 요청을 가로채 SSL 도메인으로 리다이렉트하는지 확인합니다. `YOUR_SERVER_IP`는 실제 Ubuntu 서버 IP 주소로 바꿔 입력하세요.

```bash
# 루트 IP 접속 테스트
curl -I http://YOUR_SERVER_IP/

# IP를 통한 /admin 경로 접속 테스트
curl -I http://YOUR_SERVER_IP/admin

# IP를 통한 /login 경로 접속 테스트
curl -I http://YOUR_SERVER_IP/login
```

**예상 Location 헤더:**
- `http://YOUR_SERVER_IP/` → `Location: https://cdoeroom.cloud/`
- `http://YOUR_SERVER_IP/admin` → `Location: https://cdoeroom.cloud/admin`
- `http://YOUR_SERVER_IP/login` → `Location: https://cdoeroom.cloud/login`

---

### 도메인 단위 동작 테스트
HTTPS 상태 및 경로 정규화 리다이렉션(예: `www` 서브도메인 요청이 기본 도메인으로 전달되는지)을 확인합니다:

```bash
# 기본 도메인 HTTPS /admin 테스트
curl -I https://cdoeroom.cloud/admin

# www 서브도메인 HTTPS 테스트
curl -I https://www.cdoeroom.cloud/
```

---

## 10. 문제 해결 (Troubleshooting)

* **`cp: cannot stat` 오류**: `deploy/nginx/cdoeroom.cloud.conf` 파일이 클론되지 않았거나 생성되지 않은 경우입니다. `ls -la deploy/nginx/`로 파일 존재 여부를 확인하세요.
* **`sites-enabled/cdoeroom.cloud`를 가리키는 `nginx -t` 오류 (Cannot open file)**: 삭제된 경로를 가리키는 깨진 심볼릭 링크를 Nginx가 읽으려 할 때 발생합니다. `sudo rm -f /etc/nginx/sites-enabled/cdoeroom.cloud`로 제거한 뒤 다시 링크를 생성하세요.
* **도메인 접속 시 `502 Bad Gateway` 오류**: 리버스 프록시는 정상 작동 중이나 FastAPI 백엔드 애플리케이션이 꺼져 있는 상태입니다. `sudo ss -ltnp | grep 8000`으로 Uvicorn 실행 여부를 확인하고 필요 시 재시작하세요.
