"""Publish Copiix position links and optional MT5 pending-order links."""

import argparse
from bisect import bisect_left, bisect_right
from collections import Counter
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
import re
import sys
import tempfile
import time


ORDER = re.compile(
    r"'(?P<account>[0-9]+)': order #(?P<ticket>[0-9]+) "
    r"(buy|sell)(?: (stop(?: limit)?|limit))? .+ done in "
)
MASTER_OPEN = re.compile(r"I send the command 'open'.*with the ticket '([^']+)'$")
SLAVE_OPEN = re.compile(
    r"The order was opened successfully: ([0-9]+) / Copiix Ticket : (\S+)"
    r"(?: / Position visible : (yes|no|n/a))?$"
)
DEAL = re.compile(
    r"'([0-9]+)': deal #[0-9]+ (buy|sell) \S+ (\S+) at \S+ "
    r"done \(based on order #([0-9]+)\)$"
)
MT4_ORDER = re.compile(
    r"^'([0-9]+)': order was opened\s*:\s*#([0-9]+) "
    r"(buy|sell)(?: (stop|limit))? \S+ (\S+) at \S+(?:\s|$)"
)
MT4_ACTIVATION = re.compile(
    r"^'([0-9]+)': order #([0-9]+) (buy|sell) (?:stop|limit) "
    r"\S+ (\S+) at \S+ activated at price \S+$"
)
# MT5 logs the broker position and Copiix ID together on reconciliation.
# An MT4 copy keeps its opening ticket when the pending order activates.
RECONCILED = re.compile(
    r"Ticket reconciled: order ([0-9]+) -> position ([0-9]+) "
    r"\(deal -?[0-9]+, copiix ticket ([^)]+)\)$"
)
WINDOW_MS = 100
# The broker confirmation can be logged just after Copiix sends the order.
PENDING_WINDOW_MS = 100
MT5_PENDING = re.compile(
    r"'([0-9]+)': order #([0-9]+) (buy|sell) (stop limit|stop|limit) "
    r"[0-9.]+(?: / [0-9.]+)? (\S+) at ([0-9]+(?:\.[0-9]+)?)(?: \([0-9.]+\))? done in "
)
MT4_PENDING = re.compile(
    r"^'([0-9]+)': order was opened\s*:\s*#([0-9]+) "
    r"(buy|sell) (stop|limit) [0-9.]+ (\S+) at ([0-9]+(?:\.[0-9]+)?)(?:\s|$)"
)
MT4_LOOKBACK_DAYS = 7
MT5_LOOKBACK_DAYS = 7
MAX_LINKS = 4096
PUBLISH_REPLACE_ATTEMPTS = 5
PUBLISH_REPLACE_DELAY_SECONDS = 0.05


def events(path, source, pattern, day):
    with path.open("rb") as stream:
        raw = stream.read()
    if raw.startswith(b"\xff\xfe"):
        raw = raw[:len(raw) - len(raw) % 2].decode("utf-16")
    else:
        raw = raw.decode("utf-8-sig")
    # MT5 may still be appending the last record.
    lines = raw.splitlines()
    if lines and not raw.endswith("\n"):
        lines.pop()
    for line in lines:
        if path.parent.parent.name == "MQL4" or source == "":
            fields = line.split("\t", 2)
            if len(fields) != 3 or not fields[2].startswith(source):
                continue
            clock, message = fields[1], fields[2]
        else:
            fields = line.split("\t", 4)
            if len(fields) != 5 or not fields[3].startswith(source):
                continue
            clock, message = fields[2], fields[4]
        match = pattern.search(message.strip())
        if match and re.fullmatch(r"\d\d:\d\d:\d\d\.\d{3}", clock):
            hours, minutes, seconds, ms = (int(part) for part in re.split("[:.]", clock))
            timestamp = ((day.toordinal() * 24 + hours) * 3600 + minutes * 60 + seconds) * 1000 + ms
            yield timestamp, match.groups()


def safe_events(path, source, pattern, day, failed):
    try:
        return list(events(path, source, pattern, day))
    except (OSError, UnicodeError) as error:
        failed.append((str(path), type(error).__name__))
        return []


