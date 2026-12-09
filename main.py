from fastapi import FastAPI, Request, Form, Depends, HTTPException, WebSocket, WebSocketDisconnect, BackgroundTasks
from fastapi.responses import HTMLResponse, RedirectResponse, Response, JSONResponse, StreamingResponse
from fastapi.templating import Jinja2Templates
from starlette.requests import ClientDisconnect
from google.oauth2.service_account import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import List
from pathlib import Path
import importlib.util
import os
import json
import re
import asyncio
import time
import zipfile
import io
import xml.etree.ElementTree as ET
import hashlib
import uuid
import fitz
import olefile
import struct
import zlib
import socket

# socket 타임아웃 설정 (구글 API 등 네트워크 요청이 무한 대기하는 현상 방지)
socket.setdefaulttimeout(30.0)

BASE_DIR = Path(__file__).resolve().parent
gdrive_thread_pool = ThreadPoolExecutor(max_workers=12)

# 한국 시간대 (Asia/Seoul)
KST = timezone(timedelta(hours=9))

# TTL 및 갱신 시간 제한 상수
ACTIVE_FOLDER_TTL = 60.0        # 활성 폴더 캐시 유효 시간 (1분)
INACTIVE_FOLDER_TTL = 600.0     # 비활성 폴더 캐시 유효 시간 (10분)
UNIQUE_FOLDERS_TTL = 60.0      # 폴더 목록 캐시 유효 시간 (1분)
FORCED_UPDATE_COOLDOWN_SECONDS = 60.0  # 강제 즉시 확인 쿨다운 시간 (60초)

# 글로벌 캐시 및 상태 변수
CACHED_DATA = {
    "folders": {},
    "unique_folders": {
        "items": [],
        "last_loaded_at": 0.0
    }
}
cache_lock = asyncio.Lock()
LAST_SCAN_TIME = time.time()


def safe_strip(val):
    if val is None:
        return ""
    return str(val).strip()
IS_UPDATING = False

SLIDE_CACHE_FILE = BASE_DIR / 'slide_check_cache.json'
SLIDE_CHECK_CACHE = {}
slide_cache_lock = asyncio.Lock()
CACHE_VERSION = 2

DASHBOARD_CACHE_FILE = BASE_DIR / 'dashboard_cache.json'


def load_slide_cache():
    raw = _read_json_file(SLIDE_CACHE_FILE, {})
    if isinstance(raw, dict) and raw.get("version") == CACHE_VERSION:
        return raw.get("cache", {})
    return {}


def save_slide_cache(data):
    payload = {
        "version": CACHE_VERSION,
        "cache": data
    }
    _write_json_file(SLIDE_CACHE_FILE, payload)


def load_dashboard_cache():
    global CACHED_DATA
    data = _read_json_file(DASHBOARD_CACHE_FILE, None)
    if data:
        CACHED_DATA = data
        if "folders" not in CACHED_DATA:
            CACHED_DATA["folders"] = {}
        else:
            # 서버 시작 시 기존 캐시에 남아있던 스캔 중 상태(is_scanning)를 모두 False로 초기화
            for fkey in CACHED_DATA["folders"]:
                if isinstance(CACHED_DATA["folders"][fkey], dict):
                    CACHED_DATA["folders"][fkey]["is_scanning"] = False
                    
        if "unique_folders" not in CACHED_DATA:
            CACHED_DATA["unique_folders"] = {"items": [], "last_loaded_at": 0.0}
    else:
        CACHED_DATA = {
            "folders": {},
            "unique_folders": {
                "items": [],
                "last_loaded_at": 0.0
            }
        }


def save_dashboard_cache():
    _write_json_file(DASHBOARD_CACHE_FILE, CACHED_DATA)


def get_cached_teams_for_folder(folder_label: str, config: dict):
    folders_cache = CACHED_DATA.get("folders", {})
    folder_data = folders_cache.get(folder_label, {})
    teams = folder_data.get("teams", [])
    
    if teams and len(teams) >= 12:
        clean = []
        for t in teams:
            clean.append({k: v for k, v in t.items() if k != "request"})
        return clean

    state_data = load_folder_state()
    active_states = state_data.get(folder_label, {})
    config_teams = config.get("teams", [])
    
    comments_data = load_comments()
    date_comments = comments_data.get(folder_label, {})

    cached_teams_map = {}
    if teams:
        for t in teams:
            t_idx = t.get("idx")
            if t_idx is not None:
                cached_teams_map[t_idx] = t

    default_teams = []
    for idx in range(12):
        t = config_teams[idx] if idx < len(config_teams) else {}
        t_name = t.get("name") or t.get("team") or f"팀{idx+1}"
        team_state = active_states.get(str(idx), {})
        selected_file_id = team_state.get("selected_file_id", "")
        override_status = team_state.get("override_status", "")
        presentation_status = team_state.get("presentation_status", "대기")
        comment = date_comments.get(str(idx), "")
        
        existing_cached_t = cached_teams_map.get(idx, {})
        files_list = existing_cached_t.get("files_list", [])
        file_count = existing_cached_t.get("file_count", len(files_list))
        subfolder_id = existing_cached_t.get("subfolder_id", None)
        
        topic = (
            safe_strip(team_state.get("topic", "")) or 
            safe_strip(t.get("topic", "")) or 
            safe_strip(t.get("presentation_topic", "")) or 
            safe_strip(t.get("presentation_topics", "")) or 
            safe_strip(t.get("subject", "")) or 
            safe_strip(t.get("team_topic", "")) or
            existing_cached_t.get("topic", "")
        )
        
        file_name = existing_cached_t.get("file_name", "확인 대기 중")
        file_url = existing_cached_t.get("file_url", "#")
        created_at = existing_cached_t.get("created_at", "-")
        updated_at = existing_cached_t.get("updated_at", "-")
        modifier = existing_cached_t.get("modifier", "-")
        
        if override_status:
            status = override_status
        elif existing_cached_t.get("status"):
            status = existing_cached_t["status"]
        elif folder_label:
            status = "확인 중"
        else:
            status = "미설정"
        
        default_teams.append({
            "idx": idx,
            "team": t_name,
            "member_name": t.get("member_name", ""),
            "root_folder_id": t.get("root_folder_id", ""),
            "subfolder_id": subfolder_id,
            "file_name": file_name,
            "file_url": file_url,
            "created_at": created_at,
            "updated_at": updated_at,
            "modifier": modifier,
            "files_list": files_list,
            "file_count": file_count,
            "selected_file_id": selected_file_id,
            "comment": comment,
            "override_status": override_status,
            "status": status,
            "topic": topic,
            "presentation_status": presentation_status
        })
    return default_teams


# WebSocket 연결 관리
class ConnectionManager:
    def __init__(self):
        self.active_connections: List[WebSocket] = []
        self.connection_folders = {} # websocket -> folder_label
        self.connection_roles = {}   # websocket -> role

    async def connect(self, websocket: WebSocket, role: str = "user"):
        await websocket.accept()
        self.active_connections.append(websocket)
        self.connection_folders[websocket] = ""
        self.connection_roles[websocket] = role

    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)
        if websocket in self.connection_folders:
            del self.connection_folders[websocket]
        if websocket in self.connection_roles:
            del self.connection_roles[websocket]

    async def broadcast_reload(self):
        for connection in self.active_connections:
            try:
                await connection.send_json({"type": "reload_page"})
            except Exception:
                pass

    async def broadcast_data(self):
        config = load_config()
        active_folder = config.get("active_folder_label", "")
        display_name = config.get("active_folder_display_name", "")
        auto_enabled = config.get("auto_refresh_enabled", True)
        interval_hours = config.get("auto_refresh_interval_hours", 1)
        refresh_disabled = config.get("folder_refresh_disabled", {})
        
        last_checked_str = format_datetime_kr(config.get("last_checked_at"))
        next_scheduled_str = format_datetime_kr(config.get("next_scheduled_check_at"))
        unique_items = CACHED_DATA.get("unique_folders", {}).get("items", [])
        
        for connection in self.active_connections:
            try:
                selected = self.connection_folders.get(connection, "")
                if not selected:
                    folder = active_folder
                else:
                    folder = selected
                
                folders_cache = CACHED_DATA.get("folders", {})
                folder_data = folders_cache.get(folder, {})
                clean_teams = get_cached_teams_for_folder(folder, config)
                payload = {
                    "type": "dashboard_update",
                    "teams": clean_teams,
                    "folder_label": folder,
                    "folder_topic": folder_data.get("folder_topic", ""),
                    "active_folder_label": active_folder,
                    "active_folder_display_name": folder,
                    "unique_folders": unique_items,
                    "last_checked_at": last_checked_str,
                    "next_scheduled_check_at": next_scheduled_str,
                    "auto_refresh_enabled": auto_enabled,
                    "auto_refresh_interval_hours": interval_hours,
                    "folder_refresh_disabled": refresh_disabled,
                    "is_updating": IS_UPDATING,
                    "remaining_seconds": get_remaining_cooldown_seconds(config, folder)
                }
                await connection.send_json(payload)
            except Exception as e:
                print(f"[WS Broadcast Data Error] {e}")


manager = ConnectionManager()
background_task = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global background_task, SLIDE_CHECK_CACHE
    try:
        # 슬라이드 캐시 및 대시보드 캐시 로드
        SLIDE_CHECK_CACHE = load_slide_cache()
        load_dashboard_cache()
        
        # 최초 예약 시간 계산 확인
        config = load_config()
        if not config.get("next_scheduled_check_at"):
            now = datetime.now(KST)
            interval = config.get("auto_refresh_interval_hours", 1)
            config["next_scheduled_check_at"] = (now + timedelta(hours=interval)).isoformat()
            save_config(config)

        background_task = asyncio.create_task(background_loop())
        # 서버 시작 시 백그라운드에서 구글 드라이브 폴더 목록 캐시 즉시 갱신 시도
        asyncio.create_task(update_unique_folders_cache(force=False))
        yield
    finally:
        if background_task and not background_task.done():
            background_task.cancel()
            try:
                await background_task
            except asyncio.CancelledError:
                pass


