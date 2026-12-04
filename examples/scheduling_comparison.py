from __future__ import annotations

from datetime import date

from src.planner_store import DEFAULT_SETTINGS
from src.scheduler import week_dates
from src.scheduling import (
    _split_duration,
    free_intervals,
    generate_weekly_plans,
    minutes_to_time,
    time_to_minutes,
)

START_DAY = date(2026, 11, 30)
SUBJECTS = ["数学分析", "线性代数", "几何", "程序设计"]
COURSES = [
    {"id": 1, "name": "大学英语", "weekday": 1, "start": "10:00", "end": "12:00"},
    {"id": 2, "name": "体育", "weekday": 2, "start": "14:00", "end": "16:00"},
]
MINUTES = {subject: 60 for subject in SUBJECTS}
BLOCKS = {subject: 3 for subject in SUBJECTS}


def _baseline_day_plans(
    day: date,
    subject: str,
    courses: list[dict],
    occupied: list[dict],
    settings: dict,
) -> list[dict]:
    pause = settings["break_minutes"]
    parts = _split_duration(MINUTES[subject], BLOCKS[subject])
    slots = free_intervals(
        day, courses, occupied, settings,
        plan_padding=pause, course_padding=pause,
    )
    for slot in slots:
        interval_start = time_to_minutes(slot["start"])
        interval_end = time_to_minutes(slot["end"])
        start = interval_start
        placements = []
        for part in parts:
            if start + part > interval_end:
                break
            placements.append((start, start + part))
            start += part + pause
        if len(placements) != len(parts):
            continue
        return [
            {
                "mistake_ids": [], "course": subject, "problem": "同日顺序基线",
                "date": day.isoformat(), "start": minutes_to_time(start),
                "end": minutes_to_time(end), "source": "auto", "adjusted": False,
            }
            for start, end in placements
        ]
    return []


def baseline_plans(settings: dict) -> list[dict]:
    generated = []
    occupied = []
    for subject in SUBJECTS:
        for day in week_dates(START_DAY):
            plans = _baseline_day_plans(day, subject, COURSES, occupied, settings)
            if plans:
                generated.extend(plans)
                occupied.extend(plans)
                break
    return generated


def schedule_metrics(plans: list[dict], settings: dict) -> dict:
    days = week_dates(START_DAY)
    daily_minutes = []
    longest = 0
    for day in days:
        day_text = day.isoformat()
        day_plans = sorted(
            (plan for plan in plans if plan["date"] == day_text),
            key=lambda plan: plan["start"],
        )
        daily_minutes.append(sum(
            time_to_minutes(plan["end"]) - time_to_minutes(plan["start"])
            for plan in day_plans
        ))
        chain_start = None
        chain_end = None
        for plan in day_plans:
            start = time_to_minutes(plan["start"])
            end = time_to_minutes(plan["end"])
            if chain_start is None or start > chain_end + settings["break_minutes"]:
                if chain_start is not None:
                    longest = max(longest, chain_end - chain_start)
                chain_start, chain_end = start, end
            else:
                chain_end = max(chain_end, end)
        if chain_start is not None:
            longest = max(longest, chain_end - chain_start)
    mean = sum(daily_minutes) / len(days)
    variance = sum((value - mean) ** 2 for value in daily_minutes) / len(days)
    return {
        "daily_minutes": daily_minutes,
        "variance": round(variance, 2),
        "longest_continuous_minutes": longest,
        "active_days": sum(value > 0 for value in daily_minutes),
        "total_minutes": sum(daily_minutes),
    }


def run_comparison() -> dict:
    settings = dict(DEFAULT_SETTINGS)
    baseline = baseline_plans(settings)
    current = generate_weekly_plans(
        COURSES, [], settings, SUBJECTS, START_DAY,
        subject_minutes=MINUTES, subject_blocks=BLOCKS,
    )
    return {
        "baseline": {"plans": baseline, "metrics": schedule_metrics(baseline, settings)},
        "current": {"plans": current, "metrics": schedule_metrics(current, settings)},
    }


def main() -> None:
    result = run_comparison()
    baseline = result["baseline"]["metrics"]
    current = result["current"]["metrics"]
    assert baseline["total_minutes"] == current["total_minutes"]
    assert current["variance"] < baseline["variance"]
    assert current["longest_continuous_minutes"] < baseline["longest_continuous_minutes"]
    print("每日复习分钟数不含固定课程；连续安排包含块间间隔。")
    for label, metrics in [("同日顺序基线", baseline), ("当前跨日分散", current)]:
        print(f"\n{label}")
        print(f"  每日分钟数：{metrics['daily_minutes']}")
        print(f"  每日分钟数方差：{metrics['variance']}")
        print(f"  最长连续安排：{metrics['longest_continuous_minutes']} 分钟")
        print(f"  涉及天数：{metrics['active_days']} 天；总复习时长：{metrics['total_minutes']} 分钟")


if __name__ == "__main__":
    main()
