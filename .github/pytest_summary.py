"""Print aggregate pytest JUnit counts without including captured output or test names."""

import xml.etree.ElementTree as ET


def summary(root: ET.Element) -> str:
    cases = list(root.iter("testcase"))
    if not cases:
        raise ValueError("JUnit report contains no test cases")
    counts = dict.fromkeys(("Passed", "Failed", "Errors", "Skipped"), 0)
    for case in cases:
        for tag, status in (("error", "Errors"), ("failure", "Failed"), ("skipped", "Skipped")):
            if case.find(tag) is not None:
                counts[status] += 1
                break
        else:
            counts["Passed"] += 1
    return "### Pytest results\n\n" + " · ".join(f"{name}: {count}" for name, count in counts.items())


if __name__ == "__main__":
    print(summary(ET.parse("pytest-results.xml").getroot()))