app = FastAPI(lifespan=lifespan)





templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
templates.env.cache = None

# 비밀번호 해싱 및 세션 관리 (파일 기반 영구 세션 관리)
SESSIONS_FILE = BASE_DIR / 'sessions_dashboard.json'
_SESSION_CACHE = None

def load_sessions() -> set:
    global _SESSION_CACHE
    if _SESSION_CACHE is not None:
        return _SESSION_CACHE
    candidates = [SESSIONS_FILE, Path.home() / ".fastapi-gdrive-monitor" / SESSIONS_FILE.name]
    for c in candidates:
        if c.exists():
            try:
                with open(c, "r", encoding="utf-8") as f:
                    _SESSION_CACHE = set(json.load(f))
                    return _SESSION_CACHE
            except Exception:
                pass
    _SESSION_CACHE = set()
    return _SESSION_CACHE

def save_sessions(sessions: set):
    global _SESSION_CACHE
    _SESSION_CACHE = sessions
    target = SESSIONS_FILE
    if not target.parent.exists() or not os.access(str(target.parent), os.W_OK):
        target = Path.home() / ".fastapi-gdrive-monitor" / SESSIONS_FILE.name
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "w", encoding="utf-8") as f:
            json.dump(list(sessions), f)
    except Exception as e:
        print(f"[SAVE SESSIONS ERROR] {e}")


def hash_password(password: str, salt: str = None) -> tuple[str, str]:
    if not salt:
        salt = uuid.uuid4().hex
    hashed = hashlib.sha256((password + salt).encode('utf-8')).hexdigest()
    return hashed, salt


def verify_password(password: str, hashed: str, salt: str) -> bool:
    test_hash, _ = hash_password(password, salt)
    return test_hash == hashed


def is_authenticated(request: Request) -> bool:
    session_id = request.cookies.get("session_id_dashboard")
    if not session_id:
        return False
    return session_id in load_sessions()


SCOPES           = ['https://www.googleapis.com/auth/drive.readonly']
CREDENTIALS_FILE = BASE_DIR / 'credentials.json'
CONFIG_FILE      = BASE_DIR / 'folder_config.json'
COMMENTS_FILE    = BASE_DIR / 'comments.json'
STATE_FILE       = BASE_DIR / 'folder_state.json'


def _fallback_path(path: Path) -> Path:
    return Path.home() / ".fastapi-gdrive-monitor" / path.name


def _read_json_file(path: Path, default):
    candidates = [path, _fallback_path(path)]
    existing_candidates = []
    for c in candidates:
        if c.exists():
            try:
                mtime = c.stat().st_mtime
                existing_candidates.append((mtime, c))
            except Exception:
                pass
    
    if not existing_candidates:
        return default
        
    existing_candidates.sort(key=lambda x: x[0], reverse=True)
    
    for _, candidate in existing_candidates:
        try:
            with candidate.open('r', encoding='utf-8') as f:
                return json.load(f)
        except Exception as e:
            print(f"[ERROR LOADING {candidate.name}] {e}")
    return default


def _write_json_file(path: Path, data):
    candidates = [path, _fallback_path(path)]
    last_error = None
    for candidate in candidates:
        try:
            candidate.parent.mkdir(parents=True, exist_ok=True)
            with candidate.open('w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=4)
            if candidate != path:
                print(f"[WARN] Saved to fallback path: {candidate}")
            return
        except Exception as e:
            last_error = e
    print(f"[ERROR SAVING {path.name}] {last_error}")
    if last_error:
        raise last_error


def load_comments():
    return _read_json_file(COMMENTS_FILE, {})


def save_comments(data):
    _write_json_file(COMMENTS_FILE, data)


def load_folder_state():
    return _read_json_file(STATE_FILE, {})


def save_folder_state(data):
    _write_json_file(STATE_FILE, data)


CLOSING_KEYWORDS = [
    '감사합니다', '감사해요', '감사드립니다', '감사합니다.', '감사히',
    'thank you', 'thanks', 'q&a', 'q & a', '질문', '끝', '마무리',
    'fin', 'the end', '감사', '수고하셨습니다',
]


def format_kst(iso_str):
    if not iso_str:
        return "-"
    try:
        dt  = datetime.fromisoformat(iso_str.replace('Z', '+00:00'))
        kst = dt + timedelta(hours=9)
        return kst.strftime('%Y-%m-%d %H:%M')
    except Exception:
        return iso_str[:16]


def format_datetime_kr(dt) -> str:
    if not dt:
        return "아직 확인 전"
    if isinstance(dt, str):
        try:
            dt = datetime.fromisoformat(dt)
        except Exception:
            return dt
    # timezone-aware 변환
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=KST)
    return f"{dt.year}년 {dt.month}월 {dt.day}일 {dt.hour}시 {dt.minute}분 {dt.second}초"


def get_server_remaining_seconds() -> int:
    global LAST_SCAN_TIME
    now = time.time()
    elapsed = int(now - LAST_SCAN_TIME)
    remaining = 60 - elapsed
    if remaining <= 0:
        return 60 - (elapsed % 60)
    return remaining


def get_remaining_cooldown_seconds(config=None, folder_label: str = "") -> int:
    return get_server_remaining_seconds()



def get_hwp_text(file_bytes) -> str:
    try:
        f = olefile.OleFileIO(io.BytesIO(file_bytes))
        header = f.openstream("FileHeader").read()
        compressed = (header[36] & 1) != 0
        
        dirs = f.listdir()
        sections = []
        for d in dirs:
            if len(d) >= 2 and d[0] == "BodyText" and d[1].startswith("Section"):
                sections.append(d)
                
        sections.sort(key=lambda x: int(x[1][7:]))
        
        text_runs = []
        for s in sections:
            stream = f.openstream(s)
            data = stream.read()
            if compressed:
                try:
                    data = zlib.decompress(data, -15)
                except Exception:
                    data = zlib.decompress(data)
            
            pos = 0
            while pos < len(data):
                if pos + 4 > len(data):
                    break
                header_val = struct.unpack("<I", data[pos:pos+4])[0]
                rec_type = header_val & 0x3FF
                rec_level = (header_val >> 10) & 0x3FF
                rec_size = (header_val >> 20) & 0xFFF
                
                pos += 4
                if rec_size == 0xFFF:
                    if pos + 4 > len(data):
                        break
                    rec_size = struct.unpack("<I", data[pos:pos+4])[0]
                    pos += 4
                
                if pos + rec_size > len(data):
                    break
                
                rec_data = data[pos:pos+rec_size]
                pos += rec_size
                
                if rec_type == 13: # HWP_RECORD_TYPE_TEXT
                    try:
                        text = rec_data.decode("utf-16le", errors="ignore")
                        clean_text = []
                        i = 0
                        while i < len(text):
                            c = text[i]
                            if ord(c) < 0x0020:
                                if ord(c) in (1, 2, 3, 24):
                                    i += 8
                                else:
                                    i += 1
                            else:
                                clean_text.append(c)
                                i += 1
                        text_runs.append("".join(clean_text))
                    except Exception:
                        pass
        f.close()
        return " ".join(text_runs)
    except Exception as e:
        print(f"[HWP PARSER ERROR] {e}")
        return ""


def get_hwpx_text(file_bytes) -> str:
    try:
        text_runs = []
        with zipfile.ZipFile(io.BytesIO(file_bytes)) as z:
            sections = sorted(
                [n for n in z.namelist() if re.match(r'Contents/section\d+\.xml', n)],
                key=lambda x: int(re.search(r'\d+', x).group())
            )
            for s in sections:
                xml_content = z.read(s)
                root = ET.fromstring(xml_content)
                texts = [t.text or '' for t in root.iter() if t.tag.endswith('}t')]
                text_runs.append(' '.join(texts))
        return " ".join(text_runs)
    except Exception as e:
        print(f"[HWPX PARSER ERROR] {e}")
        return ""


