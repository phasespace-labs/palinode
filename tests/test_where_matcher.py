"""The ``where`` matcher on its own: timestamps, dates, whitespace, time zones, non-scalars.

``palinode.core.where.matches_where`` is the one matcher every surface uses, but
the surfaces hand it the front matter in two shapes:

* ``GET /list`` parses the file, so a YAML timestamp arrives as a ``datetime``
  and a YAML date as a ``date``;
* search and the recency listing read the index's copy, which is the parsed
  front matter written as JSON with ``default=str``, so the same timestamp
  arrives as text with a space before the time.

Every rule below is checked against both shapes, built from the front matter by
the code the surfaces use (``parser.parse_frontmatter`` for the listing,
``reconcile.derive`` for the index). ``test_where_filter_edges.py`` and
``test_search_where_edges.py`` check that each surface reaches this matcher with
those shapes; the exhaustive matrices live here, where a case costs a parse and
not a store.

A value a save stores as text is written single-quoted, as ``POST /save``
writes it. Each docstring names the mutant it kills.
"""
from __future__ import annotations

import json
import os
import time
from collections.abc import Callable, Iterable
from functools import lru_cache

import pytest

from palinode.core import parser
from palinode.core.where import matches_where, parse_where
from palinode.indexer import reconcile


def _file(front_matter: str) -> str:
    return (
        "---\nid: insights-edge\ncategory: insights\ntype: Insight\n"
        f"{front_matter}---\n\nharborlight note\n"
    )


@lru_cache(maxsize=None)
def _listed(front_matter: str) -> dict:
    """The metadata ``GET /list`` matches: the parsed file."""
    return parser.parse_frontmatter(_file(front_matter))[0]


@lru_cache(maxsize=None)
def _indexed(front_matter: str) -> dict:
    """The metadata search matches: the index's JSON copy of the parsed file."""
    metadata = reconcile.derive("insights/edge.md", _file(front_matter)).metadata
    return json.loads(json.dumps(metadata, default=str))


_READERS: dict[str, Callable[[str], dict]] = {"list": _listed, "index": _indexed}
_READER_NAMES = list(_READERS)


def _selected(reader: str, records: dict[str, str], *entries: str) -> list[str]:
    """The names of the *records* (name -> front matter) that every entry selects."""
    conditions = parse_where(list(entries))
    read = _READERS[reader]
    return sorted(
        name for name, front_matter in records.items()
        if matches_where(read(front_matter), conditions)
    )


def _names(names: Iterable[str]) -> list[str]:
    return sorted(names)


class _LocalZone:
    """Run a block with the process in another local time zone, restored after.

    ``time.tzset`` changes the zone for the whole process, so these tests stay
    pure: no server, no client, no thread that could read the clock meanwhile.
    """

    def __init__(self, zone: str) -> None:
        self.zone = zone
        self.before: str | None = None

    def __enter__(self) -> None:
        self.before = os.environ.get("TZ")
        os.environ["TZ"] = self.zone
        time.tzset()

    def __exit__(self, *exc) -> None:
        if self.before is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = self.before
        time.tzset()


_needs_tzset = pytest.mark.skipif(not hasattr(time, "tzset"), reason="needs time.tzset")


# ── timestamps ──────────────────────────────────────────────────────────────

