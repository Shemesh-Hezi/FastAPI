"""
Shared setup for the regression tests (UI + BE). pytest loads this file automatically.

It gives you:
  1. a `check` fixture: records each check as  criteria | expected | actual | result
     a `credentials` fixture: the user name + password the tests log in with
  2. two markers to sort the tests:  @pytest.mark.ui  and  @pytest.mark.be
     (run one group only with:  pytest -m ui   or   pytest -m be)
  3. our own HTML report at the end of the run, split into UI and BE:
        Environment -> Summary UI / Summary BE -> Filters -> UI checks / BE checks
  4. opens the report in Chrome when the run ends
"""
import ast
import inspect
import os
import platform
import subprocess
import sys
import time
import webbrowser
from datetime import datetime
from html import escape
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

import pytest

# Reports go here, NOT under #_Automation (a "#" in a file path breaks links)
REPORTS_DIR = Path.home() / "pytest-reports"

ALL_CHECKS = []      # every check from every test, in run order
TEST_RESULTS = {}    # test name -> "passed" / "failed" / "skipped"
SCENARIOS = {}       # test name -> one-line description (the test's docstring)
SECTIONS = {}        # test name -> "UI" / "BE" (from the test's marker)
SECTION_TIME = {}    # "UI" / "BE" -> seconds spent running that section's tests
SECTION_ORDER = ["UI", "BE", "Other"]
RUN = {}             # start time, report path


# ---------------------------------------------------------------------------
# Login details for the tests
#   1st choice: environment variables UI_USER and UI_PASS
#   2nd choice: the first user in the app's user.txt (one folder up from UI-Tests)
# ---------------------------------------------------------------------------
USERS_FILE = Path(__file__).parent.parent / "user.txt"


@pytest.fixture(scope="session")
def credentials():
    user, password = os.getenv("UI_USER"), os.getenv("UI_PASS")
    if user and password:
        return user, password
    if USERS_FILE.exists():
        for line in USERS_FILE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and ":" in line:
                user, password = line.split(":", 1)
                return user.strip(), password.strip()
    pytest.skip("No login details: set UI_USER and UI_PASS, or add a user to user.txt")


# ---------------------------------------------------------------------------
# The `check` fixture  (soft assertion: records every check, fails at the end)
# ---------------------------------------------------------------------------
@pytest.fixture
def check(request):
    rows = []
    request.node.check_rows = rows      # the report hook reads them from the test

    def _check(criteria, expected, actual, mode="equals"):
        """criteria: what must be true, in plain words
        expected: the value we want
        actual:   the value we got from the page
        mode:     "equals" (exact match) or "contains" (expected is part of actual)"""
        caller = inspect.stack()[1]
        code = f"line {caller.lineno}: {_call_source(caller.filename, caller.lineno)}"

        if mode == "contains":
            passed = str(expected) in str(actual)
        else:
            passed = expected == actual
        rows.append({"criteria": criteria, "expected": expected, "actual": actual,
                     "mode": mode, "passed": passed, "code": code})
        return passed

    return _check


def _call_source(filename, line_no):
    """Finds the full check(...) call that starts on line_no, even if it spans several lines."""
    try:
        source = Path(filename).read_text(encoding="utf-8")
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Call) and node.lineno == line_no \
                    and getattr(node.func, "id", "") == "check":
                return " ".join(ast.get_source_segment(source, node).split())
    except (OSError, SyntaxError):
        pass
    return ""


# ---------------------------------------------------------------------------
# Collect results while the tests run
# ---------------------------------------------------------------------------
def pytest_configure(config):
    """Register our markers, so pytest knows them (and doesn't warn)."""
    config.addinivalue_line("markers", "ui: UI test - drives the browser")
    config.addinivalue_line("markers", "be: BE test - calls the server API directly, no browser")


def _section(item):
    if item.get_closest_marker("ui"):
        return "UI"
    if item.get_closest_marker("be"):
        return "BE"
    return "Other"