async def check_last_slide_closing(service, file_id, modified_time, mime_type, file_size_bytes=0, file_name=""):
    global SLIDE_CHECK_CACHE

    async with slide_cache_lock:
        if file_id in SLIDE_CHECK_CACHE:
            cached_val = SLIDE_CHECK_CACHE[file_id]
            if isinstance(cached_val, (list, tuple)):
                if len(cached_val) == 3:
                    cached_mtime, cached_size, cached_result = cached_val
                    if cached_mtime == modified_time and cached_size == file_size_bytes and cached_result is not None:
                        return cached_result
                elif len(cached_val) == 2:
                    cached_mtime, cached_result = cached_val
                    if cached_mtime == modified_time and cached_result is not None:
                        return cached_result

    MAX_PPTX_BYTES = 100 * 1024 * 1024

    result = None
    print(f"[check_last_slide_closing] Processing '{file_name}' ({file_size_bytes} bytes, mime: {mime_type})")
    try:
        loop = asyncio.get_event_loop()
        
        def _export():
            return service.files().export(fileId=file_id, mimeType='text/plain').execute()
        
        def _get_media():
            req = service.files().get_media(fileId=file_id, supportsAllDrives=True)
            buf = io.BytesIO()
            downloader = MediaIoBaseDownload(buf, req)
            done = False
            while not done:
                _, done = downloader.next_chunk()
            buf.seek(0)
            return buf

        if mime_type == 'application/vnd.google-apps.presentation':
            content = await loop.run_in_executor(None, _export)
            text = content.decode('utf-8', errors='ignore')
            parts = [p.strip() for p in text.split('\x0c') if p.strip()]
            if parts:
                last_text = parts[-1].lower().strip()
                if not last_text:
                    result = None
                else:
                    result = any(kw in last_text for kw in CLOSING_KEYWORDS)
            else:
                result = None

        elif mime_type == 'application/vnd.google-apps.document':
            content = await loop.run_in_executor(None, _export)
            text = content.decode('utf-8', errors='ignore').strip()
            if text:
                last_part = text[-500:].lower().strip()
                if not last_part:
                    result = None
                else:
                    result = any(kw in last_part for kw in CLOSING_KEYWORDS)
            else:
                result = None

        elif mime_type == 'application/pdf' or file_name.lower().endswith('.pdf'):
            buf = await loop.run_in_executor(None, _get_media)
            pdf_data = buf.read()
            doc = fitz.open(stream=pdf_data, filetype="pdf")
            if len(doc) > 0:
                last_page = doc[-1]
                text = last_page.get_text().lower().strip()
                if not text:
                    result = None
                else:
                    result = any(kw in text for kw in CLOSING_KEYWORDS)
            else:
                result = None

        elif mime_type in ('application/x-hwp', 'application/haansofthwp') or file_name.lower().endswith('.hwp'):
            buf = await loop.run_in_executor(None, _get_media)
            text = get_hwp_text(buf.read()).strip()
            if text:
                last_part = text[-500:].lower().strip()
                if not last_part:
                    result = None
                else:
                    result = any(kw in last_part for kw in CLOSING_KEYWORDS)
            else:
                result = None

        elif file_name.lower().endswith('.hwpx'):
            buf = await loop.run_in_executor(None, _get_media)
            text = get_hwpx_text(buf.read()).strip()
            if text:
                last_part = text[-500:].lower().strip()
                if not last_part:
                    result = None
                else:
                    result = any(kw in last_part for kw in CLOSING_KEYWORDS)
            else:
                result = None

        elif mime_type in (
            'application/vnd.openxmlformats-officedocument.presentationml.presentation',
            'application/vnd.ms-powerpoint',
        ):
            if file_size_bytes > MAX_PPTX_BYTES:
                print(f"[SLIDE CHECK] file_id={file_id} {file_size_bytes//1024//1024}MB 초과, 확인 생략")
                result = None
            else:
                buf = await loop.run_in_executor(None, _get_media)
                file_data = buf.read()
                slide_files = []
                with zipfile.ZipFile(io.BytesIO(file_data)) as z:
                    slide_files = sorted(
                        [n for n in z.namelist()
                         if re.match(r'ppt/slides/slide\d+\.xml', n)],
                        key=lambda x: int(re.search(r'\d+', x.split('/')[-1]).group())
                    )
                    if slide_files:
                        last_xml = z.read(slide_files[-1])
                        root = ET.fromstring(last_xml)
                        ns_t = '{http://schemas.openxmlformats.org/drawingml/2006/main}t'
                        texts = [t.text or '' for t in root.iter(ns_t)]
                        full_text = ' '.join(texts).lower().strip()
                        if not full_text:
                            result = None
                        else:
                            result = any(kw in full_text for kw in CLOSING_KEYWORDS)
                    else:
                        result = None
        else:
            result = None

    except Exception as e:
        print(f"[SLIDE CHECK ERROR] file_id={file_id} mime={mime_type}: {e}")
        result = None

    print(f"[check_last_slide_closing] Finished '{file_name}'. Result: {result}")
    if result is not None:
        async with slide_cache_lock:
            SLIDE_CHECK_CACHE[file_id] = [modified_time, file_size_bytes, result]
            save_slide_cache(SLIDE_CHECK_CACHE)
    return result


def get_date_numbers(name):
    parts = re.findall(r'\d+', name)
    nums = []
    for p in parts:
        val = int(p)
        if len(p) == 4:
            if 2000 <= val <= 2100:
                nums.append(val)
            else:
                nums.append(int(p[:2]))
                nums.append(int(p[2:]))
        elif len(p) == 8:
            nums.append(int(p[:4]))
            nums.append(int(p[4:6]))
            nums.append(int(p[6:]))
        else:
            nums.append(val)
    return nums


def folder_sort_key(name):
    if not name or not isinstance(name, str):
        return ([], "")
    numbers = get_date_numbers(name)
    return (numbers, name)


def is_folder_match(name1, name2):
    if not name1 or not name2:
        return False
    n1 = name1.strip()
    n2 = name2.strip()
    if n1 == n2:
        return True

    nums1 = get_date_numbers(n1)
    nums2 = get_date_numbers(n2)

    if nums1 and nums2:
        if len(nums1) >= 2 and len(nums2) >= 2:
            return nums1[-2:] == nums2[-2:]
        return nums1 == nums2

    c1 = n1.replace(" ", "").lower()
    c2 = n2.replace(" ", "").lower()
    return c1 in c2 or c2 in c1


def load_config():
    config = _read_json_file(CONFIG_FILE, None)
    if config is not None:
        # 새 파라미터 기본값 보장
        if "active_folder_label" not in config:
            config["active_folder_label"] = config.get("folder_label", "")
        if "active_folder_display_name" not in config:
            config["active_folder_display_name"] = config.get("active_folder_label", "")
        if config.get("auto_refresh_enabled") is False or "auto_refresh_enabled" not in config:
            config["auto_refresh_enabled"] = True
        if "auto_refresh_interval_hours" not in config:
            config["auto_refresh_interval_hours"] = 1
        if "last_checked_at" not in config:
            config["last_checked_at"] = None
        if "next_scheduled_check_at" not in config:
            config["next_scheduled_check_at"] = None
        if "manual_refresh_cooldown_seconds" not in config:
            config["manual_refresh_cooldown_seconds"] = 60
        if "folder_refresh_disabled" not in config:
            config["folder_refresh_disabled"] = {}
        if "stopped_folders" not in config:
            config["stopped_folders"] = []
        if "auto_check_interval" not in config:
            config["auto_check_interval"] = 3600
        
        # 이전 코드와의 호환 유지
        config["folder_label"] = config["active_folder_label"]
        return config

    p_hash, p_salt = hash_password("whgudwns1201")
    default = {
        "active_folder_label": "",
        "active_folder_display_name": "",
        "auto_refresh_enabled": True,
        "auto_refresh_interval_hours": 1,
        "last_checked_at": None,
        "next_scheduled_check_at": None,
        "manual_refresh_cooldown_seconds": 60,
        "folder_refresh_disabled": {},
        "admin_pw_hash": p_hash,
        "admin_pw_salt": p_salt,
        "folder_topics": {},
        "stopped_folders": [],
        "auto_check_interval": 3600,
        "teams": [{"name": f"팀{i}", "root_folder_id": "", "member_name": "", "selected_file_id": "", "comment": "", "override_status": ""} for i in range(1, 13)]
    }
    default["folder_label"] = default["active_folder_label"]
    _save_raw(default)
    return default


def _save_raw(data):
    _write_json_file(CONFIG_FILE, data)


def save_config(data):
    _save_raw(data)


async def _fetch_team(args):
    team_data, subfolders = await _fetch_team_raw(args)
    override_status = safe_strip(team_data.get("override_status", ""))
    if override_status and override_status not in ("auto", "자동", "Auto"):
        team_data["status"] = override_status
    return (team_data, subfolders)