_INSTANT = "2026-03-01T10:00:00Z"
_INSTANT_SPELLINGS = [
    "2026-03-01T10:00:00+00:00",
    "2026-03-01 10:00:00+00:00",
    "2026-03-01T10:00:00Z",
    "2026-03-01T11:00:00+01:00",
    "2026-03-01T10:00:00.000000+00:00",
    "2026-03-01T10:00:00",
    "2026-03-01 10:00:00",
    "2026-03-01T10:00:00.000000",
    "2026-03-01T12:00:00+02:00",
    "2026-03-01 12:00:00+02:00",
]
_INSTANT_IDS = [
    "T-offset", "space-offset", "Z", "other-offset", "microseconds",
    "naive-T", "naive-space", "naive-microseconds", "plus-two", "space-plus-two",
]
# `_INSTANT` as YAML timestamps, which a parser turns into datetimes, and as the
# text a save writes; and one second later.
_STAMPED = {
    "yaml-naive": "due: 2026-03-01 10:00:00\n",
    "yaml-utc": "due: 2026-03-01T10:00:00Z\n",
    "yaml-plus-two": "due: 2026-03-01T12:00:00+02:00\n",
    "text-naive-T": "due: '2026-03-01T10:00:00'\n",
    "text-naive-space": "due: '2026-03-01 10:00:00'\n",
    "text-offset": "due: '2026-03-01T10:00:00+00:00'\n",
    "other": "due: '2026-03-01T10:00:01+00:00'\n",
}
_THE_INSTANT = _names(name for name in _STAMPED if name != "other")


@pytest.mark.parametrize("reader", _READER_NAMES)
@pytest.mark.parametrize("spelling", _INSTANT_SPELLINGS, ids=_INSTANT_IDS)
def test_every_spelling_of_an_instant_selects_every_way_it_is_stored(reader, spelling):
    """A stored value with no offset equals an entry with one, and the other way
    round. Kills any change that compares a timestamp by its text, or by one
    spelling: the instant dropped, the ``[T ]`` pattern narrowed, ``Z``
    unsupported, a missing offset left unread."""
    assert _selected(reader, _STAMPED, f"due={spelling}") == _THE_INSTANT


@pytest.mark.parametrize("reader", _READER_NAMES)
def test_a_different_instant_selects_neither(reader):
    """Kills the instant comparison collapsing to a prefix or to a date match."""
    assert _selected(reader, _STAMPED, "due=2026-03-01T10:00:02Z") == []
    assert _selected(reader, _STAMPED, "due=2026-03-01T10:00:02") == []


@pytest.mark.parametrize("reader", _READER_NAMES)
def test_a_value_with_no_offset_is_not_read_in_the_offset_of_the_other(reader):
    """Kills a missing offset being compared by its wall clock: ten o'clock at
    ``+02:00`` is eight o'clock UTC, and nothing was stored then."""
    assert _selected(reader, _STAMPED, "due=2026-03-01T10:00:00+02:00") == []
    assert _selected(reader, _STAMPED, "due=2026-03-01T08:00:00") == []


@_needs_tzset
@pytest.mark.parametrize("reader", _READER_NAMES)
@pytest.mark.parametrize("zone", ["Europe/Warsaw", "America/New_York", "Asia/Kolkata"])
def test_a_value_with_no_offset_is_utc_in_every_local_zone(reader, zone):
    """Kills a missing offset being read in the machine's zone, which a laptop
    set to UTC would never show."""
    reader_fn = _READERS[reader]
    with _LocalZone(zone):
        # Read inside the zone too: the cache would otherwise hide a reader that
        # depends on it.
        conditions = parse_where([f"due={_INSTANT}"])
        found = sorted(
            name for name, fm in _STAMPED.items()
            if matches_where(reader_fn.__wrapped__(fm), conditions)
        )

    assert found == _THE_INSTANT


@pytest.mark.parametrize("reader", _READER_NAMES)
@pytest.mark.parametrize("spelling", ["2026-04-01 11:00:00+01:00", "2026-04-01T10:00:00"])
def test_a_list_of_timestamps_matches_by_element_as_an_instant(reader, spelling):
    """Kills list elements being compared by text while scalars compare as instants.
    The second element has no offset."""
    records = {
        "many": "due:\n- 2026-03-01T10:00:00Z\n- 2026-04-01 10:00:00\n",
        "one": "due: 2026-05-01T10:00:00Z\n",
    }

    assert _selected(reader, records, f"due={spelling}") == ["many"]


# ── dates ───────────────────────────────────────────────────────────────────

