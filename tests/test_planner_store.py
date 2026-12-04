import http.client
import json
import tempfile
import unittest
from datetime import date, datetime
from http.server import HTTPServer
from pathlib import Path
from threading import Thread
from unittest.mock import patch

from src.app import AppHandler
from src.auth import AccountStore, SessionStore
from src.planner_store import PlannerStore


class PlannerStoreTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.store = PlannerStore(Path(self.temporary.name) / "planner.json")

    def tearDown(self):
        self.temporary.cleanup()

    def course(self, name="数学分析", start="10:00", end="12:00"):
        return {"name": name, "weekday": 1, "start": start, "end": end}

    def plan(self, item_id=1, adjusted=False):
        return {
            "mistake_ids": [] if item_id is None else [item_id],
            "course": "数学分析",
            "problem": "题目",
            "date": "2026-11-30",
            "start": "08:00",
            "end": "08:45",
            "source": "auto",
            "adjusted": adjusted,
        }

    def test_add_and_reload_courses(self):
        added = self.store.add_courses([self.course()])
        self.assertEqual(added[0]["id"], 1)
        self.assertEqual(self.store.courses()[0]["name"], "数学分析")

    def test_overlapping_courses_are_rejected(self):
        self.store.add_courses([self.course()])
        with self.assertRaises(ValueError):
            self.store.add_courses([self.course("线性代数", "11:00", "13:00")])

    def test_regeneration_preserves_adjusted_plan(self):
        adjusted = self.plan(2, True)
        self.store.replace_generated_plans([self.plan(1), adjusted], date(2026, 11, 30))
        replacement = self.plan(3)
        replacement["start"] = "12:00"
        replacement["end"] = "12:45"
        self.store.replace_generated_plans([replacement], date(2026, 11, 30))
        plans = self.store.plans()
        self.assertEqual([plan["mistake_ids"][0] for plan in plans], [2, 3])
        self.assertTrue(plans[0]["adjusted"])

    def test_regeneration_preserves_past_automatic_history(self):
        past = self.plan()
        past["date"] = "2026-11-30"
        future = self.plan()
        future["date"] = "2026-12-01"
        self.store.replace_generated_plans([past, future], date(2026, 11, 30))
        replacement = self.plan()
        replacement["date"] = "2026-12-02"
        self.store.replace_generated_plans(
            [replacement], date(2026, 11, 30), preserve_before=date(2026, 12, 1),
        )
        plans = self.store.plans()
        self.assertEqual([plan["date"] for plan in plans], ["2026-11-30", "2026-12-02"])

    def test_regeneration_preserves_started_task_today(self):
        morning = self.plan()
        morning["date"] = "2026-12-03"
        evening = self.plan()
        evening.update(date="2026-12-03", start="19:00", end="19:45")
        self.store.replace_generated_plans([morning, evening], date(2026, 11, 30))
        self.store.replace_generated_plans(
            [], date(2026, 11, 30), preserve_before=datetime(2026, 12, 3, 15, 0),
        )
        self.assertEqual([plan["start"] for plan in self.store.plans()], ["08:00"])

    def test_regeneration_keeps_skipped_subject_tasks(self):
        math = self.plan()
        math["date"] = "2026-12-05"
        english = self.plan()
        english.update(date="2026-12-05", start="10:00", end="10:45", course="英语")
        self.store.replace_generated_plans([math, english], date(2026, 11, 30))
        self.store.replace_generated_plans(
            [], date(2026, 11, 30), preserve_before=datetime(2026, 12, 3, 15, 0),
            keep_courses={"数学分析"},
        )
        self.assertEqual([plan["course"] for plan in self.store.plans()], ["数学分析"])

    def test_past_plan_content_can_still_be_edited(self):
        item = self.store.create_plan({
            "date": "2026-12-01", "start": "09:00", "end": "09:45", "problem": "复习",
        })
        now = datetime(2026, 12, 3, 15, 0)
        updated = self.store.update_plan(item["id"], {
            "date": "2026-12-01", "start": "09:00", "end": "09:45",
            "problem": "已完成：极限", "mistake_ids": [],
        }, now=now)
        self.assertEqual(updated["problem"], "已完成：极限")
        with self.assertRaisesRegex(ValueError, "过去时段"):
            self.store.update_plan(item["id"], {
                "date": "2026-12-02", "start": "09:00", "end": "09:45",
            }, now=now)

    def test_manual_adjustment_cannot_conflict_with_course(self):
        self.store.add_courses([self.course()])
        added = self.store.replace_generated_plans([self.plan()], date(2026, 11, 30))
        with self.assertRaises(ValueError):
            self.store.update_plan(added[0]["id"], {
                "date": "2026-11-30", "start": "10:30", "end": "11:15",
            })

    def test_manual_adjustment_is_saved(self):
        added = self.store.replace_generated_plans([self.plan()], date(2026, 11, 30))
        updated = self.store.update_plan(added[0]["id"], {
            "date": "2026-12-01", "start": "14:00", "end": "15:00",
        })
        self.assertEqual(updated["start"], "14:00")
        self.assertTrue(updated["adjusted"])

    def test_subject_tags_are_saved_and_removed_with_course(self):
        courses = self.store.add_courses([
            self.course(),
            self.course("线性代数", "14:00", "16:00"),
        ])
        tags = self.store.update_subject_tags(["线性代数", "数学分析"])
        self.assertEqual(tags, ["数学分析", "线性代数"])
        self.store.delete_course(courses[0]["id"])
        self.assertEqual(self.store.subject_tags(), ["线性代数"])

    def test_subject_tag_must_come_from_timetable(self):
        with self.assertRaises(ValueError):
            self.store.update_subject_tags(["不存在的课程"])

    def test_rest_period_cannot_become_a_subject_tag(self):
        added = self.store.add_courses([{
            "name": "休息", "weekday": 1, "start": "18:00", "end": "19:00", "kind": "rest",
        }])
        self.assertEqual(added[0]["kind"], "rest")
        manual = self.store.add_courses([self.course("休息", "20:00", "21:00")])
        self.assertEqual(manual[0]["kind"], "rest")
        with self.assertRaises(ValueError):
            self.store.update_subject_tags(["休息"])

    def test_settings_support_custom_lunch_period(self):
        saved = self.store.update_settings({
            **self.store.settings(), "lunch_start": "12:15", "lunch_end": "12:45",
        })
        self.assertEqual((saved["lunch_start"], saved["lunch_end"]), ("12:15", "12:45"))
        self.assertEqual(PlannerStore(self.store.path).settings()["lunch_end"], "12:45")
        with self.assertRaisesRegex(ValueError, "午间休息"):
            self.store.update_settings({
                **self.store.settings(), "lunch_start": "13:00", "lunch_end": "12:00",
            })
        with self.assertRaisesRegex(ValueError, "学习窗口"):
            self.store.update_settings({**self.store.settings(), "lunch_end": "23:00"})

    def test_legacy_settings_receive_default_lunch_period(self):
        self.store.path.write_text(json.dumps({
            "courses": [], "plans": [],
            "settings": {
                "day_start": "09:00", "day_end": "20:00",
                "session_minutes": 30, "break_minutes": 5,
            },
        }), encoding="utf-8")
        settings = self.store.settings()
        self.assertEqual(settings["day_start"], "09:00")
        self.assertEqual((settings["lunch_start"], settings["lunch_end"]), ("12:00", "13:30"))

    def test_legacy_short_learning_window_can_still_update_settings(self):
        self.store.path.write_text(json.dumps({
            "courses": [], "plans": [],
            "settings": {
                "day_start": "08:00", "day_end": "12:00",
                "session_minutes": 45, "break_minutes": 10,
            },
        }), encoding="utf-8")
        settings = self.store.settings()
        self.assertEqual((settings["lunch_start"], settings["lunch_end"]), ("08:00", "08:00"))
        saved = self.store.update_settings({"session_minutes": 30})
        self.assertEqual(saved["session_minutes"], 30)
        self.assertEqual((saved["lunch_start"], saved["lunch_end"]), ("08:00", "08:00"))

    def test_subject_minutes_are_persisted_and_validated(self):
        saved = self.store.update_subject_minutes({"数学分析": 60, "几何": 30})
        self.assertEqual(saved["数学分析"], 60)
        self.assertEqual(PlannerStore(self.store.path).subject_minutes(), saved)
        with self.assertRaises(ValueError):
            self.store.update_subject_minutes({"数学分析": 5})
        blocks = self.store.update_subject_blocks({"数学分析": 3, "几何": 2})
        self.assertEqual(blocks["数学分析"], 3)
        self.assertEqual(PlannerStore(self.store.path).subject_blocks(), blocks)
        with self.assertRaises(ValueError):
            self.store.update_subject_blocks({"数学分析": 0})

    def test_create_and_edit_custom_task(self):
        item = self.store.create_plan({
            "date": "2026-12-02", "start": "14:00", "end": "15:00",
            "course": "几何", "problem": "整理本周错题", "mistake_ids": [],
        })
        self.assertEqual(item["source"], "manual")
        self.assertTrue(item["adjusted"])
        updated = self.store.update_plan(item["id"], {
            "course": "数学分析", "problem": "复习错题：极限", "mistake_ids": [2, 3],
        })
        self.assertEqual(updated["course"], "数学分析")
        self.assertEqual(updated["problem"], "复习错题：极限")
        self.assertEqual(updated["mistake_ids"], [2, 3])
        self.assertEqual(updated["start"], "14:00")

    def test_manual_plan_rejects_past_date_and_time(self):
        now = datetime(2026, 12, 1, 12, 0)
        with self.assertRaisesRegex(ValueError, "过去时段"):
            self.store.create_plan({
                "date": "2020-01-01", "start": "14:00", "end": "15:00", "problem": "旧任务",
            }, now=now)
        with self.assertRaisesRegex(ValueError, "过去时段"):
            self.store.create_plan({
                "date": "2026-12-01", "start": "11:00", "end": "11:30", "problem": "已过时",
            }, now=now)
        item = self.store.create_plan({
            "date": "2026-12-01", "start": "13:00", "end": "14:00", "problem": "未来任务",
        }, now=now)
        with self.assertRaisesRegex(ValueError, "过去时段"):
            self.store.update_plan(item["id"], {
                "date": "2026-12-01", "start": "11:30", "end": "12:30",
            }, now=now)

    def test_next_week_copies_previous_week_only_once(self):
        original = self.store.replace_generated_plans([self.plan()], date(2026, 11, 30))[0]
        copied = self.store.ensure_week_copy(date(2026, 12, 7), {1})
        self.assertEqual(len(copied), 1)
        self.assertEqual(copied[0]["date"], "2026-12-07")
        self.assertEqual(copied[0]["start"], original["start"])
        self.assertEqual(copied[0]["source"], "copied")
        self.assertEqual(self.store.ensure_week_copy(date(2026, 12, 8), {1}), [])
        self.store.delete_plan(copied[0]["id"])
        self.assertEqual(self.store.ensure_week_copy(date(2026, 12, 9), {1}), [])

    def test_clear_week_preserves_history_courses_other_weeks_and_copy_marker(self):
        self.store.add_courses([self.course()])
        previous = self.plan()
        previous["date"] = "2026-11-23"
        history = self.plan()
        history["date"] = "2026-11-30"
        future = self.plan()
        future.update(date="2026-12-02", start="14:00", end="14:45")
        self.store.replace_generated_plans([previous], date(2026, 11, 23))
        self.store.replace_generated_plans([history, future], date(2026, 11, 30))
        self.assertEqual(self.store.clear_week_plans(date(2026, 11, 30), today=date(2026, 12, 1)), 1)
        self.assertEqual(
            [plan["date"] for plan in self.store.plans()], ["2026-11-23", "2026-11-30"],
        )
        self.assertEqual(len(self.store.courses()), 1)
        self.assertEqual(self.store.ensure_week_copy(date(2026, 12, 1), set()), [])

    def test_clear_past_week_is_rejected(self):
        self.store.replace_generated_plans([self.plan()], date(2026, 11, 30))
        with self.assertRaisesRegex(ValueError, "过去周"):
            self.store.clear_week_plans(date(2026, 11, 30), today=date(2026, 12, 7))
        self.assertEqual(len(self.store.plans()), 1)

    def test_week_copy_filters_multiple_mistake_links(self):
        plan = self.plan()
        plan["mistake_ids"] = [1, 2]
        self.store.replace_generated_plans([plan], date(2026, 11, 30))
        copied = self.store.ensure_week_copy(date(2026, 12, 7), {2})
        self.assertEqual(copied[0]["mistake_ids"], [2])

    def test_week_copy_drops_deleted_mistake_link(self):
        self.store.replace_generated_plans([self.plan()], date(2026, 11, 30))
        copied = self.store.ensure_week_copy(date(2026, 12, 7), set())
        self.assertEqual(copied[0]["mistake_ids"], [])
        self.assertEqual(copied[0]["problem"], "题目")

    def test_prune_removes_links_to_deleted_mistakes(self):
        plan = self.plan()
        plan["mistake_ids"] = [1, 2, 3]
        self.store.replace_generated_plans([plan], date(2026, 11, 30))
        self.assertEqual(self.store.prune_mistake_links({1, 3}), 1)
        self.assertEqual(self.store.plans()[0]["mistake_ids"], [1, 3])
        self.assertEqual(self.store.prune_mistake_links({1, 3}), 0)

    def test_reused_mistake_id_is_not_linked_after_delete(self):
        from src.storage import MistakeStore

        mistakes = MistakeStore(Path(self.temporary.name) / "mistakes.json")
        mistakes.add("题A", "线性代数", "", "", date(2026, 11, 30))
        old = mistakes.add("题B", "数学分析", "", "", date(2026, 11, 30))
        self.store.create_plan({
            "date": "2026-11-30", "start": "14:00", "end": "15:00",
            "problem": "复习题B", "mistake_ids": [old.id],
        })
        mistakes.delete(old.id)
        self.store.prune_mistake_links({item.id for item in mistakes.list()})
        new = mistakes.add("无关的新题", "大学英语", "", "", date(2026, 11, 30))
        self.assertEqual(new.id, old.id)
        self.assertEqual(self.store.plans()[0]["mistake_ids"], [])

    def test_legacy_single_mistake_link_is_migrated(self):
        item = self.store.create_plan({
            "date": "2026-11-30", "start": "14:00", "end": "15:00",
            "problem": "旧任务", "mistake_ids": [7],
        })
        data = json.loads(self.store.path.read_text(encoding="utf-8"))
        data["plans"][0].pop("mistake_ids")
        data["plans"][0]["mistake_id"] = 7
        self.store.path.write_text(json.dumps(data), encoding="utf-8")
        loaded = self.store.plans()[0]
        self.assertEqual(loaded["id"], item["id"])
        self.assertEqual(loaded["mistake_ids"], [7])
        self.assertNotIn("mistake_id", loaded)

    def test_task_rejects_course_and_plan_conflicts(self):
        self.store.add_courses([self.course()])
        with self.assertRaises(ValueError):
            self.store.create_plan({
                "date": "2026-11-30", "start": "10:30", "end": "11:00", "problem": "复习",
            })
        item = self.store.create_plan({
            "date": "2026-11-30", "start": "14:00", "end": "15:00", "problem": "复习",
        })
        with self.assertRaises(ValueError):
            self.store.create_plan({
                "date": "2026-11-30", "start": "14:30", "end": "15:30", "problem": "重叠任务",
            })
        self.assertEqual(len(self.store.plans()), 1)
        self.assertEqual(item["problem"], "复习")

    def test_settings_are_persisted(self):
        settings = self.store.update_settings({
            "day_start": "09:00", "day_end": "21:30",
            "session_minutes": 30, "break_minutes": 15,
        })
        self.assertEqual(settings["session_minutes"], 30)
        self.assertEqual(self.store.settings()["day_start"], "09:00")


