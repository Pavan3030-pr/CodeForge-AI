"""Offline checks of deterministic success-conversion normalization."""
import unittest
import click
from normalize_conversion_tests import normalize_success_conversions


SOURCE = """import click

def test_r1_expected_success():
    value = click.Path().convert("a.txt", None, None)
    assert value == "a.txt"

def test_r2_expected_rejection():
    try:
        click.Path().convert("b.txt", None, None)
        assert False
    except click.BadParameter:
        pass
"""


class ConversionNormalizationTests(unittest.TestCase):
    def test_only_expected_success_is_normalized(self):
        output, changes = normalize_success_conversions(SOURCE)
        self.assertEqual([x["test"] for x in changes], ["test_r1_expected_success"])
        self.assertIn(SOURCE[SOURCE.index("def test_r2"):], output)
        self.assertEqual(normalize_success_conversions(output), (output, []))

    def test_success_is_unchanged(self):
        output, _ = normalize_success_conversions(SOURCE)
        namespace = {}
        exec(output, namespace)
        namespace["test_r1_expected_success"]()

    def test_bad_parameter_becomes_assertion_but_other_errors_do_not(self):
        from unittest.mock import patch
        output, _ = normalize_success_conversions(SOURCE)
        namespace = {}
        exec(output, namespace)
        for error, expected in [(click.BadParameter("bad"), AssertionError),
                                (RuntimeError("broken"), RuntimeError),
                                (TypeError("broken"), TypeError)]:
            with patch.object(click.Path, "convert", side_effect=error):
                with self.assertRaises(expected):
                    namespace["test_r1_expected_success"]()


if __name__ == "__main__":
    unittest.main()