# `day` in the spellings a date takes, around 12 October 2026 (UTC).
_DAYS = {
    "date": "day: 2026-10-12\n",
    "text-date": 'day: "2026-10-12"\n',
    "midnight-utc": "day: 2026-10-12T00:00:00Z\n",
    "midnight-naive": "day: 2026-10-12 00:00:00\n",
    "ten": "day: 2026-10-12T10:00:00Z\n",
    "last-second": "day: 2026-10-12T23:59:59Z\n",
    "next-day": "day: 2026-10-13T00:00:00Z\n",
    "compact": "day: 20261012\n",
    "week": "day: 2026-W42\n",
    "basic": "day: 20261012T000000Z\n",
}
_THE_DAY = ["date", "text-date", "midnight-utc", "midnight-naive", "ten", "last-second"]
_MIDNIGHT = ["date", "text-date", "midnight-utc", "midnight-naive"]

DAY_CASES = [
    ("day=2026-10-12", _THE_DAY),
    ("day=2026-10-13", ["next-day"]),
    ("day=2026-10-12T00:00:00Z", _MIDNIGHT),
    ("day=2026-10-12T00:00:00", _MIDNIGHT),
    ("day=2026-10-12 00:00:00+00:00", _MIDNIGHT),
    ("day=2026-10-12T02:00:00+02:00", _MIDNIGHT),
    ("day=2026-10-12T10:00:00Z", ["ten"]),
    ("day=2026-10-12T23:59:59Z", ["last-second"]),
    ("day=20261012", ["compact"]),
    ("day=2026-W42", ["week"]),
    ("day=20261012T000000Z", ["basic"]),
]


@pytest.mark.parametrize("reader", _READER_NAMES)
@pytest.mark.parametrize("entry, expected", DAY_CASES)
def test_dates_and_timestamps_read_as_the_date_window_reads_them(reader, entry, expected):
    """A date or a timestamp V matches as ``in_date_window(stored, V, V)`` keeps it:
    a timestamp V only that instant, a bare date V any time on that UTC day, and a
    stored bare date is midnight UTC. ``20261012``, ``2026-W42`` (Monday 12 October)
    and ``20261012T000000Z`` are text, which the window would read as dates.

    Kills the date gate being dropped on either side, a bare date V read as one
    instant or a timestamp V read as a day, a stored bare date left as text, and
    the end of the day being a day early or late."""
    assert _selected(reader, _DAYS, entry) == _names(expected)


@pytest.mark.parametrize("reader", _READER_NAMES)
@pytest.mark.parametrize("value", ["2026-02-30", "2026-13-45", "2026-00-10"])
def test_an_invalid_date_matches_only_equal_text(reader, value):
    """Kills an invalid date being rolled over to a real one (30 February to
    2 March), or compared by its first ten characters."""
    records = {
        "same": f'd: "{value}"\n',
        "timed": f'd: "{value}T10:00:00Z"\n',
        "march": 'd: "2026-03-02"\n',
        "ok": 'd: "2026-02-28"\n',
    }

    assert _selected(reader, records, f"d={value}") == ["same"]
    assert _selected(reader, records, f"d={value}T10:00:00Z") == ["timed"]
    assert _selected(reader, records, "d=2026-03-02") == ["march"]
    assert _selected(reader, records, "d=2026-02-28") == ["ok"]


@pytest.mark.parametrize("reader", _READER_NAMES)
def test_an_hour_without_minutes_is_text(reader):
    """A time needs hh:mm to be read, so ``2026-10-12T10`` is no date: it selects
    itself, and the day does not select it."""
    records = {"hour": 'd: "2026-10-12T10"\n', "full": "d: 2026-10-12T10:00:00Z\n"}

    assert _selected(reader, records, "d=2026-10-12T10") == ["hour"]
    assert _selected(reader, records, "d=2026-10-12") == ["full"]
    assert _selected(reader, records, "d=2026-10-12T10:00:00Z") == ["full"]


