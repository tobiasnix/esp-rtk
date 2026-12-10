# SPDX-License-Identifier: AGPL-3.0-only
"""Exercise the optional lexer with checked 32-bit arithmetic on the host."""
import ast
from pathlib import Path
import unittest
from unittest import mock

from support import cfg  # noqa: F401
import geo
import geo_reference


class CheckedWords(ast.NodeTransformer):
    def visit_BinOp(self, node):
        self.generic_visit(node)
        return ast.copy_location(ast.Call(ast.Name("word", ast.Load()),
                                          [node], []), node)

    def visit_AugAssign(self, node):
        value = ast.BinOp(ast.Name(node.target.id, ast.Load()), node.op,
                          node.value)
        return ast.copy_location(ast.Assign([node.target], self.visit(value)), node)


def checked_lexer():
    tree = ast.parse(Path(geo.__file__).read_text())
    function = next(node for node in ast.walk(tree)
                    if isinstance(node, ast.FunctionDef)
                    and node.name == "_coord_parts")
    function.decorator_list = []
    tree = ast.fix_missing_locations(CheckedWords().visit(
        ast.Module(body=[function], type_ignores=[])))

    def word(value):
        if not -(2 ** 31) <= value < 2 ** 31:
            raise AssertionError("lexer exceeded signed 32-bit arithmetic")
        return value

    class Buffer:
        def __init__(self, text):
            self.data = text.encode("utf-8")

        def __getitem__(self, index):
            if not 0 <= index < len(self.data):
                raise AssertionError("lexer read outside its string buffer")
            return self.data[index]

    namespace = {"word": word, "ptr8": Buffer}
    exec(compile(tree, "<checked coordinate lexer>", "exec"), namespace)
    return namespace["_coord_parts"]


class TestViperCoordinateBounds(unittest.TestCase):
    def test_fast_branch_and_fallback_match_frozen_parser(self):
        lexer = checked_lexer()
        counts = [0, 0]

        def counted(text, limit):
            result = lexer(text, limit)
            counts[result is None] += 1
            return result

        with mock.patch.object(geo, "_coord_parts", counted):
            for degrees in ("0", "9", "89", "90", "99", "089", "179",
                            "180", "181", "999"):
                for minutes in ("00", "01", "59", "60", "99"):
                    for fraction in ("", ".", ".0", ".0000001", ".9999999",
                                     ".00000001", ".99999999"):
                        text = degrees + minutes + fraction
                        for hemi in ("N", "S", "E", "W"):
                            self.assertEqual(geo.parse_nmea_coord_e8(text, hemi),
                                             geo_reference.parse_nmea_coord_e8(text, hemi))
            for text in ("", ".", "..", "000.0.0", "+000.0", "000.\x00",
                         "٠00.0", "000.١", "000.😀", "000.0" + "0" * 27):
                self.assertEqual(geo.parse_nmea_coord_e8(text, "N"),
                                 geo_reference.parse_nmea_coord_e8(text, "N"))
        self.assertGreater(counts[0], 0)
        self.assertGreater(counts[1], 0)

    def test_changed_digits_or_scale_keeps_general_parser(self):
        def forbidden(*args):
            raise AssertionError("optional lexer should have been bypassed")

        with mock.patch.object(geo, "_coord_parts", forbidden):
            with mock.patch.object(geo, "_digits", lambda text: False):
                self.assertIsNone(geo.parse_nmea_coord_e8("000.0", "N"))
            with mock.patch.object(geo, "COORD_SCALE", 10 ** 7):
                self.assertEqual(geo.parse_nmea_coord_e8("100.0", "N"), 10 ** 7)

    def test_private_lexer_bounds_before_access_and_rounding_at_limit(self):
        lexer = checked_lexer()
        for text in ("", "00", "0" * 14, "0" * 10000):
            self.assertIsNone(lexer(text, 180))
        # A nonzero minute fraction can round to zero, but remains outside
        # the exact degree limit. This check must precede integer rounding.
        self.assertIsNone(lexer("9000.0000001", 90))
        self.assertEqual(lexer("8959.9999999", 90), (89, 100000000))
        self.assertEqual(lexer("18000.0000000", 180), (180, 0))

    def test_string_subclasses_keep_the_general_parser(self):
        lexer = checked_lexer()

        class Longer(str):
            def __len__(self):
                return 13

        class Shorter(str):
            def __len__(self):
                return 3

        def forbidden(*args):
            raise AssertionError("string subclass reached pointer lexer")

        def outcome(text):
            try:
                return ("value", geo.parse_nmea_coord_e8(text, "N"))
            except Exception as error:
                return ("error", type(error))

        for text in (Longer("100"), Shorter("100.5")):
            self.assertIsNone(lexer(text, 90))
            with mock.patch.object(geo, "_coord_parts", None):
                expected = outcome(text)
            with mock.patch.object(geo, "_coord_parts", forbidden):
                self.assertEqual(outcome(text), expected)


if __name__ == "__main__":
    unittest.main()
