"""decision_log_check のテスト。

Usage:
    python3 -m unittest discover -s tools/decision-log-check
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import decision_log_check as dlc

FIXTURES = HERE / "fixtures"
DECISIONS = FIXTURES / "decisions"
VIRTUAL = HERE / "virtual"

P = dlc.PREMISE
R = dlc.RATIONALE
V = dlc.REVISIT
O = dlc.OUTCOME


def run(*args: str, stdin: str = "") -> tuple[int, str, str]:
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.ExitStack() as stack:
        stack.enter_context(mock.patch("sys.stdin", io.StringIO(stdin)))
        stack.enter_context(contextlib.redirect_stdout(out))
        stack.enter_context(contextlib.redirect_stderr(err))
        code = dlc.main(list(args))
    return code, out.getvalue(), err.getvalue()


def decisions_of(text: str) -> list[dlc.Decision]:
    return dlc.analyze(text, "x.md", None, VIRTUAL)


def one(text: str) -> dlc.Decision:
    found = decisions_of(text)
    if len(found) != 1:
        raise AssertionError(f"判断が1件でない: {len(found)}")
    return found[0]


def present(body: str) -> dict[str, bool]:
    decision = one("# D-001 削る\n\n" + body)
    return {kind: decision.present(kind) for kind in dlc.KINDS}


def build(files: dict[str, str]) -> dlc.Report:
    entries = []
    for name, text in files.items():
        key = (VIRTUAL / name).resolve()
        entries.append((name, key, key.parent, text))
    return dlc.build_report(entries)


def by_id(report: dlc.Report, ident: str) -> dlc.Decision:
    return next(d for d in report.decisions if d.id == ident)


def refs(report: dlc.Report, ident: str) -> list[tuple[str | None, bool]]:
    source = by_id(report, ident)
    return [
        (r.target.id, dlc.counted(source, r.target)) for r in report.references[source]
    ]


def ids(decisions: list[dlc.Decision]) -> list[str | None]:
    return [d.id for d in decisions]


NONE = {P: False, R: False, V: False, O: False}


class SplitTest(unittest.TestCase):
    def test_spans(self) -> None:
        testCases = {
            "ID の見出しが1つならファイルの全体を1つの判断にする": {
                "text": "日付 — 2026-01-01\n\n# D-001 削る\n\n- 前提 — a\n",
                "want": [(3, "D-001 削る", "D-001")],
            },
            "ID で始まる見出しが2つ以上なら見出しごとに分ける": {
                "text": "# 記録\n\n## D-001 削る\n- 前提 — a\n## D-002 磨く\n本文\n",
                "want": [(3, "D-001 削る", "D-001"), (5, "D-002 磨く", "D-002")],
            },
            "日付で始まる見出しでも分ける": {
                "text": "## 2026-01-10 削る\n## 2026/02/01 磨く\n",
                "want": [(1, "2026-01-10 削る", None), (2, "2026/02/01 磨く", None)],
            },
            "括弧で囲んだ ID の見出しも判断の始まりにする": {
                "text": "## [D-001] 削る\n## （D-002） 磨く\n",
                "want": [(1, "[D-001] 削る", "D-001"), (2, "（D-002） 磨く", "D-002")],
            },
            "欄でない小見出しは判断を分けない": {
                "text": "# 加工の手段を選ぶ\n## 背景\n本文\n## 選択肢\n- 5軸\n## 前提\na\n",
                "want": [(1, "加工の手段を選ぶ", None)],
            },
            "下の階層の ID の見出しは判断を分けない": {
                "text": "## D-004 磨く\n### D-001 との違い\n本文\n## D-005 測る\n",
                "want": [(1, "D-004 磨く", "D-004"), (4, "D-005 測る", "D-005")],
            },
            "欄の見出しの下の日付の見出しは判断の始まりにしない": {
                "text": "# 加工の手段を選ぶ\n- 前提 — a\n## 結果\n### 2026-03-02\n減った\n### 2026-04-10\nさらに減った\n",
                "want": [(1, "加工の手段を選ぶ", None)],
            },
            "欄の見出しの後ろの同じ階層の ID の見出しは判断の始まりにする": {
                "text": "## D-001 削る\n## 前提\na\n## D-002 磨く\n",
                "want": [(1, "D-001 削る", "D-001"), (4, "D-002 磨く", "D-002")],
            },
            "英字の続く ID や小文字の ID は判断の始まりにしない": {
                "text": "## D-001a 削る\n## d-002 磨く\n",
                "want": [(1, "D-001a 削る", None)],
            },
            "フェンスの中の見出しは数えない": {
                "text": "```\n## D-001 a\n## D-002 b\n```\n本文\n",
                "want": [(1, "x", None)],
            },
            "見出しが無ければファイルの名前を題にする": {
                "text": "前提 — a\n",
                "want": [(1, "x", None)],
            },
            "空のファイルは判断にしない": {"text": "\n\n", "want": []},
        }
        for tn, tc in testCases.items():
            with self.subTest(tn):
                got = [(d.start, d.title, d.id) for d in decisions_of(tc["text"])]
                self.assertEqual(got, tc["want"])

    def test_fields_stay_in_their_decision(self) -> None:
        text = "## D-001 削る\n- 前提 — a\n## D-002 磨く\n本文\n## 付録\n- 前提 — b\n"
        found = decisions_of(text)
        self.assertEqual(ids(found), ["D-001", "D-002"])
        self.assertEqual([d.present(P) for d in found], [True, False])
        self.assertEqual([(d.start, d.end) for d in found], [(1, 2), (3, 4)])

    def test_field_headings_do_not_close_a_decision(self) -> None:
        text = "## D-001 削る\n## 前提\na\n## 結果\nb\n## D-002 磨く\n- 前提 — c\n"
        found = decisions_of(text)
        self.assertEqual(ids(found), ["D-001", "D-002"])
        self.assertEqual([(d.start, d.end) for d in found], [(1, 5), (6, 7)])
        self.assertEqual(
            [(d.present(P), d.present(O)) for d in found], [(True, True), (True, False)]
        )

    def test_whole_file_keeps_lines_before_heading(self) -> None:
        decision = one("日付 — 2026-01-01\n\n# D-001 削る\n\n- 前提 — a\n")
        self.assertEqual((decision.start, decision.end), (3, 5))
        self.assertEqual(decision.decided, date(2026, 1, 1))

    def test_id_from_field(self) -> None:
        decision = one("# 削る\n\n- ID — D-007\n- 日付 — 2026-01-01\n")
        self.assertEqual(decision.id, "D-007")
        self.assertEqual(decision.decided, date(2026, 1, 1))


class FieldTest(unittest.TestCase):
    def test_present(self) -> None:
        testCases = {
            "欄名 — 中身の行": ("- 前提 — 月に200個\n", {P: True}),
            "太字の欄名": ("**根拠** — 速い\n", {R: True}),
            "太字の中のコロン": ("**結果:** 減った\n", {O: True}),
            "半角のコロン": ("再判断の条件: 500個を超えたら\n", {V: True}),
            "全角のコロン": ("前提：月に200個\n", {P: True}),
            "括弧で補った欄名": (
                "- 再判断の条件（何が起きたら見直すか） — 500個を超えたら\n",
                {V: True},
            ),
            "見出しの欄": ("## 根拠\n\n速い\n", {R: True}),
            "見出しの欄の括弧": ("## 結果（2026-03-02）\n\n減った\n", {O: True}),
            "見出しの欄の下の階層の見出しも中身にする": (
                "## 結果\n### 3月\n減った\n",
                {O: True},
            ),
            "欄名だけの行の下の入れ子を中身にする": (
                "- 前提\n  - 月に200個\n",
                {P: True},
            ),
            "英語の欄名": (
                "- Rationale: faster\n- Outcome — fewer\n",
                {R: True, O: True},
            ),
            "同じ意味の欄名": (
                "- 理由 — 速い\n- 見直す条件 — 増えたら\n",
                {R: True, V: True},
            ),
            "同じ欄の2つ目が埋まっていれば有り": (
                "- 結果 — 未定\n\n## 結果\n\n減った\n",
                {O: True},
            ),
        }
        for tn, (body, want) in testCases.items():
            with self.subTest(tn):
                self.assertEqual(present(body), {**NONE, **want})

    def test_absent(self) -> None:
        testCases = {
            "中身が空": "- 前提 —\n- 根拠:\n- 再判断の条件\n## 結果\n",
            "未定 / TBD / tbd / -": "- 前提 — 未定\n- 根拠 — TBD\n- 再判断の条件 — tbd\n- 結果 — -\n",
            "見出しの本文が箇条書きの未定": "## 結果\n\n- 未定\n",
            "見出しの本文が太字の TBD": "## 根拠\n\n**TBD**\n",
            "見出しの本文が空のまま次の見出し": "## 前提\n\n## 根拠\n\n",
            "見出しの欄は同じ階層の見出しで閉じる": "## 結果\n## メモ\n減った\n",
            "HTML のコメントだけ": "## 結果\n\n<!-- 決めた後に書く -->\n",
            "欄名だけの行の下の入れ子が未定": "- 結果\n  - 未定\n",
            "欄名の部分一致は欄にしない": (
                "- 検討結果 — a\n- 結果として速くなった\n"
                "- 前提条件の確認結果 — b\n- 理由は後で書く\n"
            ),
            "フェンスの中の欄は読まない": "```\n- 前提 — a\n```\n",
        }
        for tn, body in testCases.items():
            with self.subTest(tn):
                self.assertEqual(present(body), NONE)

    def test_next_item_is_not_content(self) -> None:
        self.assertEqual(present("- 結果\n- 前提 — a\n"), {**NONE, P: True})


class CompleteTest(unittest.TestCase):
    def test_complete(self) -> None:
        testCases = {
            "再判断の条件だけ無い判断は3つがそろう": {
                "body": "- 前提 — a\n- 根拠 — b\n- 結果 — c\n",
                "complete": True,
                "missing": [V],
            },
            "結果が無く再判断の条件がある判断は3つがそろわない": {
                "body": "- 前提 — a\n- 根拠 — b\n- 再判断の条件 — c\n",
                "complete": False,
                "missing": [O],
            },
            "根拠が無い判断は3つがそろわない": {
                "body": "- 前提 — a\n- 再判断の条件 — c\n- 結果 — d\n",
                "complete": False,
                "missing": [R],
            },
            "4つがそろう判断": {
                "body": "- 前提 — a\n- 根拠 — b\n- 再判断の条件 — c\n- 結果 — d\n",
                "complete": True,
                "missing": [],
            },
        }
        for tn, tc in testCases.items():
            with self.subTest(tn):
                decision = one("# D-001 削る\n" + tc["body"])
                self.assertEqual(decision.complete(), tc["complete"])
                self.assertEqual(decision.missing(), tc["missing"])

    def test_summary_rates(self) -> None:
        report = build(
            {
                "a.md": "# D-001 a\n- 前提 — a\n- 根拠 — b\n- 結果 — c\n",
                "b.md": "# D-002 b\n- 前提 — a\n- 根拠 — b\n- 再判断の条件 — c\n",
                "c.md": "# D-003 c\n本文\n",
            }
        )
        summary = dlc.summarize(report)
        self.assertEqual(summary["complete"], {"present": 1, "rate": 0.3333})
        self.assertEqual(
            summary["fields"],
            {
                P: {"present": 2, "rate": 0.6667},
                R: {"present": 2, "rate": 0.6667},
                V: {"present": 1, "rate": 0.3333},
                O: {"present": 1, "rate": 0.3333},
            },
        )

    def test_no_decisions_rates_are_null(self) -> None:
        summary = dlc.summarize(build({"a.md": "\n"}))
        self.assertEqual(summary["decisions"], 0)
        self.assertEqual(summary["complete"], {"present": 0, "rate": None})
        self.assertIsNone(summary["fields"][P]["rate"])


A = "# D-001 a\n- 日付 — 2026-01-01\n"


class ReferenceTest(unittest.TestCase):
    def test_reuse(self) -> None:
        log = "## D-001 削る\n日付 — 2026-01-01\n## D-002 磨く\n日付 — 2026-01-05\n"
        testCases = {
            "ID で前の日付の判断を参照すれば再利用に数える": {
                "files": {
                    "a.md": A,
                    "b.md": "# D-002 b\n- 日付 — 2026-02-01\n- 根拠 — D-001 の結果\n",
                },
                "reuse": (1, 1, 1.0),
                "refs": ("D-002", [("D-001", True)]),
            },
            "自分の ID だけを書いた判断は再利用に数えない": {
                "files": {
                    "a.md": A,
                    "b.md": "# D-002 b\n- 日付 — 2026-02-01\n- 根拠 — D-002 は前と同じ\n",
                },
                "reuse": (0, 1, 0.0),
                "refs": ("D-002", []),
            },
            "自分のファイルへのリンクは参照に数えない": {
                "files": {
                    "a.md": A,
                    "b.md": "# D-002 b\n- 日付 — 2026-02-01\n- 根拠 — [この判断](b.md)\n",
                },
                "reuse": (0, 1, 0.0),
                "refs": ("D-002", []),
            },
            "後の日付の判断への参照は数えない": {
                "files": {
                    "a.md": A + "- 補足 — D-002 で変えた\n",
                    "b.md": "# D-002 b\n- 日付 — 2026-02-01\n",
                },
                "reuse": (0, 1, 0.0),
                "refs": ("D-001", [("D-002", False)]),
            },
            "同じ日付の判断への参照は数えない": {
                "files": {
                    "a.md": A,
                    "b.md": "# D-002 b\n- 日付 — 2026-01-01\n- 根拠 — D-001\n",
                },
                "reuse": (0, 0, None),
                "refs": ("D-002", [("D-001", False)]),
            },
            "日付の無い判断は分母に入れず、参照先にも数えない": {
                "files": {
                    "a.md": "# D-001 a\n",
                    "b.md": "# D-002 b\n- 日付 — 2026-02-01\n- 根拠 — D-001\n",
                    "c.md": "# D-003 c\n- 根拠 — D-002\n",
                },
                "reuse": (0, 0, None),
                "refs": ("D-002", [("D-001", False)]),
            },
            "入力に無い ID は参照に数えない": {
                "files": {
                    "a.md": A,
                    "b.md": "# D-002 b\n- 日付 — 2026-02-01\n- 根拠 — D-099\n",
                },
                "reuse": (0, 1, 0.0),
                "refs": ("D-002", []),
            },
            "ID の前後の英数字の境界を見る": {
                "files": {
                    "a.md": "# D-01 a\n日付 — 2026-01-01\n",
                    "c.md": "# D-012 c\n日付 — 2026-01-02\n",
                    "b.md": "# D-020 b\n日付 — 2026-02-01\n根拠 — D-0120 と XD-01 と xD-01 と D-01a は別の型番\n",
                },
                "reuse": (0, 2, 0.0),
                "refs": ("D-020", []),
            },
            "コードの中の ID は数えない": {
                "files": {
                    "a.md": A,
                    "b.md": "# D-002 b\n- 日付 — 2026-02-01\n- 根拠 — `D-001` の例\n",
                },
                "reuse": (0, 1, 0.0),
                "refs": ("D-002", []),
            },
            "1つの判断のファイルへの相対リンクを参照に数える": {
                "files": {
                    "a.md": A,
                    "b.md": "# D-002 b\n- 日付 — 2026-02-01\n- 根拠 — [前の判断](./a.md)\n",
                },
                "reuse": (1, 1, 1.0),
                "refs": ("D-002", [("D-001", True)]),
            },
            "複数の判断のファイルへのリンクは見出しの slug で選ぶ": {
                "files": {
                    "log.md": log,
                    "b.md": "# D-003 c\n日付 — 2026-02-01\n根拠 — [磨く判断](log.md#d-002-磨く)\n",
                },
                "reuse": (1, 2, 0.5),
                "refs": ("D-003", [("D-002", True)]),
            },
            "複数の判断のファイルへの slug の合わないリンクは数えない": {
                "files": {
                    "log.md": log,
                    "b.md": "# D-003 c\n日付 — 2026-02-01\n根拠 — [記録](log.md) と [記録](log.md#nothing)\n",
                },
                "reuse": (0, 2, 0.0),
                "refs": ("D-003", []),
            },
            "%エンコードした slug とファイルの名前を読む": {
                "files": {
                    "a b.md": "# D-010 a\n- 日付 — 2026-01-02\n",
                    "log.md": log,
                    "c.md": "# D-003 c\n日付 — 2026-02-01\n根拠 — [磨く](log.md#d-002-%E7%A3%A8%E3%81%8F) と [前](a%20b.md)\n",
                },
                "reuse": (1, 3, 0.3333),
                "refs": ("D-003", [("D-002", True), ("D-010", True)]),
            },
            "同じファイルの見出しへのリンクを読む": {
                "files": {"log.md": log + "根拠 — [前](#d-001-削る)\n"},
                "reuse": (1, 1, 1.0),
                "refs": ("D-002", [("D-001", True)]),
            },
            "入力に無いファイルと URL へのリンクは数えない": {
                "files": {
                    "a.md": A,
                    "b.md": "# D-002 b\n- 日付 — 2026-02-01\n- 根拠 — [仕様](spec.md) [外](https://example.com/a.md)\n",
                },
                "reuse": (0, 1, 0.0),
                "refs": ("D-002", []),
            },
            "同じ判断への ID とリンクは1件にまとめる": {
                "files": {
                    "a.md": A,
                    "b.md": "# D-002 b\n- 日付 — 2026-02-01\n- 根拠 — D-001 と [前](a.md)\n",
                },
                "reuse": (1, 1, 1.0),
                "refs": ("D-002", [("D-001", True)]),
            },
        }
        for tn, tc in testCases.items():
            with self.subTest(tn):
                report = build(tc["files"])
                reuse = dlc.summarize(report)["reuse"]
                self.assertEqual(
                    (reuse["reusing"], reuse["eligible"], reuse["rate"]), tc["reuse"]
                )
                ident, want = tc["refs"]
                self.assertEqual(refs(report, ident), want)

    def test_reference_via(self) -> None:
        report = build(
            {
                "a.md": A,
                "b.md": "# D-002 b\n- 日付 — 2026-02-01\n- 根拠 — [前](a.md) と D-001\n",
            }
        )
        self.assertEqual(
            [
                (r.via, r.match, r.line)
                for r in report.references[by_id(report, "D-002")]
            ],
            [(dlc.LINK_REF, "a.md", 3)],
        )

    def test_unreferenced(self) -> None:
        testCases = {
            "後の判断から参照された判断は並べず、最新でないのに参照されていない判断を並べる": {
                "files": {
                    "a.md": A,
                    "b.md": "# D-002 b\n- 日付 — 2026-02-01\n- 根拠 — D-001\n",
                    "c.md": "# D-003 c\n- 日付 — 2026-03-01\n- 根拠 — D-001\n",
                    "d.md": "# D-004 d\n",
                },
                "unreferenced": ["D-002", "D-003"],
                "undated": ["D-004"],
            },
            "前の判断からの参照だけでは参照されたことにしない": {
                "files": {
                    "a.md": A + "- 補足 — D-002 で変えた\n",
                    "b.md": "# D-002 b\n- 日付 — 2026-02-01\n",
                },
                "unreferenced": ["D-001", "D-002"],
                "undated": [],
            },
            "自分の ID だけを書いた判断は参照されたことにしない": {
                "files": {"a.md": A + "- 補足 — D-001 の続き\n"},
                "unreferenced": ["D-001"],
                "undated": [],
            },
        }
        for tn, tc in testCases.items():
            with self.subTest(tn):
                report = build(tc["files"])
                self.assertEqual(ids(report.unreferenced()), tc["unreferenced"])
                self.assertEqual(ids(report.undated()), tc["undated"])
                self.assertEqual(
                    dlc.summarize(report)["unreferenced"], len(tc["unreferenced"])
                )

    def test_duplicate_ids_are_input_errors(self) -> None:
        with self.assertRaises(dlc.InputError) as raised:
            build({"a.md": A, "b.md": "# D-001 b\n"})
        self.assertIn("ID「D-001」が2つの判断にある", str(raised.exception))


class DaysTest(unittest.TestCase):
    def test_days(self) -> None:
        testCases = {
            "結果の欄の最初の日付までの日数": (
                "日付 — 2026-01-01\n結果 — 2026-01-11に減った。2026-02-01に再び測る\n",
                10,
            ),
            "結果の見出しの括弧の日付を読む": (
                "日付 — 2026-01-01\n## 結果（2026-01-31）\n減った\n",
                30,
            ),
            "和文の年月日の形も読む": (
                "日付 — 2026年1月5日\n結果 — 2026年1月15日に減った\n",
                10,
            ),
            "斜線の日付も読む": ("日付 — 2026/1/5\n結果 — 2026/01/25に減った\n", 20),
            "日付の無い結果は数えない": ("日付 — 2026-01-01\n結果 — 減った\n", None),
            "暦に無い日は判断の日付にしない": (
                "日付 — 2026-02-30\n結果 — 2026-03-10\n",
                None,
            ),
            "暦に無い日を飛ばし、次の日付を読む": (
                "日付 — 2026-02-30 を直して 2026-03-01\n結果 — 2026-03-10\n",
                9,
            ),
            "結果が未定なら日付は数えない": (
                "日付 — 2026-01-01\n## 結果（2026-01-31）\n未定\n",
                None,
            ),
        }
        for tn, (body, want) in testCases.items():
            with self.subTest(tn):
                self.assertEqual(one("# D-001 削る\n" + body).days_to_result(), want)

    def test_decision_date_from_heading(self) -> None:
        testCases = {
            "日付の欄が無ければ見出しの先頭の日付を判断の日付にする": (
                "## 2026-01-10 削る\n結果 — 2026-01-20 減った\n## 2026-02-01 磨く\n",
                [date(2026, 1, 10), date(2026, 2, 1)],
            ),
            "日付の欄を見出しの日付より先に使う": (
                "## 2026-01-10 削る\n日付 — 2026-01-05\n## 2026-02-01 磨く\n",
                [date(2026, 1, 5), date(2026, 2, 1)],
            ),
            "ID の見出しの中の日付は判断の日付にしない": (
                "# D-001 2026-01-10 の削り\n",
                [None],
            ),
        }
        for tn, (text, want) in testCases.items():
            with self.subTest(tn):
                self.assertEqual([d.decided for d in decisions_of(text)], want)

    def test_median_and_before_decision(self) -> None:
        def record(ident: str, decided: str, result: str) -> str:
            return f"# {ident} x\n- 日付 — {decided}\n- 結果 — {result}に測った\n"

        testCases = {
            "奇数の件数の中央値": (
                [
                    ("2026-01-01", "2026-01-11"),
                    ("2026-02-01", "2026-02-21"),
                    ("2026-03-01", "2026-04-10"),
                ],
                {"count": 3, "median": 20, "before_decision": 0},
            ),
            "偶数の件数の中央値": (
                [("2026-01-01", "2026-01-11"), ("2026-02-01", "2026-02-22")],
                {"count": 2, "median": 15.5, "before_decision": 0},
            ),
            "結果の日付が判断の日付より前なら数えず、件数を出す": (
                [("2026-02-01", "2026-01-01"), ("2026-03-01", "2026-03-05")],
                {"count": 1, "median": 4, "before_decision": 1},
            ),
            "数えられる判断が無ければ中央値は null": (
                [("2026-02-01", "2026-01-01")],
                {"count": 0, "median": None, "before_decision": 1},
            ),
        }
        for tn, (pairs, want) in testCases.items():
            with self.subTest(tn):
                files = {
                    f"d{n}.md": record(f"D-00{n}", decided, result)
                    for n, (decided, result) in enumerate(pairs, start=1)
                }
                self.assertEqual(dlc.summarize(build(files))["days_to_result"], want)


class FixtureTest(unittest.TestCase):
    def test_fixture_decisions(self) -> None:
        _, out, _ = run("--json", str(DECISIONS))
        report = json.loads(out)
        got = {
            d["id"]: (
                d["missing"],
                d["complete"],
                d["eligible"],
                d["reuses"],
                d["days_to_result"],
            )
            for d in report["decisions"]
        }
        self.assertEqual(
            got,
            {
                "D-001": ([], True, False, False, 46),
                "D-002": ([P, R, V, O], False, True, False, None),
                "D-003": ([O], False, True, False, None),
                "D-004": ([], True, True, True, 41),
                "D-005": ([], True, True, False, 41),
                "D-006": ([O], False, True, True, None),
            },
        )


class CliTest(unittest.TestCase):
    def test_exit_codes(self) -> None:
        complete = "# D-001 a\n- 前提 — a\n- 根拠 — b\n- 再判断の条件 — c\n- 結果 — d\n"
        testCases = {
            "欠けがあれば1": {"args": (str(DECISIONS),), "stdin": "", "code": 1},
            "--report-only は欠けがあっても0": {
                "args": ("--report-only", str(DECISIONS)),
                "stdin": "",
                "code": 0,
            },
            "欠けが無ければ0": {"args": ("-",), "stdin": complete, "code": 0},
            "判断が無ければ0": {"args": ("-",), "stdin": "\n", "code": 0},
            "再判断の条件だけの欠けも1": {
                "args": ("-",),
                "stdin": "# D-001 a\n- 前提 — a\n- 根拠 — b\n- 結果 — d\n",
                "code": 1,
            },
        }
        for tn, tc in testCases.items():
            with self.subTest(tn):
                code, out, err = run(*tc["args"], stdin=tc["stdin"])
                self.assertEqual(code, tc["code"])
                self.assertIn("# decision-log-check", out)
                self.assertEqual(err, "")

    def test_input_errors_exit_2_without_output(self) -> None:
        missing = str(FIXTURES / "missing.md")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.md").write_text(A, encoding="utf-8")
            (root / "b.md").write_text("# D-001 b\n", encoding="utf-8")
            broken = root / "broken.md"
            broken.write_bytes(b"\xff\xfe# \xe3\n")
            testCases = {
                "無いパスは2": {"args": (missing,), "err": "パスが無い"},
                "--report-only でも無いパスは2": {
                    "args": ("--report-only", missing),
                    "err": "パスが無い",
                },
                "読めるパスと無いパスを混ぜても2": {
                    "args": (str(DECISIONS), missing),
                    "err": "パスが無い",
                },
                "UTF-8 で読めないファイルは2": {
                    "args": (str(broken),),
                    "err": "読めない",
                },
                "同じ ID を2つの判断が持てば2": {
                    "args": ("--report-only", str(root / "a.md"), str(root / "b.md")),
                    "err": "ID「D-001」が2つの判断にある",
                },
            }
            for tn, tc in testCases.items():
                with self.subTest(tn):
                    code, out, err = run(*tc["args"])
                    self.assertEqual(code, 2)
                    self.assertEqual(out, "")
                    self.assertIn(tc["err"], err)

    def test_no_paths_exit_2(self) -> None:
        with contextlib.ExitStack() as stack:
            stack.enter_context(contextlib.redirect_stderr(io.StringIO()))
            raised = stack.enter_context(self.assertRaises(SystemExit))
            dlc.main([])
        self.assertEqual(raised.exception.code, 2)

    def test_links_on_disk(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "sub").mkdir()
            (root / ".hidden").mkdir()
            (root / "a.md").write_text(A, encoding="utf-8")
            (root / "sub" / "b.md").write_text(
                "# D-002 b\n- 日付 — 2026-02-01\n- 根拠 — [前](../a.md)\n",
                encoding="utf-8",
            )
            (root / ".hidden" / "c.md").write_text("# D-003 c\n", encoding="utf-8")
            code, out, _ = run("--json", "--report-only", str(root))
            report = json.loads(out)
            self.assertEqual(code, 0)
            self.assertEqual([d["id"] for d in report["decisions"]], ["D-001", "D-002"])
            self.assertEqual(
                report["summary"]["reuse"], {"reusing": 1, "eligible": 1, "rate": 1.0}
            )

    def test_markdown_output(self) -> None:
        code, out, _ = run(str(DECISIONS))
        self.assertEqual(code, 1)
        lines = out.splitlines()
        jig = DECISIONS / "d-002-inspection-jig.md"
        testCases = {
            "件数を出す": "読んだファイル5件 / 判断6件",
            "欄ごとの記録率を出す": "| 結果 | 3/6（50%） |",
            "3つがそろう割合を出す": "| 前提 / 根拠 / 結果の3つがそろう | 3/6（50%） |",
            "再判断の条件を別に出す": "| 再判断の条件 | 5/6（83%） |",
            "再利用率を出す": "過去の判断を参照した判断 / 参照できる過去の判断がある判断 2/5（40%）",
            "日付の無い判断の件数を出す": "日付の無い判断0件（再利用率に数えない）",
            "参照されていない判断を出す": f"- D-002 検査の治具を外注で作る（{jig} 1行目）",
            "中央値を出す": "中央値41日（3件）",
            "欠けた欄を出す": "  - 欠け 前提 / 根拠 / 再判断の条件 / 結果",
        }
        for tn, want in testCases.items():
            with self.subTest(tn):
                self.assertIn(want, lines)
        _, empty, _ = run("-", stdin="\n")
        self.assertIn("判断と結果の日付がそろう判断が無い", empty.splitlines())
        self.assertIn(
            "過去の判断を参照した判断 / 参照できる過去の判断がある判断 0/0（-）",
            empty.splitlines(),
        )

    def test_json_shape(self) -> None:
        _, out, _ = run("--json", str(DECISIONS))
        report = json.loads(out)
        self.assertEqual(
            report["summary"],
            {
                "files": 5,
                "decisions": 6,
                "fields": {
                    P: {"present": 5, "rate": 0.8333},
                    R: {"present": 5, "rate": 0.8333},
                    V: {"present": 5, "rate": 0.8333},
                    O: {"present": 3, "rate": 0.5},
                },
                "complete": {"present": 3, "rate": 0.5},
                "reuse": {"reusing": 2, "eligible": 5, "rate": 0.4},
                "unreferenced": 3,
                "undated": 0,
                "days_to_result": {"count": 3, "median": 41, "before_decision": 0},
            },
        )
        surface = next(d for d in report["decisions"] if d["id"] == "D-004")
        self.assertEqual(
            [
                (r["id"], r["via"], r["from_line"], r["counted"])
                for r in surface["references"]
            ],
            [("D-001", dlc.LINK_REF, 4, True), ("D-003", dlc.LINK_REF, 6, True)],
        )
        self.assertEqual(surface["fields"][O], {"present": True, "line": 8})
        self.assertEqual(
            (surface["date"], surface["result_date"]), ("2026-04-01", "2026-05-12")
        )
        parts = next(d for d in report["decisions"] if d["id"] == "D-005")
        self.assertEqual([r["id"] for r in parts["referenced_by"]], ["D-006"])
        self.assertEqual(
            [d["id"] for d in report["unreferenced"]], ["D-002", "D-004", "D-006"]
        )


if __name__ == "__main__":
    unittest.main()