@pytest.mark.parametrize("reader", _READER_NAMES)
def test_the_last_microsecond_of_the_day_is_in_the_day(reader):
    """Kills the end of the day being cut at the second, or a microsecond early."""
    records = {"last": "d: 2026-10-12T23:59:59.999999Z\n", "next": "d: 2026-10-13T00:00:00Z\n"}

    assert _selected(reader, records, "d=2026-10-12") == ["last"]


@pytest.mark.parametrize("reader", _READER_NAMES)
def test_fractions_of_a_second_are_compared_exactly_against_a_timestamp(reader):
    """Kills fractions being dropped or rounded before the comparison."""
    records = {
        "half": "d: 2026-10-12T10:00:00.500000Z\n",
        "half-offset": 'd: "2026-10-12T12:00:00.5+02:00"\n',
        "whole": "d: 2026-10-12T10:00:00Z\n",
        "micro": "d: 2026-10-12T10:00:00.000001Z\n",
    }

    assert _selected(reader, records, "d=2026-10-12T10:00:00.5Z") == ["half", "half-offset"]
    assert _selected(reader, records, "d=2026-10-12T10:00:00Z") == ["whole"]
    assert _selected(reader, records, "d=2026-10-12T10:00:00.000001Z") == ["micro"]


@_needs_tzset
@pytest.mark.parametrize("reader", _READER_NAMES)
@pytest.mark.parametrize(
    "zone", ["UTC", "Europe/Warsaw", "America/New_York", "Asia/Kolkata", "Pacific/Auckland"]
)
def test_a_day_is_the_utc_day_and_not_the_local_one(reader, zone):
    """``00:30+02:00`` on the 12th is the 11th in UTC; ``23:30-02:00`` on the 11th
    is the 12th. Kills the day being cut in the machine's zone or in the stored
    offset."""
    records = {"early": 'd: "2026-10-12T00:30+02:00"\n', "late": 'd: "2026-10-11T23:30-02:00"\n'}
    reader_fn = _READERS[reader]
    with _LocalZone(zone):
        read = {name: reader_fn.__wrapped__(fm) for name, fm in records.items()}
        on_the_12th = [n for n, m in read.items() if matches_where(m, [("d", "2026-10-12")])]
        on_the_11th = [n for n, m in read.items() if matches_where(m, [("d", "2026-10-11")])]

    assert on_the_12th == ["late"]
    assert on_the_11th == ["early"]


@pytest.mark.parametrize("reader", _READER_NAMES)
def test_a_day_selects_a_list_when_one_element_is_on_it(reader):
    """Kills a list needing every element on the day, or only its first or last."""
    records = {
        "middle": "d:\n- 2026-10-11T23:59:59Z\n- 2026-10-12T08:00:00Z\n- 2026-10-13T00:00:00Z\n",
        "by-offset": 'd:\n- "2026-10-12T00:30+02:00"\n- "2026-10-13T01:00+02:00"\n',
        "none": "d:\n- 2026-10-11T23:59:59Z\n- 2026-10-13T00:00:00Z\n",
        "offset-none": 'd:\n- "2026-10-12T00:30+02:00"\n- "2026-10-13T02:00+02:00"\n',
    }

    assert _selected(reader, records, "d=2026-10-12") == ["by-offset", "middle"]


# ── the edges of the calendar ───────────────────────────────────────────────

# Valid ISO values whose UTC reading falls outside years 1 to 9999. They are not dates
# to compare, so they are text, like any value that is not a date.
_EARLY = "0001-01-01T00:00+01:00"
_LATE = "9999-12-31T23:59-01:00"
_EXTREMES = {"early": _EARLY, "late": _LATE}
_ON_THE_DAY = "2026-10-12T05:00:00Z"