def journal_events(terminal, platform, name, day, failed):
    path = terminal / "logs" / name
    if platform == "MQL5":
        orders = safe_events(path, "Trades", ORDER, day, failed)
        deals = safe_events(path, "Trades", DEAL, day, failed)
        return orders, deals

    opened = safe_events(path, "", MT4_ORDER, day, failed)
    activated = safe_events(path, "", MT4_ACTIVATION, day, failed)
    orders = [(stamp, (account, ticket, side, kind))
              for stamp, (account, ticket, side, kind, _) in opened]
    deals = [(stamp, (account, side, symbol, ticket))
             for stamp, (account, ticket, side, kind, symbol) in opened if not kind]
    for stamp, (account, ticket, side, symbol) in activated:
        orders.append((stamp, (account, ticket, side, None)))
        deals.append((stamp, (account, side, symbol, ticket)))
    return orders, deals


def collect(master, slave, master_account, slave_account, days):
    orders, sends, copies, pending_copies = [], {}, {}, {}
    master_links, slave_links = {}, {}
    mt4_open_links = {}
    slave_trade_tickets = set()
    failed = []
    master_platform = "MQL4" if (master / "MQL4").is_dir() else "MQL5"
    slave_platform = "MQL4" if (slave / "MQL4").is_dir() else "MQL5"
    master_source = "Copiix " if master_platform == "MQL4" else "Copiix ("
    slave_source = "Copiix " if slave_platform == "MQL4" else "Copiix ("
    for day in sorted(set(days)):
        name = day.strftime("%Y%m%d.log")
        journal, master_deals = journal_events(master, master_platform, name, day, failed)
        slave_journal, slave_deals = journal_events(slave, slave_platform, name, day, failed)
        master_experts = master / master_platform / "logs" / name
        slave_experts = slave / slave_platform / "logs" / name
        outbound = safe_events(master_experts, master_source, MASTER_OPEN, day, failed)
        inbound = safe_events(slave_experts, slave_source, SLAVE_OPEN, day, failed)
        master_reconciled = safe_events(master_experts, master_source, RECONCILED, day, failed)
        slave_reconciled = safe_events(slave_experts, slave_source, RECONCILED, day, failed)
        orders.extend((stamp, int(ticket), side, kind, None)
                      for stamp, (account, ticket, side, kind) in journal
                      if account == master_account)
        orders.extend((stamp, int(ticket), side, None, symbol)
                      for stamp, (account, side, symbol, ticket) in master_deals
                      if account == master_account)
        slave_orders = {}
        slave_market_sides = {}
        for _, (account, ticket, side, kind) in slave_journal:
            if account == slave_account:
                if kind:
                    slave_orders.setdefault(ticket, set()).add((side, kind, None))
                # Market execution is independently confirmed by the broker.
                if not kind:
                    slave_trade_tickets.add(int(ticket))
                    slave_market_sides.setdefault(ticket, set()).add(side)
        for _, (account, side, symbol, ticket) in slave_deals:
            if account != slave_account:
                continue
            # A broker deal also confirms execution of an activated pending order.
            slave_trade_tickets.add(int(ticket))
            if side in slave_market_sides.get(ticket, ()):
                slave_orders.setdefault(ticket, set()).add((side, None, symbol))
        for stamp, (copy_id,) in outbound:
            sends.setdefault(copy_id, stamp)
        for _, (ticket, copy_id, visibility) in inbound:
            order_types = frozenset(slave_orders.get(ticket, ()))
            evidence = (int(ticket), order_types)
            pending_copies.setdefault(copy_id, set()).add(evidence)
            if visibility is None:
                # Preserve the established position-link evidence.
                copies.setdefault(copy_id, set()).add(evidence)
                if slave_platform == "MQL4":
                    mt4_open_links.setdefault(copy_id, set()).add(int(ticket))
        for _, (order, position, copy_id) in master_reconciled:
            if order == position:
                master_links.setdefault(copy_id, set()).add(int(position))
        for _, (order, position, copy_id) in slave_reconciled:
            if order == position:
                slave_links.setdefault(copy_id, set()).add(int(position))
    for copy_id, tickets in mt4_open_links.items():
        slave_links.setdefault(copy_id, set()).update(tickets)
    direct = set()
    for copy_id in master_links.keys() & slave_links.keys():
        if len(master_links[copy_id]) == len(slave_links[copy_id]) == 1:
            master_ticket = next(iter(master_links[copy_id]))
            slave_ticket = next(iter(slave_links[copy_id]))
            if slave_ticket in slave_trade_tickets:
                direct.add((master_ticket, slave_ticket))
    return orders, sends, copies, pending_copies, direct, failed