def pytest_sessionstart(session):
    RUN["start"] = time.time()
    RUN["started_at"] = datetime.now()


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    test = item.name.replace("[chromium]", "")
    # The test's docstring (first line) is shown under its name in the report
    doc = (item.function.__doc__ or "").strip().splitlines()
    SCENARIOS[test] = doc[0].strip() if doc else ""
    section = SECTIONS[test] = _section(item)
    SECTION_TIME[section] = SECTION_TIME.get(section, 0) + report.duration   # setup + call + teardown

    # A skipped test - record it so it doesn't vanish from the report
    if report.skipped:
        TEST_RESULTS[test] = "skipped"
        reason = report.longrepr[2] if isinstance(report.longrepr, tuple) else str(report.longrepr)
        ALL_CHECKS.append({"test": test, "criteria": "Test was skipped", "expected": "",
                           "actual": reason, "mode": "", "passed": None, "code": ""})
        return

    # Setup errors (e.g. the browser didn't start) - record them as a failed row
    if report.when == "setup" and report.failed:
        TEST_RESULTS[test] = "failed"
        ALL_CHECKS.append(_error_row(test, "Test setup completed", report))
        return

    if report.when != "call":
        return

    rows = getattr(item, "check_rows", [])
    for r in rows:
        ALL_CHECKS.append({"test": test, **r})

    # The test crashed before finishing (timeout, element not found, etc.)
    if report.failed:
        ALL_CHECKS.append(_error_row(test, "Test ran to the end without errors", report))

    # Soft assertions: fail the test if any check failed
    failed_checks = [r for r in rows if not r["passed"]]
    if failed_checks and report.passed:
        report.outcome = "failed"
        report.longrepr = "\n".join(
            f"FAILED CHECK: {r['criteria']}\n   expected: {r['expected']!r}\n   actual:   {r['actual']!r}"
            for r in failed_checks
        )

    TEST_RESULTS[test] = report.outcome


def _error_row(test, criteria, report):
    lines = str(report.longrepr).strip().splitlines()
    # The most useful line is usually the "E   SomeError: ..." one
    error_lines = [l for l in lines if l.startswith("E ")]
    short = (error_lines[0][1:].strip() if error_lines else (lines[-1] if lines else "error"))
    return {"test": test, "criteria": criteria, "expected": "no error",
            "actual": short[:300], "mode": "", "passed": False, "code": ""}


# ---------------------------------------------------------------------------
# Build the report at the end of the run
# ---------------------------------------------------------------------------
def pytest_sessionfinish(session):
    if not TEST_RESULTS:
        return
    duration = time.time() - RUN.get("start", time.time())
    REPORTS_DIR.mkdir(exist_ok=True)
    stamp = RUN["started_at"].strftime("%Y-%m-%d_%H-%M-%S")
    report_file = REPORTS_DIR / f"regression-report_{stamp}.html"
    report_file.write_text(_build_html(duration), encoding="utf-8")
    RUN["report_file"] = report_file


def pytest_terminal_summary(terminalreporter):
    if "report_file" in RUN:
        terminalreporter.write_sep("-", f"Report: {RUN['report_file']}")


def pytest_unconfigure(config):
    report = RUN.get("report_file")
    if not report or not report.is_file():
        return
    chrome_paths = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        str(Path.home() / r"AppData\Local\Google\Chrome\Application\chrome.exe"),
    ]
    chrome = next((p for p in chrome_paths if Path(p).exists()), None)
    if chrome:
        subprocess.Popen([chrome, str(report)])
    else:
        webbrowser.open(report.as_uri())


def _pkg(name):
    try:
        return version(name)
    except PackageNotFoundError:
        return "-"


def _fmt_time(seconds):
    if seconds < 60:
        return f"{seconds:.1f} sec"
    return f"{int(seconds // 60)} min {seconds % 60:.0f} sec"


def _status(c):
    if c["passed"] is True:
        return "passed", "PASS"
    if c["passed"] is False:
        return "failed", "FAIL"
    return "skipped", "SKIP"


def _counts(p, f, sk):
    text = f'<span class="passed">{p} passed</span> &middot; <span class="failed">{f} failed</span>'
    return text + (f' &middot; <span class="skipped">{sk} skipped</span>' if sk else "")


def _check_row(c):
    status, label = _status(c)
    expected = repr(c["expected"]) if c["mode"] else str(c["expected"])
    actual = repr(c["actual"]) if c["mode"] else str(c["actual"])
    scenario = SCENARIOS.get(c["test"], "")
    return (
        f'<tr data-status="{status}" data-test="{escape(c["test"])}">'
        f"<td>{escape(c['test'])}"
        + (f'<div class="scenario">{escape(scenario)}</div>' if scenario else "")
        + "</td>"
        f"<td>{escape(str(c['criteria']))}</td>"
        f"<td><code>{escape(c['code'])}</code></td>"
        f"<td>{escape(c['mode'])}</td>"
        f"<td>{escape(expected)}</td>"
        f"<td>{escape(actual)}</td>"
        f'<td class="res {status}">{label}</td></tr>'
    )


