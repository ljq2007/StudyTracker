import unittest
from datetime import date, datetime

from src.planner_store import DEFAULT_SETTINGS
from src.scheduling import free_intervals, generate_weekly_plans


class SchedulingTests(unittest.TestCase):
    def setUp(self):
        self.settings = dict(DEFAULT_SETTINGS)
        self.courses = [{"id": 1, "name": "线性代数", "weekday": 1, "start": "10:00", "end": "12:00"}]

    def test_free_intervals_subtract_courses_and_plans(self):
        plans = [{"date": "2026-11-30", "start": "18:00", "end": "19:00"}]
        slots = free_intervals(date(2026, 11, 30), self.courses, plans, self.settings)
        self.assertEqual([(slot["start"], slot["end"]) for slot in slots], [
            ("08:00", "10:00"), ("13:30", "18:00"), ("19:00", "22:00"),
        ])

    def test_custom_lunch_period_changes_free_intervals(self):
        settings = dict(self.settings, lunch_start="12:30", lunch_end="13:00")
        slots = free_intervals(date(2026, 12, 1), [], [], settings)
        self.assertEqual([(slot["start"], slot["end"]) for slot in slots], [
            ("08:00", "12:30"), ("13:00", "22:00"),
        ])

    def test_subjects_get_custom_tasks_without_mistakes(self):
        plans = generate_weekly_plans(
            self.courses, [], self.settings, ["数学分析", "几何"], date(2026, 11, 30),
            subject_minutes={"数学分析": 60, "几何": 30},
        )
        self.assertEqual([plan["course"] for plan in plans], ["数学分析", "几何"])
        self.assertEqual([(plan["date"], plan["start"], plan["end"]) for plan in plans], [
            ("2026-11-30", "08:00", "09:00"), ("2026-12-01", "08:00", "08:30"),
        ])
        self.assertTrue(all(plan["mistake_ids"] == [] for plan in plans))

    def test_total_duration_splits_into_multiple_blocks(self):
        plans = generate_weekly_plans(
            self.courses, [], self.settings, ["数学分析"], date(2026, 11, 30),
            subject_minutes={"数学分析": 60}, subject_blocks={"数学分析": 3},
        )
        self.assertEqual([(plan["date"], plan["start"], plan["end"]) for plan in plans], [
            ("2026-11-30", "08:00", "08:20"),
            ("2026-12-01", "08:00", "08:20"),
            ("2026-12-02", "08:00", "08:20"),
        ])
        self.assertEqual(sum(
            int(plan["end"][3:]) - int(plan["start"][3:]) for plan in plans
        ), 60)

    def test_four_subjects_are_spread_across_four_days(self):
        subjects = ["数学分析", "几何", "代数", "程序设计"]
        plans = generate_weekly_plans(
            [], [], self.settings, subjects, date(2026, 11, 30),
            subject_minutes={subject: 30 for subject in subjects},
        )
        self.assertEqual([plan["date"] for plan in plans], [
            "2026-11-30", "2026-12-01", "2026-12-02", "2026-12-03",
        ])

    def test_blocks_prefer_separate_intervals_and_leave_course_buffer(self):
        occupied = [{
            "date": day, "start": "08:00", "end": "22:00", "course": "其他",
        } for day in ("2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04", "2026-12-05", "2026-12-06")]
        plans = generate_weekly_plans(
            self.courses, occupied, self.settings, ["数学分析"], date(2026, 11, 30),
            subject_minutes={"数学分析": 60}, subject_blocks={"数学分析": 2},
        )
        self.assertEqual([(plan["start"], plan["end"]) for plan in plans], [
            ("08:00", "08:30"), ("13:30", "14:00"),
        ])

    def test_split_parts_can_be_reordered_to_fit_fragmented_intervals(self):
        settings = dict(self.settings, day_start="08:00", day_end="09:00", break_minutes=0)
        courses = [
            {"id": 1, "name": "占用", "weekday": 1, "start": "08:16", "end": "08:20"},
            {"id": 2, "name": "占用", "weekday": 1, "start": "08:37", "end": "08:40"},
            {"id": 3, "name": "占用", "weekday": 1, "start": "08:57", "end": "09:00"},
        ]
        occupied = [{
            "date": day, "start": "08:00", "end": "22:00", "course": "其他",
        } for day in ("2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04", "2026-12-05", "2026-12-06")]
        plans = generate_weekly_plans(
            courses, occupied, settings, ["数学分析"], date(2026, 11, 30),
            subject_minutes={"数学分析": 50}, subject_blocks={"数学分析": 3},
        )
        self.assertEqual([(plan["start"], plan["end"]) for plan in plans], [
            ("08:00", "08:16"), ("08:20", "08:37"), ("08:40", "08:57"),
        ])

    def test_split_rejects_blocks_below_ten_minutes(self):
        with self.assertRaises(ValueError):
            generate_weekly_plans(
                [], [], self.settings, ["数学分析"], date(2026, 11, 30),
                subject_minutes={"数学分析": 20}, subject_blocks={"数学分析": 3},
            )

    def test_same_subject_class_reduces_duration(self):
        courses = [{"id": 1, "name": "数学分析", "weekday": 1, "start": "10:00", "end": "12:00"}]
        plans = generate_weekly_plans(
            courses, [], self.settings, ["数学分析"], date(2026, 11, 30),
            subject_minutes={"数学分析": 60},
        )
        self.assertEqual((plans[0]["start"], plans[0]["end"]), ("08:00", "08:45"))

    def test_existing_subject_task_prevents_duplicate(self):
        existing = [{
            "mistake_ids": [], "course": "几何", "date": "2026-11-30",
            "start": "08:00", "end": "09:00", "source": "manual", "adjusted": True,
        }]
        plans = generate_weekly_plans(
            [], existing, self.settings, ["几何"], date(2026, 11, 30),
        )
        self.assertEqual(plans, [])

    def test_existing_subject_can_receive_additional_tasks_when_enabled(self):
        existing = [{
            "mistake_ids": [], "course": "几何", "date": "2026-11-30",
            "start": "08:00", "end": "09:00", "source": "manual", "adjusted": True,
        }]
        plans = generate_weekly_plans(
            [], existing, self.settings, ["几何"], date(2026, 11, 30),
            subject_minutes={"几何": 30}, allow_existing_subjects=True,
        )
        self.assertEqual(len(plans), 1)
        self.assertEqual((plans[0]["date"], plans[0]["start"], plans[0]["end"]), (
            "2026-12-01", "08:00", "08:30",
        ))
        self.assertEqual(existing[0]["start"], "08:00")

    def test_today_does_not_schedule_in_past(self):
        plans = generate_weekly_plans(
            [], [], self.settings, ["数学分析"], date(2026, 11, 30),
            now=datetime(2026, 11, 30, 21, 30),
        )
        self.assertEqual(plans[0]["date"], "2026-12-01")
        self.assertEqual(plans[0]["start"], "08:00")


if __name__ == "__main__":
    unittest.main()