async def _fetch_team_raw(args):
    idx, team, active_folder_name = args
    loop = asyncio.get_event_loop()
    
    def _blocking_drive_calls():
        team_name = team.get("name", f"팀{idx+1}")
        root_folder_id = safe_strip(team.get("root_folder_id", ""))
        member_name = team.get("member_name", "")
        
        state_data = load_folder_state()
        date_states = state_data.get(active_folder_name, {})
        team_state = date_states.get(str(idx), {})
        selected_file_id = safe_strip(team_state.get("selected_file_id", ""))
        override_status = safe_strip(team_state.get("override_status", ""))
        presentation_status = safe_strip(team_state.get("presentation_status", "대기"))
        topic = (
            safe_strip(team_state.get("topic", "")) or 
            safe_strip(team.get("topic", "")) or 
            safe_strip(team.get("presentation_topic", "")) or 
            safe_strip(team.get("presentation_topics", "")) or 
            safe_strip(team.get("subject", "")) or 
            safe_strip(team.get("team_topic", ""))
        )
        
        comments_data = load_comments()
        date_comments = comments_data.get(active_folder_name, {})
        comment = date_comments.get(str(idx), "")

        base = dict(idx=idx, team=team_name, member_name=member_name,
                    root_folder_id=root_folder_id, subfolder_id=None, file_url="#",
                    created_at="-", updated_at="-", modifier="-", files_list=[],
                    file_count=0, selected_file_id=selected_file_id, comment=comment,
                    override_status=override_status, topic=topic,
                    presentation_status=presentation_status)

        if not root_folder_id: return ({**base, "status": "미설정", "file_name": "설정 탭에서 상위 폴더 ID를 등록해주세요."}, [], [], None)
        if not os.path.exists(CREDENTIALS_FILE): return ({**base, "status": "⚠️ API 에러", "file_name": "credentials.json 파일이 없습니다."}, [], [], None)

        print(f"[_fetch_team_raw] Team '{team_name}': Starting drive API calls.")
        try:
            creds = Credentials.from_service_account_file(CREDENTIALS_FILE, scopes=SCOPES)
            service = build('drive', 'v3', credentials=creds, cache_discovery=False)
            
            try:
                service.files().get(fileId=root_folder_id, fields="id, name", supportsAllDrives=True).execute()
            except Exception as e:
                return ({**base, "status": "⚠️ ID 에러", "file_name": f"상위 폴더 접근 불가: {str(e)[:50]}"}, [], [], None)

            sub_res = service.files().list(
                q=f"'{root_folder_id}' in parents and mimeType='application/vnd.google-apps.folder' and trashed=false",
                fields="files(id, name)", pageSize=100, supportsAllDrives=True, includeItemsFromAllDrives=True
            ).execute()
            subfolders = sub_res.get('files', [])
            subfolder_names = [sf['name'] for sf in subfolders]

            target_folder_id = None
            if active_folder_name:
                # 1. 정확한 이름 일치 우선
                for sf in subfolders:
                    if sf['name'].strip() == active_folder_name.strip():
                        target_folder_id = sf['id']
                        break
                # 2. 정확히 일치하는 폴더가 없을 경우 유사도 일치 검사
                if not target_folder_id:
                    for sf in subfolders:
                        if is_folder_match(sf['name'], active_folder_name):
                            target_folder_id = sf['id']
                            break
            else:
                if not subfolders: target_folder_id = root_folder_id
                else: return ({**base, "status": "미설정", "file_name": "감지할 폴더 이름을 선택해 주세요."}, subfolder_names, [], None)

            if active_folder_name and not target_folder_id: return ({**base, "status": "미제출", "file_name": f"'{active_folder_name}' 폴더가 생성되지 않음"}, subfolder_names, [], None)
            if target_folder_id: base["subfolder_id"] = target_folder_id

            file_q = f"'{target_folder_id}' in parents and mimeType!='application/vnd.google-apps.folder' and trashed=false"
            result = service.files().list(
                q=file_q, pageSize=20, fields="files(id,name,mimeType,size,webViewLink,createdTime,modifiedTime,lastModifyingUser)",
                orderBy="modifiedTime desc", supportsAllDrives=True, includeItemsFromAllDrives=True
            ).execute()
            files = [f for f in result.get('files', []) if not f.get('name', '').startswith('~$') and not f.get('name', '').startswith('.') and f.get('name', '').lower() not in ('desktop.ini', 'thumbs.db')]

            files_list = []
            for fl in files:
                lmu = fl.get('lastModifyingUser', {})
                files_list.append({"id": fl['id'], "name": fl['name'], "mimeType": fl.get('mimeType', ''), "url": fl.get('webViewLink', '#'), "created_at": format_kst(fl.get('createdTime')), "updated_at": format_kst(fl.get('modifiedTime')), "modifier": f"{lmu.get('displayName', '')} ({lmu.get('emailAddress', '')})" if lmu.get('displayName') else lmu.get('emailAddress', '-')})
            base["files_list"] = files_list
            base["file_count"] = len(files)
            
            return (base, subfolder_names, files, service)
        
        except Exception as e:
            return ({**base, "status": "⚠️ ID 에러", "file_name": f"오류: {str(e)[:80]}"}, [], [], None)

    base, subfolder_names, files, service = await loop.run_in_executor(gdrive_thread_pool, _blocking_drive_calls)

    if not service or ('status' in base and '에러' in base['status']):
        return base, subfolder_names

    async def resolve_file_status(f):
        lmu = f.get('lastModifyingUser', {})
        mime = f.get('mimeType', '')
        fsize = int(f.get('size', 0))
        print(f"[_fetch_team_raw] Team '{base.get('team')}': Resolving file '{f.get('name')}' ({fsize} bytes)")
        has_closing = await check_last_slide_closing(service, f['id'], f.get('modifiedTime', ''), mime, fsize, f.get('name', ''))
        print(f"[_fetch_team_raw] Team '{base.get('team')}': Done resolving file '{f.get('name')}' -> status: {has_closing}")
        
        if has_closing is True: status = "제출 완료"
        elif has_closing is False: status = "미완성"
        else: status = "확인 필요"
        
        mn = lmu.get('displayName', '')
        me = lmu.get('emailAddress', '')
        return {
            **base, "status": status, "file_name": f['name'], "file_url": f.get('webViewLink', '#'),
            "created_at": format_kst(f.get('createdTime')), "updated_at": format_kst(f.get('modifiedTime')),
            "modifier": f"{mn} ({me})" if mn else me or "-",
        }

    designated_file = next((fl for fl in files if fl.get('id') == base['selected_file_id']), None) if base['selected_file_id'] else None

    if designated_file:
        resolved = await resolve_file_status(designated_file)
        resolved["file_name"] = designated_file.get('name', '')
        return resolved, subfolder_names

    if len(files) == 1:
        return await resolve_file_status(files[0]), subfolder_names
    elif len(files) >= 2:
        # 2개 이상 제출된 경우: 가장 최신 파일(files[0])의 메타데이터 및 제출 상태를 연산하여 화면에 표시하되, 상태를 "중복 제출"로 표기합니다.
        newest_res = await resolve_file_status(files[0])
        return {
            **newest_res,
            "status": "중복 제출",
            "file_name": files[0].get('name', '')
        }, subfolder_names
    else:
        return {**base, "status": "미제출", "file_name": "제출된 파일 없음"}, subfolder_names


async def update_unique_folders_cache(force=False):
    global CACHED_DATA
    current_time = time.time()
    
    if "unique_folders" not in CACHED_DATA:
        CACHED_DATA["unique_folders"] = {"items": [], "last_loaded_at": 0.0}
        
    if not force and (current_time - CACHED_DATA["unique_folders"]["last_loaded_at"] < UNIQUE_FOLDERS_TTL):
        return
        
    try:
        print("[update_unique_folders_cache] Loading unique folders list (Concurrency: 2)...")
        config = load_config()
        teams_list = config.get("teams", [])
        
        sem = asyncio.Semaphore(2)

        async def fetch_one(idx, team):
            async with sem:
                return await _fetch_team((idx, team, ""))

        tasks = [fetch_one(idx, team) for idx, team in enumerate(teams_list)]
        results = await asyncio.gather(*tasks, return_exceptions=True)
            
        all_subfolders = set()
        for res in results:
            if isinstance(res, tuple) and len(res) >= 2:
                _, subfolders = res
                all_subfolders.update(subfolders)
            
        unique_folders = sorted(list(all_subfolders), key=folder_sort_key, reverse=True)
        if not unique_folders:
            unique_folders = ["설정 필요"]
            
        async with cache_lock:
            CACHED_DATA["unique_folders"] = {
                "items": unique_folders,
                "last_loaded_at": time.time()
            }
        save_dashboard_cache()
        print(f"[update_unique_folders_cache] Loaded folders: {unique_folders}")
    except Exception as e:
        print(f"[update_unique_folders_cache] Error: {e}")


async def update_folder_cache(folder_label: str, force=False):
    global CACHED_DATA
    if not folder_label:
        return

    # 업데이트 중지 상태 확인
    config = load_config()
    stopped = config.get("folder_refresh_disabled", {})
    if stopped.get(folder_label):
        print(f"[update_folder_cache] {folder_label} is refresh disabled. Skipping scan.")
        return

    # in-flight 스캔 체크
    async with cache_lock:
        if "folders" not in CACHED_DATA:
            CACHED_DATA["folders"] = {}
        if folder_label not in CACHED_DATA["folders"]:
            CACHED_DATA["folders"][folder_label] = {
                "teams": [],
                "folder_topic": "",
                "last_scanned_at": 0.0,
                "is_scanning": False,
                "scan_error": None
            }
        
        folder_cache = CACHED_DATA["folders"][folder_label]
        if folder_cache.get("is_scanning") and not force:
            print(f"[update_folder_cache] {folder_label} is already scanning. Skipped.")
            return
            
        folder_cache["is_scanning"] = True

    try:
        print(f"[update_folder_cache] Start scanning folder: {folder_label} (Concurrency: 2)")
        teams_list = config.get("teams", [])
        folder_topic = config.get("folder_topics", {}).get(folder_label, "")
        
        # 스캔 에러 초기화
        async with cache_lock:
            CACHED_DATA["folders"][folder_label]["scan_error"] = None
        
        sem = asyncio.Semaphore(2)
        all_discovered_subfolders = set()

        async def scan_single_team(idx, team):
            async with sem:
                res_data, subfolders = await _fetch_team((idx, team, folder_label))
                async with cache_lock:
                    if subfolders:
                        all_discovered_subfolders.update(subfolders)
                    teams_cache = CACHED_DATA["folders"][folder_label].setdefault("teams", [])
                    while len(teams_cache) <= idx:
                        teams_cache.append({})
                    teams_cache[idx] = res_data
                # 한 팀이라도 스캔 시 폴더 발견 즉시 대시보드 브로드캐스트
                await manager.broadcast_data()
                return res_data

        state_data = load_folder_state()
        active_states = state_data.get(folder_label, {})

        # 현재 메모리에 캐시된 상태 정보 가져오기
        folders_cache = CACHED_DATA.get("folders", {})
        folder_data = folders_cache.get(folder_label, {})
        cached_teams = folder_data.get("teams", [])
        cached_teams_map = {t.get("idx"): t for t in cached_teams if t.get("idx") is not None}

        def team_priority_key(item):
            idx, team = item
            # 1. '확인 중' 상태인 팀을 최우선으로 배치 (0)
            cached_t = cached_teams_map.get(idx, {})
            if cached_t.get("status") == "확인 중":
                return 0
            
            # 2. 그 외 팀은 기본 조 순서대로 차례대로 배치 (1)
            return 1

        ordered_teams = sorted(enumerate(teams_list), key=team_priority_key)
        tasks = [scan_single_team(idx, team) for idx, team in ordered_teams]
        await asyncio.gather(*tasks, return_exceptions=True)
            
        unique_folders = sorted(list(all_discovered_subfolders), key=folder_sort_key, reverse=True)

        async with cache_lock:
            CACHED_DATA["folders"][folder_label]["last_scanned_at"] = time.time()
            CACHED_DATA["folders"][folder_label]["folder_topic"] = folder_topic
            if unique_folders:
                CACHED_DATA["unique_folders"] = {
                    "items": unique_folders,
                    "last_loaded_at": time.time()
                }
            global LAST_SCAN_TIME
            LAST_SCAN_TIME = time.time()
            
        print(f"[update_folder_cache] Successfully scanned {folder_label}. Discovered subfolders: {unique_folders}")
    except Exception as e:
        print(f"[update_folder_cache] Error scanning {folder_label}: {e}")
        async with cache_lock:
            if folder_label in CACHED_DATA.get("folders", {}):
                CACHED_DATA["folders"][folder_label]["scan_error"] = str(e)
    finally:
        async with cache_lock:
            if folder_label in CACHED_DATA.get("folders", {}):
                CACHED_DATA["folders"][folder_label]["is_scanning"] = False
        save_dashboard_cache()
        await manager.broadcast_data()