@pytest.mark.parametrize("extreme", _EXTREMES.values(), ids=_EXTREMES.keys())
def test_an_extreme_stored_value_is_text_and_never_raises(extreme):
    """Moving the value to UTC overflows, so it is text and the matcher does not
    raise. Kills the date comparison catching ``ValueError`` only."""
    assert matches_where({"d": extreme}, [("d", "2026-10-12")]) is False
    assert matches_where({"d": extreme}, [("d", extreme)]) is True
    assert matches_where({"d": [extreme, "2026-10-12"]}, [("d", "2026-10-12")]) is True


@pytest.mark.parametrize("extreme", _EXTREMES.values(), ids=_EXTREMES.keys())
def test_an_extreme_entry_is_text_and_never_raises(extreme):
    """Moving the entry to UTC overflows, so it is text and the matcher does not
    raise for any record that has the key. Kills the date comparison catching
    ``ValueError`` only."""
    assert matches_where({"d": "2026-10-12"}, [("d", extreme)]) is False
    assert matches_where({"d": [_ON_THE_DAY, extreme]}, [("d", extreme)]) is True


# Records with an extreme `d`, alone and in a list beside a date on 12 October.
_EXTREME_RECORDS = {
    "on-the-day": f"status: open\nd: {_ON_THE_DAY}\n",
    "elsewhere": "status: open\nd: 2026-10-13T05:00:00Z\n",
}
for _tag, _value in _EXTREMES.items():
    _EXTREME_RECORDS[_tag] = f'status: open\nd: "{_value}"\n'
    _EXTREME_RECORDS[f"{_tag}-then-day"] = f'status: open\nd:\n- "{_value}"\n- {_ON_THE_DAY}\n'
    _EXTREME_RECORDS[f"day-then-{_tag}"] = f'status: open\nd:\n- {_ON_THE_DAY}\n- "{_value}"\n'
_THE_DAY_AND_ITS_LISTS = _names(
    ["on-the-day"] + [f"{t}-then-day" for t in _EXTREMES] + [f"day-then-{t}" for t in _EXTREMES]
)


@pytest.mark.parametrize("reader", _READER_NAMES)
def test_a_record_with_an_extreme_value_fails_only_a_date_condition(reader):
    """The extreme record is selected by another condition, and is not a date on
    12 October."""
    assert _selected(reader, _EXTREME_RECORDS, "status=open") == _names(_EXTREME_RECORDS)
    found = _selected(reader, _EXTREME_RECORDS, "d=2026-10-12")
    assert "early" not in found and "late" not in found


@pytest.mark.parametrize("reader", _READER_NAMES)
def test_an_extreme_value_in_a_list_does_not_hide_the_element_that_matches(reader):
    """An extreme element must not stop the next one being read."""
    assert _selected(reader, _EXTREME_RECORDS, "d=2026-10-12") == _THE_DAY_AND_ITS_LISTS
    assert _selected(
        reader, _EXTREME_RECORDS, "status=open", "d=2026-10-12"
    ) == _THE_DAY_AND_ITS_LISTS
    assert _selected(reader, _EXTREME_RECORDS, "d=2026-10-12", "status=resolved") == []


@pytest.mark.parametrize("reader", _READER_NAMES)
@pytest.mark.parametrize("tag", _EXTREMES)
def test_an_extreme_entry_selects_the_records_whose_text_equals_it(reader, tag):
    """The entry is text, so it selects the records that hold exactly it and no
    date, including a record that holds a date before the equal text: comparing
    the entry with that date must not raise."""
    found = _selected(reader, _EXTREME_RECORDS, f"d={_EXTREMES[tag]}")

    assert found == _names([tag, f"{tag}-then-day", f"day-then-{tag}"])


@pytest.mark.parametrize(
    "stored, entry",
    [
        ("0001-01-01T00:00:00Z", "0001-01-01"),
        ("0001-01-01T00:00:00+00:00", "0001-01-01T00:00:00Z"),
        ("9999-12-31T23:59:59Z", "9999-12-31"),
        ("9999-12-31T23:59:59.999999+00:00", "9999-12-31"),
    ],
)
def test_the_first_and_last_instants_of_the_calendar_are_still_dates(stored, entry):
    """A guard that must keep passing. Kills the out-of-range fallback
    reaching every value in years 1 and 9999 instead of those that overflow."""
    assert matches_where({"d": stored}, [("d", entry)]) is True


