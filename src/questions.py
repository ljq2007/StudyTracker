from __future__ import annotations

import re

QUESTION_START = re.compile(
    r"^\s*(?:"
    r"第\s*(?:\d{1,3}|[一二三四五六七八九十百]{1,3})\s*题"
    r"|[（(]\s*(?:\d{1,3}|[一二三四五六七八九十]{1,3})\s*[）)]"
    r"|\d{1,3}\s*(?:[、.．]|\))"
    r"|[一二三四五六七八九十]{1,3}、"
    r")(?!\d)"
)
SECTION_HEADING = re.compile(
    r"^\s*[一二三四五六七八九十]{1,3}、\s*"
    r"(?:单项选择题|多项选择题|不定项选择题|选择题|填空题|判断题|计算题|证明题|"
    r"解答题|简答题|综合题|论述题|应用题|作图题|实验题)"
    r"(?:\s*[（(][^）)]*[）)])?\s*[:：。．.]?\s*$"
)
CHINESE_SECTION = re.compile(r"^\s*[一二三四五六七八九十]{1,3}、\s*(.+?)\s*$")
SECTION_QUESTION_START = re.compile(
    r"^(?:下列|若|如果|假如|已知|设|求|计算(?!方法)|证明|判断|解答|解(?!析)|选择|填空|"
    r"作图|推导|比较|分析|说明|回答|简述|论述|讨论|化简|验证|确定|写出)"
)
PAREN_NUMBER = re.compile(r"^\s*[（(]\s*(\d{1,3}|[一二三四五六七八九十]{1,3})\s*[）)]")
LEADING_NUMBER = re.compile(r"^\s*(\d{1,3})\s*(?:[、.．]|\))")
DECLARED_NUMBER = re.compile(r"^\s*第\s*(\d{1,3}|[一二三四五六七八九十百]{1,3})\s*题")
CHINESE_DIGITS = {
    "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
    "六": 6, "七": 7, "八": 8, "九": 9,
}


def _chinese_number(value: str) -> int | None:
    if value.isdigit():
        return int(value)
    total = 0
    remainder = value
    if "百" in remainder:
        left, remainder = remainder.split("百", 1)
        if left and left not in CHINESE_DIGITS:
            return None
        total += CHINESE_DIGITS.get(left, 1) * 100
    if not remainder:
        return total or None
    if "十" in remainder:
        left, right = remainder.split("十", 1)
        if (left and left not in CHINESE_DIGITS) or (right and right not in CHINESE_DIGITS):
            return None
        total += CHINESE_DIGITS.get(left, 1) * 10 + CHINESE_DIGITS.get(right, 0)
        return total
    if remainder not in CHINESE_DIGITS:
        return None
    return total + CHINESE_DIGITS[remainder]


def _marker_number(line: str) -> int | None:
    for pattern in (PAREN_NUMBER, LEADING_NUMBER, DECLARED_NUMBER):
        match = pattern.match(line)
        if match:
            return _chinese_number(match.group(1))
    return None


def _is_section_heading(line: str) -> bool:
    if SECTION_HEADING.match(line):
        return True
    match = CHINESE_SECTION.match(line)
    if not match:
        return False
    title = match.group(1).strip().rstrip(":：").rstrip()
    if not title or len(title) > 20 or re.search(r"[。．？?！!，,；;=<>≤≥]", title):
        return False
    return SECTION_QUESTION_START.match(title) is None


def _question_starts(lines: list[str]) -> list[int]:
    starts = []
    last_main_number = None
    subquestion_run = False
    has_main_in_section = False
    for index, line in enumerate(lines):
        if _is_section_heading(line):
            last_main_number = None
            subquestion_run = False
            has_main_in_section = False
            continue
        if not QUESTION_START.match(line):
            continue
        parenthesized = re.match(r"^\s*[（(]", line) is not None
        number = _marker_number(line)
        if parenthesized and has_main_in_section:
            if subquestion_run:
                continue
            if number is None or last_main_number is None or number != last_main_number + 1:
                subquestion_run = True
                continue
        starts.append(index)
        last_main_number = number
        subquestion_run = False
        has_main_in_section = True
    return starts


def split_questions(pages: list[str]) -> tuple[list[str], list[str]]:
    lines: list[str] = []
    for page in pages:
        if not isinstance(page, str):
            raise ValueError("识别结果必须是文本")
        lines.extend(page.replace("\r\n", "\n").replace("\r", "\n").split("\n"))
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    if not lines:
        return [], []

    starts = _question_starts(lines)
    if not starts:
        return ["\n".join(lines).strip()], ["未检测到明确题号，已保留为一段内容，请人工核对。"]

    segment_starts = []
    for start in starts:
        heading_index = start - 1
        while heading_index >= 0 and not lines[heading_index].strip():
            heading_index -= 1
        if heading_index >= 0 and _is_section_heading(lines[heading_index]):
            segment_starts.append(heading_index)
        else:
            segment_starts.append(start)

    questions: list[str] = []
    prefix = "\n".join(lines[:segment_starts[0]]).strip()
    for position, start in enumerate(segment_starts):
        end = segment_starts[position + 1] if position + 1 < len(segment_starts) else len(lines)
        segment = "\n".join(lines[start:end]).strip()
        if position == 0 and prefix:
            segment = prefix + "\n" + segment
        if segment:
            questions.append(segment)

    warnings = []
    if prefix:
        warnings.append("文件开头的未编号内容已并入第一段，请检查是否属于题目。")
    if len(questions) == 1:
        warnings.append("只检测到一个题号，可能存在漏分，请人工核对。")
    return questions, warnings