async def run_single_team_scan(folder_label: str, team_idx: int):
    try:
        async with cache_lock:
            if "folders" in CACHED_DATA and folder_label in CACHED_DATA["folders"]:
                CACHED_DATA["folders"][folder_label]["is_scanning"] = True
        await manager.broadcast_data()

        config = load_config()
        teams_list = config.get("teams", [])
        if 0 <= team_idx < len(teams_list):
            team = teams_list[team_idx]
            print(f"[SINGLE TEAM SCAN] Scanning team_idx={team_idx} ({team.get('name')}) in folder '{folder_label}'")
            res_data, subfolders = await _fetch_team((team_idx, team, folder_label))
            async with cache_lock:
                if "folders" in CACHED_DATA and folder_label in CACHED_DATA["folders"]:
                    teams_cache = CACHED_DATA["folders"][folder_label].setdefault("teams", [])
                    while len(teams_cache) <= team_idx:
                        teams_cache.append({})
                    teams_cache[team_idx] = res_data
            save_dashboard_cache()
            print(f"[SINGLE TEAM SCAN] Done team_idx={team_idx} -> status: {res_data.get('status')}")
    except Exception as e:
        print(f"[SINGLE TEAM SCAN ERROR] team_idx={team_idx}: {e}")
    finally:
        async with cache_lock:
            if "folders" in CACHED_DATA and folder_label in CACHED_DATA["folders"]:
                CACHED_DATA["folders"][folder_label]["is_scanning"] = False
        await manager.broadcast_data()


async def update_cache(force=False):
    # 최초 구동 혹은 전체 동기화 용도
    global IS_UPDATING
    IS_UPDATING = True
    try:
        config = load_config()
        await update_unique_folders_cache(force=force)
        active_folder = config.get("active_folder_label", "")
        if active_folder:
            await update_folder_cache(active_folder, force=force)
    finally:
        IS_UPDATING = False


async def apply_comment_change(folder_label: str, team_idx: int, comment: str):
    async with cache_lock:
        folders_cache = CACHED_DATA.get("folders", {})
        if folder_label in folders_cache:
            for t in folders_cache[folder_label].get("teams", []):
                if t.get("idx") == team_idx:
                    t["comment"] = comment
                    break
    save_dashboard_cache()
    await manager.broadcast_data()


async def apply_override_status_change(folder_label: str, team_idx: int, status: str):
    async with cache_lock:
        folders_cache = CACHED_DATA.get("folders", {})
        if folder_label in folders_cache:
            for t in folders_cache[folder_label].get("teams", []):
                if t.get("idx") == team_idx:
                    t["override_status"] = status
                    if status:
                        # 수동 지정: 지정한 수동 상태 즉시 반영
                        t["status"] = status
                    else:
                        # 수동 -> 자동 변경: 하늘색 "확인 중"으로 변경 후 다음 60초 정기 스캔 대기
                        t["status"] = "확인 중"
                    break
    save_dashboard_cache()
    await manager.broadcast_data()


async def apply_selected_file_change(folder_label: str, team_idx: int, file_id: str):
    async with cache_lock:
        folders_cache = CACHED_DATA.get("folders", {})
        if folder_label in folders_cache:
            for t in folders_cache[folder_label].get("teams", []):
                if t.get("idx") == team_idx:
                    t["selected_file_id"] = file_id
                    files_list = t.get("files_list", [])
                    chosen = next((f for f in files_list if f.get("id") == file_id), None)
                    if chosen:
                        t["file_name"] = chosen.get("name")
                        t["file_url"] = chosen.get("url")
                        t["created_at"] = chosen.get("created_at")
                        t["updated_at"] = chosen.get("updated_at")
                        t["modifier"] = chosen.get("modifier")
                    t["status"] = "확인 중"
                    break
    save_dashboard_cache()
    await manager.broadcast_data()


async def run_cycle_scan():
    global IS_UPDATING
    if IS_UPDATING:
        return
    IS_UPDATING = True
    await manager.broadcast_data()
    try:
        # 1분 주기 스캔 시 폴더 목록 캐시도 갱신 시도 (TTL 10분이 적용되므로 API 과호출 방지)
        await update_unique_folders_cache(force=False)
        
        config = load_config()
        active_folder = config.get("active_folder_label", "")
        refresh_disabled = config.get("folder_refresh_disabled", {})
        
        folders_to_scan = set()
        if active_folder and not refresh_disabled.get(active_folder):
            folders_to_scan.add(active_folder)
        for f in manager.connection_folders.values():
            if f and not refresh_disabled.get(f):
                folders_to_scan.add(f)

        print(f"[CYCLE SCAN] Scanning folders: {folders_to_scan}...")
        for folder in folders_to_scan:
            await update_folder_cache(folder, force=True)
        
        now_done = datetime.now(KST)
        config["last_checked_at"] = now_done.isoformat()
        save_config(config)
        
        # 1분 자동 갱신 완료 후 모든 접속 클라이언트 페이지 강제 새로고침
        await manager.broadcast_reload()
    except Exception as e:
        print(f"[CYCLE SCAN ERROR] {e}")
    finally:
        IS_UPDATING = False
        await manager.broadcast_data()


async def background_loop():
    global IS_UPDATING
    scanned_in_cycle = False
    tick_count = 0
    last_is_updating = IS_UPDATING

    while True:
        try:
            await asyncio.sleep(1)  # 1초 주기로 서버 실시간 틱
            rem_sec = get_server_remaining_seconds()

            # 5초 전 선제 자동 스캔 (서버 직접 카운트)
            if rem_sec <= 5 and not scanned_in_cycle and not IS_UPDATING:
                config = load_config()
                if config.get("auto_refresh_enabled", True):
                    scanned_in_cycle = True
                    print(f"[BACKGROUND] 5s countdown reached. Triggering cycle scan for active/selected folders...")
                    asyncio.create_task(run_cycle_scan())

            # T > 5 일 때 이번 60초 주기 스캔 완료 플래그 초기화
            if rem_sec > 5:
                scanned_in_cycle = False

            # 4초 주기로 서버 시간 동기화 브로드캐스트 전송 (또는 스캔 상태 변경 시 즉시 전송)
            tick_count += 1
            if tick_count % 4 == 0 or IS_UPDATING != last_is_updating:
                last_is_updating = IS_UPDATING
                time_payload = {
                    "type": "time_sync",
                    "remaining_seconds": rem_sec,
                    "is_updating": IS_UPDATING
                }
                for connection in list(manager.active_connections):
                    try:
                        await connection.send_json(time_payload)
                    except Exception:
                        pass

        except asyncio.CancelledError:
            break
        except Exception as e:
            print(f"[BACKGROUND LOOP ERROR] {e}")



# ────────────────── 라우트 ──────────────────

@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    role = websocket.query_params.get("role", "user")
    await manager.connect(websocket, role=role)
    try:
        config = load_config()
        default_folder = config.get("active_folder_label", "")
        # 모든 연결은 처음에는 비어있어 기본 활성 폴더를 추적하도록 함
        manager.connection_folders[websocket] = ""
        
        folders_cache = CACHED_DATA.get("folders", {})
        folder_data = folders_cache.get(default_folder, {})
        
        clean_teams = get_cached_teams_for_folder(default_folder, config)

        unique_items = CACHED_DATA.get("unique_folders", {}).get("items", [])

        last_checked_str = format_datetime_kr(config.get("last_checked_at"))
        next_scheduled_str = format_datetime_kr(config.get("next_scheduled_check_at"))
        auto_enabled = config.get("auto_refresh_enabled", True)
        interval_hours = config.get("auto_refresh_interval_hours", 1)
        refresh_disabled = config.get("folder_refresh_disabled", {})
        display_name = config.get("active_folder_display_name", "")

        initial_payload = {
            "type": "dashboard_update",
            "teams": clean_teams,
            "folder_label": default_folder,
            "folder_topic": folder_data.get("folder_topic", ""),
            "active_folder_label": default_folder,
            "active_folder_display_name": display_name,
            "unique_folders": unique_items,
            "last_checked_at": last_checked_str,
            "next_scheduled_check_at": next_scheduled_str,
            "auto_refresh_enabled": auto_enabled,
            "auto_refresh_interval_hours": interval_hours,
            "folder_refresh_disabled": refresh_disabled,
            "is_updating": IS_UPDATING,
            "remaining_seconds": get_remaining_cooldown_seconds(config, default_folder)
        }
        await websocket.send_json(initial_payload)

        while True:
            data_str = await websocket.receive_text()
            try:
                msg = json.loads(data_str)
                if msg.get("action") == "select_folder":
                    folder = msg.get("folder", "")
                    manager.connection_folders[websocket] = folder
                    
                    fresh_config = load_config()
                    folders_cache = CACHED_DATA.get("folders", {})
                    folder_data = folders_cache.get(folder, {})
                    
                    clean_teams = get_cached_teams_for_folder(folder, fresh_config)

                    last_checked_str = format_datetime_kr(fresh_config.get("last_checked_at"))
                    next_scheduled_str = format_datetime_kr(fresh_config.get("next_scheduled_check_at"))
                    payload = {
                        "type": "dashboard_update",
                        "teams": clean_teams,
                        "folder_label": folder,
                        "folder_topic": folder_data.get("folder_topic", ""),
                        "active_folder_label": fresh_config.get("active_folder_label", ""),
                        "active_folder_display_name": folder,
                        "unique_folders": CACHED_DATA.get("unique_folders", {}).get("items", []),
                        "last_checked_at": last_checked_str,
                        "next_scheduled_check_at": next_scheduled_str,
                        "auto_refresh_enabled": fresh_config.get("auto_refresh_enabled", True),
                        "auto_refresh_interval_hours": fresh_config.get("auto_refresh_interval_hours", 1),
                        "folder_refresh_disabled": fresh_config.get("folder_refresh_disabled", {}),
                        "is_updating": IS_UPDATING,
                        "remaining_seconds": get_remaining_cooldown_seconds(fresh_config, folder)
                    }
                    await websocket.send_json(payload)
                elif msg.get("action") == "sync_time":
                    fresh_config = load_config()
                    folder = manager.connection_folders.get(websocket, "")
                    if not folder:
                        folder = fresh_config.get("active_folder_label", "")
                    payload = {
                        "type": "time_sync",
                        "remaining_seconds": get_remaining_cooldown_seconds(fresh_config, folder),
                        "is_updating": IS_UPDATING
                    }
                    await websocket.send_json(payload)
            except Exception:
                pass
    except WebSocketDisconnect:
        manager.disconnect(websocket)
        print("[WebSocket] Client disconnected.")





