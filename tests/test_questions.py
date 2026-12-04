import unittest

from src.questions import split_questions


class QuestionSplitTests(unittest.TestCase):
    def test_common_number_formats(self):
        questions, warnings = split_questions([
            "1. 求矩阵的特征值\n2、证明数列收敛\n（3）计算下列积分\n第4题 求矩阵的秩",
        ])
        self.assertEqual(len(questions), 4)
        self.assertTrue(questions[0].startswith("1."))
        self.assertTrue(questions[1].startswith("2、"))
        self.assertTrue(questions[2].startswith("（3）"))
        self.assertTrue(questions[3].startswith("第4题"))
        self.assertEqual(warnings, [])

    def test_decimal_is_not_question_number(self):
        questions, warnings = split_questions(["1.25 是一个小数\n这一段没有题号"])
        self.assertEqual(len(questions), 1)
        self.assertIn("1.25", questions[0])
        self.assertIn("未检测到明确题号", warnings[0])

    def test_question_can_continue_on_next_page(self):
        questions, _ = split_questions([
            "1. 第一题\n第一问",
            "这是上一题的续页\n2. 第二题",
        ])
        self.assertEqual(len(questions), 2)
        self.assertIn("这是上一题的续页", questions[0])
        self.assertEqual(questions[1], "2. 第二题")

    def test_prefix_is_preserved_with_warning(self):
        questions, warnings = split_questions(["线性代数练习\n1. 求特征值"])
        self.assertEqual(len(questions), 1)
        self.assertIn("线性代数练习", questions[0])
        self.assertTrue(any("未编号内容" in warning for warning in warnings))

    def test_math_subquestions_stay_with_parent_question(self):
        questions, _ = split_questions([
            "1. 计算下列各题\n（1）求导数\n（2）求积分\n2. 证明下列结论\n（1）必要条件\n（2）充分条件",
        ])
        self.assertEqual(len(questions), 2)
        self.assertIn("（2）求积分", questions[0])
        self.assertIn("（1）必要条件", questions[1])

    def test_section_headings_are_kept_with_following_question(self):
        questions, warnings = split_questions([
            "一、选择题：\n1. 第一题\n二、填空题.\n2. 第二题",
        ])
        self.assertEqual(len(questions), 2)
        self.assertTrue(questions[0].startswith("一、选择题："))
        self.assertTrue(questions[1].startswith("二、填空题."))
        self.assertEqual(warnings, [])

    def test_generic_section_headings_are_kept_with_questions(self):
        questions, _ = split_questions([
            "一、集合与函数\n（1）第一题\n（2）第二题\n二、极限\n（1）第三题",
        ])
        self.assertEqual(len(questions), 3)
        self.assertTrue(questions[0].startswith("一、集合与函数"))
        self.assertTrue(questions[2].startswith("二、极限"))

    def test_ambiguous_chinese_numbered_stems_remain_questions(self):
        for stem in ("下列说法正确的是", "若 x > 0，比较大小"):
            with self.subTest(stem=stem):
                questions, _ = split_questions([f"一、{stem}\n1. 后续题"])
                self.assertEqual(len(questions), 2)
                self.assertTrue(questions[0].startswith(f"一、{stem}"))

    def test_subject_names_with_verb_prefixes_remain_section_headings(self):
        for title in ("解析几何", "计算方法"):
            with self.subTest(title=title):
                questions, _ = split_questions([f"一、{title}\n1. 后续题"])
                self.assertEqual(len(questions), 1)
                self.assertTrue(questions[0].startswith(f"一、{title}"))

    def test_chinese_numbered_questions_are_not_treated_as_headings(self):
        questions, _ = split_questions([
            "一、已知函数 f(x)，求定义域\n二、证明数列收敛",
        ])
        self.assertEqual(len(questions), 2)
        self.assertTrue(questions[1].startswith("二、证明"))

    def test_consecutive_chinese_parenthesized_numbers_are_main_questions(self):
        questions, _ = split_questions(["（一）第一题\n（二）第二题\n（三）第三题"])
        self.assertEqual(len(questions), 3)
        self.assertTrue(questions[1].startswith("（二）"))

    def test_sections_can_restart_parenthesized_question_numbers(self):
        questions, _ = split_questions([
            "一、选择题\n（1）第一题\n（2）第二题\n"
            "二、填空题\n（1）第三题\n（2）第四题",
        ])
        self.assertEqual(len(questions), 4)
        self.assertTrue(questions[2].startswith("二、填空题"))

    def test_empty_input(self):
        self.assertEqual(split_questions(["", "\n"]), ([], []))


if __name__ == "__main__":
    unittest.main()
