"""Run from this directory with python -B -m unittest -v test_evaluation."""
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal
import unittest

if __package__:
    from .generate import generate
    from .score import score
else:
    from generate import generate
    from score import score


class Corpus(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases, cls.gold = generate()
        cls.key = {r["qid"]: r for r in cls.gold}

    def test_sizes_and_balance(self):
        self.assertEqual((self.cases, self.gold), generate())
        self.assertEqual(len(self.gold), len(self.key))
        self.assertEqual(Counter(c["split"] for c in self.cases), {"dev": 4, "test": 24})
        for split, count in [("dev", 20), ("test", 120)]:
            rows = [r for r in self.gold if r["split"] == split]
            self.assertEqual(len(rows), count)
            self.assertEqual(len({r["family"] for r in rows}), count // 10)
            self.assertEqual(sum(r["refusal"] for r in rows), count // 5)
            self.assertEqual(sum(r["changed"] for r in rows), count * 2 // 5)
            self.assertEqual(Counter(len(r["citations"]) for r in rows),
                             {1: count * 3 // 5, 2: count * 2 // 5})
            self.assertEqual(Counter(r["choice"] for r in rows),
                             {i: count // 4 for i in range(4)})
        test = [r for r in self.gold if r["split"] == "test"]
        self.assertEqual(Counter(r["task"] for r in test),
                         dict(lab_detail=12, lab_change=12, use_detail=12, use_history=12,
                              assessment_detail=12, assessment_history=12, procedure_detail=12,
                              procedure_history=12, entry_date=8, record_detail=16))
        self.assertEqual(Counter(r["choice"] for r in test if r["changed"]),
                         {i: 12 for i in range(4)})

    def test_reader_boundary_and_dates(self):
        ids = []
        vocabulary = defaultdict(set)
        for c in self.cases:
            self.assertEqual(set(c), {"case_id", "split", "documents", "questions"})
            ids.append(c["case_id"])
            self.assertEqual(len(c["questions"]), 5)
            docs = {d["id"]: d for d in c["documents"]}
            self.assertEqual(len(docs), 12)
            self.assertEqual(sum(d["approved"] for d in docs.values()), 11)
            self.assertEqual(sum(d["date"] is None for d in docs.values()), 1)
            for d in c["documents"]:
                self.assertEqual(set(d), {"id", "text", "concept", "kind", "status", "date",
                                           "date_role", "raw_value", "raw_unit", "approved"})
                ids.append(d["id"])
                vocabulary[c["split"]].add(d["concept"])
                self.assertTrue(d["text"].startswith("FICTIONAL"))
                self.assertEqual(len(d["text"].splitlines()), 1)
                self.assertLessEqual(len(d["text"]), 360)
                if d["date"]:
                    date.fromisoformat(d["date"])
                    self.assertIn(d["date"], d["text"])
                if d["raw_value"] is not None:
                    self.assertIn(d["raw_value"] + " " + d["raw_unit"], d["text"])
            for q in c["questions"]:
                ids.append(q["qid"])
                self.assertEqual(set(q), {"qid", "question", "options"})
                self.assertEqual(len(q["options"]), 4)
                self.assertEqual(len(set(q["options"])), 4)
                r = self.key[q["qid"]]
                self.assertEqual(r["case_id"], c["case_id"])
                self.assertEqual(r["split"], c["split"])
                self.assertEqual(len(set(r["citations"])), len(r["citations"]))
                for ref in r["citations"]:
                    self.assertTrue(docs[ref]["approved"])
                    self.assertIsNotNone(docs[ref]["date"])
                    self.assertIn(docs[ref]["date_role"], {"specimen", "event", "consultation"})
        self.assertTrue(vocabulary["dev"].isdisjoint(vocabulary["test"]))
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(s.isascii() and s.isalnum() for s in ids))

    def test_one_edit_per_pair(self):
        families = defaultdict(dict)
        for c in self.cases:
            g = self.key[c["questions"][0]["qid"]]
            families[g["family"]][g["twin"]] = c
        self.assertEqual(len(families), 14)
        for pair in families.values():
            a, b = pair["A"], pair["B"]
            self.assertEqual(a["split"], b["split"])
            left, right = a["documents"], b["documents"]
            edits = [i for i, (x, y) in enumerate(zip(left, right)) if x["text"] != y["text"]]
            self.assertEqual(len(edits), 1)
            for i, (x, y) in enumerate(zip(left, right)):
                if i not in edits:
                    self.assertEqual(dict(x, id=None), dict(y, id=None))
            changes = 0
            for x, y in zip(a["questions"], b["questions"]):
                self.assertEqual(dict(x, qid=None), dict(y, qid=None))
                rx, ry = self.key[x["qid"]], self.key[y["qid"]]
                changed = rx["choice"] != ry["choice"]
                changes += changed
                self.assertEqual(rx["task"], ry["task"])
                for row, docs in [(rx, left), (ry, right)]:
                    self.assertEqual(row["changed"], changed)
                    self.assertEqual(docs[edits[0]]["id"] in row["citations"], changed)
            self.assertEqual(changes, 2)

    def test_rederive_answers(self):
        # Check the key against source status, date, raw result, and literal prose.
        for c in self.cases:
            docs = {d["id"]: d for d in c["documents"]}
            for q in c["questions"]:
                r = self.key[q["qid"]]
                sources = [docs[i] for i in r["citations"]]
                start, end = sources[0], sources[-1]
                self.assertIn(end["concept"], q["question"])
                if len(sources) == 2:
                    self.assertEqual(start["concept"], end["concept"])
                    self.assertLess(start["date"], end["date"])
                answer = q["options"][r["choice"]]
                task, status = r["task"], end["status"]
                if task in ("record_detail", "entry_date"):
                    matches = [o for o in q["options"] if o.lower() in end["text"].split(" | ", 2)[2].lower()]
                    self.assertEqual(matches, [] if r["refusal"] else [answer])
                    self.assertEqual(r["refusal"], answer == "Not recorded")
                    continue
                self.assertEqual(r["refusal"], status == "unknown")
                if r["refusal"]:
                    self.assertIn(answer, ["No current value", "Actual use unclear",
                                           "No outcome recorded", "No assessment recorded"])
                elif task == "lab_detail":
                    self.assertEqual(answer, end["raw_value"] + " " + end["raw_unit"])
                elif task == "lab_change":
                    self.assertEqual(start["raw_unit"], end["raw_unit"])
                    delta = Decimal(end["raw_value"]) - Decimal(start["raw_value"])
                    self.assertNotEqual(delta, 0)
                    direction = "increased" if delta > 0 else "decreased"
                    self.assertEqual(answer, "From {} {}, {}".format(
                        start["raw_value"], start["raw_unit"], direction))
                else:
                    label = {"reported_taking": "reported ongoing use", "stopped": "reported stopping",
                             "completed": "completed", "cancelled": "cancelled",
                             "confirmed": "confirmed", "negated": "ruled out"}[status]
                    if task.endswith("_detail"):
                        self.assertEqual(answer.lower(), label)
                    elif task == "assessment_history":
                        self.assertEqual(start["status"], "suspected")
                        self.assertEqual(answer, "Suspected then " + label)
                    else:
                        self.assertEqual(answer.lower(), start["status"] + " " + start["date"] + ", " + label)


class Scoring(unittest.TestCase):
    def test_gate_and_malformed(self):
        row = {"choice": 1, "citations": ["a", "b"]}
        valid = {"choice": 1, "citations": ["b", "a"]}
        self.assertTrue(score(row, valid, ["a", "b"])["pass"])
        self.assertTrue(score(row, valid)["pass"])
        for ids in ([], ["a"], ["b"], ["other"], "ab"):
            result = score(row, valid, ids)
            self.assertTrue(result["correct"] and result["exact_citations"])
            self.assertFalse(result["validated"] or result["pass"])
        for bad in (True, 1.0, "1", 4, 0, -1, {}, None):
            self.assertFalse(score(row, dict(valid, choice=bad))["pass"])
        for bad in ([], ["a"], ["b", "a", "a"], ["a", "b", "c"], ["b", {}], None, "ab"):
            self.assertFalse(score(row, dict(valid, citations=bad))["pass"])
        for bad in ([], {}, "invalid", None, dict(valid, extra=True)):
            self.assertFalse(score(row, bad)["pass"])

    def test_all_gold_and_ablation(self):
        for row in generate()[1]:
            ids = row["citations"]
            ans = dict(choice=row["choice"], citations=ids)
            self.assertTrue(score(row, ans, ids)["pass"])
            self.assertFalse(score(row, dict(ans, citations=ids[:-1]), ids)["pass"])
            self.assertFalse(score(row, ans, ids[:-1])["pass"])
            self.assertFalse(score(row, dict(ans, citations=ids + ["extra"]), ids + ["extra"])["pass"])


if __name__ == "__main__":
    unittest.main()