def unique_links(links):
    # An inconsistent ID or conflicting log must never create an authoritative link.
    masters = Counter(master for master, _ in links)
    slaves = Counter(slave for _, slave in links)
    return sorted((master, slave) for master, slave in links
                  if masters[master] == 1 and slaves[slave] == 1)[-MAX_LINKS:]


def correlate(orders, sends, copies, *, pending_only=False):
    # Index by the same PC clock on the Master. A Copiix ID identifies the
    # Slave ticket directly, but association with the Master ticket is inferred.
    orders = sorted(set(orders), key=lambda event: event[0])
    times = [event[0] for event in orders]
    candidates = {}
    for copy_id, sent in sends.items():
        start = bisect_left(times, sent - WINDOW_MS)
        end = bisect_right(times, sent)
        candidates[copy_id] = {}
        for _, ticket, side, kind, symbol in orders[start:end]:
            candidates[copy_id].setdefault(ticket, set()).add((side, kind, symbol))
    claims = Counter(ticket for group in candidates.values() for ticket in group)
    slave_claims = Counter(ticket for group in copies.values() for ticket, _ in group)
    links = []
    for copy_id, group in candidates.items():
        slave_group = copies.get(copy_id, set())
        if len(group) == len(slave_group) == 1:
            (master_ticket, master_order_types), = group.items()
            (slave_ticket, slave_order_types), = slave_group
            compatible = any(
                (not pending_only or kind is not None) and (side, kind, symbol) in slave_order_types
                for side, kind, symbol in master_order_types
            )
            if (compatible
                    and claims[master_ticket] == slave_claims[slave_ticket] == 1):
                links.append((master_ticket, slave_ticket))
    return sorted(links)[-MAX_LINKS:]


def pending_journal(terminal, account, days, failed):
    mt4 = (terminal / "MQL4").is_dir()
    pattern, source = (MT4_PENDING, "") if mt4 else (MT5_PENDING, "Trades")
    confirmed = set()
    for day in sorted(set(days)):
        file = terminal / "logs" / day.strftime("%Y%m%d.log")
        for stamp, (login, ticket, side, kind, symbol, price) in safe_events(
            file, source, pattern, day, failed
        ):
            if login == account:
                # Decimal preserves the quoted entry across different digit counts.
                confirmed.add((stamp, int(ticket), (side, kind, symbol, Decimal(price))))
    return sorted(confirmed)


def maximum_pending_matching(candidates, excluded=None):
    masters = {}

    def augment(slave, visited):
        for master in candidates[slave]:
            if (master, slave) == excluded or master in visited:
                continue
            visited.add(master)
            if master not in masters or augment(masters[master], visited):
                masters[master] = slave
                return True
        return False

    for slave in candidates:
        augment(slave, set())
    return masters


def unambiguous_pending_pairs(candidates):
    slaves_by_master = {}
    for slave, masters in candidates.items():
        for master in masters:
            slaves_by_master.setdefault(master, set()).add(slave)
    remaining = set(candidates)
    while remaining:
        first = remaining.pop()
        component = {}
        queue = [first]
        visited_masters = set()
        while queue:
            slave = queue.pop()
            component[slave] = candidates[slave]
            for master in candidates[slave] - visited_masters:
                neighbors = slaves_by_master[master] & remaining
                queue.extend(neighbors)
                remaining.difference_update(neighbors)
                visited_masters.add(master)

        # A pair is trustworthy only when every largest assignment needs it.
        try:
            matching = maximum_pending_matching(component)
            confirmed = [(master, slave) for master, slave in matching.items()
                         if len(maximum_pending_matching(component, (master, slave))) < len(matching)]
        except RecursionError:
            # Leave unusually large ambiguous groups unverified.
            continue
        yield from confirmed