# ── whitespace around a date ────────────────────────────────────────────────

_PADDINGS = [" ", "\t"]
_PADDING_IDS = ["space", "tab"]


@pytest.mark.parametrize("padding", _PADDINGS, ids=_PADDING_IDS)
@pytest.mark.parametrize("side", ["before", "after"])
def test_whitespace_around_a_bare_date_entry_is_ignored(padding, side):
    """The date window strips its bounds, so ``where`` does too: a padded bare date
    still selects any time on its UTC day. Kills the date test reading the entry
    unstripped."""
    entry = padding + "2026-10-12" if side == "before" else "2026-10-12" + padding

    assert matches_where({"d": "2026-10-12T15:00:00Z"}, [("d", entry)]) is True
    assert matches_where({"d": "2026-10-12T00:00:00Z"}, [("d", entry)]) is True
    assert matches_where({"d": "2026-10-13T00:00:00Z"}, [("d", entry)]) is False
    assert matches_where({"d": "2026-10-11T23:59:59Z"}, [("d", entry)]) is False


@pytest.mark.parametrize("padding", _PADDINGS, ids=_PADDING_IDS)
@pytest.mark.parametrize("side", ["before", "after"])
def test_whitespace_around_a_stored_bare_date_is_ignored_and_it_is_midnight(padding, side):
    """A stored bare date with padding is still midnight UTC, as the window reads
    it. Kills the date test reading the stored value unstripped, and a padded date
    being read as a whole day."""
    stored = padding + "2026-10-12" if side == "before" else "2026-10-12" + padding

    assert matches_where({"d": stored}, [("d", "2026-10-12")]) is True
    assert matches_where({"d": stored}, [("d", "2026-10-12T00:00:00Z")]) is True
    assert matches_where({"d": stored}, [("d", "2026-10-12T10:00:00Z")]) is False
    assert matches_where({"d": stored}, [("d", "2026-10-13")]) is False
    assert matches_where({"d": [stored, "2026-10-20"]}, [("d", "2026-10-12")]) is True


@pytest.mark.parametrize("padding", _PADDINGS, ids=_PADDING_IDS)
def test_a_leading_whitespace_on_a_timestamp_is_ignored_on_either_side(padding):
    """Kills the date test reading a timestamp unstripped at its start."""
    spelled = padding + "2026-10-12T10:00:00Z"

    assert matches_where({"d": "2026-10-12T10:00:00Z"}, [("d", spelled)]) is True
    assert matches_where({"d": spelled}, [("d", "2026-10-12T10:00:00Z")]) is True
    assert matches_where({"d": spelled}, [("d", "2026-10-12")]) is True
    assert matches_where({"d": spelled}, [("d", "2026-10-12T10:00:01Z")]) is False
    assert matches_where({"d": "2026-10-12T10:00:01Z"}, [("d", spelled)]) is False


@pytest.mark.parametrize("padding", [" ", "\n", "\t"], ids=["space", "newline", "tab"])
def test_a_trailing_whitespace_on_a_timestamp_is_ignored_on_either_side(padding):
    """Kills the date test reading a timestamp unstripped at its end, including the
    newline that ``.`` in the date pattern does not match."""
    spelled = "2026-10-12T10:00" + padding

    assert matches_where({"d": "2026-10-12T10:00:00Z"}, [("d", spelled)]) is True
    assert matches_where({"d": spelled}, [("d", "2026-10-12T10:00:00Z")]) is True
    assert matches_where({"d": spelled}, [("d", "2026-10-12")]) is True
    assert matches_where({"d": spelled}, [("d", "2026-10-12T10:01:00Z")]) is False


