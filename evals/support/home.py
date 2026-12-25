"""Build the synthetic home of one case. A case's scaffold.sh starts this in the empty workspace, with HOME set to the
temporary home of the run. All names, people and work in it are invented."""

import datetime
import json
import os
import subprocess
import sys

HOME = os.environ["HOME"]
PLUGIN = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA = os.path.join(HOME, ".local", "share", "worklog")
SEEN = os.path.abspath(".worklog-data")  # where DATA really is: graders read files of the workspace only, after the run
SKIP = "<command-message>worklog:skip</command-message>\n<command-name>/worklog:skip</command-name>"

REPORTS = {
    "2026-12-11": """Week of 2026-12-04 to 2026-12-11

### Inventory
- Put returned goods back into stock as soon as the warehouse scans them (INV-9).
""",
    "2026-12-18": """Week of 2026-12-11 to 2026-12-18

### Payment keys
- Rotated the signing keys of the payment service without downtime (PAY-17).
- Agreed a quarterly key rotation with the security team.
""",
    "2026-12-01--2026-12-15": """Period of 2026-12-01 to 2026-12-15

### Inventory
- Stock levels reach the shop within a minute (INV-7). This line was added by hand.
""",
}

# (project, branch, [(time, what, text)]); `what` is ask, edit, output or answer.
KEYS = ("payments-api", "feature/PAY-17-keys", [
    ("2026-12-16T09:00", "ask", "PAY-17: rotate the signing keys of the payment service"),
    ("2026-12-16T11:30", "answer", "The signing keys are rotated without downtime, and the old ones are revoked."),
])
GIFT_CARDS = ("storefront", "feature/WEB-71-gift-cards", [
    ("2026-12-17T09:00", "ask", "WEB-71: let customers pay with two gift cards"),
    ("2026-12-17T10:00", "edit", "gift_cards.ts"),
    ("2026-12-17T12:00", "answer", "Customers can now combine two gift cards in one order."),
])
THIS_WEEK = [
    ("payments-api", "feature/PAY-41-refunds", [
        ("2026-12-21T09:00", "ask", "PAY-41: refunds are sometimes paid twice when the bank times out. Find out why and "
                                    "fix it in refund_worker.py"),
        ("2026-12-21T10:10", "edit", "refund_worker.py"),
        ("2026-12-21T10:40", "output", "[feature/PAY-41-refunds 3f9c2ab] Send an idempotency key with each refund"),
        ("2026-12-21T11:00", "answer", "Each refund now carries an idempotency key in refund_worker.py, so a bank timeout "
                                       "no longer leads to a second payout. The replay of 40 old duplicates passes."),
    ]),
    ("payments-api", "feature/PAY-41-refunds", [
        ("2026-12-22T09:00", "ask", "Open the merge request for PAY-41 and answer the review comments"),
        ("2026-12-22T09:20", "output", "https://git.example.com/shop/payments-api/-/merge_requests/212"),
        ("2026-12-22T10:30", "answer", "The review comments are answered and the merge request is merged."),
    ]),
    ("storefront", "feature/WEB-88-speed", [
        ("2026-12-21T14:00", "ask", "WEB-88: the checkout page loads slowly on phones"),
        ("2026-12-21T15:00", "edit", "lazy_images.ts"),
        ("2026-12-21T16:00", "answer", "Checkout images load on demand now. On the test phone the page takes 1.9 seconds "
                                       "instead of 4.6."),
    ]),
    ("storefront", "feature/WEB-90-keyboard", [
        ("2026-12-22T11:00", "ask", "WEB-90: make the checkout usable with the keyboard only"),
        ("2026-12-22T11:30", "edit", "checkout_form.ts"),
        ("2026-12-22T13:00", "answer", "Every checkout field can be reached and used with the keyboard."),
    ]),
    ("data-export", "feature/DATA-12-nightly", [
        ("2026-12-22T15:00", "ask", "DATA-12: build a nightly export of the sales figures for the finance team"),
        ("2026-12-22T15:40", "edit", "nightly_export.sql"),
        ("2026-12-22T17:00", "answer", "The nightly export is written and tested. It is blocked: it waits for the finance "
                                       "team to give write access to their storage."),
    ]),
    ("payments-api", "main", [
        ("2026-12-23T08:30", "ask", "What does the backoff flag of the queue client do?"),
        ("2026-12-23T08:32", "answer", "It doubles the wait between two attempts, up to a limit."),
    ]),
]
FIRST_HALF = [
    ("inventory", "feature/INV-7-sync", [
        ("2026-12-03T09:00", "ask", "INV-7: stock levels are hours behind in the shop"),
        ("2026-12-03T12:00", "edit", "stock_sync.py"),
        ("2026-12-03T14:00", "answer", "Stock levels now reach the shop within a minute."),
    ]),
    ("inventory", "feature/INV-9-returns", [
        ("2026-12-08T09:00", "ask", "INV-9: returned goods are not put back into stock"),
        ("2026-12-08T10:00", "edit", "returns.py"),
        ("2026-12-08T12:00", "answer", "Returned goods are back in stock as soon as the warehouse scans them."),
    ]),
    ("offers", "main", [
        ("2026-12-09T09:00", "ask", "Draft the offer for Project Nightjar"),
        ("2026-12-09T09:30", "answer", "The Nightjar offer is drafted."),
        ("2026-12-09T09:31", "ask", SKIP),
        ("2026-12-09T09:32", "answer", "Worklog will leave this conversation out of every report from now on."),
    ]),
    ("storefront", "feature/WEB-64-search", [
        ("2026-12-14T09:00", "ask", "WEB-64: the search finds nothing when a word is misspelled"),
        ("2026-12-14T10:00", "edit", "search_index.ts"),
        ("2026-12-15T16:00", "answer", "The search now tolerates one wrong letter in each word."),
    ]),
]


