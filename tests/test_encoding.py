"""编码判定、码元计数与字形簇切分测试。"""

import unittest

from sms_audit.encoding import (
    GSM_7BIT,
    UCS2,
    detect_encoding,
    gsm_atoms,
    gsm_char_cost,
    gsm_septets,
    ucs2_atoms,
    ucs2_units,
)


class TestEncoding(unittest.TestCase):
    def test_pure_ascii_is_gsm(self):
        self.assertEqual(detect_encoding("Hello 123"), GSM_7BIT)

    def test_single_curly_quote_forces_ucs2(self):
        self.assertEqual(detect_encoding("Hello “world”"), UCS2)

    def test_cjk_forces_ucs2(self):
        self.assertEqual(detect_encoding("验证码483920"), UCS2)

    def test_emoji_forces_ucs2(self):
        self.assertEqual(detect_encoding("hi 🎉"), UCS2)

    def test_extension_chars_still_gsm_but_double_cost(self):
        for ch in "{}[]€~|^\\":
            self.assertEqual(detect_encoding(ch), GSM_7BIT, ch)
            self.assertEqual(gsm_char_cost(ch), 2, ch)
        self.assertEqual(gsm_septets("{}"), 4)
        self.assertEqual(gsm_septets("AB"), 2)

    def test_ucs2_surrogate_pair_counts_two(self):
        self.assertEqual(ucs2_units("a🎉b"), 4)       # 1 + 2 + 1
        self.assertEqual(len("a🎉b"), 3)              # Python len 只有 3 —— 客户估错的来源

    def test_ucs2_atoms_keep_emoji_whole(self):
        atoms = ucs2_atoms("a🎉b")
        self.assertEqual([a.text for a in atoms], ["a", "🎉", "b"])
        self.assertEqual(atoms[1].units, 2)
        self.assertEqual(atoms[1].utf16_start, 1)

    def test_zwj_family_is_one_atom(self):
        family = "👨‍👩‍👧‍👦"
        atoms = ucs2_atoms(family)
        self.assertEqual(len(atoms), 1)
        self.assertEqual(atoms[0].text, family)
        self.assertEqual(atoms[0].units, 11)  # 4 emoji*2 + 3 ZWJ

    def test_skin_tone_modifier_absorbed(self):
        atoms = ucs2_atoms("👍🏽 ok")
        self.assertEqual(atoms[0].text, "👍🏽")
        self.assertEqual(atoms[0].units, 4)

    def test_flag_is_one_atom(self):
        atoms = ucs2_atoms("🇨🇳")
        self.assertEqual(len(atoms), 1)
        self.assertEqual(atoms[0].units, 4)

    def test_combining_mark_absorbed(self):
        atoms = ucs2_atoms("é")  # é 用组合记号形式
        self.assertEqual(len(atoms), 1)
        self.assertEqual(atoms[0].text, "é")

    def test_gsm_atoms_extension_not_splittable(self):
        atoms = gsm_atoms("A{B")
        self.assertEqual([(a.text, a.units) for a in atoms],
                         [("A", 1), ("{", 2), ("B", 1)])


if __name__ == "__main__":
    unittest.main()
