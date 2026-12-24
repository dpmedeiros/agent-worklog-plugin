"""Eight simulated weeks: every work entry is in exactly one scheduled report, whatever fails or is switched off.

The sessions and the events are random but seeded. A week's report is written on Friday, at a later slot after a
failure or an absence, or not at all: then the next Friday has to include it. Two weeks in a row are never lost, because
14 days is what a report reaches back. Previews and range reports are asked for in between, and must change nothing.
"""

import collections
import datetime
import random
import unittest

from wl_acc_diary import DiaryCase, day_after, once, tokens_in

FIRST_FRIDAY = "2026-10-30"  # the clocks go back two days later
WEEKS = 8
SLOTS = ((0, "17:05:00"), (1, "10:00:00"), (3, "09:00:00"), (4, "09:00:00"))  # days after the Friday, time
PLANS = {  # what the model or the computer does at each slot
    "on time": "ok ok ok ok", "one failure": "fail ok ok ok", "off until Monday": "off off ok ok",
    "three failures": "fail fail fail ok", "every slot fails": "fail fail fail fail", "off all week": "off off off off",
}
LOST = ("every slot fails", "off all week")


def plan_weeks(rng):
    """Eight plans with both kinds of a lost week: never two in a row, and neither the first week, which has no mark
    before it, nor the last."""
    names = list(PLANS) + ["on time", "one failure"]
    while True:
        rng.shuffle(names)
        lost = [name in LOST for name in names]
        if not lost[0] and not lost[-1] and not any(a and b for a, b in zip(lost, lost[1:])):
            return names


def add_random_sessions(d, rng, count=10):
    """Sessions of an hour up to five weeks, some of whose entries fall on a close or carry no timestamp."""
    first = datetime.datetime.fromisoformat(day_after(FIRST_FRIDAY, -13) + "T00:00:00")
    closes = [day_after(FIRST_FRIDAY, 7 * number) + clock for number in range(WEEKS)
              for clock in ("T17:00:00", "T17:00:01")]
    for number in range(count):
        length = rng.choice([1 / 24, 3, 20, 35])
        begin = first + datetime.timedelta(days=rng.uniform(0, 60))
        times = [begin + datetime.timedelta(days=rng.uniform(0, length)) for _ in range(rng.randrange(3, 9))]
        times += [datetime.datetime.fromisoformat(at) for at in rng.sample(closes, 3)
                  if begin <= datetime.datetime.fromisoformat(at) <= begin + datetime.timedelta(days=length)]
        session = d.session(f"s{number}", repo=rng.choice(["alpha", "beta"]))
        for at in sorted(times):
            session.work(at.isoformat(timespec="milliseconds"))
            if rng.random() < 0.2:
                session.work(None)


class EightWeeks(DiaryCase):

    def ask_for_something(self, d, rng, now):
        """A preview or a range report. It may write its own file and nothing else."""
        day = now[:10]
        name = f"{day_after(day, -9)}--{day_after(day, -2)}.md"
        args, stdin, allowed = rng.choice([
            (("digest",), None, ()), (("report",), None, (".draft.md",)), (("save",), "- Mine\n", (".draft.md",)),
            (("report", "--from", day_after(day, -9), "--to", day_after(day, -2), "--force"), None, (name,)),
        ])
        d.model(works=True)
        run = d.run(*args, stdin=stdin, now=now)
        self.assertEqual(run.status, 0, f"{args} at {now}: {run.stderr}")
        self.assertEqual([file for file in run.written() if not file.endswith(allowed or ("no file",))], [])

    def check_weeks(self, seed):
        rng = random.Random(seed)
        d = self.diary()
        add_random_sessions(d, rng)
        plans = plan_weeks(rng)
        start = day_after(FIRST_FRIDAY, -14) + "T17:00:00"
        reported = collections.Counter()
        for week, plan in enumerate(plans):
            friday = day_after(FIRST_FRIDAY, 7 * week)
            name, close, done = friday + ".md", friday + "T17:00:00", False
            for (days, clock), event in zip(SLOTS, PLANS[plan].split()):
                now = f"{day_after(friday, days)}T{clock}"
                if event == "off":
                    continue
                d.model(works=event == "ok")
                run = d.run("weekly", now=now)
                expected = d.between(start, close)
                with self.subTest(seed=seed, now=now, plan=plan):
                    if done:
                        self.assertEqual((run.status, run.prompts, run.written()), (0, [], []))
                        break
                    if expected:
                        self.assertEqual(run.tokens, expected)
                    else:
                        self.assertEqual(run.prompts, [], "no work, no model run")
                    if event == "ok" or not expected:
                        self.assertEqual((run.status, run.written()), (0, [name]))
                        reported.update(tokens_in(run.prompts[0]) if run.prompts else ())
                        done = True
                    else:
                        self.assertEqual(run.status, 1)
                        self.assertNotIn(name, run.after)
                if rng.random() < 0.3:
                    self.ask_for_something(d, rng, now)
            if done:
                start = close
        with self.subTest(seed=seed, check="the union of all scheduled reports"):
            everything = d.between(day_after(FIRST_FRIDAY, -14) + "T17:00:00", close)
            self.assertGreater(len(everything), 30)
            self.assertEqual(sum(plan in LOST for plan in plans), 2)
            self.assertEqual(reported, once(everything))

    def test_no_work_is_reported_twice_and_none_is_left_out(self):
        for seed in (11, 12, 13):
            self.check_weeks(seed)


if __name__ == "__main__":
    unittest.main()
