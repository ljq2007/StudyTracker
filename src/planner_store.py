from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path

from .scheduler import week_dates, week_start
from .scheduling import time_to_minutes

DEFAULT_SETTINGS = {
    "day_start": "08:00",
    "day_end": "22:00",
    "lunch_start": "12:00",
    "lunch_end": "13:30",
    "session_minutes": 45,
    "break_minutes": 10,
}


def is_rest_course(course: dict) -> bool:
    return course.get("kind") == "rest" or course.get("name") == "休息"


class PlannerStore:
    def __init__(self, path: str | Path):
        self.path = Path(path)

    def _load(self) -> dict:
        empty = {"courses": [], "plans": [], "settings": dict(DEFAULT_SETTINGS), "subject_tags": [], "subject_minutes": {}, "subject_blocks": {}, "copied_weeks": []}
        if not self.path.exists():
            return empty
        text = self.path.read_text(encoding="utf-8")
        if not text.strip():
            return empty
        try:
            data = json.loads(text)
        except (json.JSONDecodeError, UnicodeError) as exc:
            raise ValueError("课表数据文件无法解析") from exc
        if not isinstance(data, dict) or not isinstance(data.get("courses"), list) or not isinstance(data.get("plans"), list):
            raise ValueError("课表数据文件格式无效")
        data.setdefault("subject_tags", [])
        data.setdefault("subject_minutes", {})
        data.setdefault("subject_blocks", {})
        data.setdefault("copied_weeks", [])
        raw_settings = data.get("settings", {})
        settings = dict(DEFAULT_SETTINGS)
        settings.update(raw_settings)
        if "lunch_start" not in raw_settings and "lunch_end" not in raw_settings:
            day_start = time_to_minutes(settings["day_start"])
            day_end = time_to_minutes(settings["day_end"])
            lunch_start = time_to_minutes(settings["lunch_start"])
            lunch_end = time_to_minutes(settings["lunch_end"])
            if lunch_start < day_start or lunch_end > day_end or lunch_start >= lunch_end:
                settings["lunch_start"] = settings["day_start"]
                settings["lunch_end"] = settings["day_start"]
        data["settings"] = settings
        for plan in data["plans"]:
            if "mistake_ids" not in plan:
                old_id = plan.get("mistake_id")
                plan["mistake_ids"] = [] if old_id is None else [old_id]
            plan.pop("mistake_id", None)
        return data

    def _save(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(self.path.suffix + ".tmp")
        temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(self.path)

    def courses(self) -> list[dict]:
        return sorted(self._load()["courses"], key=lambda item: (item["weekday"], item["start"], item["id"]))

    def plans(self, start: date | None = None) -> list[dict]:
        plans = self._load()["plans"]
        if start is not None:
            dates = {day.isoformat() for day in week_dates(start)}
            plans = [plan for plan in plans if plan["date"] in dates]
        return sorted(plans, key=lambda item: (item["date"], item["start"], item["id"]))

    def clear_week_plans(self, start_day: date, today: date | None = None) -> int:
        week = week_start(start_day)
        days = week_dates(week)
        if today is not None and days[-1] < today:
            raise ValueError("过去周仅用于查看，不能清空")
        dates = {day.isoformat() for day in days}
        is_current_week = today is not None and week == week_start(today)
        today_text = today.isoformat() if is_current_week else None
        data = self._load()
        kept = [
            plan for plan in data["plans"]
            if plan["date"] not in dates
            or (today_text is not None and plan["date"] < today_text)
        ]
        removed = len(data["plans"]) - len(kept)
        data["plans"] = kept
        current_key = week.isoformat()
        should_mark = is_current_week and current_key not in data["copied_weeks"]
        if should_mark:
            data["copied_weeks"].append(current_key)
        if removed or should_mark:
            self._save(data)
        return removed

    def ensure_week_copy(self, today: date, valid_mistake_ids: set[int] | None = None) -> list[dict]:
        current = week_start(today)
        current_key = current.isoformat()
        data = self._load()
        if current_key in data["copied_weeks"]:
            return []
        current_dates = {day.isoformat() for day in week_dates(current)}
        previous = current - timedelta(days=7)
        previous_dates = {day.isoformat() for day in week_dates(previous)}
        copied = []
        if not any(plan["date"] in current_dates for plan in data["plans"]):
            next_id = max((plan["id"] for plan in data["plans"]), default=0) + 1
            for plan in data["plans"]:
                if plan["date"] not in previous_dates:
                    continue
                item = dict(plan)
                item["id"] = next_id
                next_id += 1
                weekday = date.fromisoformat(plan["date"]).weekday()
                item["date"] = (current + timedelta(days=weekday)).isoformat()
                item["source"] = "copied"
                item["adjusted"] = False
                if valid_mistake_ids is not None:
                    item["mistake_ids"] = [
                        mistake_id for mistake_id in item.get("mistake_ids", [])
                        if mistake_id in valid_mistake_ids
                    ]
                copied.append(item)
            data["plans"].extend(copied)
        data["copied_weeks"].append(current_key)
        self._save(data)
        return copied

    def prune_mistake_links(self, valid_mistake_ids: set[int]) -> int:
        data = self._load()
        removed = 0
        for plan in data["plans"]:
            kept = [item for item in plan.get("mistake_ids", []) if item in valid_mistake_ids]
            removed += len(plan.get("mistake_ids", [])) - len(kept)
            plan["mistake_ids"] = kept
        if removed:
            self._save(data)
        return removed

    def settings(self) -> dict:
        return self._load()["settings"]

    def subject_tags(self) -> list[str]:
        data = self._load()
        course_names = {course["name"] for course in data["courses"] if not is_rest_course(course)}
        return [tag for tag in data["subject_tags"] if tag in course_names]

    def update_subject_tags(self, subjects: list[str]) -> list[str]:
        if not isinstance(subjects, list) or not all(isinstance(item, str) and item.strip() for item in subjects):
            raise ValueError("课程标签格式无效")
        data = self._load()
        course_names = {course["name"] for course in data["courses"] if not is_rest_course(course)}
        tags = sorted({item.strip() for item in subjects})
        if any(tag not in course_names for tag in tags):
            raise ValueError("课程标签必须来自已生成的课表，且不能是休息时段")
        data["subject_tags"] = tags
        self._save(data)
        return tags

    def subject_minutes(self) -> dict[str, int]:
        return dict(self._load()["subject_minutes"])

    def update_subject_minutes(self, record: dict) -> dict[str, int]:
        if not isinstance(record, dict):
            raise ValueError("科目复习时长格式无效")
        cleaned = {}
        for subject, minutes in record.items():
            if not isinstance(subject, str) or not subject.strip():
                raise ValueError("科目名称无效")
            if type(minutes) is not int or not 10 <= minutes <= 180:
                raise ValueError("每科复习时长应在 10 到 180 分钟之间")
            cleaned[subject.strip()] = minutes
        data = self._load()
        data["subject_minutes"] = cleaned
        self._save(data)
        return cleaned

    def subject_blocks(self) -> dict[str, int]:
        return dict(self._load()["subject_blocks"])

    def update_subject_blocks(self, record: dict) -> dict[str, int]:
        if not isinstance(record, dict):
            raise ValueError("科目时间块格式无效")
        cleaned = {}
        for subject, blocks in record.items():
            if not isinstance(subject, str) or not subject.strip():
                raise ValueError("科目名称无效")
            if type(blocks) is not int or not 1 <= blocks <= 6:
                raise ValueError("每科时间块数量应在 1 到 6 之间")
            cleaned[subject.strip()] = blocks
        data = self._load()
        data["subject_blocks"] = cleaned
        self._save(data)
        return cleaned

    @staticmethod
    def _course(record: dict) -> dict:
        if not isinstance(record, dict):
            raise ValueError("课程记录格式无效")
        name = record.get("name", "")
        weekday = record.get("weekday")
        start, end = record.get("start", ""), record.get("end", "")
        kind = record.get("kind", "course")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("课程名称不能为空")
        if not isinstance(kind, str) or kind not in {"course", "rest"}:
            raise ValueError("课表类型无效")
        if type(weekday) is not int or not 1 <= weekday <= 7:
            raise ValueError("星期值必须在 1 到 7 之间")
        if time_to_minutes(start) >= time_to_minutes(end):
            raise ValueError("课程开始时间必须早于结束时间")
        if name.strip() == "休息":
            kind = "rest"
        return {
            "name": "休息" if kind == "rest" else name.strip(),
            "weekday": weekday,
            "start": start,
            "end": end,
            "kind": kind,
        }

    @staticmethod
    def _check_course_conflicts(courses: list[dict]) -> None:
        ordered = sorted(courses, key=lambda item: (item["weekday"], time_to_minutes(item["start"])))
        for previous, current in zip(ordered, ordered[1:]):
            if previous["weekday"] != current["weekday"]:
                continue
            if time_to_minutes(current["start"]) < time_to_minutes(previous["end"]):
                raise ValueError(f"{current['name']} 与 {previous['name']} 的时间冲突")

    def add_courses(self, records: list[dict]) -> list[dict]:
        if not isinstance(records, list) or not records:
            raise ValueError("请至少添加一门课程")
        data = self._load()
        added = []
        next_id = max((item["id"] for item in data["courses"]), default=0) + 1
        for record in records:
            course = self._course(record)
            course["id"] = next_id
            next_id += 1
            added.append(course)
        self._check_course_conflicts(data["courses"] + added)
        data["courses"].extend(added)
        self._save(data)
        return added

    def update_course(self, course_id: int, record: dict) -> dict:
        data = self._load()
        for index, existing in enumerate(data["courses"]):
            if existing["id"] == course_id:
                course = self._course(record)
                course["id"] = course_id
                remaining = data["courses"][:index] + data["courses"][index + 1:]
                self._check_course_conflicts(remaining + [course])
                data["courses"][index] = course
                self._save(data)
                return course
        raise KeyError("未找到这门课程")

    def delete_course(self, course_id: int) -> None:
        data = self._load()
        remaining = [item for item in data["courses"] if item["id"] != course_id]
        if len(remaining) == len(data["courses"]):
            raise KeyError("未找到这门课程")
        data["courses"] = remaining
        course_names = {course["name"] for course in remaining if not is_rest_course(course)}
        data["subject_tags"] = [tag for tag in data["subject_tags"] if tag in course_names]
        self._save(data)

    def update_settings(self, record: dict) -> dict:
        data = self._load()
        current = data["settings"]
        settings = {
            field: record.get(field, current[field])
            for field in (
                "day_start", "day_end", "lunch_start", "lunch_end",
                "session_minutes", "break_minutes",
            )
        }
        day_start = time_to_minutes(settings["day_start"])
        day_end = time_to_minutes(settings["day_end"])
        if day_start >= day_end:
            raise ValueError("每日学习开始时间必须早于结束时间")
        lunch_start = time_to_minutes(settings["lunch_start"])
        lunch_end = time_to_minutes(settings["lunch_end"])
        if lunch_start > lunch_end:
            raise ValueError("午间休息开始时间不能晚于结束时间")
        if lunch_start < day_start or lunch_end > day_end:
            raise ValueError("午间休息应在每日学习窗口内")
        if type(settings["session_minutes"]) is not int or not 10 <= settings["session_minutes"] <= 180:
            raise ValueError("单次复习时长应在 10 到 180 分钟之间")
        if type(settings["break_minutes"]) is not int or not 0 <= settings["break_minutes"] <= 60:
            raise ValueError("间隔应在 0 到 60 分钟之间")
        data["settings"] = settings
        self._save(data)
        return settings

    @staticmethod
    def is_regenerable(
        plan: dict,
        dates: set[str],
        preserve_before: date | datetime | None = None,
        keep_courses: set[str] | None = None,
    ) -> bool:
        if plan["date"] not in dates or plan["source"] != "auto" or plan["adjusted"]:
            return False
        if keep_courses and plan.get("course") in keep_courses:
            return False
        if isinstance(preserve_before, datetime):
            plan_start = datetime.fromisoformat(f"{plan['date']}T{plan['start']}")
            return plan_start >= preserve_before
        if preserve_before is not None:
            return date.fromisoformat(plan["date"]) >= preserve_before
        return True

    def replace_generated_plans(
        self,
        plans: list[dict],
        start_day: date,
        preserve_before: date | datetime | None = None,
        keep_courses: set[str] | None = None,
    ) -> list[dict]:
        data = self._load()
        dates = {day.isoformat() for day in week_dates(start_day)}
        kept = [
            plan for plan in data["plans"]
            if not self.is_regenerable(plan, dates, preserve_before, keep_courses)
        ]
        next_id = max((plan["id"] for plan in data["plans"]), default=0) + 1
        added = []
        for plan in plans:
            item = dict(plan)
            item["id"] = next_id
            next_id += 1
            added.append(item)
        data["plans"] = kept + added
        self._save(data)
        return added

    def append_generated_plans(self, plans: list[dict]) -> list[dict]:
        if not plans:
            return []
        data = self._load()
        next_id = max((plan["id"] for plan in data["plans"]), default=0) + 1
        added = []
        for plan in plans:
            item = dict(plan)
            item["id"] = next_id
            next_id += 1
            added.append(item)
        data["plans"].extend(added)
        self._save(data)
        return added

    def _plan_for_save(
        self,
        data: dict,
        record: dict,
        existing: dict | None = None,
        now: datetime | None = None,
    ) -> dict:
        updated = dict(existing or {})
        for field in ("date", "start", "end", "course", "problem", "mistake_ids"):
            if field in record:
                updated[field] = record[field]
        updated.setdefault("course", "")
        updated.setdefault("problem", "")
        updated.setdefault("mistake_ids", [])
        updated.setdefault("date", "")
        updated.setdefault("start", "")
        updated.setdefault("end", "")
        if not isinstance(updated.get("date"), str):
            raise ValueError("任务日期格式无效")
        try:
            day = date.fromisoformat(updated["date"])
        except ValueError as exc:
            raise ValueError("任务日期格式无效") from exc
        start, end = time_to_minutes(updated["start"]), time_to_minutes(updated["end"])
        if start >= end:
            raise ValueError("任务开始时间必须早于结束时间")
        time_changed = existing is None or any(
            updated[field] != existing.get(field) for field in ("date", "start", "end")
        )
        if now and time_changed:
            current_minutes = now.hour * 60 + now.minute
            if day < now.date() or (day == now.date() and start < current_minutes):
                raise ValueError("任务不能安排在过去时段")
        settings = data["settings"]
        if start < time_to_minutes(settings["day_start"]) or end > time_to_minutes(settings["day_end"]):
            raise ValueError("任务应在每日学习窗口内")
        if not isinstance(updated["course"], str) or not isinstance(updated["problem"], str):
            raise ValueError("科目和任务内容必须是文本")
        if not updated["problem"].strip():
            raise ValueError("任务内容不能为空")
        if not isinstance(updated["mistake_ids"], list) or any(
            type(mistake_id) is not int or mistake_id <= 0
            for mistake_id in updated["mistake_ids"]
        ):
            raise ValueError("关联错题编号列表无效")
        updated["mistake_ids"] = list(dict.fromkeys(updated["mistake_ids"]))
        updated["course"] = updated["course"].strip()
        updated["problem"] = updated["problem"].strip()
        for course in data["courses"]:
            if course["weekday"] == day.isoweekday():
                course_start, course_end = time_to_minutes(course["start"]), time_to_minutes(course["end"])
                if start < course_end and course_start < end:
                    raise ValueError(f"该时间与课表中的 {course['name']} 冲突")
        for other in data["plans"]:
            if other["id"] != updated.get("id") and other["date"] == updated["date"]:
                other_start, other_end = time_to_minutes(other["start"]), time_to_minutes(other["end"])
                if start < other_end and other_start < end:
                    raise ValueError("该时间与另一项任务冲突")
        updated["adjusted"] = True
        return updated

    def create_plan(self, record: dict, now: datetime | None = None) -> dict:
        data = self._load()
        item = self._plan_for_save(data, record, now=now)
        item["id"] = max((plan["id"] for plan in data["plans"]), default=0) + 1
        item["source"] = "manual"
        data["plans"].append(item)
        self._save(data)
        return item

    def update_plan(
        self,
        plan_id: int,
        record: dict,
        now: datetime | None = None,
    ) -> dict:
        data = self._load()
        for index, existing in enumerate(data["plans"]):
            if existing["id"] != plan_id:
                continue
            updated = self._plan_for_save(data, record, existing, now)
            updated["id"] = plan_id
            data["plans"][index] = updated
            self._save(data)
            return updated
        raise KeyError("未找到这项任务")

    def delete_plan(self, plan_id: int) -> None:
        data = self._load()
        remaining = [plan for plan in data["plans"] if plan["id"] != plan_id]
        if len(remaining) == len(data["plans"]):
            raise KeyError("未找到这项任务")
        data["plans"] = remaining
        self._save(data)