def test_a_space_before_an_offset_is_still_a_timestamp():
    """A guard that must keep passing: the YAML timestamp form, read as 08:00Z.
    Kills a date pattern that refuses any inner space."""
    spelled = "2026-10-12T10:00:00 +02:00"

    assert matches_where({"d": spelled}, [("d", "2026-10-12T08:00:00Z")]) is True
    assert matches_where({"d": "2026-10-12T08:00:00Z"}, [("d", spelled)]) is True
    assert matches_where({"d": spelled}, [("d", "2026-10-12T10:00:00Z")]) is False


def test_trailing_junk_after_a_timestamp_keeps_it_text():
    """A guard that must keep passing. Kills a date test that stops reading at the
    first character it cannot parse."""
    junk = "2026-10-12T10:00x"

    assert matches_where({"d": junk}, [("d", "2026-10-12T10:00:00Z")]) is False
    assert matches_where({"d": junk}, [("d", "2026-10-12")]) is False
    assert matches_where({"d": "2026-10-12T10:00:00Z"}, [("d", junk)]) is False
    assert matches_where({"d": junk}, [("d", junk)]) is True


@pytest.mark.parametrize("blank", ["   ", "\t", " \n "], ids=["spaces", "tab", "mixed"])
def test_a_value_of_only_whitespace_never_matches_a_date(blank):
    """A guard that must keep passing. Kills a stripped empty string being read as
    a date, or as the start or end of a day."""
    assert matches_where({"d": blank}, [("d", "2026-10-12")]) is False
    assert matches_where({"d": "2026-10-12"}, [("d", blank)]) is False
    assert matches_where({"d": blank}, [("d", "2026-10-12T00:00:00Z")]) is False


# `day` stored with whitespace around a date, a timestamp, and junk.
_PADDED = {
    "trail-date": 'day: "2026-10-12 "\n',
    "lead-date": 'day: " 2026-10-12"\n',
    "tab-date": 'day: "2026-10-12\\t"\n',
    "lead-timed": 'day: " 2026-10-12T10:00:00Z"\n',
    "trail-timed": 'day: "2026-10-12T10:00:00Z "\n',
    "newline-timed": 'day: "2026-10-12T10:00\\n"\n',
    "offset": 'day: "2026-10-12T10:00:00 +02:00"\n',
    "junk": 'day: "2026-10-12T10:00x"\n',
    "blank": 'day: "   "\n',
    "date": "day: 2026-10-12\n",
    "ten": "day: 2026-10-12T10:00:00Z\n",
}
_PADDED_DATES = ["trail-date", "lead-date", "tab-date", "date"]
_PADDED_TEN = ["lead-timed", "trail-timed", "newline-timed", "ten"]
_PADDED_THE_DAY = _PADDED_DATES + _PADDED_TEN + ["offset"]

PADDED_CASES = [
    ("day=2026-10-12", _PADDED_THE_DAY),
    ("day=2026-10-12 ", _PADDED_THE_DAY),
    ("day= 2026-10-12", _PADDED_THE_DAY),
    ("day=2026-10-12\t", _PADDED_THE_DAY),
    ("day=2026-10-12T00:00:00Z", _PADDED_DATES),
    ("day= 2026-10-12T00:00:00Z", _PADDED_DATES),
    ("day=2026-10-12T10:00:00Z", _PADDED_TEN),
    ("day= 2026-10-12T10:00:00Z", _PADDED_TEN),
    ("day=2026-10-12T10:00 ", _PADDED_TEN),
    ("day=2026-10-12T08:00:00Z", ["offset"]),
    ("day=2026-10-12T10:00x", ["junk"]),
    ("day=   ", ["blank"]),
    ("day=2026-10-13", []),
]


@pytest.mark.parametrize("reader", _READER_NAMES)
@pytest.mark.parametrize("entry, expected", PADDED_CASES)
def test_whitespace_around_a_date_does_not_change_what_is_selected(reader, entry, expected):
    """Padded dates and timestamps are read as the window reads them, on the stored
    side and the entry side alike; junk and blanks stay text, a space before an
    offset stays a timestamp. Kills the date test reading either side unstripped,
    and a date pattern that refuses an inner space."""
    assert _selected(reader, _PADDED, entry) == _names(expected)