class _QuietAppHandler(AppHandler):
    def log_message(self, format, *args):
        pass


class PlannerApiTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        root = Path(self.temporary.name)
        AppHandler.accounts = AccountStore(
            root / "accounts.json", root / "users",
            root / "mistakes.json", root / "planner.json",
        )
        AppHandler.sessions = SessionStore()
        self.server = HTTPServer(("127.0.0.1", 0), _QuietAppHandler)
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        status, payload, cookie = self.post("/api/auth/register", {
            "username": "ApiTest", "password": "test-password",
        }, authenticated=False)
        self.assertEqual(status, 201)
        self.cookie = cookie.split(";", 1)[0]
        _, self.planner = AppHandler.accounts.stores(payload["user"]["id"])

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        self.temporary.cleanup()

    def post(self, path, payload, authenticated=True):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=5)
        headers = {"Content-Type": "application/json"}
        if authenticated:
            headers["Cookie"] = self.cookie
        connection.request("POST", path, json.dumps(payload).encode("utf-8"), headers)
        response = connection.getresponse()
        body = response.read()
        result = response.status, json.loads(body), response.getheader("Set-Cookie")
        connection.close()
        return result

    @staticmethod
    def auto_plan(course, day, start, end):
        return {
            "mistake_ids": [], "course": course, "problem": f"复习{course}",
            "date": day, "start": start, "end": end,
            "source": "auto", "adjusted": False,
        }

    def test_generate_endpoint_preserves_started_and_same_subject_future_tasks(self):
        added = self.planner.replace_generated_plans([
            self.auto_plan("数学分析", "2026-12-03", "08:00", "08:45"),
            self.auto_plan("数学分析", "2026-12-04", "10:00", "10:45"),
            self.auto_plan("线性代数", "2026-12-04", "09:00", "09:45"),
        ], date(2026, 11, 30))
        self.assertEqual([plan["id"] for plan in added], [1, 2, 3])
        with patch("src.app.datetime", wraps=datetime) as datetime_mock:
            datetime_mock.now.return_value = datetime(2026, 12, 3, 15, 0)
            status, payload, _ = self.post("/api/planner/generate", {
                "week_start": "2026-11-30",
                "subjects": ["数学分析", "线性代数"],
                "subject_minutes": {"数学分析": 45, "线性代数": 45},
                "subject_blocks": {"数学分析": 1, "线性代数": 2},
            })
        self.assertEqual(status, 201)
        self.assertEqual(payload["count"], 2)
        self.assertEqual(payload["skipped_subjects"], ["数学分析"])
        self.assertEqual(payload["unscheduled_subjects"], [])
        self.assertTrue(all(item["course"] == "线性代数" for item in payload["items"]))

        plans = self.planner.plans()
        math_plans = [plan for plan in plans if plan["course"] == "数学分析"]
        self.assertEqual([
            (plan["id"], plan["date"], plan["start"], plan["end"])
            for plan in math_plans
        ], [
            (1, "2026-12-03", "08:00", "08:45"),
            (2, "2026-12-04", "10:00", "10:45"),
        ])
        self.assertEqual(len([plan for plan in plans if plan["course"] == "线性代数"]), 2)
        self.assertNotIn(3, [plan["id"] for plan in plans])
        for generated in payload["items"]:
            for preserved in math_plans:
                if generated["date"] == preserved["date"]:
                    self.assertFalse(
                        generated["start"] < preserved["end"]
                        and preserved["start"] < generated["end"]
                    )

    def test_remaining_generate_appends_and_preserves_all_existing_tasks(self):
        self.planner.replace_generated_plans([
            self.auto_plan("数学分析", "2026-12-03", "08:00", "08:45"),
            self.auto_plan("数学分析", "2026-12-04", "10:00", "10:45"),
        ], date(2026, 11, 30))
        before = self.planner.plans()
        with patch("src.app.datetime", wraps=datetime) as datetime_mock:
            datetime_mock.now.return_value = datetime(2026, 12, 3, 15, 0)
            status, payload, _ = self.post("/api/planner/generate", {
                "mode": "remaining",
                "week_start": "2026-11-30",
                "subjects": ["数学分析"],
                "subject_minutes": {"数学分析": 45},
                "subject_blocks": {"数学分析": 1},
            })
        self.assertEqual(status, 201)
        self.assertEqual(payload["mode"], "remaining")
        self.assertEqual(payload["count"], 1)
        self.assertEqual(payload["skipped_subjects"], [])
        self.assertEqual(payload["unscheduled_subjects"], [])

        after = self.planner.plans()
        self.assertEqual(len(after), 3)
        self.assertEqual([plan for plan in after if plan["id"] in {1, 2}], before)
        added = payload["items"][0]
        self.assertEqual(added["id"], 3)
        self.assertEqual(added["course"], "数学分析")
        self.assertGreaterEqual(added["date"], "2026-12-03")
        if added["date"] == "2026-12-03":
            self.assertGreaterEqual(added["start"], "15:00")
        for preserved in before:
            if added["date"] == preserved["date"]:
                self.assertFalse(
                    added["start"] < preserved["end"]
                    and preserved["start"] < added["end"]
                )

    def test_generate_rejects_past_week_in_both_modes(self):
        for mode in ("week", "remaining"):
            with self.subTest(mode=mode):
                with patch("src.app.datetime", wraps=datetime) as datetime_mock:
                    datetime_mock.now.return_value = datetime(2026, 12, 7, 9, 0)
                    status, payload, _ = self.post("/api/planner/generate", {
                        "mode": mode,
                        "week_start": "2026-11-30",
                        "subjects": ["数学分析"],
                    })
                self.assertEqual(status, 400)
                self.assertIn("过去周", payload["error"])
        self.assertEqual(self.planner.plans(), [])

    def test_generate_rejects_unknown_mode(self):
        status, payload, _ = self.post("/api/planner/generate", {
            "mode": "fortnight",
            "week_start": "2026-11-30",
            "subjects": ["数学分析"],
        })
        self.assertEqual(status, 400)
        self.assertEqual(payload["error"], "生成模式无效")
        self.assertEqual(self.planner.plans(), [])


if __name__ == "__main__":
    unittest.main()
