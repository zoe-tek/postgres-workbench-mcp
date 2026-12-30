import runpy
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

summary = runpy.run_path(str(Path(__file__).resolve().parents[2] / ".github" / "pytest_summary.py"))["summary"]


def test_summary_separates_xfail_and_omits_details():
    report = ET.fromstring("""<testsuites><testsuite>
        <testcase name="private"/><testcase><skipped type="pytest.xfail"/></testcase>
        <testcase><skipped type="pytest.skip"/></testcase><testcase><skipped/></testcase>
        </testsuite><testsuite><testcase><failure>private</failure></testcase>
        <testcase><error/></testcase></testsuite></testsuites>""")
    assert summary(report) == "### Pytest results\n\nPassed: 1 · Failed: 1 · Errors: 1 · Skipped: 2 · Expected failures: 1"


def test_summary_rejects_empty_report():
    with pytest.raises(ValueError, match="no test cases"):
        summary(ET.fromstring("<testsuites/>"))