@pytest.mark.parametrize(
    "stored, entry, expected",
    [
        ("ready ", "ready", False),
        (" ready", "ready", False),
        ("ready", "ready ", False),
        ("ready ", "ready ", True),
        ("2026-10-12 ", "2026-10-12 ", True),
        ("20261012 ", "20261012", False),
    ],
)
def test_text_that_is_not_a_date_is_compared_exactly(stored, entry, expected):
    """A guard that must keep passing: only the date test ignores whitespace. Kills
    the strip being applied to the equality comparison."""
    assert matches_where({"k": stored}, [("k", entry)]) is expected


@pytest.mark.parametrize("reader", _READER_NAMES)
@pytest.mark.parametrize(
    "stored, entry, expected",
    [
        ("ready ", "ready", False),
        (" ready", "ready", False),
        ("ready", "ready ", False),
        ("ready ", "ready ", True),
    ],
)
def test_stored_text_that_is_not_a_date_is_compared_exactly(reader, stored, entry, expected):
    """The same, through both readers: neither strips a quoted value."""
    records = {"plain": f'status: "{stored}"\n'}

    assert (_selected(reader, records, f"status={entry}") == ["plain"]) is expected


# ── non-scalar values ───────────────────────────────────────────────────────

_SHAPED = {
    "null": "owner:\n",
    "mapping": "meta:\n  name: alice\n",
    "mappings": "reviewers:\n- name: alice\n- name: bob\n",
    "mixed": "reviewers:\n- alice\n- name: bob\n- null\n- - carol\n",
}


@pytest.mark.parametrize("reader", _READER_NAMES)
@pytest.mark.parametrize("entry", ["owner=None", "owner=null", "owner=~", "owner=owner"])
def test_a_null_value_never_matches(reader, entry):
    """Kills ``_as_text`` turning ``None`` into the string ``"None"``."""
    assert _selected(reader, _SHAPED, entry) == []


@pytest.mark.parametrize("reader", _READER_NAMES)
@pytest.mark.parametrize(
    "entry", ["meta=alice", "meta=name", "meta=name: alice", "meta={'name': 'alice'}"]
)
def test_a_mapping_value_never_matches(reader, entry):
    """Kills a mapping being matched by its keys, values or Python text."""
    assert _selected(reader, _SHAPED, entry) == []


@pytest.mark.parametrize("reader", _READER_NAMES)
@pytest.mark.parametrize(
    "entry", ["reviewers=alice", "reviewers=name", "reviewers={'name': 'alice'}"]
)
def test_a_list_of_mappings_never_matches(reader, entry):
    """Kills the mappings in a list being matched through their Python text or
    their keys and values."""
    assert "mappings" not in _selected(reader, _SHAPED, entry)


@pytest.mark.parametrize("reader", _READER_NAMES)
def test_a_list_that_mixes_strings_and_mappings_matches_its_strings_only(reader):
    """Kills a list with a non-scalar element being skipped as a whole, and a
    mapping element being matched."""
    assert _selected(reader, _SHAPED, "reviewers=alice") == ["mixed"]
    assert _selected(reader, _SHAPED, "reviewers=bob") == []
    assert _selected(reader, _SHAPED, "reviewers=None") == []
    assert _selected(reader, _SHAPED, "reviewers=['carol']") == []


def test_the_two_readers_really_differ_on_a_yaml_timestamp():
    """The premise of reading every case twice: the listing hands the matcher a
    datetime, the index hands it text. If they stopped differing, one reader
    would be redundant, not wrong."""
    listed = _listed("due: 2026-03-01T10:00:00Z\n")["due"]
    indexed = _indexed("due: 2026-03-01T10:00:00Z\n")["due"]

    assert not isinstance(listed, str)
    assert isinstance(indexed, str)
