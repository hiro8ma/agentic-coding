"""open_reasons のテスト。

Usage:
    python3 -m unittest discover -s tools/open-reasons
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import open_reasons as ors

FIXTURES = HERE / "fixtures"
RULES = FIXTURES / "rules.md"
ANSWERED = FIXTURES / "answered.md"
SKILL = HERE.parent.parent / "skills" / "ask-reasons" / "SKILL.md"
EMPTY_WORD = ors.EMPTY_MARKER[1]


def run(*args: str, stdin: str = "") -> tuple[int, str, str]:
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.ExitStack() as stack:
        stack.enter_context(mock.patch("sys.stdin", io.StringIO(stdin)))
        stack.enter_context(contextlib.redirect_stdout(out))
        stack.enter_context(contextlib.redirect_stderr(err))
        code = ors.main(list(args))
    return code, out.getvalue(), err.getvalue()


def picked(text: str) -> list[tuple[int, list[str]]]:
    return [
        (found.line, [word for _, word in found.markers])
        for found in ors.analyze(text, "x.md").findings
    ]


class MarkerTest(unittest.TestCase):
    def test_default_markers(self) -> None:
        testCases = {
            "理由は未確認": (ors.UNKNOWN, "机を窓に寄せた（理由は未確認）"),
            "理由が未確認": (ors.UNKNOWN, "机を窓に寄せたが、理由が未確認"),
            "理由は不明": (ors.UNKNOWN, "机を窓に寄せた。理由は不明"),
            "理由が不明": (ors.UNKNOWN, "理由が不明のまま机を寄せた"),
            "こちらの解釈": (ors.GUESS, "明るいから（この読みはこちらの解釈）"),
            "私の解釈": (ors.GUESS, "明るいから（私の解釈）"),
            "と読んだ": (ors.GUESS, "明るい席がよいから、と読んだ"),
            "こちらは読んだ": (ors.GUESS, "明るい席がよいから、とこちらは読んだ"),
        }
        self.assertEqual(list(testCases), [word for _, word in ors.DEFAULT_MARKERS])
        for tn, (kind, text) in testCases.items():
            with self.subTest(tn):
                found = ors.analyze(f"前の行\n- {text}\n", "x.md").findings
                self.assertEqual(
                    [(f.line, f.markers) for f in found], [(2, ((kind, tn),))]
                )

    def test_lines(self) -> None:
        testCases = {
            "1行に別の目印が2つあっても1件にする": {
                "text": "明るいから、と読んだ（理由は未確認）\n",
                "want": [(1, ["と読んだ", "理由は未確認"])],
            },
            "1行に同じ目印が2つあっても1件にする": {
                "text": "机は、と読んだ。椅子は、と読んだ\n",
                "want": [(1, ["と読んだ"])],
            },
            "別の行は別に数える": {
                "text": "机（理由は未確認）\n椅子（理由は未確認）\n",
                "want": [(1, ["理由は未確認"]), (2, ["理由は未確認"])],
            },
            "見出しの目印も拾う": {
                "text": "## 机を寄せる（理由は未確認）\n",
                "want": [(1, ["理由は未確認"])],
            },
            "未確認や読んだの語だけでは拾わない": {
                "text": "未確認の本は棚に戻す\n読んだ本は箱に入れる\n",
                "want": [],
            },
            "コードブロックの中は数えない": {
                "text": "```\n理由は未確認\n```\n~~~text\n理由は未確認\n~~~\n",
                "want": [],
            },
            "字下げしたコードブロックの中も数えない": {
                "text": "- 例\n  ```\n  理由は未確認\n  ```\n",
                "want": [],
            },
            "短い印ではコードブロックを閉じない": {
                "text": "````\n```\n理由は未確認\n````\n",
                "want": [],
            },
            "コードブロックの後ろは数え、行番号もずれない": {
                "text": "```\n理由は未確認\n```\n机（理由は未確認）\n",
                "want": [(4, ["理由は未確認"])],
            },
            "行の中で閉じる印はコードブロックの始まりにしない": {
                "text": "```a``` は例\n机（理由は未確認）\n",
                "want": [(2, ["理由は未確認"])],
            },
            "インラインコードの中は数えない": {
                "text": "`理由は未確認` と書く\n",
                "want": [],
            },
            "インラインコードの後ろの目印は数える": {
                "text": "`<!--` を消した（理由は未確認）\n机（理由は未確認）\n",
                "want": [(1, ["理由は未確認"]), (2, ["理由は未確認"])],
            },
            "語だけを「」で囲んだ引用は数えない": {
                "text": "「理由は未確認」の行を聞く\n",
                "want": [],
            },
            "「」の中の文の目印は数える": {
                "text": "「机の理由は未確認」\n「理由は未確認のまま」\n",
                "want": [(1, ["理由は未確認"]), (2, ["理由は未確認"])],
            },
            "行を分ける文字があっても行番号をエディタと合わせる": {
                "text": "机\u2028椅子\n棚（理由は未確認）\n",
                "want": [(2, ["理由は未確認"])],
            },
        }
        for tn, tc in testCases.items():
            with self.subTest(tn):
                self.assertEqual(picked(tc["text"]), tc["want"])

    def test_excerpts(self) -> None:
        far = "あ" * 200
        testCases = {
            "前後を短く切る": {
                "text": f"{far}理由は未確認{far}",
                "want": ("…" + "あ" * 30 + "理由は未確認" + "あ" * 30 + "…",),
            },
            "離れた2か所は2つに分ける": {
                "text": f"机（理由は未確認）{far}椅子（理由は未確認）",
                "want": (
                    "机（理由は未確認）" + "あ" * 29 + "…",
                    "…" + "あ" * 27 + "椅子（理由は未確認）",
                ),
            },
            "近い2か所は1つにまとめる": {
                "text": "- 明るいから、と読んだ（理由は未確認）",
                "want": ("明るいから、と読んだ（理由は未確認）",),
            },
            "空の欄は前の行と並べる": {
                "text": "- 雑誌は貸し出さない\n\n  - **Why:**",
                "want": ("雑誌は貸し出さない / **Why:**",),
            },
        }
        for tn, tc in testCases.items():
            with self.subTest(tn):
                (found,) = ors.analyze(tc["text"], "x.md").findings
                self.assertEqual(found.excerpts, tc["want"])

    def test_heading_is_the_one_above(self) -> None:
        text = "# 部屋\n## 机\n机（理由は未確認）\n## 理由\n"
        found = ors.analyze(text, "x.md").findings
        self.assertEqual([f.heading for f in found], ["机", "机"])


class EmptyReasonTest(unittest.TestCase):
    def test_empty_fields(self) -> None:
        testCases = {
            "箇条書きの Why が空": ("- 決まり\n  - **Why:**\n- 次\n", [2]),
            "太字の外のコロン": ("- 決まり\n  - **Why**:\n", [2]),
            "段落の理由が空": ("決まり\n理由：\n", [2]),
            "根拠が空": ("- 根拠 —\n", [1]),
            "次が別の欄": ("**Why:**\n**How to apply:** 朝に見る\n", [1]),
            "空行の後が別の欄": ("**Why:**\n\n**How to apply:** 朝に見る\n", [1]),
            "次が見出し": ("**Why:**\n\n## 次\n本文\n", [1]),
            "次が水平線": ("**Why:**\n\n---\n本文\n", [1]),
            "箇条書きの空の Why の後の段落は中身にしない": (
                "- Why:\n\n次の段落\n",
                [1],
            ),
            "次の項目は中身にしない": ("- Why:\n- 次の決まり\n", [1]),
            "次の項目が別の理由の欄": ("Why:\n- 理由: 明るい\n", [1]),
            "未確認": ("- 理由: 未確認\n", [1]),
            "括弧と句点の付いた未確認": ("- 理由: （未確認）。\n", [1]),
            "未定 / TBD / - / ?": (
                "- 理由: 未定\n- 理由: tbd\n- 理由: -\n- 理由: ？\n",
                [1, 2, 3, 4],
            ),
            "入れ子の中身が未定だけ": ("- 理由:\n  - 未定\n", [1]),
            "次の行が未定だけ": ("理由:\n未定\n", [1]),
            "HTML のコメントだけ": ("- 理由: <!-- 後で書く -->\n", [1]),
            "見出しの下が空": ("## 理由\n\n## 結果\n速い\n", [1]),
            "見出しの下が未定だけ": ("## 理由\n未定\n", [1]),
            "見出しの行が未定": ("## 理由 — 未定\n", [1]),
        }
        for tn, (text, want) in testCases.items():
            with self.subTest(tn):
                self.assertEqual(picked(text), [(line, [EMPTY_WORD]) for line in want])

    def test_filled_fields(self) -> None:
        testCases = {
            "同じ行に中身がある": "- **Why:** 明るい席がよいから\n",
            "字下げした続きの行": "- **Why:**\n  明るい席がよいから\n",
            "入れ子の項目": "- **Why:**\n  - 明るい席がよいから\n",
            "次の行から書く": "**Why:**\n明るい席がよいから\n",
            "箇条書きの次の行に字下げなしで書く": "- **Why:**\n明るい席がよいから\n",
            "空行の後の段落": "**Why:**\n\n明るい席がよいから\n",
            "空行の後の箇条書き": "**Why:**\n\n- 明るさ: 窓に近い\n",
            "時刻で始まる続きの行": "**Why:**\n12:30に日が当たる\n",
            "URL の続きの行": "**Why:**\nhttps://example.com/a\n",
            "コードブロックで書く": "**Why:**\n```\nerror\n```\n",
            "字下げしたコードブロックで書く": "- **Why:**\n  ```\n  error\n  ```\n",
            "インラインコードだけで書く": "- 理由: `make test`\n",
            "見出しの下に書く": "## 理由\n\n明るい席がよいから\n",
            "見出しの行に書く": "## 理由 — 明るい席がよいから\n",
            "欄名だけの項目は欄の並びと見る": "書くこと\n- 理由\n- 日付\n",
            "理由のほかの空の欄": "- 結果:\n",
            "コードブロックの中の空の欄": "```\n**Why:**\n```\n",
            "特に無いは答えと見る": "- 理由: 特に無い\n- 理由: なし\n",
        }
        for tn, text in testCases.items():
            with self.subTest(tn):
                self.assertEqual(picked(text), [])

    def test_line_with_marker_and_empty_field_is_one(self) -> None:
        markers = ((ors.CUSTOM, "未確認"),)
        (found,) = ors.analyze("- 理由: 未確認\n", "x.md", markers).findings
        self.assertEqual(found.markers, ((ors.CUSTOM, "未確認"), ors.EMPTY_MARKER))


class AnswerFormTest(unittest.TestCase):
    def test_forms_in_the_skill_are_not_picked_again(self) -> None:
        text = SKILL.read_text(encoding="utf-8")
        forms = [line for line in text.split("\n") if "YYYY-MM-DD）" in line]
        self.assertGreaterEqual(len(forms), 5)
        self.assertTrue(any("覚えていない" in form for form in forms))
        for form in forms:
            answer = form.replace("YYYY-MM-DD", "2026-03-02")
            with self.subTest(form):
                self.assertEqual(picked(f"- 机を寄せる（{answer}）\n"), [])
                self.assertEqual(picked(f"- 決まり\n  - **Why:** {answer}\n"), [])


class MainTest(unittest.TestCase):
    def test_json(self) -> None:
        code, out, err = run("--json", str(RULES), str(ANSWERED))
        self.assertEqual((code, err), (0, ""))
        report = json.loads(out)
        self.assertEqual(
            (report["summary"]["files"], report["summary"]["lines"]), (2, 4)
        )
        counts = {m["marker"]: m["lines"] for m in report["summary"]["by_marker"]}
        self.assertEqual(
            counts,
            {
                "理由は未確認": 2,
                "理由が未確認": 0,
                "理由は不明": 0,
                "理由が不明": 0,
                "こちらの解釈": 1,
                "私の解釈": 0,
                "と読んだ": 0,
                "こちらは読んだ": 1,
                EMPTY_WORD: 1,
            },
        )
        self.assertEqual(
            report["files"],
            [
                {"path": str(RULES), "lines": 4, "unclosed_fence": None},
                {"path": str(ANSWERED), "lines": 0, "unclosed_fence": None},
            ],
        )
        self.assertEqual([f["line"] for f in report["findings"]], [7, 9, 14, 17])
        self.assertEqual(
            report["findings"][0],
            {
                "path": str(RULES),
                "line": 7,
                "heading": "貸し出し",
                "markers": [{"kind": ors.UNKNOWN, "marker": "理由は未確認"}],
                "excerpts": ["新しい本は入口の机に置く（理由は未確認）"],
            },
        )

    def test_markdown(self) -> None:
        code, out, _ = run(str(RULES), str(ANSWERED))
        self.assertEqual(code, 0)
        lines = out.splitlines()
        testCases = {
            "合計を出す": "読んだファイル2件 / 理由が抜けているか推測のままの行4件",
            "目印ごとの行を出す": "| 理由が未確認 | 理由は未確認 | 2 |",
            "空の欄の行を出す": f"| 欄が空 | {EMPTY_WORD} | 1 |",
            "ファイルごとの件数を出す": f"## {RULES}（4件）",
            "0件のファイルの数を出す": "## 読んで0件だったファイル（1件）",
            "0件のファイルも出す": f"- {ANSWERED}",
            "行番号と種類と見出しを出す": "- 7行目 理由が未確認「理由は未確認」（見出し 貸し出し）",
            "抜粋を出す": "  - 新しい本は入口の机に置く（理由は未確認）",
        }
        for tn, want in testCases.items():
            with self.subTest(tn):
                self.assertIn(want, lines)

    def test_no_findings(self) -> None:
        testCases = {"目印の無いファイル": "机を拭く\n", "空のファイル": ""}
        for tn, text in testCases.items():
            with self.subTest(tn):
                code, out, err = run("-", stdin=text)
                self.assertEqual((code, err), (0, ""))
                self.assertIn(
                    "読んだファイル1件 / 理由が抜けているか推測のままの行0件",
                    out.splitlines(),
                )

    def test_unreadable_input(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            good = root / "good.md"
            good.write_text("机（理由は未確認）\n", encoding="utf-8")
            broken = root / "broken.md"
            broken.write_bytes("理由は未確認".encode("shift_jis"))
            empty = root / "empty"
            empty.mkdir()
            testCases = {
                "無いパス": (root / "none.md", "パスが無い"),
                "UTF-8 でないファイル": (broken, "読めない"),
                "Markdown の無いディレクトリ": (empty, "読む Markdown が無い"),
            }
            for tn, (path, want) in testCases.items():
                with self.subTest(tn):
                    code, out, err = run(str(good), str(path))
                    self.assertEqual((code, out), (2, ""))
                    self.assertIn(f"{want}: {path}", err)

    @unittest.skipIf(os.geteuid() == 0, "root は権限の無いファイルも読める")
    def test_permission_denied(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            locked = Path(tmp) / "locked.md"
            locked.write_text("机\n", encoding="utf-8")
            locked.chmod(0)
            code, out, err = run(str(locked))
            self.assertEqual((code, out), (2, ""))
            self.assertIn(f"読めない: {locked}", err)

    def test_same_file_twice_is_read_once(self) -> None:
        code, out, _ = run("--json", str(RULES), str(FIXTURES))
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["summary"]["lines"], 4)

    def test_unclosed_fence_is_reported(self) -> None:
        text = "机\n```\n理由は未確認\n"
        _, out, _ = run("--json", "-", stdin=text)
        self.assertEqual(json.loads(out)["files"][0]["unclosed_fence"], 2)
        code, out, _ = run("-", stdin=text)
        self.assertEqual(code, 0)
        self.assertIn("- - 2行目から", out.splitlines())
        _, out, _ = run("-", stdin="机\n```\na\n```\n")
        self.assertNotIn("閉じていない", out)

    def test_marker_options(self) -> None:
        text = "机（理由は未確認）\n椅子は後で聞く\n- 理由:\n"
        testCases = {
            "足した語も拾う": (["--marker", "後で聞く"], [1, 2, 3]),
            "既定の語を外す": (
                ["--no-default-markers", "--marker", "後で聞く"],
                [2, 3],
            ),
            "語の記号をそのまま読む": (["--marker", "後.聞く"], [1, 3]),
        }
        for tn, (args, want) in testCases.items():
            with self.subTest(tn):
                code, out, _ = run("--json", *args, "-", stdin=text)
                self.assertEqual(code, 0)
                self.assertEqual([f["line"] for f in json.loads(out)["findings"]], want)

    def test_marker_added_twice_is_counted_once(self) -> None:
        args = [
            "--marker",
            "後で聞く",
            "--marker",
            "後で聞く",
            "--marker",
            "理由は未確認",
        ]
        _, out, _ = run("--json", *args, "-", stdin="椅子は後で聞く\n")
        words = [m["marker"] for m in json.loads(out)["summary"]["by_marker"]]
        self.assertEqual(len(words), len(set(words)))

    def test_blank_marker_is_an_argument_error(self) -> None:
        with self.assertRaises(SystemExit) as raised:
            run("--marker", " ", str(RULES))
        self.assertEqual(raised.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