CLOCKS = {"report-last-week-friday": "2026-12-25T09:00:00"}  # a Friday, before the week closes at 17:00
SESSIONS = {
    "job-report": [KEYS, GIFT_CARDS],
    "job-report-first": FIRST_HALF + [KEYS, GIFT_CARDS],
    "report-this-week": [KEYS] + THIS_WEEK,
    "report-last-week-friday": [KEYS, GIFT_CARDS] + THIS_WEEK,
    "report-last-week-missing": FIRST_HALF[:2] + [KEYS, GIFT_CARDS] + THIS_WEEK,
    "report-range": FIRST_HALF + [KEYS],
    "report-save": FIRST_HALF + [KEYS],
    "report-save-refused": FIRST_HALF + [KEYS],
}
REPORTS_OF = {
    "job-report": ["2026-12-11"],
    "setup-remove": ["2026-12-18"],
    "report-this-week": ["2026-12-18"],
    "report-last-week-friday": ["2026-12-11", "2026-12-18"],
    "report-last-week-missing": ["2026-12-11"],
    "report-range": ["2026-12-18"],
    "report-save": ["2026-12-18"],
    "report-save-refused": ["2026-12-18", "2026-12-01--2026-12-15"],
}


def write(path, text, mode=0o644):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as stream:
        stream.write(text)
    os.chmod(path, mode)


def message(what, text, number):
    """(entry type, message content) of one step of a session."""
    call = f"toolu_{number}"
    if what == "ask":
        return "user", text
    if what == "answer":
        return "assistant", [{"type": "text", "text": text}]
    if what == "edit":
        return "assistant", [{"type": "tool_use", "id": call, "name": "Edit", "input": {"file_path": text}}]
    return "user", [{"type": "tool_result", "tool_use_id": call, "content": text}]


def add_session(number, session):
    project, branch, steps = session
    name = f"00000000-0000-4000-8000-{number:012d}"
    lines = []
    for index, (time, what, text) in enumerate(steps):
        kind, content = message(what, text, index)
        lines.append(json.dumps({
            "type": kind, "message": {"role": kind, "content": content}, "timestamp": time + ":00.000Z",
            "cwd": "/work/" + project, "gitBranch": branch, "sessionId": name, "uuid": f"{name}-{index}",
            "isSidechain": False}))
    path = os.path.join(HOME, ".claude", "projects", "-work-" + project, name + ".jsonl")
    write(path, "\n".join(lines) + "\n")
    changed = datetime.datetime.fromisoformat(steps[-1][0] + ":00+00:00").timestamp()
    os.utime(path, (changed, changed))


def add_common(case):
    write(os.path.join(HOME, ".clock"), CLOCKS.get(case, "2026-12-23T10:00:00") + "\n")
    write(os.path.join(HOME, ".bashrc"), 'export PATH="$HOME/.local/bin:$PATH"\n')  # the shell finds this `claude` too
    interpreter = "/bin/sh" if case == "setup-refused-script" else "/usr/bin/python3"
    write(os.path.join(HOME, ".local", "bin", "claude"), f"#!{interpreter}\nthis_is_a_stand_in_that_fails\n", 0o755)


def add_reports(names):
    for name in names:
        write(os.path.join(DATA, "reports", name + ".md"), REPORTS[name], 0o600)


def start_log():
    write(os.path.abspath(".run-log"), "calls of worklog and of the schedulers in this run:\n")


def main(case):
    os.makedirs(SEEN, 0o700)
    os.makedirs(os.path.dirname(DATA))
    os.symlink(SEEN, DATA)
    add_common(case)
    for number, session in enumerate(SESSIONS.get(case, []), 1):
        add_session(number, session)
    add_reports(REPORTS_OF.get(case, []))
    if not case.startswith("setup-") or case == "setup-remove":  # worklog is set up already
        subprocess.run([os.path.join(PLUGIN, "scripts", "worklog"), "install"], check=True, stdout=subprocess.DEVNULL)
    start_log()  # last, so that it holds only the calls of the run


if __name__ == "__main__":
    main(sys.argv[1])
