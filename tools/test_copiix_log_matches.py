"""Regression tests for the conservative Copiix log correlation."""

from datetime import date
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import copiix_log_matches_v1_37_fixed as fixed

from copiix_log_matches import (
    ORDER,
    collect,
    correlate,
    events,
    publish,
    replace_with_retry,
)


class CopiixLogMatchesTests(unittest.TestCase):
    def test_fixed_correlates_mt4_activation_with_market_copy_on_both_platforms(self):
        day = date(2026, 11, 11)
        filename = "20261111.log"

        def write_log(root, folder, lines):
            path = root / folder / filename
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("\n".join(lines) + "\n", encoding="utf-16")

        with tempfile.TemporaryDirectory() as directory:
            master = Path(directory) / "master"
            write_log(master, "logs", [
                "0\t12:00:00.000\t'123': order #101 sell stop 0.01 GBPUSD "
                "at 1.31538 activated at price 1.31536",
                "0\t12:01:00.000\t'123': order #102 sell stop 0.01 GBPUSD "
                "at 1.31538 activated at price 1.31533",
            ])
            write_log(master, "MQL4/logs", [
                "0\t12:00:00.079\tCopiix EURUSD,H1: I send the command 'open' "
                "to have the trade copied with the ticket 'copy-1'",
                "0\t12:01:00.001\tCopiix EURUSD,H1: I send the command 'open' "
                "to have the trade copied with the ticket 'copy-2'",
            ])
            master_mt5 = Path(directory) / "master_mt5"
            write_log(master_mt5, "logs", [
                "AB\t0\t12:00:00.000\tTrades\t'123': deal #301 sell 0.01 GBPUSD "
                "at 1.31536 done (based on order #101)",
                "AB\t0\t12:01:00.000\tTrades\t'123': deal #302 sell 0.01 GBPUSD "
                "at 1.31533 done (based on order #102)",
            ])
            write_log(master_mt5, "MQL5/logs", [
                "AB\t0\t12:00:00.079\tCopiix (EURUSD,H1)\tI send the command 'open' "
                "to have the trade copied with the ticket 'copy-1'",
                "AB\t0\t12:01:00.001\tCopiix (EURUSD,H1)\tI send the command 'open' "
                "to have the trade copied with the ticket 'copy-2'",
            ])
            for platform in ("MQL4", "MQL5"):
                with self.subTest(slave_platform=platform):
                    slave = Path(directory) / platform
                    journal, experts = [], []
                    for minute, ticket, copy_id, symbol in (
                        ("00", 201, "copy-1", "GBPUSD"),
                        ("01", 202, "copy-2", "GBPUSD"),
                    ):
                        stamp = f"12:{minute}:00.200"
                        opened = f"The order was opened successfully: {ticket} / Copiix Ticket : {copy_id}"
                        if platform == "MQL4":
                            journal.append(
                                f"0\t{stamp}\t'456': order was opened : #{ticket} "
                                f"sell 0.01 {symbol} at 1.31535"
                            )
                            experts.append(f"0\t{stamp}\tCopiix EURUSD,H1: {opened}")
                        else:
                            journal.extend([
                                f"AB\t0\t{stamp}\tTrades\t'456': order #{ticket} "
                                f"sell 0.01 / 0.01 {symbol} at market done in 20 ms",
                                f"AB\t0\t{stamp}\tTrades\t'456': deal #{ticket + 100} sell "
                                f"0.01 {symbol} at 1.31535 done (based on order #{ticket})",
                            ])
                            experts.append(f"AB\t0\t{stamp}\tCopiix (EURUSD,H1)\t{opened}")
                    write_log(slave, "logs", journal)
                    write_log(slave, f"{platform}/logs", experts)
                    for master_terminal in (master, master_mt5):
                        orders, sends, copies, direct, failed = fixed.collect(
                            master_terminal, slave, "123", "456", [day]
                        )
                        self.assertEqual(failed, [])
                        self.assertEqual(direct, set())
                        self.assertEqual(fixed.correlate(orders, sends, copies), [(101, 201), (102, 202)])

                    write_log(slave, "logs", [line.replace("GBPUSD", "EURUSD") for line in journal])
                    orders, sends, copies, _, _ = fixed.collect(master, slave, "123", "456", [day])
                    self.assertEqual(fixed.correlate(orders, sends, copies), [])

    def test_events_reads_utf16_and_ignores_partial_last_record(self):
        day = date(2026, 11, 11)
        complete = (
            "AB\t0\t12:34:56.789\tTrades\t"
            "'123': order #456 buy stop EURUSD at 1.2 done in 1 ms\r\n"
        )
        partial = (
            "AB\t0\t12:34:57.000\tTrades\t"
            "'123': order #999 sell limit EURUSD at 1.3 done in 1 ms"
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "journal.log"
            path.write_text(complete + partial, encoding="utf-16")

            parsed = list(events(path, "Trades", ORDER, day))

        self.assertEqual(
            parsed,
            [
                (
                    ((day.toordinal() * 24 + 12) * 3600 + 34 * 60 + 56) * 1000
                    + 789,
                    ("123", "456", "buy", "stop"),
                )
            ],
        )

    def test_log_reader_and_external_appender_do_not_block_each_other(self):
        day = date(2026, 11, 11)
        first = (
            "AB\t0\t12:34:56.789\tTrades\t"
            "'123': order #456 buy stop EURUSD at 1.2 done in 1 ms\r\n"
        )
        second = (
            "AB\t0\t12:34:57.000\tTrades\t"
            "'123': order #789 sell limit EURUSD at 1.3 done in 1 ms\r\n"
        )
        writer_code = (
            "import os, pathlib, sys; "
            "stream=pathlib.Path(sys.argv[1]).open('ab', buffering=0); "
            "print('READY', flush=True); "
            "sys.stdin.readline(); "
            "stream.write(sys.argv[2].encode('utf-16-le')); os.fsync(stream.fileno()); "
            "print('WROTE', flush=True); "
            "sys.stdin.readline(); stream.close()"
        )

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "journal.log"
            path.write_text(first, encoding="utf-16")
            writer = subprocess.Popen(
                [sys.executable, "-c", writer_code, str(path), second],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            try:
                self.assertEqual(writer.stdout.readline().strip(), "READY")

                # The reader can open and parse while another process keeps an
                # append handle alive.
                self.assertEqual(len(list(events(path, "Trades", ORDER, day))), 1)

                # A read handle opened exactly like events() must not prevent
                # that external process from appending and flushing a record.
                with path.open("rb") as reader:
                    writer.stdin.write("append\n")
                    writer.stdin.flush()
                    self.assertEqual(writer.stdout.readline().strip(), "WROTE")
                    self.assertTrue(reader.read(2).startswith(b"\xff\xfe"))

                parsed = list(events(path, "Trades", ORDER, day))
                self.assertEqual([groups[1] for _, groups in parsed], ["456", "789"])
            finally:
                if writer.stdin:
                    writer.stdin.write("close\n")
                    writer.stdin.flush()
                writer.communicate(timeout=5)

    @mock.patch("copiix_log_matches.time.sleep")
    @mock.patch("pathlib.Path.replace")
    def test_atomic_publish_retries_a_short_lived_reader(self, replace, sleep):
        replace.side_effect = [PermissionError("busy"), PermissionError("busy"), None]

        replace_with_retry(Path("temporary"), Path("published"))

        self.assertEqual(replace.call_count, 3)
        self.assertEqual(sleep.call_count, 2)

    def test_correlate_accepts_exact_pending_type_among_lifecycle_records(self):
        orders = [(1_000, 101, "buy", "stop")]
        sends = {"copy-1": 1_050}
        copies = {
            "copy-1": {
                (201, frozenset({("buy", "stop"), ("buy", None)})),
            }
        }

        self.assertEqual(correlate(orders, sends, copies), [(101, 201)])

    def test_collect_preserves_all_order_types_for_a_slave_ticket(self):
        parsed_logs = [
            [(1_000, ("111", "101", "buy", "stop"))],
            [
                (2_000, ("222", "201", "buy", "stop")),
                (3_000, ("222", "201", "buy", None)),
            ],
            [(1_050, ("copy-1",))],
            [(3_050, ("201", "copy-1"))],
        ]
        with mock.patch("copiix_log_matches.events", side_effect=parsed_logs):
            orders, sends, copies, failed = collect(
                Path("master"), Path("slave"), "111", "222", [date(2026, 11, 11)]
            )

        self.assertEqual(failed, [])
        self.assertEqual(
            copies,
            {"copy-1": {(201, frozenset({("buy", "stop"), ("buy", None)}))}},
        )
        self.assertEqual(correlate(orders, sends, copies), [(101, 201)])

    def test_correlate_rejects_wrong_type_and_market_orders(self):
        copies = {"copy-1": {(201, frozenset({("buy", "limit")}))}}
        self.assertEqual(
            correlate([(1_000, 101, "buy", "stop")], {"copy-1": 1_050}, copies),
            [],
        )
        self.assertEqual(
            correlate([(1_000, 101, "buy", None)], {"copy-1": 1_050}, copies),
            [],
        )

    def test_correlate_rejects_non_unique_master_or_slave_claims(self):
        order_types = frozenset({("buy", "stop")})
        self.assertEqual(
            correlate(
                [(1_000, 101, "buy", "stop"), (1_010, 102, "buy", "stop")],
                {"copy-1": 1_050},
                {"copy-1": {(201, order_types)}},
            ),
            [],
        )
        self.assertEqual(
            correlate(
                [(1_000, 101, "buy", "stop")],
                {"copy-1": 1_050, "copy-2": 1_050},
                {"copy-1": {(201, order_types)}, "copy-2": {(201, order_types)}},
            ),
            [],
        )

    def test_publish_writes_canonical_sorted_index(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "CM_COPIIX_CH_222.txt"
            publish(path, "CH", "111", "222", [(101, 201), (102, 202)])
            lines = path.read_text(encoding="ascii").splitlines()

        self.assertRegex(lines[0], r"^META\|1\|CH\|111\|222\|[0-9]+$")
        self.assertEqual(lines[1:], ["POS|101|201", "POS|102|202", "END"])


if __name__ == "__main__":
    unittest.main()