def reconcile_pending(master_orders, slave_orders, sends, copies, saved=()):
    saved = set(saved)
    reserved_masters = {master for master, _ in saved}
    reserved_slaves = {slave for _, slave in saved}
    by_slave = {}
    for _, slave, signature in slave_orders:
        by_slave.setdefault(slave, set()).add(signature)
    slave_claims = Counter(slave for group in copies.values() for slave, _ in group)
    times = [stamp for stamp, _, _ in master_orders]
    candidates = {}
    for copy_id, sent in sends.items():
        group = copies.get(copy_id, ())
        if len(group) != 1:
            continue
        (slave, _), = group
        if slave in reserved_slaves or slave_claims[slave] != 1:
            continue
        signatures = by_slave.get(slave, ())
        start = bisect_left(times, sent - PENDING_WINDOW_MS)
        end = bisect_right(times, sent + PENDING_WINDOW_MS)
        for _, master, signature in master_orders[start:end]:
            if master not in reserved_masters and signature in signatures:
                candidates.setdefault(slave, set()).add(master)

    saved.update(unambiguous_pending_pairs(candidates))
    return unique_links(saved)


def read_records(path):
    with path.open(encoding="latin-1") as stream:
        return [line.rstrip("\r\n").split("|") for line in stream]


def open_master_positions(path, channel, account):
    try:
        records = read_records(path)
    except OSError:
        return None
    if len(records) < 2 or records[-1] != ["END"]:
        return None
    header = records[0]
    if (len(header) != 11 or header[:2] != ["META", "5"]
            or header[3] != channel or header[5] != account or header[9] != "1"):
        return None
    if not all(re.fullmatch(r"[0-9]+", header[i]) for i in (6, 7)):
        return None
    positions = set()
    pending_count = 0
    for row in records[1:-1]:
        if row[0] == "ORD" and len(row) == 9:
            pending_count += 1
            continue
        if row[0] != "POS" or len(row) != 8 or not re.fullmatch(r"[1-9][0-9]{0,19}", row[1]):
            return None
        if int(row[1]) in positions:
            return None
        positions.add(int(row[1]))
    if len(positions) != int(header[6]) or pending_count != int(header[7]):
        return None
    return positions


def retained_links(path, channel, master_account, slave_account, record_type="POS"):
    try:
        records = read_records(path)
    except FileNotFoundError:
        return set()
    header = ["META", "1", channel, master_account, slave_account]
    if (len(records) < 2 or len(records[0]) != 6
            or records[0][:5] != header or records[-1] != ["END"]):
        raise ValueError("Cabecera o final del índice no válido")
    links = set()
    for row in records[1:-1]:
        if (len(row) != 3 or row[0] != record_type
                or not all(re.fullmatch(r"[1-9][0-9]{0,19}", ticket) for ticket in row[1:])):
            raise ValueError(f"Registro {record_type} no válido en el índice")
        links.add((int(row[1]), int(row[2])))
    return links


def replace_with_retry(source, destination):
    """Atomically publish despite a short-lived reader on Windows."""
    for attempt in range(PUBLISH_REPLACE_ATTEMPTS):
        try:
            source.replace(destination)
            return
        except PermissionError:
            if attempt + 1 == PUBLISH_REPLACE_ATTEMPTS:
                raise
            time.sleep(PUBLISH_REPLACE_DELAY_SECONDS)