@app.get("/login", response_class=HTMLResponse)
async def login_get(request: Request, error: str = None):
    if is_authenticated(request): 
        return RedirectResponse(url="/", status_code=303)
    return templates.TemplateResponse(request=request, name="login.html", context={"error": error})


@app.post("/login")
async def login_post(request: Request, username: str = Form(...), password: str = Form(...), remember_me: str = Form(None)):
    config = load_config()
    if username == "admin" and verify_password(password, config.get("admin_pw_hash"), config.get("admin_pw_salt")):
        session_id = uuid.uuid4().hex
        sessions = load_sessions()
        sessions.add(session_id)
        save_sessions(sessions)
        
        response = RedirectResponse(url="/?login=true", status_code=303)
        
        # 로그인 상태 유지 여부에 따른 쿠키 만료 기한 설정
        max_age = 30 * 24 * 60 * 60 if remember_me == "true" else None
        response.set_cookie(key="session_id_dashboard", value=session_id, httponly=True, samesite="lax", max_age=max_age)
        response.set_cookie(key="remember_me_dashboard", value="true" if remember_me == "true" else "false", httponly=False, samesite="lax", max_age=max_age)
        return response
    return templates.TemplateResponse(request=request, name="login.html", context={"error": "아이디 또는 비밀번호가 잘못되었습니다."})


@app.get("/logout")
@app.post("/logout")
async def logout(request: Request):
    session_id = request.cookies.get("session_id_dashboard")
    if session_id:
        sessions = load_sessions()
        if session_id in sessions:
            sessions.remove(session_id)
            save_sessions(sessions)
    response = RedirectResponse(url="/login", status_code=303)
    response.delete_cookie("session_id_dashboard")
    response.delete_cookie("remember_me_dashboard")
    return response


@app.post("/refresh", response_class=JSONResponse)
async def refresh_dashboard(request: Request):
    if not is_authenticated(request): 
        return JSONResponse(status_code=401, content={"status": "unauthorized"})
    
    config = load_config()
    active_folder = config.get("active_folder_label", "")
    
    try:
        form = await request.form()
        force = form.get("force") == "true"
        folder_label = safe_strip(form.get("folder_label", ""))
    except Exception:
        force = False
        folder_label = ""
        
    if not folder_label:
        folder_label = active_folder
        
    if not folder_label:
        return JSONResponse(status_code=400, content={"status": "error", "message": "활성 폴더가 없습니다."})
        
    stopped_folders = config.get("folder_refresh_disabled", {})
    if stopped_folders.get(folder_label):
        return JSONResponse(status_code=400, content={"status": "error", "message": f"'{folder_label}' 폴더는 업데이트 중지(완료) 상태이므로 즉시 확인할 수 없습니다."})
        
    folders_cache = CACHED_DATA.get("folders", {})
    folder_data = folders_cache.get(folder_label, {})
    if folder_data.get("is_scanning", False):
        return JSONResponse(status_code=400, content={"status": "error", "message": f"'{folder_label}' 폴더는 이미 확인 중입니다."})
        
    # 쿨다운 50초 검사 (폴더별 개별 쿨다운 적용, force=True인 경우 우회)
    if not force:
        now = time.time()
        last_scanned = folder_data.get("last_scanned_at", 0.0)
        diff = now - last_scanned
        if diff < 50:
            wait_sec = int(50 - diff)
            return JSONResponse(
                status_code=429, 
                content={
                    "status": "error", 
                    "message": f"아직 갱신 대기 시간입니다. {wait_sec}초 후 다시 시도합니다.",
                    "remaining_seconds": wait_sec
                }
            )

    async with cache_lock:
        if "folders" not in CACHED_DATA:
            CACHED_DATA["folders"] = {}
        if folder_label not in CACHED_DATA["folders"]:
            CACHED_DATA["folders"][folder_label] = {
                "teams": [],
                "folder_topic": "",
                "last_scanned_at": 0.0,
                "is_scanning": True,
                "scan_error": None
            }
        else:
            CACHED_DATA["folders"][folder_label]["is_scanning"] = True
            
    await manager.broadcast_data()
    
    try:
        await update_folder_cache(folder_label, force=True)
        
        # 성공 시 스케줄 재구성 및 config 파일 갱신
        now_done = datetime.now(KST)
        config["last_checked_at"] = now_done.isoformat()
        interval = config.get("auto_refresh_interval_hours", 1)
        config["next_scheduled_check_at"] = (now_done + timedelta(hours=interval)).isoformat()
        save_config(config)
    except Exception as e:
        return JSONResponse(status_code=500, content={"status": "error", "message": f"확인 중 오류가 발생했습니다: {str(e)}"})
    finally:
        async with cache_lock:
            if folder_label in CACHED_DATA.get("folders", {}):
                CACHED_DATA["folders"][folder_label]["is_scanning"] = False
        await manager.broadcast_data()
        
    return {"status": "success", "message": "즉시 조회가 완료되었습니다."}


@app.get("/", response_class=HTMLResponse)
async def admin_dashboard(request: Request, folder: str = ""):
    if not is_authenticated(request): 
        return RedirectResponse(url="/login", status_code=303)
    config = load_config()
    folder = safe_strip(folder)
    if not folder:
        folder = config.get("active_folder_label", "")
    folders_cache = CACHED_DATA.get("folders", {})
    folder_data = folders_cache.get(folder, {})
    unique_items = CACHED_DATA.get("unique_folders", {}).get("items", [])
    
    last_checked_str = format_datetime_kr(config.get("last_checked_at"))
    next_scheduled_str = format_datetime_kr(config.get("next_scheduled_check_at"))
    
    state_data = load_folder_state()
    active_states = state_data.get(folder, {})
    config_teams = []
    teams_config = config.get("teams", [])
    for idx in range(12):
        t = teams_config[idx] if idx < len(teams_config) else {}
        team_name = t.get("name") or t.get("team") or f"팀{idx+1}"
        team_state = active_states.get(str(idx), {})
        topic_val = (
            safe_strip(team_state.get("topic", "")) or 
            safe_strip(t.get("topic", "")) or 
            safe_strip(t.get("presentation_topic", "")) or 
            safe_strip(t.get("presentation_topics", "")) or 
            safe_strip(t.get("subject", "")) or 
            safe_strip(t.get("team_topic", ""))
        )
        config_teams.append({
            "idx": idx,
            "team": team_name,
            "member_name": t.get("member_name", ""),
            "root_folder_id": t.get("root_folder_id", ""),
            "topic": topic_val,
        })
        
    context_data = {
        "teams": get_cached_teams_for_folder(folder, config),
        "config_teams": config_teams,
        "folder_label": folder,
        "active_folder_label": folder,
        "active_folder_display_name": folder,
        "folder_topic": folder_data.get("folder_topic", ""),
        "unique_folders": unique_items,
        "last_checked_at": last_checked_str,
        "next_scheduled_check_at": next_scheduled_str,
        "auto_refresh_enabled": config.get("auto_refresh_enabled", True),
        "auto_refresh_interval_hours": config.get("auto_refresh_interval_hours", 1),
        "folder_refresh_disabled": config.get("folder_refresh_disabled", {}),
        "is_updating": IS_UPDATING,
        "is_admin": True,
        "remaining_seconds": get_remaining_cooldown_seconds(config, folder)
    }
    return templates.TemplateResponse(request=request, name="admin_dashboard.html", context=context_data)


async def run_settings_save_scan(active_label: str):
    global IS_UPDATING
    IS_UPDATING = True
    await manager.broadcast_data()
    try:
        await update_folder_cache(active_label, force=True)

    except Exception as scan_err:
        print(f"[SETTINGS SAVE SCAN ERROR] {scan_err}")
    finally:
        IS_UPDATING = False
        await manager.broadcast_data()
        await manager.broadcast_reload()


