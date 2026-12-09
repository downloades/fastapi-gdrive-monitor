# Rules

## Server Deployment Instructions Requirement
Whenever providing code modifications or work completions to the user, ALWAYS include the "🚀 서버 반영 방법" (Server Deployment Guide) at the end of the chat response.

Format:
### 🚀 서버 반영 방법
수정된 파일을 WinSCP로 덮어쓰기하여 올려주세요.

1. **업로드 파일**:
   - `main.py`
   - `templates/admin_dashboard.html` (또는 실제 수정된 파일 목록)

2. **재시작 명령어**:
   - **SSH 세션 진입**:
     ```bash
     screen -r gdrive
     ```
   - **서버 종료**: `Ctrl + C`
   - **서버 재시작**:
     ```bash
     python -m uvicorn main:app --host 0.0.0.0 --port 8000
     ```
   - **세션 나가기**: `Ctrl + A` 누른 뒤 `D`