def publish(path, channel, master_account, slave_account, links, record_type="POS"):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="ascii", newline="\r\n", dir=path.parent, delete=False
    ) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(f"META|1|{channel}|{master_account}|{slave_account}|{int(time.time())}\n")
            for master, slave in links:
                stream.write(f"{record_type}|{master}|{slave}\n")
            stream.write("END\n")
            stream.close()
            replace_with_retry(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--master-data", type=Path, required=True)
    parser.add_argument("--slave-data", type=Path, required=True)
    parser.add_argument("--master-account", required=True)
    parser.add_argument("--slave-account", required=True)
    parser.add_argument("--channel", required=True)
    parser.add_argument("--common-files", type=Path, required=True)
    parser.add_argument("--date", type=date.fromisoformat, action="append")
    parser.add_argument("--interval", type=int, default=0,
                        help="Refresh every N seconds (5–60). Default: run once.")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--pending-links", action="store_true",
                        help="Also publish the separate MT5 pending-order index.")
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,32}", args.channel):
        parser.error("invalid channel")
    if any(not re.fullmatch(r"[1-9][0-9]{0,18}", a)
           for a in (args.master_account, args.slave_account)):
        parser.error("invalid account")
    if args.interval and not 5 <= args.interval <= 60:
        parser.error("--interval must be 0 or between 5 and 60")
    if args.master_data.resolve() == args.slave_data.resolve():
        parser.error("Master and Slave data directories must differ")
    output = (args.common_files / "CopyMonitorMulti" /
              f"CM_COPIIX_{args.channel}_{args.slave_account}.txt")
    snapshot = output.with_name(f"CM_{args.channel}.txt")
    mt4_slave = (args.slave_data / "MQL4").is_dir()
    if args.pending_links and mt4_slave:
        parser.error("--pending-links requires an MT5 Slave")
    pending_output = output.with_name(f"CM_COPIIX_ORD_{args.channel}_{args.slave_account}.txt")
    lookback = MT4_LOOKBACK_DAYS if mt4_slave else MT5_LOOKBACK_DAYS
    previous = None
    while True:
        today = date.today()
        days = args.date or [today - timedelta(days=offset) for offset in range(lookback)]
        orders, sends, copies, pending_copies, direct, failed = collect(
            args.master_data, args.slave_data, args.master_account, args.slave_account, days
        )
        # Reconciled IDs take precedence; legacy timing evidence is retained
        # only if it does not conflict with an exact Copiix-ID pair.
        inferred = set(correlate(orders, sends, copies))
        direct_masters = {master for master, _ in direct}
        direct_slaves = {slave for _, slave in direct}
        inferred = {(master, slave) for master, slave in inferred
                    if master not in direct_masters and slave not in direct_slaves}
        links = unique_links(direct | inferred)
        try:
            # The snapshot describes the MASTER, independently of Slave platform.
            # Explicit historical dry-runs remain diagnostic and never write.
            # All writes (including --date) must preserve existing active links.
            if not (args.dry_run and args.date):
                active = open_master_positions(snapshot, args.channel, args.master_account)
                if active is None:
                    warning = "Snapshot Master ausente, inválido o desconectado. Se conserva el índice."
                    if previous != warning:
                        print(warning, file=sys.stderr, flush=True)
                    previous = warning
                    if not args.interval:
                        return 1
                    time.sleep(args.interval)
                    continue
                saved = retained_links(output, args.channel, args.master_account, args.slave_account)
                # Never resolve conflicting claims arbitrarily.
                eligible = {pair for pair in saved | direct | inferred if pair[0] in active}
                links = unique_links(eligible)
            if not args.dry_run:
                publish(output, args.channel, args.master_account, args.slave_account, links)
            if args.pending_links:
                saved_pending = retained_links(pending_output, args.channel,
                                               args.master_account, args.slave_account, "ORD")
                pending = reconcile_pending(
                    pending_journal(args.master_data, args.master_account, days, failed),
                    pending_journal(args.slave_data, args.slave_account, days, failed),
                    sends, pending_copies, saved_pending,
                )
                if not args.dry_run:
                    publish(pending_output, args.channel, args.master_account,
                            args.slave_account, pending, "ORD")
                elif not args.interval:
                    for master, slave in sorted(pending):
                        print(f"ORD {master} -> {slave}")
            status = (len(links), failed)
            if status != previous:
                print(f"Copiix: {len(links)} pares; días omitidos: {failed}", flush=True)
            previous = status
            if args.dry_run and not args.interval:
                for master, slave in links:
                    print(f"{master} -> {slave}")
        except (OSError, ValueError) as error:
            print(f"No se pudo publicar el índice Copiix ({type(error).__name__}: {error}).",
                  file=sys.stderr, flush=True)
            if not args.interval:
                return 1
        if not args.interval:
            return 0
        time.sleep(args.interval)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(0)