@app.post("/save-settings", response_class=JSONResponse)
async def save_settings(request: Request, background_tasks: BackgroundTasks):
    if not is_authenticated(request): 
        return JSONResponse(status_code=401, content={"status": "unauthorized"})
    try:
        form = await request.form()
        config = load_config()
        
        # 이전 설정 백업 (드라이브 재스캔 필요 여부 판단용)
        old_active_label = config.get("active_folder_label", "")
        old_teams = config.get("teams", [])
        
        # 1. 발표 자료 폴더 기본 설정
        active_label = safe_strip(form.get("active_folder_label", ""))
        if not active_label or active_label == "-- 감지 폴더 선택 --":
            return JSONResponse(status_code=400, content={"status": "error", "message": "유효한 발표 자료 폴더를 선택해 주세요."})
            
        config["active_folder_label"] = active_label
        config["active_folder_display_name"] = active_label
        config["folder_label"] = active_label  # 호환성 유지
        
        # 2. 자동 확인 스케줄링 설정 (폼에 관련 필드가 없으면 기존 설정값을 보존)
        if form.get("auto_refresh_enabled") is not None:
            config["auto_refresh_enabled"] = form.get("auto_refresh_enabled") == "true"
        else:
            config.setdefault("auto_refresh_enabled", True)
            
        if form.get("auto_refresh_interval_hours") is not None:
            config["auto_refresh_interval_hours"] = int(form.get("auto_refresh_interval_hours", 1))
        else:
            config.setdefault("auto_refresh_interval_hours", 1)
        
        # 주기 변경 시 다음 확인 예정 시각 자동 재계산
        now = datetime.now(KST)
        config["next_scheduled_check_at"] = (now + timedelta(hours=config["auto_refresh_interval_hours"])).isoformat()
        
        # 3. 업데이트 중지 상태 목록
        disabled_json = form.get("folder_refresh_disabled_json", "{}")
        try:
            config["folder_refresh_disabled"] = json.loads(disabled_json)
        except Exception:
            pass
            
        # 4. 조별 설정 (팀명, 구성원, 주제, 구글 드라이브 폴더)
        state_data = load_folder_state()
        if active_label not in state_data: 
            state_data[active_label] = {}

        for idx in range(12):
            while len(config["teams"]) <= idx:
                config["teams"].append({"name": f"팀{len(config['teams'])+1}", "root_folder_id": "", "member_name": "", "selected_file_id": "", "comment": "", "override_status": ""})
            team = config["teams"][idx]
            if f"name_{idx}" in form: team["name"] = safe_strip(form[f"name_{idx}"])
            if f"member_{idx}" in form: team["member_name"] = safe_strip(form[f"member_{idx}"])
            if f"root_folder_{idx}" in form: team["root_folder_id"] = safe_strip(form[f"root_folder_{idx}"])
            
            t_topic = safe_strip(form.get(f"topic_{idx}", ""))
            team["topic"] = t_topic  # 글로벌 config에 저장
            
            if str(idx) not in state_data[active_label]:
                state_data[active_label][str(idx)] = {"selected_file_id": "", "override_status": "", "topic": "", "presentation_status": "대기"}
            state_data[active_label][str(idx)]["topic"] = t_topic
            
        save_folder_state(state_data)
        save_config(config)
        
        # 캐시에 활성 폴더 기본 구조 생성 (스캔은 수동이나 스케줄러가 발생했을 때만!)
        if active_label and active_label not in CACHED_DATA.get("folders", {}):
            CACHED_DATA["folders"][active_label] = {
                "teams": [{"idx": i, "team": t.get("name"), "member_name": t.get("member_name"), "status": "미설정", "file_name": "아직 확인 전", "file_url": "#", "created_at": "-", "updated_at": "-", "modifier": "-", "files_list": [], "file_count": 0, "selected_file_id": "", "comment": "", "override_status": "", "topic": t.get("topic", "").strip() or t.get("presentation_topic", "").strip() or t.get("presentation_topics", "").strip() or t.get("subject", "").strip() or t.get("team_topic", "").strip(), "presentation_status": state_data.get(active_label, {}).get(str(i), {}).get("presentation_status", "대기")} for i, t in enumerate(config["teams"])],
                "folder_topic": "",
                "last_scanned_at": 0.0,
                "is_scanning": False,
                "scan_error": None
            }
        elif active_label and active_label in CACHED_DATA.get("folders", {}):
            # 기존 캐시가 있을 경우: 팀 주제, 팀명, 구성원, 상위폴더ID를 즉시 반영 (Drive 재스캔 없이)
            async with cache_lock:
                cached_teams = CACHED_DATA["folders"][active_label].get("teams", [])
                team_map = {}
                member_map = {}
                root_folder_map = {}
                topic_map = {}
                state_data_fresh = load_folder_state()
                active_states_fresh = state_data_fresh.get(active_label, {})
                for idx2, t2 in enumerate(config["teams"]):
                    t_topic2 = (
                        safe_strip(active_states_fresh.get(str(idx2), {}).get("topic", "")) or
                        safe_strip(t2.get("topic", "")) or
                        safe_strip(t2.get("presentation_topic", "")) or
                        safe_strip(t2.get("presentation_topics", "")) or
                        safe_strip(t2.get("subject", "")) or
                        safe_strip(t2.get("team_topic", ""))
                    )
                    topic_map[idx2] = t_topic2
                    team_map[idx2] = safe_strip(t2.get("name", ""))
                    member_map[idx2] = safe_strip(t2.get("member_name", ""))
                    root_folder_map[idx2] = safe_strip(t2.get("root_folder_id", ""))
                for cached_t in cached_teams:
                    cidx = cached_t.get("idx")
                    if cidx is not None and cidx in topic_map:
                        cached_t["topic"] = topic_map[cidx]
                        cached_t["team"] = team_map.get(cidx, cached_t.get("team", ""))
                        cached_t["member_name"] = member_map.get(cidx, cached_t.get("member_name", ""))
                        cached_t["root_folder_id"] = root_folder_map.get(cidx, cached_t.get("root_folder_id", ""))
                        cached_t["presentation_status"] = active_states_fresh.get(str(cidx), {}).get("presentation_status", cached_t.get("presentation_status", "대기"))
        


        save_dashboard_cache()
            
        await manager.broadcast_data()

        # 활성 폴더명이나 팀별 상위 폴더 ID가 실제로 변경된 경우에만 드라이브 재스캔 시작
        should_rescan = False
        if active_label != old_active_label:
            should_rescan = True
        else:
            new_teams = config.get("teams", [])
            for i, old_t in enumerate(old_teams):
                if i < len(new_teams):
                    if safe_strip(old_t.get("root_folder_id", "")) != safe_strip(new_teams[i].get("root_folder_id", "")):
                        should_rescan = True
                        break
                        
        if should_rescan:
            background_tasks.add_task(update_unique_folders_cache, force=True)
            if active_label:
                background_tasks.add_task(update_folder_cache, active_label, force=True)
        else:
            print("[save_settings] No drive folder ID or active folder change. Skipping API rescan.")
            
        return {"status": "success", "message": "설정이 저장되었습니다."}
    except ClientDisconnect:
        return JSONResponse(status_code=400, content={"status": "error", "message": "Client disconnected"})
    except Exception as e:
        return JSONResponse(status_code=500, content={"status": "error", "message": str(e)})


@app.post("/select-file", response_class=JSONResponse)
async def select_file(request: Request):
    if not is_authenticated(request): 
        return JSONResponse(status_code=401, content={"status": "unauthorized"})
    form = await request.form()
    team_idx = int(form.get("team_idx", -1))
    file_id = safe_strip(form.get("file_id", ""))
    config = load_config()
    folder_label = safe_strip(form.get("folder_label", "")) or safe_strip(config.get("active_folder_label", ""))

    if team_idx >= 0:
        state_data = load_folder_state()
        if folder_label not in state_data: state_data[folder_label] = {}
        if str(team_idx) not in state_data[folder_label]: state_data[folder_label][str(team_idx)] = {}
        state_data[folder_label][str(team_idx)]["selected_file_id"] = file_id
        save_folder_state(state_data)
        
        await apply_selected_file_change(folder_label, team_idx, file_id)
        return {"status": "success"}
    return JSONResponse(status_code=400, content={"status": "error", "message": "Invalid team index"})


@app.post("/override-status", response_class=JSONResponse)
async def override_status(request: Request):
    if not is_authenticated(request): 
        return JSONResponse(status_code=401, content={"status": "unauthorized"})
    form = await request.form()
    team_idx = int(form.get("team_idx", -1))
    status = safe_strip(form.get("status", ""))
    config = load_config()
    folder_label = safe_strip(form.get("folder_label", "")) or safe_strip(config.get("active_folder_label", ""))

    if team_idx >= 0:
        if status in ("auto", "자동", "Auto"): status = ""
        
        state_data = load_folder_state()
        if folder_label not in state_data: state_data[folder_label] = {}
        if str(team_idx) not in state_data[folder_label]: state_data[folder_label][str(team_idx)] = {}
        
        current_status = safe_strip(state_data[folder_label][str(team_idx)].get("override_status", ""))
        if status == current_status:
            return {"status": "success", "changed": False}
            
        state_data[folder_label][str(team_idx)]["override_status"] = status
        save_folder_state(state_data)
        
        await apply_override_status_change(folder_label, team_idx, status)
        return {"status": "success", "changed": True}
    return JSONResponse(status_code=400, content={"status": "error", "message": "Invalid team index"})


@app.post("/toggle-presentation", response_class=JSONResponse)
async def toggle_presentation(request: Request):
    if not is_authenticated(request): 
        return JSONResponse(status_code=401, content={"status": "unauthorized"})
    form = await request.form()
    team_idx = int(form.get("team_idx", -1))
    config = load_config()
    folder_label = safe_strip(form.get("folder_label", "")) or safe_strip(config.get("active_folder_label", ""))

    if team_idx >= 0 and folder_label:
        state_data = load_folder_state()
        if folder_label not in state_data: 
            state_data[folder_label] = {}
        if str(team_idx) not in state_data[folder_label]: 
            state_data[folder_label][str(team_idx)] = {}
            
        current_p_status = state_data[folder_label][str(team_idx)].get("presentation_status", "대기")
        new_p_status = "완료" if current_p_status != "완료" else "대기"
        
        state_data[folder_label][str(team_idx)]["presentation_status"] = new_p_status
        save_folder_state(state_data)
        
        # 캐시 즉시 업데이트
        async with cache_lock:
            folders_cache = CACHED_DATA.get("folders", {})
            if folder_label in folders_cache:
                for t in folders_cache[folder_label].get("teams", []):
                    if t.get("idx") == team_idx:
                        t["presentation_status"] = new_p_status
                        break
        save_dashboard_cache()
        await manager.broadcast_data()
        
        return {"status": "success", "presentation_status": new_p_status}
        
    return JSONResponse(status_code=400, content={"status": "error", "message": "유효하지 않은 요청 데이터입니다."})


@app.post("/save-comment", response_class=JSONResponse)
async def save_comment(request: Request):
    if not is_authenticated(request): 
        return JSONResponse(status_code=401, content={"status": "unauthorized"})
    try:
        form = await request.form()
        team_idx = int(form.get("team_idx", -1))
        comment = safe_strip(form.get("comment", ""))
        config = load_config()
        folder_label = safe_strip(form.get("folder_label", "")) or safe_strip(config.get("active_folder_label", ""))
        
        if team_idx >= 0:
            comments_data = load_comments()
            if folder_label not in comments_data: 
                comments_data[folder_label] = {}
            if not comment:
                if str(team_idx) in comments_data[folder_label]:
                    del comments_data[folder_label][str(team_idx)]
            else:
                comments_data[folder_label][str(team_idx)] = comment
            save_comments(comments_data)
            
            await apply_comment_change(folder_label, team_idx, comment)
            msg = "메모가 삭제되었습니다." if not comment else "메모가 저장되었습니다."
            return {"status": "success", "message": msg}
        return JSONResponse(status_code=400, content={"status": "error", "message": "Invalid team index"})
    except Exception as e:
        return JSONResponse(status_code=500, content={"status": "error", "message": f"메모 저장 중 오류가 발생했습니다: {str(e)}"})


