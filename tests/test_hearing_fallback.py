"""Offline tests for House hearing fallbacks and empty schedules. Run: python3 tests/test_hearing_fallback.py"""
import os, sys
from pathlib import Path
from contextlib import ExitStack
import unittest
from unittest.mock import patch
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from fetcher import hearings

F = os.path.join(os.path.dirname(__file__), "fixtures")
XML = "https://documents.house.mo.gov/xml/271-UpcomingHearingList.xml"
EMPTY = "<html><head><title>Missouri House of Representatives - Hearings Time Order</title></head><body>Hearing Schedule</body></html>"
POPULATED = """<ROOT><HearingInfo>
<CommitteeName>Elementary &amp; Secondary Education</CommitteeName>
<HearingLocation>House Hearing Room 7</HearingLocation>
<HearingDate>01/07/2027</HearingDate><HearingTime>8:00AM</HearingTime>
<Comments>Public hearing</Comments><HearingStatus>Created</HearingStatus><HearingProgress>Upcoming</HearingProgress>
<HearingBills><HearingBill><CurrentBillString>HCS HB 100</CurrentBillString><BillType>HB</BillType>
<BillNumber>100</BillNumber><ExecutiveSession>False</ExecutiveSession><PublicHearing>True</PublicHearing></HearingBill>
<HearingBill><CurrentBillString>SB 12</CurrentBillString><ExecutiveSession>True</ExecutiveSession>
<PublicHearing>False</PublicHearing></HearingBill></HearingBills></HearingInfo></ROOT>"""


class _MP:
    def __init__(self, stack):
        self.stack = stack
    def setattr(self, obj, name, value):
        self.stack.enter_context(patch.object(obj, name, value))


def run(monkeypatch, pages, session="R"):
    calls, logs = [], []
    def get(url):
        calls.append(url)
        value = pages.get(url)
        if value is None:
            raise RuntimeError(f"{url}: HTTP 403")
        return value
    monkeypatch.setattr(hearings, "get", get)
    result = hearings.fetch(2027, lambda name, ok, detail: logs.append((name, ok, detail)), year=2027, session=session)
    return result, logs, calls


def _test_empty_schedule_is_normal(monkeypatch):
    result, logs, calls = run(monkeypatch, {hearings.HOUSE_URL: EMPTY, hearings.SENATE_URL: "<html></html>"})
    assert result == []
    assert logs[0] == ("house_hearings", True, "No House hearings scheduled yet")
    assert XML not in calls


def _test_populated_primary_schedule(monkeypatch):
    html = Path(F, "house_hearings_2025-03-09_wayback.html").read_text(errors="ignore")
    result, logs, calls = run(monkeypatch, {hearings.HOUSE_URL: html, hearings.SENATE_URL: ""})
    assert len(result) >= 10 and logs[0][1]
    assert XML not in calls


def _test_blocked_schedule_uses_official_xml(monkeypatch):
    for xml in ["<ROOT></ROOT>", POPULATED]:
        check_blocked(monkeypatch, xml)


def check_blocked(monkeypatch, xml):
    result, logs, calls = run(monkeypatch, {XML: xml, hearings.SENATE_URL: ""})
    assert logs[0][1] and "official House hearings XML" in logs[0][2]
    if xml == POPULATED:
        assert result[0]["date"] == "2027-01-07"
        assert result[0]["time"] == "8:00 AM"
        assert result[0]["room"] == "House Hearing Room 7"
        assert result[0]["bills"] == [{"id": "HB100", "exec": False}, {"id": "SB12", "exec": True}]
        assert result[0]["source"] == hearings.HOUSE_URL
    else:
        assert result == [] and logs[0][2].startswith("No House hearings scheduled yet")


def _test_error_page_with_success_status_falls_back(monkeypatch):
    error = "<html><title>Missouri House of Representatives - Error</title><body>Error</body></html>"
    result, logs, _ = run(monkeypatch, {hearings.HOUSE_URL: error, XML: POPULATED, hearings.SENATE_URL: ""})
    assert len(result) == 1 and logs[0][1]
    _, logs, _ = run(monkeypatch, {XML: error, hearings.SENATE_URL: ""})
    assert not logs[0][1]


def _test_special_session_and_cancellation(monkeypatch):
    url = "https://documents.house.mo.gov/xml/272-UpcomingHearingList.xml"
    xml = POPULATED.replace("<HearingStatus>Created", "<HearingStatus>Cancelled")
    result, logs, _ = run(monkeypatch, {url: xml, hearings.SENATE_URL: ""}, session="S1")
    assert logs[0][1] and result[0]["status"] == "Cancelled"


def _test_all_sources_fail(monkeypatch):
    result, logs, _ = run(monkeypatch, {hearings.SENATE_URL: ""})
    assert result == [] and logs[0][0] == "house_hearings" and not logs[0][1]

class HearingFallbackTests(unittest.TestCase):
    pass


def _make(fn):
    def test(self):
        with ExitStack() as stack:
            fn(_MP(stack))
    return test


for _name, _fn in list(globals().items()):
    if _name.startswith("_test_") and callable(_fn):
        setattr(HearingFallbackTests, _name[1:], _make(_fn))

if __name__ == "__main__":
    unittest.main()
