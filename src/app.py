from __future__ import annotations

import base64
import binascii
import json
import logging
import re
from datetime import date, datetime
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .auth import SESSION_SECONDS, AccountStore, AuthenticationError, SessionStore
from .ocr import MAX_FILE_BYTES, OcrError, recognize_document
from .planner_store import PlannerStore, is_rest_course
from .scheduler import week_dates, week_start
from .scheduling import free_intervals, generate_weekly_plans
from .storage import MistakeStore
from .timetable import parse_excel, parse_image

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/planner.js": ("planner.js", "text/javascript; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
}
MAX_REQUEST_BYTES = MAX_FILE_BYTES * 4 // 3 + 1024 * 1024
EXCEL_MEDIA_TYPES = {
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/octet-stream",
}


class AppHandler(BaseHTTPRequestHandler):
    store: MistakeStore
    planner: PlannerStore
    accounts: AccountStore
    sessions: SessionStore

    def _session_token(self) -> str | None:
        cookie = SimpleCookie()
        try:
            cookie.load(self.headers.get("Cookie", ""))
        except CookieError:
            return None
        token = cookie.get("mistakeplanner_session")
        return token.value if token else None

    def _current_user(self) -> dict | None:
        user_id = self.sessions.user_id(self._session_token())
        return self.accounts.get(user_id)

    def _require_user(self) -> dict:
        user = self._current_user()
        if user is None:
            raise AuthenticationError("请先登录")
        self.store, self.planner = self.accounts.stores(user["id"])
        return user

    @staticmethod
    def _session_cookie(token: str, max_age: int = SESSION_SECONDS) -> str:
        return f"mistakeplanner_session={token}; HttpOnly; SameSite=Strict; Path=/; Max-Age={max_age}"

    def do_GET(self) -> None:
        try:
            parsed = urlsplit(self.path)
            if parsed.path == "/api/health":
                self._json(200, {"ok": True})
                return
            if parsed.path == "/api/auth/status":
                self._json(200, {"user": self._current_user()})
                return
            if parsed.path == "/api/mistakes":
                self._require_user()
                query = parse_qs(parsed.query).get("query", [""])[0]
                items = self.store.list(query)
                self._json(200, {
                    "items": [item.to_dict() for item in items],
                    "stats": self.store.stats(),
                })
                return
            if parsed.path == "/api/planner":
                self._require_user()
                today = date.today()
                anchor_text = parse_qs(parsed.query).get("week", [today.isoformat()])[0]
                start = week_start(date.fromisoformat(anchor_text))
                mistake_items = self.store.list()
                valid_ids = {item.id for item in mistake_items}
                self.planner.prune_mistake_links(valid_ids)
                self.planner.ensure_week_copy(today, valid_ids)
                courses = self.planner.courses()
                plans = self.planner.plans(start)
                settings = self.planner.settings()
                free_slots = []
                for day in week_dates(start):
                    free_slots.extend(free_intervals(day, courses, plans, settings))
                subjects = sorted(
                    {course["name"] for course in courses if not is_rest_course(course)}
                    | {item.course for item in mistake_items if item.course and item.course != "休息"}
                )
                self._json(200, {
                    "courses": courses,
                    "plans": plans,
                    "settings": settings,
                    "free_slots": free_slots,
                    "subjects": subjects,
                    "subject_tags": self.planner.subject_tags(),
                    "subject_minutes": self.planner.subject_minutes(),
                    "subject_blocks": self.planner.subject_blocks(),
                    "week_start": start.isoformat(),
                    "today": today.isoformat(),
                })
                return
            self._static(parsed.path)
        except Exception as exc:
            self._handle_error(exc)

    def do_POST(self) -> None:
        try:
            path = urlsplit(self.path).path
            if path == "/api/auth/register":
                data = self._read_json()
                user = self.accounts.register(data.get("username", ""), data.get("password", ""))
                token = self.sessions.create(user["id"])
                self._json(201, {"user": user}, self._session_cookie(token))
                return
            if path == "/api/auth/login":
                data = self._read_json()
                user = self.accounts.authenticate(data.get("username", ""), data.get("password", ""))
                token = self.sessions.create(user["id"])
                self._json(200, {"user": user}, self._session_cookie(token))
                return
            if path == "/api/auth/logout":
                self.sessions.delete(self._session_token())
                self._json(200, {"ok": True}, self._session_cookie("", 0))
                return
            self._require_user()
            if path == "/api/ocr":
                data = self._read_json()
                content, media_type = self._decode_file(data.get("file", data.get("image")))
                self._json(200, recognize_document(content, media_type))
                return
            if path == "/api/timetable/import":
                data = self._read_json()
                content, media_type = self._decode_file(data.get("file"))
                if media_type in EXCEL_MEDIA_TYPES:
                    courses, warnings = parse_excel(content)
                elif media_type in {"image/png", "image/jpeg", "image/webp"}:
                    courses, warnings = parse_image(content)
                else:
                    raise OcrError("课表仅支持图片和 .xlsx 文件")
                self._json(200, {"courses": courses, "warnings": warnings})
                return
            if path == "/api/mistakes/batch":
                data = self._read_json()
                items = self.store.add_many(data.get("items"), date.today())
                self._json(201, {"items": [item.to_dict() for item in items], "count": len(items)})
                return
            if path == "/api/mistakes":
                data = self._read_json()
                item = self.store.add(
                    problem=data.get("problem", ""),
                    course=data.get("course", ""),
                    knowledge_point=data.get("knowledge_point", ""),
                    error_reason=data.get("error_reason", ""),
                    today=date.today(),
                )
                self._json(201, {"item": item.to_dict()})
                return
            if path == "/api/courses":
                data = self._read_json()
                items = self.planner.add_courses([data])
                self._json(201, {"items": items})
                return
            if path == "/api/courses/batch":
                data = self._read_json()
                items = self.planner.add_courses(data.get("courses"))
                self._json(201, {"items": items, "count": len(items)})
                return
            if path == "/api/plans":
                data = self._read_json()
                self._validate_mistake_ids(data)
                item = self.planner.create_plan(data, now=datetime.now())
                self._json(201, {"item": item})
                return
            if path == "/api/planner/clear":
                data = self._read_json()
                start_text = data.get("week_start", date.today().isoformat())
                if not isinstance(start_text, str):
                    raise ValueError("周起始日期格式无效")
                start = week_start(date.fromisoformat(start_text))
                count = self.planner.clear_week_plans(start, today=date.today())
                self._json(200, {"count": count})
                return
            if path == "/api/planner/generate":
                data = self._read_json()
                subjects = data.get("subjects", [])
                if not isinstance(subjects, list) or not all(isinstance(item, str) and item.strip() for item in subjects):
                    raise ValueError("科目列表格式无效")
                mode = data.get("mode", "week")
                if mode not in {"week", "remaining"}:
                    raise ValueError("生成模式无效")
                start_text = data.get("week_start", date.today().isoformat())
                if not isinstance(start_text, str):
                    raise ValueError("周起始日期格式无效")
                start = week_start(date.fromisoformat(start_text))
                now = datetime.now()
                today = now.date()
                if week_dates(start)[-1] < today:
                    raise ValueError("过去周仅用于查看，不能重新生成")
                subject_minutes = self.planner.update_subject_minutes(
                    data.get("subject_minutes", self.planner.subject_minutes())
                )
                subject_blocks = self.planner.update_subject_blocks(
                    data.get("subject_blocks", self.planner.subject_blocks())
                )
                dates = {day.isoformat() for day in week_dates(start)}
                all_plans = self.planner.plans()
                requested_subjects = list(dict.fromkeys(subjects))
                existing_subjects = set()
                keep_courses = set()
                existing_plans = all_plans
                if mode == "week":
                    existing_subjects = {
                        plan.get("course") for plan in all_plans
                        if plan["date"] in dates and plan.get("course")
                        and not self.planner.is_regenerable(plan, dates, now)
                    }
                    keep_courses = set(requested_subjects) & existing_subjects
                    existing_plans = [
                        plan for plan in all_plans
                        if not self.planner.is_regenerable(plan, dates, now, keep_courses)
                    ]
                generated = generate_weekly_plans(
                    self.planner.courses(),
                    existing_plans,
                    self.planner.settings(),
                    subjects,
                    start,
                    now=now,
                    subject_minutes=subject_minutes,
                    subject_blocks=subject_blocks,
                    allow_existing_subjects=mode == "remaining",
                )
                if mode == "remaining":
                    items = self.planner.append_generated_plans(generated)
                else:
                    items = self.planner.replace_generated_plans(
                        generated, start, preserve_before=now, keep_courses=keep_courses,
                    )
                generated_subjects = {plan["course"] for plan in generated}
                skipped_subjects = [
                    subject for subject in requested_subjects if subject in existing_subjects
                ]
                unscheduled_subjects = [
                    subject for subject in requested_subjects
                    if subject not in existing_subjects and subject not in generated_subjects
                ]
                self._json(201, {
                    "mode": mode,
                    "items": items,
                    "count": len(items),
                    "skipped_subjects": skipped_subjects,
                    "unscheduled_subjects": unscheduled_subjects,
                })
                return
            self._json(404, {"error": "接口不存在"})
        except Exception as exc:
            self._handle_error(exc)

    def do_PUT(self) -> None:
        try:
            path = urlsplit(self.path).path
            self._require_user()
            data = self._read_json()
            if path == "/api/planner/settings":
                self._json(200, {"settings": self.planner.update_settings(data)})
                return
            if path == "/api/planner/tags":
                tags = self.planner.update_subject_tags(data.get("subjects"))
                self._json(200, {"subject_tags": tags})
                return
            mistake_match = re.fullmatch(r"/api/mistakes/(\d+)", path)
            if mistake_match:
                item = self.store.update(int(mistake_match.group(1)), data)
                self._json(200, {"item": item.to_dict()})
                return
            course_match = re.fullmatch(r"/api/courses/(\d+)", path)
            if course_match:
                item = self.planner.update_course(int(course_match.group(1)), data)
                self._json(200, {"item": item})
                return
            plan_match = re.fullmatch(r"/api/plans/(\d+)", path)
            if plan_match:
                self._validate_mistake_ids(data)
                item = self.planner.update_plan(int(plan_match.group(1)), data, now=datetime.now())
                self._json(200, {"item": item})
                return
            self._json(404, {"error": "接口不存在"})
        except Exception as exc:
            self._handle_error(exc)

    def do_DELETE(self) -> None:
        try:
            path = urlsplit(self.path).path
            self._require_user()
            match = re.fullmatch(r"/api/mistakes/(\d+)", path)
            if match:
                self.store.delete(int(match.group(1)))
                self.planner.prune_mistake_links({item.id for item in self.store.list()})
                self._json(200, {"ok": True})
                return
            match = re.fullmatch(r"/api/(courses|plans)/(\d+)", path)
            if match:
                target = self.planner.delete_course if match.group(1) == "courses" else self.planner.delete_plan
                target(int(match.group(2)))
                self._json(200, {"ok": True})
                return
            self._json(404, {"error": "接口不存在"})
        except Exception as exc:
            self._handle_error(exc)

    def _validate_mistake_ids(self, data: dict) -> None:
        if "mistake_ids" not in data:
            return
        mistake_ids = data["mistake_ids"]
        if not isinstance(mistake_ids, list) or any(type(item) is not int for item in mistake_ids):
            raise ValueError("关联错题编号列表无效")
        available = {item.id for item in self.store.list()}
        if any(item not in available for item in mistake_ids):
            raise ValueError("部分关联错题不存在")

    def _read_json(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as exc:
            raise ValueError("请求长度无效") from exc
        if length <= 0 or length > MAX_REQUEST_BYTES:
            raise ValueError("请求为空或超过大小限制")
        try:
            data = json.loads(self.rfile.read(length).decode("utf-8"))
        except (json.JSONDecodeError, UnicodeError) as exc:
            raise ValueError("请求不是有效的 JSON") from exc
        if not isinstance(data, dict):
            raise ValueError("请求格式无效")
        return data

    @staticmethod
    def _decode_file(value) -> tuple[bytes, str]:
        if not isinstance(value, str):
            raise OcrError("请选择需要识别的文件")
        match = re.fullmatch(
            r"data:(image/(?:png|jpeg|webp)|application/pdf|application/vnd\.openxmlformats-officedocument\.spreadsheetml\.sheet|application/octet-stream);base64,(.+)",
            value,
            re.DOTALL,
        )
        if not match:
            raise OcrError("文件格式无效")
        try:
            content = base64.b64decode(match.group(2), validate=True)
        except (binascii.Error, ValueError) as exc:
            raise OcrError("文件数据无效") from exc
        if len(content) > MAX_FILE_BYTES:
            raise OcrError("文件不能超过 20 MB")
        return content, match.group(1)

    def _static(self, path: str) -> None:
        if path not in STATIC_FILES:
            self._json(404, {"error": "页面不存在"})
            return
        filename, content_type = STATIC_FILES[path]
        content = (STATIC_DIR / filename).read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(content)

    def _json(self, status: int, data: dict, session_cookie: str | None = None) -> None:
        content = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        if session_cookie is not None:
            self.send_header("Set-Cookie", session_cookie)
        self.end_headers()
        self.wfile.write(content)

    def _handle_error(self, exc: Exception) -> None:
        if isinstance(exc, AuthenticationError):
            status, message = 401, str(exc)
        elif isinstance(exc, KeyError):
            status, message = 404, str(exc.args[0]) if exc.args else "记录不存在"
        elif isinstance(exc, (ValueError, OcrError)):
            status, message = 400, str(exc)
        else:
            status, message = 500, "服务器处理失败，请查看终端日志"
            logging.exception("Request failed", exc_info=exc)
        self._json(status, {"error": message})


def serve(port: int, data_path: str, planner_path: str) -> None:
    data_file = Path(data_path)
    planner_file = Path(planner_path)
    AppHandler.accounts = AccountStore(
        data_file.parent / "accounts.json",
        data_file.parent / "users",
        data_file,
        planner_file,
    )
    AppHandler.sessions = SessionStore()
    server = HTTPServer(("127.0.0.1", port), AppHandler)
    actual_port = server.server_address[1]
    print(f"错题计划助手已启动：http://127.0.0.1:{actual_port}")
    print("按 Ctrl+C 停止程序")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n程序已停止")
    finally:
        server.server_close()