@app.post("/change-password", response_class=JSONResponse)
async def change_password(request: Request):
    if not is_authenticated(request): 
        return JSONResponse(status_code=401, content={"status": "unauthorized"})
    try:
        form = await request.form()
        old_pw = safe_strip(form.get("old_password", ""))
        new_pw = safe_strip(form.get("new_password", ""))
        
        config = load_config()
        if not verify_password(old_pw, config.get("admin_pw_hash"), config.get("admin_pw_salt")):
            return JSONResponse(status_code=400, content={"status": "error", "message": "현재 비밀번호가 일치하지 않습니다."})
            
        new_hash, new_salt = hash_password(new_pw)
        config["admin_pw_hash"] = new_hash
        config["admin_pw_salt"] = new_salt
        save_config(config)
        
        return {"status": "success", "message": "비밀번호가 변경되었습니다."}
    except Exception as e:
        return JSONResponse(status_code=500, content={"status": "error", "message": f"오류가 발생했습니다: {str(e)}"})
@app.get("/export-data")
async def export_data(request: Request, format: str = "xlsx", scope: str = "all", folder_label: str = ""):
    if not is_authenticated(request):
        raise HTTPException(status_code=401, detail="Unauthorized")
        
    import io
    import csv
    from urllib.parse import quote
    
    # 1. 대상 데이터 수집
    folders_cache = CACHED_DATA.get("folders", {})
    export_data_list = []
    
    if scope == "folder" and folder_label:
        # 특정 폴더만 내보내기
        if folder_label in folders_cache:
            for team in folders_cache[folder_label].get("teams", []):
                export_data_list.append({
                    "folder": folder_label,
                    "team": team.get("team", ""),
                    "member_name": team.get("member_name", ""),
                    "topic": team.get("topic", ""),
                    "status": team.get("status", ""),
                    "presentation_status": team.get("presentation_status", "대기"),
                    "file_name": team.get("file_name", ""),
                    "updated_at": team.get("updated_at", ""),
                    "modifier": team.get("modifier", ""),
                    "comment": team.get("comment", "")
                })
    else:
        # 전체 폴더 내보내기
        for folder_name in sorted(folders_cache.keys()):
            for team in folders_cache[folder_name].get("teams", []):
                export_data_list.append({
                    "folder": folder_name,
                    "team": team.get("team", ""),
                    "member_name": team.get("member_name", ""),
                    "topic": team.get("topic", ""),
                    "status": team.get("status", ""),
                    "presentation_status": team.get("presentation_status", "대기"),
                    "file_name": team.get("file_name", ""),
                    "updated_at": team.get("updated_at", ""),
                    "modifier": team.get("modifier", ""),
                    "comment": team.get("comment", "")
                })
                
    if not export_data_list:
        raise HTTPException(status_code=404, detail="내보낼 데이터가 없습니다.")

    headers = ["감지 폴더", "조 이름", "팀원", "발표 주제", "제출 상태", "발표 여부", "파일명", "최종 수정 시각", "최종 수정자", "메모"]
    
    filename_base = f"발표현황_{datetime.now(KST).strftime('%Y%m%d_%H%M%S')}"

    if format == "csv":
        # CSV 내보내기
        output = io.StringIO()
        # 한글 깨짐 방지를 위해 BOM 작성
        output.write('\ufeff')
        writer = csv.writer(output)
        writer.writerow(headers)
        
        for row in export_data_list:
            writer.writerow([
                row["folder"],
                row["team"],
                row["member_name"],
                row["topic"],
                row["status"],
                row["presentation_status"],
                row["file_name"],
                row["updated_at"],
                row["modifier"],
                row["comment"]
            ])
            
        output.seek(0)
        encoded_filename = quote(f"{filename_base}.csv")
        return StreamingResponse(
            io.BytesIO(output.read().encode("utf-8")),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{encoded_filename}"}
        )
        
    else:
        # Excel (.xlsx) 내보내기
        try:
            import openpyxl
            from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
            from openpyxl.utils import get_column_letter
            import re
        except ImportError:
            raise HTTPException(status_code=500, detail="서버에 openpyxl 라이브러리가 설치되어 있지 않습니다. pip install openpyxl을 실행해 주세요.")
            
        wb = openpyxl.Workbook()
        
        # 기본 생성된 빈 시트 제거
        default_sheet = wb.active
        wb.remove(default_sheet)
        
        # 데이터를 폴더명 기준으로 그룹핑
        from collections import defaultdict
        grouped_data = defaultdict(list)
        for row in export_data_list:
            grouped_data[row["folder"]].append(row)
            
        # 헤더 스타일 정의
        header_font = Font(name="Malgun Gothic", size=11, bold=True, color="FFFFFF")
        header_fill = PatternFill(start_color="4F81BD", end_color="4F81BD", fill_type="solid")
        header_alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        
        # 데이터 스타일 정의
        data_font = Font(name="Malgun Gothic", size=10)
        center_alignment = Alignment(horizontal="center", vertical="center")
        left_alignment = Alignment(horizontal="left", vertical="center")
        
        thin_border = Border(
            left=Side(style='thin', color='D9D9D9'),
            right=Side(style='thin', color='D9D9D9'),
            top=Side(style='thin', color='D9D9D9'),
            bottom=Side(style='thin', color='D9D9D9')
        )
        
        # 폴더별로 시트 생성 및 데이터 작성
        for folder_name in sorted(grouped_data.keys()):
            # Excel 시트 이름은 최대 31자이며, 특수문자 \ / ? * [ ] 등을 포함할 수 없음
            # 특수문자(/ 등)를 공백으로 치환하여 구분하도록 수정
            safe_title = re.sub(r'[\\/*?:\[\]]', ' ', folder_name)
            safe_title = re.sub(r'\s+', ' ', safe_title).strip()[:30]
            if not safe_title:
                safe_title = "Sheet"
                
            ws = wb.create_sheet(title=safe_title)
            
            # 그리드 라인 보이게 설정
            ws.views.sheetView[0].showGridLines = True
            
            # 헤더 작성
            for col_idx, header in enumerate(headers, 1):
                cell = ws.cell(row=1, column=col_idx, value=header)
                cell.font = header_font
                cell.fill = header_fill
                cell.alignment = header_alignment
                cell.border = thin_border
                
            ws.row_dimensions[1].height = 28
            
            # 데이터 작성
            for row_idx, row in enumerate(grouped_data[folder_name], 2):
                row_data = [
                    row["folder"],
                    row["team"],
                    row["member_name"],
                    row["topic"],
                    row["status"],
                    row["presentation_status"],
                    row["file_name"],
                    row["updated_at"],
                    row["modifier"],
                    row["comment"]
                ]
                for col_idx, val in enumerate(row_data, 1):
                    cell = ws.cell(row=row_idx, column=col_idx, value=val)
                    cell.font = data_font
                    cell.border = thin_border
                    
                    # 가운데 정렬할 열들
                    if col_idx in [1, 2, 5, 6, 8]:
                        cell.alignment = center_alignment
                    else:
                        cell.alignment = left_alignment
                        
                ws.row_dimensions[row_idx].height = 22
                
            # 열 너비 자동 맞춤
            for col in ws.columns:
                max_len = 0
                col_letter = get_column_letter(col[0].column)
                for cell in col:
                    val_str = str(cell.value or '')
                    val_len = sum(2 if ord(char) > 128 else 1 for char in val_str)
                    if val_len > max_len:
                        max_len = val_len
                ws.column_dimensions[col_letter].width = max(max_len + 3, 10)
                
        excel_stream = io.BytesIO()
        wb.save(excel_stream)
        excel_stream.seek(0)
        
        encoded_filename = quote(f"{filename_base}.xlsx")
        return StreamingResponse(
            excel_stream,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{encoded_filename}"}
        )


@app.get("/server-status", response_class=JSONResponse)
async def server_status(request: Request):
    if not is_authenticated(request): 
        return JSONResponse(status_code=403, content={"status": "forbidden", "message": "Admin login required"})
    try:
        import psutil
        import time
        cpu_percent = psutil.cpu_percent(interval=None)
        
        mem = psutil.virtual_memory()
        memory_data = {
            "total": mem.total,
            "used": mem.used,
            "available": mem.available,
            "percent": mem.percent
        }
        
        disk = psutil.disk_usage('/')
        disk_data = {
            "total": disk.total,
            "used": disk.used,
            "free": disk.free,
            "percent": disk.percent
        }
        
        uptime_seconds = int(time.time() - psutil.boot_time())
        
        import os
        pid = os.getpid()
        proc = psutil.Process(pid)
        proc_mem = proc.memory_info().rss
        
        cpu_cores = psutil.cpu_count(logical=True)
        total_connections = len(manager.active_connections)
        admin_connections = sum(1 for ws, r in manager.connection_roles.items() if r == "admin")
        user_connections = sum(1 for ws, r in manager.connection_roles.items() if r == "user")
        
        now = datetime.now(KST)
        
        return {
            "ok": True,
            "cpu_percent": cpu_percent,
            "cpu_cores": cpu_cores,
            "memory": memory_data,
            "disk": disk_data,
            "server_time": now.isoformat(),
            "uptime_seconds": uptime_seconds,
            "process": {
                "pid": pid,
                "memory_rss": proc_mem
            },
            "connections": {
                "total_websocket": total_connections,
                "admin_websocket": admin_connections,
                "user_websocket": user_connections
            }
        }
    except Exception as e:
        return JSONResponse(status_code=500, content={"status": "error", "message": str(e)})


def _ensure_websocket_support():
    has_websockets = importlib.util.find_spec("websockets") is not None
    has_wsproto = importlib.util.find_spec("wsproto") is not None
    if not has_websockets and not has_wsproto:
        print("[WARN] No WebSocket support library detected. Install with: pip install 'uvicorn[standard]' websockets")


if __name__ == "__main__":
    import uvicorn

    _ensure_websocket_support()

    host = os.getenv("HOST", "0.0.0.0")
    port = int(os.getenv("PORT", "80"))
    reload_enabled = os.getenv("RELOAD", "false").lower() in {"1", "true", "yes", "on"}
    uvicorn.run(
        "main:app",
        host=host,
        port=port,
        reload=reload_enabled,
        ws="websockets",
        proxy_headers=True,
        forwarded_allow_ips="*",
    )