def _build_html(duration):
    sections = [s for s in SECTION_ORDER if s in SECTIONS.values()]
    tests_in = {sec: [t for t in TEST_RESULTS if SECTIONS.get(t) == sec] for sec in sections}
    checks_in = {sec: [c for c in ALL_CHECKS if SECTIONS.get(c["test"]) == sec] for sec in sections}

    all_failed = list(TEST_RESULTS.values()).count("failed")
    overall, overall_cls = ("PASSED", "passed") if all_failed == 0 else ("FAILED", "failed")

    # --- 1. Environment ---
    env = {
        "Run started": RUN["started_at"].strftime("%d-%b-%Y %H:%M:%S"),
        "Python": platform.python_version(),
        "Platform": f"{platform.system()} {platform.release()}",
        "pytest": _pkg("pytest"),
        "Playwright": _pkg("playwright"),
        "Browser": "Chromium (UI tests only)",
        "Command": "pytest " + " ".join(sys.argv[1:]),
    }
    env_rows = "".join(f"<tr><th>{escape(k)}</th><td>{escape(v)}</td></tr>" for k, v in env.items())

    # --- 2. Summary: one block per section ---
    summary_blocks = []
    for sec in sections:
        results = [TEST_RESULTS[t] for t in tests_in[sec]]
        statuses = [_status(c)[0] for c in checks_in[sec]]
        sec_badge = "failed" if "failed" in results else "passed"
        summary_blocks.append(f"""
    <div class="summary-block">
      <h3>Summary {sec} <span class="badge {sec_badge}">{sec_badge.upper()}</span></h3>
      <div class="cards">
        <div class="card"><div class="big">{len(results)}</div>tests
          <div class="sub">{_counts(*(results.count(x) for x in ("passed", "failed", "skipped")))}</div></div>
        <div class="card"><div class="big">{len(statuses)}</div>checks
          <div class="sub">{_counts(*(statuses.count(x) for x in ("passed", "failed", "skipped")))}</div></div>
        <div class="card"><div class="big">{_fmt_time(SECTION_TIME.get(sec, 0))}</div>{sec} run time</div>
      </div>
    </div>""")

    # --- 3. Filters (work on both sections) ---
    statuses = [_status(c)[0] for c in ALL_CHECKS]
    c_passed, c_failed, c_skipped = (statuses.count(x) for x in ("passed", "failed", "skipped"))
    boxes = [("passed", "Passed", c_passed), ("failed", "Failed", c_failed)]
    if c_skipped:
        boxes.append(("skipped", "Skipped", c_skipped))
    filter_boxes = "".join(
        f'<label><input type="checkbox" class="f-status" value="{v}" checked> '
        f'<span class="{v}">{label} ({n})</span></label>'
        for v, label, n in boxes
    )
    test_options = "".join(
        f'<optgroup label="{sec}">'
        + "".join(f'<option value="{escape(t)}">{escape(t)}</option>' for t in tests_in[sec])
        + "</optgroup>"
        for sec in sections
    )

    # --- 4. One checks table per section ---
    tables = []
    for sec in sections:
        rows = "".join(_check_row(c) for c in checks_in[sec])
        tables.append(f"""
  <h3 class="section-title">{sec} checks</h3>
  <table class="checks" data-section="{sec}">
    <thead><tr><th>Test</th><th>Success criteria</th><th>Test code</th>
      <th>Match</th><th>Expected</th><th>Actual</th><th>Result</th></tr></thead>
    <tbody>{rows}</tbody>
  </table>
  <p class="no-match" data-section="{sec}">No {sec} checks match the filters.</p>""")

    return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>Regression Test Report</title><style>{REPORT_CSS}</style></head>
<body>
  <h1>Regression Test Report <span class="badge {overall_cls}">{overall}</span></h1>

  <h2>1. Environment</h2>
  <table class="env">{env_rows}</table>

  <h2>2. Summary</h2>
  <p class="total">{len(TEST_RESULTS)} tests &middot; {len(ALL_CHECKS)} checks &middot;
     total run time <b>{_fmt_time(duration)}</b></p>
  {"".join(summary_blocks)}

  <h2>3. Filters</h2>
  <div class="filters">
    {filter_boxes}
    <select id="f-test"><option value="">All tests</option>{test_options}</select>
    <input id="f-text" placeholder="Search text...">
    <span id="f-count"></span>
  </div>

  <h2>4. All checks</h2>
  {"".join(tables)}
  <script>{REPORT_JS}</script>
