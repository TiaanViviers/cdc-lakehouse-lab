"""Check the transaction harness's failure detection without lake services."""

from contextlib import redirect_stdout
import importlib.util
from io import StringIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

SCENARIO = Path(__file__).resolve().parents[1] / "integration/ducklake-transactions/scenario.py"
spec = importlib.util.spec_from_file_location("ducklake_transactions", SCENARIO)
transactions = importlib.util.module_from_spec(spec)
spec.loader.exec_module(transactions)


class DuckLakeTransactionsTests(unittest.TestCase):
    def test_exact_oracle_rejects_partial_and_duplicate_results(self):
        for rows, diagnostic in (
            ([(1, 100), (2, 200)], "expected 125"),
            ([(1, 125), (1, 125), (2, 200)], "duplicate actual key"),
            ([(1, 125), (99, -999)], "missing key"),
        ):
            with self.subTest(rows=rows), self.assertRaisesRegex(AssertionError, diagnostic):
                transactions.check_rows("balances", [(1, 125), (2, 200)], rows)

    def test_barriers_accept_one_signal_and_timeout_when_missing(self):
        with tempfile.TemporaryDirectory() as folder, redirect_stdout(StringIO()):
            with patch.object(transactions, "COORD", Path(folder)):
                transactions.signal("staged")
                transactions.wait_for("staged")
                with self.assertRaises(FileExistsError):
                    transactions.signal("staged")
                with patch.object(transactions, "BARRIER_SECONDS", 0):
                    with self.assertRaisesRegex(TimeoutError, "missing timed out"):
                        transactions.wait_for("missing")

    def test_unexpected_or_absent_error_cannot_pass_denial_or_enable_retry(self):
        tokens = ("transaction conflict", "deleted from it")
        conflict = Mock(side_effect=RuntimeError("Transaction conflict: deleted from it"))
        with redirect_stdout(StringIO()) as output:
            transactions.expect_error("expected", RuntimeError, tokens, conflict)
        self.assertIn('"event": "expected"', output.getvalue())
        conflict.assert_called_once_with()
        with self.assertRaisesRegex(RuntimeError, "request timed out"):
            transactions.expect_error("unexpected", RuntimeError, tokens,
                                      Mock(side_effect=RuntimeError("request timed out")))
        with self.assertRaisesRegex(AssertionError, "unexpectedly succeeded"):
            transactions.expect_error("missing", RuntimeError, tokens, Mock())
