"""Review-only SQL plan generation: deterministic input and no silent overwrite."""
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from shadow_km1_bootstrap_plan import main, render_plan, write_plan


class BootstrapPlanTests(unittest.TestCase):
    def test_explicit_database_and_distinct_prefixed_role_names_are_required(self):
        for database, writer, owner in (
            ("db'; DROP SCHEMA actual", "km1_w", "km1_o"),
            ("db", "postgres", "km1_o"),
            ("db", "km1_same", "km1_same"),
            ("db", "km1_w; --", "km1_o"),
        ):
            with self.subTest(database=database, writer=writer), self.assertRaises(ValueError):
                render_plan(database, writer=writer, owner=owner)

    def test_plan_is_bound_deterministic_transactional_and_has_no_price_or_password_mutation(self):
        text = render_plan("fix1_shadow_test")
        self.assertEqual(text, render_plan("fix1_shadow_test"))
        self.assertIn("current_database() <> 'fix1_shadow_test'", text)
        self.assertIn("BEGIN;", text)
        self.assertTrue(text.rstrip().endswith("COMMIT;"))
        self.assertIn("GRANT SELECT,INSERT", text)
        self.assertNotRegex(text, r"(?im)^\s*(UPDATE|DELETE|TRUNCATE|ALTER|DROP)\s")
        self.assertNotIn("PASSWORD", text)
        self.assertNotIn("model.", text)
        self.assertNotIn("raw.snapshots", text)

    def test_new_plan_file_is_atomic_private_and_never_replaces_an_existing_output(self):
        with TemporaryDirectory() as root:
            path = Path(root) / "plan.sql"
            text = render_plan("fix1_shadow_test")
            digest = write_plan(path, text)
            self.assertEqual(sha256(path.read_bytes()).hexdigest(), digest)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            with self.assertRaises(FileExistsError):
                write_plan(path, "do not replace")
            self.assertEqual(path.read_text(), text)
            self.assertEqual(list(Path(root).glob(".km1-plan-*")), [])

    def test_cli_builds_only_review_sql_and_sanitizes_errors(self):
        with TemporaryDirectory() as root:
            path = Path(root) / "plan.sql"
            with redirect_stdout(StringIO()) as out:
                self.assertEqual(main(["--database", "fix1_shadow_test", "--output", str(path)]), 0)
            result = json.loads(out.getvalue())
            self.assertEqual(result["status"], "REVIEW_ONLY")
            self.assertFalse(result["database_executed"])
            self.assertFalse(result["production_ready"])
            with redirect_stdout(StringIO()) as out:
                self.assertEqual(main(["--database", "bad-secret';", "--output", str(path)]), 1)
            self.assertNotIn("secret", out.getvalue())


if __name__ == "__main__":
    unittest.main()