</body></html>"""


# The report's design and filter code. Normal strings (not f-strings), so { } stay single.
REPORT_CSS = """
  body { font-family: "Segoe UI", Arial, sans-serif; margin: 24px 32px; color: #1f2937; background: #f8fafc; }
  h1 { font-size: 24px; margin: 0 0 8px; }
  h2 { font-size: 17px; margin: 28px 0 10px; color: #374151; }
  .badge { font-size: 13px; padding: 4px 10px; border-radius: 12px; color: white !important; vertical-align: middle; }
  .badge.passed { background: #16a34a; } .badge.failed { background: #dc2626; }
  table { border-collapse: collapse; background: white; }
  th, td { border: 1px solid #e5e7eb; padding: 7px 10px; text-align: left; font-size: 13px; vertical-align: top; }
  .env th { background: #f3f4f6; width: 120px; }
  .checks { width: 100%; }
  .checks thead th { background: #f3f4f6; position: sticky; top: 0; }
  code { font-size: 12px; color: #4b5563; }
  .scenario { font-size: 12px; color: #6b7280; margin-top: 3px; }
  .cards { display: flex; gap: 12px; flex-wrap: wrap; }
  .card { background: white; border: 1px solid #e5e7eb; border-radius: 10px; padding: 14px 20px;
          min-width: 170px; font-size: 13px; color: #6b7280; }
  .card .big { font-size: 26px; font-weight: 600; color: #1f2937; }
  .card .sub { margin-top: 4px; }
  .passed { color: #16a34a; font-weight: 600; }
  .failed { color: #dc2626; font-weight: 600; }
  .skipped { color: #d97706; font-weight: 600; }
  .filters { display: flex; gap: 18px; align-items: center; flex-wrap: wrap; background: white;
             border: 1px solid #e5e7eb; border-radius: 10px; padding: 10px 16px; font-size: 14px; }
  .filters select, #f-text { padding: 6px 8px; border: 1px solid #d1d5db; border-radius: 6px; font-size: 13px; }
  #f-count { color: #6b7280; font-size: 13px; margin-left: auto; }
  .res { font-weight: 700; text-align: center; }
  h3 { font-size: 15px; margin: 18px 0 8px; color: #1f2937; }
  .total { font-size: 14px; color: #4b5563; margin: 0 0 4px; }
  .summary-block { margin-bottom: 8px; }
  .summary-block h3 .badge { font-size: 11px; padding: 2px 8px; }
  .section-title { margin-top: 22px; padding-left: 8px; border-left: 4px solid #2563eb; }
  .no-match { display: none; color: #9ca3af; font-size: 13px; margin: 6px 0 0; }
"""

REPORT_JS = """
  function applyFilters() {
    const statuses = [...document.querySelectorAll('.f-status:checked')].map(c => c.value);
    const test = document.getElementById('f-test').value;
    const text = document.getElementById('f-text').value.toLowerCase();
    const rows = document.querySelectorAll('.checks tbody tr');
    let shown = 0;
    rows.forEach(r => {
      const ok = statuses.includes(r.dataset.status)
              && (!test || r.dataset.test === test)
              && (!text || r.innerText.toLowerCase().includes(text));
      r.style.display = ok ? '' : 'none';
      if (ok) shown++;
    });
    document.getElementById('f-count').textContent = 'Showing ' + shown + ' of ' + rows.length + ' checks';
    // Per section: hide the table when nothing in it matches, and say so
    document.querySelectorAll('table.checks').forEach(t => {
      const visible = [...t.querySelectorAll('tbody tr')].some(r => r.style.display !== 'none');
      t.style.display = visible ? '' : 'none';
      document.querySelector('.no-match[data-section="' + t.dataset.section + '"]').style.display = visible ? 'none' : 'block';
    });
  }
  document.querySelectorAll('.f-status, #f-test').forEach(e => e.addEventListener('change', applyFilters));
  document.getElementById('f-text').addEventListener('input', applyFilters);
  applyFilters();
"""
