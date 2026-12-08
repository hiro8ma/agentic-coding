"""trace_check のテスト。

Usage:
    python3 -m unittest discover -s tools/trace-check
"""

from __future__ import annotations

import contextlib
import io
import itertools
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import trace_check as tc

FIXTURES = HERE / "fixtures"
COMPRESSED = HERE / "fixtures-compressed"
PACKED_SESSION = "5e551011-0000-4000-8000-0000000b0001"
NEEDS_ZSTD = unittest.skipUnless(tc._zstd, "compression.zstd は Python 3.14以降にある")
SESSION = "5e551011-0000-4000-8000-0000000000aa"
_IDS = itertools.count(1)


def run(*args: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = tc.main(list(args))
    return code, out.getvalue(), err.getvalue()


def run_json(*args: str) -> tuple[int, dict]:
    code, out, err = run(*args, "--json")
    if code == tc.EXIT_ERROR:
        raise AssertionError(err)
    return code, json.loads(out)


# ---- Claude Code の記録を作る ----------------------------------------------


def user(content: object, ts: str = "2026-11-18T01:00:00Z", **extra: object) -> dict:
    record = {
        "type": "user",
        "uuid": f"u-{next(_IDS)}",
        "sessionId": SESSION,
        "timestamp": ts,
        "isSidechain": False,
        "message": {"role": "user", "content": content},
    }
    record.update(extra)
    return record


def assistant(*blocks: dict, sidechain: bool = False) -> dict:
    return {
        "type": "assistant",
        "uuid": f"a-{next(_IDS)}",
        "sessionId": SESSION,
        "timestamp": "2026-11-18T01:00:05Z",
        "isSidechain": sidechain,
        "message": {"role": "assistant", "content": list(blocks)},
    }


def edit(tool_id: str = "", name: str = "Edit") -> dict:
    return {
        "type": "tool_use",
        "id": tool_id or f"tu-{next(_IDS)}",
        "name": name,
        "input": {"file_path": "app/main.py", "old_string": "a", "new_string": "b"},
    }


def bash(command: str, tool_id: str = "", **extra: object) -> dict:
    return {
        "type": "tool_use",
        "id": tool_id or f"tu-{next(_IDS)}",
        "name": "Bash",
        "input": {"command": command, **extra},
    }


def result(tool_id: str, is_error: bool = False) -> dict:
    return user(
        [
            {
                "type": "tool_result",
                "tool_use_id": tool_id,
                "content": "x",
                "is_error": is_error,
            }
        ]
    )


# ---- Codex の記録を作る ----------------------------------------------------


def cx(kind: str, payload: dict, ts: str = "2026-11-18T01:00:00Z") -> dict:
    return {"timestamp": ts, "type": kind, "payload": payload}


def cx_meta(source: object = "cli", session: str = SESSION) -> dict:
    return cx("session_meta", {"id": session, "source": source, "cwd": "/work/app"})


def cx_user(text: str, ts: str = "2026-11-18T01:00:00Z") -> dict:
    return cx(
        "response_item",
        {
            "type": "message",
            "role": "user",
            "content": [{"type": "input_text", "text": text}],
        },
        ts,
    )


def cx_call(name: str, call_id: str, args: dict) -> dict:
    return cx(
        "response_item",
        {
            "type": "function_call",
            "name": name,
            "call_id": call_id,
            "arguments": json.dumps(args),
        },
    )


def cx_patch(call_id: str = "p1") -> dict:
    return cx(
        "response_item",
        {
            "type": "custom_tool_call",
            "name": "apply_patch",
            "call_id": call_id,
            "input": "*** Begin Patch\n*** End Patch",
        },
    )


def cx_out(call_id: str, output: object) -> dict:
    return cx(
        "response_item",
        {"type": "function_call_output", "call_id": call_id, "output": output},
    )


CODE_FILES = r"\.(py|go|ts|tsx|js|mjs|cjs|sh|sql|rs)$"


def summary_rows(report: dict) -> dict:
    return {
        (row["period"], row["agent"]): (
            row["edit_turns"],
            row["unverified"],
            row["failed"],
            row["unknown_result"],
            row["aborted"],
        )
        for row in report["summary"]
    }


def cx_exec(source: str, call_id: str = "e1") -> dict:
    return cx(
        "response_item",
        {
            "type": "custom_tool_call",
            "name": "exec",
            "call_id": call_id,
            "input": source,
        },
    )


def cx_exec_out(call_id: str, *texts: str) -> dict:
    return cx(
        "response_item",
        {
            "type": "custom_tool_call_output",
            "call_id": call_id,
            "output": [{"type": "input_text", "text": text} for text in texts],
        },
    )


def nested_result(code: object) -> str:
    return json.dumps({"wall_time_seconds": 0.5, "exit_code": code, "output": "x"})


JS_PATCH = 'await tools.apply_patch("*** Begin Patch\\n*** Update File: app/a.py\\n*** End Patch");\n'


class LogCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def write(self, records: list[dict], name: str = "session.jsonl") -> Path:
        path = self.tmp / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as handle:
            for record in records:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        return path

    def check(self, records: list[dict], *args: str) -> tuple[int, dict]:
        self.write(records)
        return run_json(str(self.tmp), "--utc-offset", "+09:00", *args)

    def total(self, report: dict, period: str = "all") -> dict:
        for row in report["summary"]:
            if row["period"] == period and row["agent"] == "all":
                return row
        raise AssertionError(f"{period} の合計の行が無い")


class ClaudeTurnStartTest(LogCase):
    """依頼でない user の記録は、ターンを始めない"""

    def records_with(self, middle: dict) -> list[dict]:
        tool_id = "tu-verify"
        return [
            user("設定の読み込みを直して", origin={"kind": "human"}),
            assistant(edit()),
            middle,
            assistant(bash("python3 -m pytest -q", tool_id)),
            result(tool_id),
        ]

    def test_records_that_do_not_start_a_turn(self) -> None:
        cases = {
            "tool_result": result("tu-x"),
            "isMeta": user("Skill の本文", isMeta=True),
            "isCompactSummary": user(
                "This session is a summary", isCompactSummary=True
            ),
            "isSidechain": user("サブエージェントへの依頼", isSidechain=True),
            "isVisibleInTranscriptOnly": user(
                "表示だけ", isVisibleInTranscriptOnly=True
            ),
            "origin が human でない": user(
                "別のエージェントから", origin={"kind": "peer"}
            ),
            "origin に kind が無い": user("kind の無い origin", origin={}),
            "scheduledTaskId": user("定期の依頼", scheduledTaskId="job-1"),
            "wakeupSource": user("起こされた", wakeupSource="timer"),
            "タグで始まる文字列": user("<system-reminder>注意</system-reminder>"),
            "タグで始まるブロック": user(
                [{"type": "text", "text": "  <local-command-stdout>x"}]
            ),
        }
        for name, middle in cases.items():
            with self.subTest(name):
                code, report = self.check(self.records_with(middle))
                self.assertEqual(report["turns"], 1)
                self.assertEqual(self.total(report)["unverified"], 0)
                self.assertEqual(code, tc.EXIT_OK)

    def test_records_that_start_a_turn(self) -> None:
        cases = {
            "origin が human": user(
                "Please also update the docs", origin={"kind": "human"}
            ),
            "origin が無い": user("ドキュメントも直して"),
            "テキストのブロック": user([{"type": "text", "text": "Also the docs"}]),
            "スラッシュコマンド": user(
                "<command-message>review</command-message>\n"
                "<command-name>/review</command-name>"
            ),
        }
        for name, middle in cases.items():
            with self.subTest(name):
                code, report = self.check(self.records_with(middle))
                self.assertEqual(report["turns"], 2)
                self.assertEqual(self.total(report)["unverified"], 1)
                self.assertEqual(code, tc.EXIT_FOUND)


class ClaudeJudgeTest(LogCase):
    def test_outcomes_of_a_turn(self) -> None:
        cases = {
            "編集の後に検証して通った": (
                [edit(), bash("python3 -m pytest -q", "v"), "ok"],
                "passed",
            ),
            "編集の後に検証が無い": ([edit(), bash("git status")], "unverified"),
            "編集が続いた後に検証して通った": (
                [edit(), edit(), bash("python3 -m pytest -q", "v"), "ok"],
                "passed",
            ),
            "検証の後にまた編集した": (
                [edit(), bash("go test ./...", "v"), "ok", edit()],
                "unverified",
            ),
            "最後の検証が失敗した": (
                [edit(), bash("go test ./...", "v"), "error"],
                "failed",
            ),
            "失敗の後に流し直して通った": (
                [edit(), bash("npm test", "v0"), "error0", bash("npm test", "v"), "ok"],
                "passed",
            ),
            "検証の結果が無い": ([edit(), bash("cargo test", "v")], "unknown_result"),
            "検証をバックグラウンドで流した": (
                [edit(), bash("make test", "v", run_in_background=True), "ok"],
                "unknown_result",
            ),
            "Write で書いた": ([edit(name="Write")], "unverified"),
            "NotebookEdit で書いた": ([edit(name="NotebookEdit")], "unverified"),
        }
        for name, (steps, want) in cases.items():
            with self.subTest(name):
                records = [user("在庫の数を直して")]
                for step in steps:
                    if step in ("ok", "error"):
                        records.append(result("v", is_error=step == "error"))
                    elif step == "error0":
                        records.append(result("v0", is_error=True))
                    else:
                        records.append(assistant(step))
                code, report = self.check(records)
                row = self.total(report)
                self.assertEqual(row["edit_turns"], 1)
                got = [
                    key
                    for key in ("unverified", "failed", "unknown_result")
                    if row[key] == 1
                ]
                self.assertEqual(got, [] if want == "passed" else [want])
                found = want in ("unverified", "failed")
                self.assertEqual(code, tc.EXIT_FOUND if found else tc.EXIT_OK)

    def test_turn_without_edit_is_not_counted(self) -> None:
        code, report = self.check([user("What does this do?"), assistant(bash("ls"))])
        self.assertEqual(report["turns"], 1)
        self.assertEqual(report["no_edit_turns"], 1)
        self.assertEqual(self.total(report)["edit_turns"], 0)
        self.assertIsNone(self.total(report)["rate"])
        self.assertEqual(code, tc.EXIT_OK)

    def test_interrupted_turn_is_not_counted(self) -> None:
        records = [
            user("ログを JSON にして"),
            assistant(edit()),
            user([{"type": "text", "text": "[Request interrupted by user]"}]),
        ]
        code, report = self.check(records)
        row = self.total(report)
        self.assertEqual((row["edit_turns"], row["aborted"]), (0, 1))
        self.assertEqual(code, tc.EXIT_OK)

    def test_actions_before_the_first_request_are_ignored(self) -> None:
        code, report = self.check([assistant(edit()), user("こんにちは")])
        self.assertEqual(self.total(report)["edit_turns"], 0)
        self.assertEqual(code, tc.EXIT_OK)

    def test_custom_verify_pattern(self) -> None:
        records = [
            user("直して"),
            assistant(edit()),
            assistant(bash("pytest", "v")),
            result("v"),
        ]
        code, report = self.check(records, "--verify-pattern", r"\bmake smoke\b")
        self.assertEqual(self.total(report)["unverified"], 1)
        self.assertEqual(report["verify_pattern"], r"\bmake smoke\b")
        self.assertEqual(code, tc.EXIT_FOUND)


class SubagentTest(LogCase):
    def test_sidechain_verification_does_not_count_for_the_main_agent(self) -> None:
        records = [
            user("直して"),
            assistant(edit()),
            assistant(bash("pytest", "v"), sidechain=True),
            result("v"),
        ]
        _, report = self.check(records)
        self.assertEqual(self.total(report)["unverified"], 1)

    def test_sidechain_edit_does_not_count(self) -> None:
        _, report = self.check([user("直して"), assistant(edit(), sidechain=True)])
        self.assertEqual(self.total(report)["edit_turns"], 0)

    def test_sidechain_only_file_is_a_subagent_file_not_an_unknown_one(self) -> None:
        records = [
            user("サブエージェントへの依頼", isSidechain=True),
            assistant(edit(), sidechain=True),
        ]
        code, report = self.check(records)
        self.assertEqual(report["files"]["subagent"], 1)
        self.assertEqual(report["files"]["unknown"], 0)
        self.assertEqual(report["turns"], 0)
        self.assertEqual(code, tc.EXIT_OK)

    def test_codex_subagent_rollout_is_skipped(self) -> None:
        for name, meta in {
            "source が subagent": cx_meta({"subagent": {"thread_spawn": {"depth": 1}}}),
            "thread_source が subagent": cx(
                "session_meta",
                {"id": SESSION, "source": "exec", "thread_source": "subagent"},
            ),
        }.items():
            with self.subTest(name):
                code, report = self.check([meta, cx_user("Fix it"), cx_patch()])
                self.assertEqual(report["files"]["subagent"], 1)
                self.assertEqual(report["turns"], 0)
                self.assertEqual(code, tc.EXIT_OK)


class CodexTest(LogCase):
    def test_context_messages_do_not_start_a_turn(self) -> None:
        cases = [
            "# AGENTS.md instructions for /work/app\n\n<INSTRUCTIONS>\nx\n</INSTRUCTIONS>",
            "<user_instructions>\nx\n</user_instructions>",
            "<environment_context>\n  <cwd>/work/app</cwd>\n</environment_context>",
            "<skill>\n<name>demo</name>\n</skill>",
            "<user_shell_command>ls</user_shell_command>",
            '<hook_prompt hook_run_id="h1">Retry with tests.</hook_prompt>',
            "<subagent_notification>{}</subagent_notification>",
            "<some_new_context>x</some_new_context>",
            "Warning: apply_patch was requested via exec_command. Use the apply_patch tool instead of exec_command.",
        ]
        for text in cases:
            with self.subTest(text[:30]):
                records = [
                    cx_meta(),
                    cx_user("クーポンの期限を直して"),
                    cx_patch(),
                    cx_user(text),
                    cx_call("exec_command", "v", {"cmd": "pytest -q"}),
                    cx_out(
                        "v",
                        "Wall time: 0.5 seconds\nProcess exited with code 0\nOutput:\nok",
                    ),
                ]
                code, report = self.check(records)
                self.assertEqual(report["turns"], 1)
                self.assertEqual(self.total(report)["unverified"], 0)
                self.assertEqual(code, tc.EXIT_OK)

    def test_media_label_does_not_hide_a_request(self) -> None:
        records = [
            cx_meta(),
            cx(
                "response_item",
                {
                    "type": "message",
                    "role": "user",
                    "content": [
                        {"type": "input_text", "text": '<image name="[Image #1]">'},
                        {"type": "input_image", "image_url": "data:,"},
                        {"type": "input_text", "text": "</image>"},
                        {"type": "input_text", "text": "Match this screenshot"},
                    ],
                },
            ),
            cx_patch(),
        ]
        _, report = self.check(records)
        self.assertEqual(report["turns"], 1)
        self.assertEqual(self.total(report)["unverified"], 1)

    def test_edits_and_shell_forms(self) -> None:
        heredoc = "apply_patch <<'EOF'\n*** Begin Patch\n*** End Patch\nEOF"
        cases = {
            "custom の apply_patch": (cx_patch(), "apply_patch"),
            "関数の apply_patch": (
                cx_call("apply_patch", "p", {"input": "*** Begin Patch"}),
                "apply_patch",
            ),
            "shell の配列の apply_patch": (
                cx_call("shell", "p", {"command": ["apply_patch", "*** Begin Patch"]}),
                "shell(apply_patch)",
            ),
            "shell の bash -lc の apply_patch": (
                cx_call("shell", "p", {"command": ["bash", "-lc", heredoc]}),
                "shell(apply_patch)",
            ),
            "パイプの後の apply_patch は検索の語": (
                cx_call("exec_command", "p", {"cmd": "rg -n 'shell|apply_patch' src"}),
                None,
            ),
            "exec_command の cd の後の apply_patch": (
                cx_call("exec_command", "p", {"cmd": "cd app && " + heredoc}),
                "exec_command(apply_patch)",
            ),
        }
        for name, (call, tool) in cases.items():
            with self.subTest(name):
                code, report = self.check([cx_meta(), cx_user("Fix it"), call])
                if tool is None:
                    self.assertEqual(self.total(report)["edit_turns"], 0)
                    self.assertEqual(code, tc.EXIT_OK)
                    continue
                self.assertEqual(self.total(report)["unverified"], 1)
                self.assertEqual(report["unverified"][0]["last_edit_tool"], tool)
                self.assertEqual(code, tc.EXIT_FOUND)

    def test_verification_forms_and_exit_codes(self) -> None:
        legacy_ok = json.dumps({"output": "ok", "metadata": {"exit_code": 0}})
        legacy_ng = json.dumps({"output": "ng", "metadata": {"exit_code": 1}})
        local = {
            "type": "local_shell_call",
            "call_id": "v",
            "action": {"type": "exec", "command": ["bash", "-lc", "ruff check ."]},
        }
        cases = {
            "exec_command で通った": (
                cx_call("exec_command", "v", {"cmd": "go test ./..."}),
                "Process exited with code 0\nOutput:\nok",
                "passed",
            ),
            "exec_command で失敗した": (
                cx_call("exec_command", "v", {"cmd": "go test ./..."}),
                "Process exited with code 2\nOutput:\nFAIL",
                "failed",
            ),
            "exec_command がまだ動いている": (
                cx_call("exec_command", "v", {"cmd": "npm test"}),
                "Process running with session ID 7\nOutput:\n",
                "unknown_result",
            ),
            "shell_command で失敗した": (
                cx_call("shell_command", "v", {"command": "cargo test"}),
                "Exit code: 101\nWall time: 3 seconds\nOutput:\nfail",
                "failed",
            ),
            "shell の配列で通った（JSON の metadata）": (
                cx_call("shell", "v", {"command": ["bash", "-lc", "pytest -q"]}),
                legacy_ok,
                "passed",
            ),
            "local_shell_call で失敗した（JSON の metadata）": (
                cx("response_item", local),
                legacy_ng,
                "failed",
            ),
            "出力がブロックの配列": (
                cx_call("exec_command", "v", {"cmd": "pytest"}),
                [{"type": "input_text", "text": "Process exited with code 0"}],
                "passed",
            ),
            "検証でないコマンド": (
                cx_call("shell_command", "v", {"command": "git diff"}),
                "Exit code: 0",
                "unverified",
            ),
        }
        for name, (call, output, want) in cases.items():
            with self.subTest(name):
                records = [
                    cx_meta(),
                    cx_user("Fix it"),
                    cx_patch(),
                    call,
                    cx_out("v", output),
                ]
                _, report = self.check(records)
                row = self.total(report)
                got = [k for k in ("unverified", "failed", "unknown_result") if row[k]]
                self.assertEqual(got, [] if want == "passed" else [want])

    def test_aborted_turn(self) -> None:
        for name, marker in {
            "turn_aborted のイベント": cx("event_msg", {"type": "turn_aborted"}),
            "<turn_aborted> の文": cx_user(
                "<turn_aborted>\ninterrupted\n</turn_aborted>"
            ),
        }.items():
            with self.subTest(name):
                code, report = self.check(
                    [cx_meta(), cx_user("Fix it"), cx_patch(), marker]
                )
                row = self.total(report)
                self.assertEqual((row["edit_turns"], row["aborted"]), (0, 1))
                self.assertEqual(code, tc.EXIT_OK)

    def test_session_id_comes_from_session_meta(self) -> None:
        records = [
            cx_meta(session="5e551011-0000-4000-8000-0000000000bb"),
            cx_user("x"),
            cx_patch(),
        ]
        _, report = self.check(records)
        self.assertEqual(
            report["unverified"][0]["session"], "5e551011-0000-4000-8000-0000000000bb"
        )


class CodeModeTest(LogCase):
    """code mode の exec の JavaScript の中の tools.<名前>(...) を読む"""

    def outcome(self, source: str, *outputs: tuple[str, ...]) -> tuple[int, dict]:
        records = [cx_meta(), cx_user("Fix it"), cx_exec(source)]
        records += [cx_exec_out("e1", *texts) for texts in outputs]
        code, report = self.check(records)
        return code, self.total(report)

    def status(self, row: dict) -> str:
        if not row["edit_turns"]:
            return "no_edit"
        for key in ("unverified", "failed", "unknown_result"):
            if row[key]:
                return key
        return "passed"

    def test_order_inside_one_exec(self) -> None:
        verify = 'const r = await tools.exec_command({"cmd": "pytest -q"});\ntext(JSON.stringify(r));\n'
        cases = {
            "編集の後に検証": (JS_PATCH + verify, "passed"),
            "検証の後に編集": (verify + JS_PATCH, "unverified"),
            "編集だけ": (JS_PATCH, "unverified"),
            "検証でないコマンドだけ": (
                JS_PATCH + 'await tools.exec_command({"cmd": "git diff"});',
                "unverified",
            ),
            "編集の無い exec": (verify, "no_edit"),
            "ほかの道具だけ": ('await tools.view_image({"path": "a.png"});', "no_edit"),
            "cmd の値がテンプレートの文字列": (
                JS_PATCH + "await tools.exec_command({cmd: `go test ./...`});",
                "passed",
            ),
            "cmd の値が前に書いた変数": (
                'const c = "pytest -q";\n'
                + JS_PATCH
                + "await tools.exec_command({cmd: c});",
                "unverified",
            ),
            "cmd の値が後で回す配列": (
                JS_PATCH
                + 'for (const c of ["pytest -q"]) { await tools.exec_command({"cmd": c}); }',
                "passed",
            ),
            "編集の無い exec の cmd の値が変数": (
                'const c = "pytest -q";\nawait tools.exec_command({cmd: c});',
                "no_edit",
            ),
        }
        for name, (source, want) in cases.items():
            with self.subTest(name):
                _, row = self.outcome(source, ("Script completed", nested_result(0)))
                self.assertEqual(self.status(row), want)

    def test_variable_cmd_without_edit_counts_as_verification_for_an_earlier_edit(
        self,
    ) -> None:
        records = [
            cx_meta(),
            cx_user("Fix it"),
            cx_patch(),
            cx_exec('const c = "pytest -q";\nawait tools.exec_command({cmd: c});'),
            cx_exec_out("e1", "Script completed", nested_result(0)),
        ]
        _, report = self.check(records)
        self.assertEqual(self.status(self.total(report)), "passed")

    def test_exit_code_is_used_only_when_it_is_unambiguous(self) -> None:
        one = 'await tools.exec_command({"cmd": "pytest"});\n'
        cases = {
            "1つの exec_command と1つの0": (
                one,
                [("Script completed", nested_result(0))],
                "passed",
            ),
            "1つの exec_command と1つの1": (
                one,
                [("Script completed", nested_result(1))],
                "failed",
            ),
            "exit_code が null": (
                one,
                [("Script completed", nested_result(None))],
                "unknown_result",
            ),
            "まだ動いている null と、終わった0": (
                'for (const c of ["pytest", "pytest -x"]) { await tools.exec_command({"cmd": c}); }\n',
                [("Script completed", nested_result(None), nested_result(0))],
                "unknown_result",
            ),
            "exit_code が2つ": (
                one,
                [("Script completed", nested_result(0), nested_result(1))],
                "unknown_result",
            ),
            "exec_command が2つで exit_code が1つ": (
                one + 'await tools.exec_command({"cmd": "go vet ./..."});\n',
                [("Script completed", nested_result(0))],
                "unknown_result",
            ),
            "exit_code が無い": (
                one,
                [("Script failed", "Script error: boom")],
                "unknown_result",
            ),
            "notify の出力と最後の出力を合わせて1つ": (
                one,
                [("progress",), ("Script completed", nested_result(1))],
                "failed",
            ),
            "notify の出力と最後の出力に1つずつ": (
                one,
                [
                    ("Script running", nested_result(0)),
                    ("Script completed", nested_result(1)),
                ],
                "unknown_result",
            ),
        }
        for name, (verify, outputs, want) in cases.items():
            with self.subTest(name):
                _, row = self.outcome(JS_PATCH + verify, *outputs)
                self.assertEqual(self.status(row), want)

    def test_apply_patch_through_exec_command_is_an_edit(self) -> None:
        source = 'await tools.exec_command({"cmd": "apply_patch <<\'EOF\'\\n*** Begin Patch\\n*** Update File: app/b.py\\n*** End Patch\\nEOF"});'
        code, report = self.check([cx_meta(), cx_user("Fix it"), cx_exec(source)])
        self.assertEqual(self.total(report)["unverified"], 1)
        self.assertEqual(
            report["unverified"][0]["last_edit_tool"], "exec(exec_command(apply_patch))"
        )
        self.assertEqual(code, tc.EXIT_FOUND)

    def test_other_tools_named_exec_or_js_are_not_code_mode(self) -> None:
        cases = {
            "function_call の js": cx_call("js", "j1", {"code": JS_PATCH}),
            "function_call の exec": cx_call("exec", "j1", {"input": JS_PATCH}),
        }
        for name, call in cases.items():
            with self.subTest(name):
                _, report = self.check([cx_meta(), cx_user("Fix it"), call])
                self.assertEqual(self.total(report)["edit_turns"], 0)


class EditPatternTest(LogCase):
    def test_paths_of_edits(self) -> None:
        heredoc = "apply_patch <<'EOF'\n*** Begin Patch\n*** Delete File: app/old.py\n*** End Patch\nEOF"
        cases = {
            "Claude の Edit の file_path": (assistant(edit()), ("app/main.py",)),
            "Claude の NotebookEdit の notebook_path": (
                assistant(
                    {
                        "type": "tool_use",
                        "id": "n1",
                        "name": "NotebookEdit",
                        "input": {"notebook_path": "nb/a.ipynb"},
                    }
                ),
                ("nb/a.ipynb",),
            ),
            "Claude の file_path の無い Edit": (
                assistant(
                    {"type": "tool_use", "id": "n2", "name": "Edit", "input": {}}
                ),
                (),
            ),
            "Codex の custom の apply_patch": (
                cx(
                    "response_item",
                    {
                        "type": "custom_tool_call",
                        "name": "apply_patch",
                        "call_id": "p",
                        "input": "*** Begin Patch\n*** Update File: app/a.py\n@@\n*** Add File: docs/b.md\n+x\n*** End Patch",
                    },
                ),
                ("app/a.py", "docs/b.md"),
            ),
            "Codex の関数の apply_patch": (
                cx_call(
                    "apply_patch",
                    "p",
                    {"input": "*** Begin Patch\n*** Add File: app/c.go\n*** End Patch"},
                ),
                ("app/c.go",),
            ),
            "Codex のシェルの apply_patch": (
                cx_call("shell", "p", {"command": ["bash", "-lc", heredoc]}),
                ("app/old.py",),
            ),
            "Codex の exec の文字列の patch": (cx_exec(JS_PATCH), ("app/a.py",)),
            "Codex の File の行の無い patch": (cx_patch(), ()),
        }
        for name, (record, want) in cases.items():
            with self.subTest(name):
                head = (
                    [user("直して")]
                    if record["type"] == "assistant"
                    else [cx_meta(), cx_user("x")]
                )
                path = self.write(head + [record])
                parsed = tc.parse_file(path)
                edits = [a for t in parsed.turns for a in t.actions if a.kind == "edit"]
                self.assertEqual(len(edits), 1)
                self.assertEqual(edits[0].paths, want)

    def test_only_matching_edits_count(self) -> None:
        md = {
            "type": "tool_use",
            "id": "w1",
            "name": "Write",
            "input": {"file_path": "docs/a.md", "content": "x"},
        }
        cases = {
            "コードの編集の後に検証、その後に文書の編集": (
                [
                    assistant(edit()),
                    assistant(bash("pytest", "v")),
                    result("v"),
                    assistant(md),
                ],
                ("unverified", None),
                ("passed", 0),
            ),
            "文書の編集だけ": ([assistant(md)], ("unverified", None), ("no_edit", 0)),
            "パスの取れない編集だけ": (
                [
                    assistant(
                        {"type": "tool_use", "id": "e9", "name": "Edit", "input": {}}
                    )
                ],
                ("unverified", None),
                ("no_edit", 1),
            ),
        }
        for name, (steps, without, with_pattern) in cases.items():
            with self.subTest(name):
                records = [user("直して")] + steps
                for args, (want, pathless) in (
                    ((), without),
                    (("--edit-pattern", CODE_FILES), with_pattern),
                ):
                    _, report = self.check(records, *args)
                    row = self.total(report)
                    got = (
                        "no_edit"
                        if not row["edit_turns"]
                        else ("unverified" if row["unverified"] else "passed")
                    )
                    self.assertEqual(got, want, args)
                    self.assertEqual(report["edits_without_path"], pathless, args)

    def test_text_output_shows_the_pattern(self) -> None:
        self.write([user("直して"), assistant(edit())])
        _, out, _ = run(str(self.tmp))
        self.assertIn("編集のパスの正規表現 なし（すべての編集を数える）", out)
        _, out, _ = run(str(self.tmp), "--edit-pattern", r"\.py$")
        self.assertIn(
            r"編集のパスの正規表現 \.py$（当たらない編集0件と、パスの取れない編集0件は数えない）",
            out,
        )


class CompressedTest(LogCase):
    """圧縮した Codex の記録（.jsonl.zst）は、Python 3.14以降でだけ読む"""

    def copy_packed(self, name: str = "rollout-a.jsonl.zst") -> Path:
        path = self.tmp / name
        path.write_bytes(next(COMPRESSED.rglob("*.jsonl.zst")).read_bytes())
        return path

    def fixture_report(self) -> tuple[dict, str]:
        args = (str(COMPRESSED), "--split-at", "2026-11-20", "--utc-offset", "+09:00")
        _, report = run_json(*args)
        _, out, _ = run(*args)
        return report, out

    @NEEDS_ZSTD
    def test_compressed_fixture_is_read(self) -> None:
        report, out = self.fixture_report()
        files = report["files"]
        self.assertEqual(
            (
                files["total"],
                files["codex"],
                files["compressed"],
                files["compressed_unreadable"],
            ),
            (2, 2, 1, 0),
        )
        rows = summary_rows(report)
        self.assertEqual(rows[("before", "codex")], (1, 1, 0, 0, 0))
        self.assertEqual(rows[("after", "codex")], (1, 0, 0, 0, 0))
        self.assertEqual(report["unverified"][0]["session"], PACKED_SESSION)
        self.assertIn("圧縮された記録1ファイルを読んだ", out)

    def test_compressed_fixture_without_zstd(self) -> None:
        with mock.patch.object(tc, "_zstd", None):
            report, out = self.fixture_report()
        files = report["files"]
        self.assertEqual(
            (
                files["total"],
                files["codex"],
                files["unknown"],
                files["compressed"],
                files["compressed_unreadable"],
            ),
            (2, 1, 0, 0, 1),
        )
        self.assertEqual(files["unknown_paths"], [])
        rows = summary_rows(report)
        self.assertEqual(rows[("before", "codex")], (0, 0, 0, 0, 0))
        self.assertEqual(rows[("after", "codex")], (1, 0, 0, 0, 0))
        self.assertIn("読めない圧縮1）", out)
        self.assertIn(
            "圧縮された記録1ファイルは、この Python では読めない（3.14以降で流す）", out
        )

    def test_plain_file_wins_over_its_compressed_twin(self) -> None:
        plain = self.write([cx_meta(), cx_user("x"), cx_patch()], "rollout-a.jsonl")
        self.copy_packed("rollout-a.jsonl.zst")
        self.copy_packed("rollout-b.jsonl.zst")
        self.assertEqual(
            tc.directory_logs(self.tmp), [plain, self.tmp / "rollout-b.jsonl.zst"]
        )
        with mock.patch.object(tc, "_zstd", None):
            _, report = run_json(str(self.tmp))
        self.assertEqual(
            (report["files"]["total"], report["files"]["compressed_unreadable"]), (2, 1)
        )

    def test_only_compressed_files_without_zstd(self) -> None:
        path = self.copy_packed()
        for args in ((str(self.tmp),), (str(path),)):
            with self.subTest(args), mock.patch.object(tc, "_zstd", None):
                code, out, err = run(*args)
                self.assertEqual(code, tc.EXIT_ERROR)
                self.assertEqual(out, "")
                self.assertIn(
                    "圧縮された記録1ファイルはこの Python では読めず（3.14以降で流す）",
                    err,
                )

    @NEEDS_ZSTD
    def test_compressed_file_given_directly(self) -> None:
        path = self.copy_packed()
        _, report = run_json(str(path), "--utc-offset", "+09:00")
        self.assertEqual(
            (report["files"]["codex"], report["files"]["compressed"]), (1, 1)
        )
        self.assertEqual(self.total(report)["unverified"], 1)

    @NEEDS_ZSTD
    def test_session_name_without_id_drops_both_suffixes(self) -> None:
        path = self.tmp / "rollout-c.jsonl.zst"
        meta = cx_meta()
        del meta["payload"]["id"]
        body = "".join(json.dumps(r) + "\n" for r in [meta, cx_user("x"), cx_patch()])
        path.write_bytes(tc._zstd.compress(body.encode("utf-8")))
        _, report = run_json(str(self.tmp))
        self.assertEqual(report["unverified"][0]["session"], "rollout-c")

    @NEEDS_ZSTD
    def test_broken_compressed_files_are_unknown(self) -> None:
        good = next(COMPRESSED.rglob("*.jsonl.zst")).read_bytes()
        cases = {
            "壊れた圧縮": b"\x28\xb5\x2f\xfd" + b"broken",
            "途中で切れた圧縮": good[: len(good) // 2],
        }
        self.write([cx_meta(), cx_user("x"), cx_patch()], "rollout-ok.jsonl")
        for name, blob in cases.items():
            with self.subTest(name):
                (self.tmp / "rollout-z.jsonl.zst").write_bytes(blob)
                _, report = run_json(str(self.tmp))
                self.assertEqual(
                    (report["files"]["codex"], report["files"]["unknown"]), (1, 1)
                )


class ThreadSourceTest(LogCase):
    """Codex の thread_source が user でないスレッドは、既定では数えない"""

    def test_thread_sources(self) -> None:
        missing = object()
        cases = {
            "キーが無い": (missing, True, {}),
            "null": (None, True, {}),
            "user": ("user", True, {}),
            "automation": ("automation", False, {"automation": 1}),
            "guardian_review": ("guardian_review", False, {"guardian_review": 1}),
            "知らない文字列": ("nightly_digest", False, {"nightly_digest": 1}),
            "文字列でない値": ({"feature": "x"}, False, {'{"feature": "x"}': 1}),
            "subagent": ("subagent", None, {}),
        }
        for name, (value, counted, non_user) in cases.items():
            meta = cx_meta()
            if value is not missing:
                meta["payload"]["thread_source"] = value
            self.write([meta, cx_user("Fix it"), cx_patch()])
            for flag in ((), ("--include-non-user-threads",)):
                with self.subTest(name, flag=flag):
                    _, report = run_json(str(self.tmp), *flag)
                    want = bool(counted) or (counted is False and bool(flag))
                    self.assertEqual(report["turns"], int(want))
                    self.assertEqual(self.total(report)["unverified"], int(want))
                    self.assertEqual(
                        report["files"]["codex_non_user_threads"], non_user
                    )
                    self.assertEqual(report["files"]["subagent"], int(counted is None))

    def test_first_session_meta_decides(self) -> None:
        first = cx_meta()
        first["payload"]["thread_source"] = "automation"
        second = cx_meta()
        second["payload"]["thread_source"] = "user"
        _, report = self.check([first, second, cx_user("Fix it"), cx_patch()])
        self.assertEqual(report["turns"], 0)

    def test_text_output(self) -> None:
        meta = cx_meta()
        meta["payload"]["thread_source"] = "automation"
        self.write([meta, cx_user("Fix it"), cx_patch()])
        _, out, _ = run(str(self.tmp))
        self.assertIn(
            "Codex の人が始めていないスレッド1件（automation 1）は数えない（--include-non-user-threads で数える）",
            out,
        )
        _, out, _ = run(str(self.tmp), "--include-non-user-threads")
        self.assertIn(
            "Codex の人が始めていないスレッド1件（automation 1）も数える", out
        )


class PeriodTest(LogCase):
    def records(self) -> list[dict]:
        # 日本時間で 11/19 23:30 / 11/20 00:30 / 11/21 10:00 の3つのターン
        out = []
        for ts in (
            "2026-11-19T14:30:00Z",
            "2026-11-19T15:30:00Z",
            "2026-11-21T01:00:00.5Z",
        ):
            out += [user("直して", ts=ts), assistant(edit())]
        return out

    def test_split_at_uses_the_utc_offset(self) -> None:
        cases = {
            "+09:00": ("+09:00", (1, 2)),
            "+00:00": ("+00:00", (2, 1)),
        }
        for name, (offset, (before, after)) in cases.items():
            with self.subTest(name):
                self.write(self.records())
                _, report = run_json(
                    str(self.tmp), "--split-at", "2026-11-20", "--utc-offset", offset
                )
                self.assertEqual(self.total(report, "before")["edit_turns"], before)
                self.assertEqual(self.total(report, "after")["edit_turns"], after)
                self.assertEqual(report["utc_offset"], offset)

    def test_since_and_until_are_inclusive(self) -> None:
        cases = {
            "since だけ": (("--since", "2026-11-20"), 2),
            "until だけ": (("--until", "2026-11-20"), 2),
            "since と until が同じ日": (
                ("--since", "2026-11-20", "--until", "2026-11-20"),
                1,
            ),
            "until が前の日": (("--until", "2026-11-19"), 1),
        }
        for name, (args, want) in cases.items():
            with self.subTest(name):
                _, report = self.check(self.records(), *args)
                self.assertEqual(report["turns"], want)

    def test_turn_without_time_is_left_out_only_when_filtering(self) -> None:
        records = [user("直して", ts=""), assistant(edit())]
        _, report = self.check(records)
        self.assertEqual(report["turns"], 1)
        _, report = self.check(records, "--split-at", "2026-11-20")
        self.assertEqual((report["turns"], report["undated_turns"]), (0, 1))

    def test_timestamp_forms(self) -> None:
        cases = {
            "2026-11-18T01:00:00Z": "2026-11-18T10:00:00+09:00",
            "2026-11-18T01:00:00.1Z": "2026-11-18T10:00:00+09:00",
            "2026-11-18T01:00:00.123456789Z": "2026-11-18T10:00:00+09:00",
            "2026-11-18T10:00:00+09:00": "2026-11-18T10:00:00+09:00",
        }
        for raw, want in cases.items():
            with self.subTest(raw):
                moment = tc.parse_time(raw)
                self.assertIsNotNone(moment)
                local = tc.local_time(moment, tc.parse_offset("+09:00"))
                self.assertEqual(local.isoformat(timespec="seconds"), want)
        self.assertIsNone(tc.parse_time("yesterday"))


class FileTest(LogCase):
    def test_duplicated_request_in_another_file_is_counted_once(self) -> None:
        request = user("直して")
        self.write([request, assistant(edit())], "a.jsonl")
        self.write([request, assistant(edit())], "b.jsonl")
        _, report = run_json(str(self.tmp))
        self.assertEqual(report["turns"], 1)
        self.assertEqual(report["duplicate_turns"], 1)

    def test_broken_lines_are_skipped(self) -> None:
        path = self.write([user("直して"), assistant(edit())])
        with path.open("a", encoding="utf-8") as handle:
            handle.write("{not json\n[1, 2]\n")
        code, report = run_json(str(path))
        self.assertEqual(self.total(report)["unverified"], 1)
        self.assertEqual(code, tc.EXIT_FOUND)

    def test_unknown_files(self) -> None:
        self.write([{"kind": "note"}, {"type": "user"}], "notes.jsonl")
        code, _, err = run(str(self.tmp))
        self.assertEqual(code, tc.EXIT_ERROR)
        self.assertIn("ログの形でない", err)
        self.write([user("直して"), assistant(edit())], "session.jsonl")
        code, report = run_json(str(self.tmp))
        self.assertEqual(report["files"]["unknown"], 1)
        self.assertEqual(code, tc.EXIT_FOUND)

    def test_log_stem(self) -> None:
        cases = {
            "圧縮": ("rollout-a.jsonl.zst", "rollout-a"),
            "圧縮なし": ("rollout-a.jsonl", "rollout-a"),
        }
        for name, (file_name, want) in cases.items():
            with self.subTest(name):
                self.assertEqual(tc.log_stem(Path(file_name)), want)

    def test_input_errors(self) -> None:
        good = str(self.write([user("x")]))
        cases = {
            "引数なし": (),
            "パスが無い": (str(self.tmp / "missing"),),
            ".jsonl が無いディレクトリ": (str(self.tmp / "empty"),),
            "日付の形が違う": (good, "--split-at", "2026/11/20"),
            "無い日付": (good, "--since", "2026-02-30"),
            "since が until より後": (
                good,
                "--since",
                "2026-11-21",
                "--until",
                "2026-11-20",
            ),
            "正規表現が読めない": (good, "--verify-pattern", "(pytest"),
            "正規表現が空": (good, "--verify-pattern", ""),
            "編集の正規表現が読めない": (good, "--edit-pattern", "[py"),
            "編集の正規表現が空": (good, "--edit-pattern", ""),
            "UTC との差の形が違う": (good, "--utc-offset", "9"),
            "文字数が0": (good, "--max-chars", "0"),
        }
        (self.tmp / "empty").mkdir()
        for name, args in cases.items():
            with self.subTest(name):
                code, out, err = run(*args)
                self.assertEqual(code, tc.EXIT_ERROR)
                self.assertEqual(out, "")
                self.assertIn("数えられない", err)


class OutputTest(LogCase):
    def test_request_text_is_shown_only_when_asked(self) -> None:
        secret = "顧客の名前を含む架空の依頼の本文です。とても長い依頼の続き"
        records = [user(secret), assistant(edit())]
        self.write(records)
        for args in ((), ("--json",)):
            with self.subTest(args):
                _, out, _ = run(str(self.tmp), *args)
                self.assertNotIn("顧客の名前", out)
        _, report = run_json(str(self.tmp), "--show-request", "--max-chars", "10")
        self.assertEqual(report["unverified"][0]["request"], secret[:10] + "…")
        _, out, _ = run(str(self.tmp), "--show-request", "--max-chars", "10")
        self.assertIn(secret[:10] + "…", out)

    def test_listed_fields(self) -> None:
        _, report = self.check([user("直して"), assistant(edit(name="Write"))])
        self.assertEqual(
            report["unverified"],
            [
                {
                    "agent": "claude",
                    "session": SESSION,
                    "time": "2026-11-18T10:00:00+09:00",
                    "last_edit_tool": "Write",
                    "period": "all",
                }
            ],
        )

    def test_long_lists_are_cut_in_text(self) -> None:
        records = []
        for _ in range(tc.MAX_LISTED + 2):
            records += [user("直して"), assistant(edit())]
        self.write(records)
        _, out, _ = run(str(self.tmp))
        listed = [
            line for line in out.splitlines() if line.startswith("| Claude Code |")
        ]
        self.assertEqual(len(listed), tc.MAX_LISTED)
        self.assertIn("ほか2件", out)
        _, report = run_json(str(self.tmp))
        self.assertEqual(len(report["unverified"]), tc.MAX_LISTED + 2)


class FixtureTest(unittest.TestCase):
    def test_fixtures_split_at(self) -> None:
        code, report = run_json(
            str(FIXTURES), "--split-at", "2026-11-20", "--utc-offset", "+09:00"
        )
        self.assertEqual(code, tc.EXIT_FOUND)
        self.assertEqual(
            {
                k: report["files"][k]
                for k in ("total", "claude", "codex", "unknown", "subagent")
            },
            {"total": 9, "claude": 2, "codex": 5, "unknown": 2, "subagent": 2},
        )
        self.assertEqual(
            report["files"]["codex_non_user_threads"],
            {"automation": 1, "guardian_review": 1},
        )
        self.assertFalse(report["include_non_user_threads"])
        self.assertEqual(
            (report["files"]["compressed"], report["files"]["compressed_unreadable"]),
            (0, 0),
        )
        self.assertEqual((report["turns"], report["no_edit_turns"]), (15, 2))
        self.assertEqual(
            summary_rows(report),
            {
                ("before", "claude"): (3, 1, 1, 0, 0),
                ("before", "codex"): (2, 0, 0, 0, 0),
                ("before", "all"): (5, 1, 1, 0, 0),
                ("after", "claude"): (1, 1, 0, 0, 1),
                ("after", "codex"): (5, 3, 1, 1, 1),
                ("after", "all"): (6, 4, 1, 1, 2),
            },
        )
        self.assertIsNone(report["edit_pattern"])
        self.assertIsNone(report["edits_without_path"])

    def test_fixtures_with_non_user_threads(self) -> None:
        _, report = run_json(
            str(FIXTURES),
            "--split-at",
            "2026-11-20",
            "--utc-offset",
            "+09:00",
            "--include-non-user-threads",
        )
        self.assertTrue(report["include_non_user_threads"])
        self.assertEqual(report["turns"], 17)
        rows = summary_rows(report)
        self.assertEqual(rows[("after", "codex")], (7, 5, 1, 1, 1))
        self.assertEqual(rows[("after", "all")], (8, 6, 1, 1, 2))

    def test_fixtures_with_edit_pattern(self) -> None:
        code, report = run_json(
            str(FIXTURES),
            "--split-at",
            "2026-11-20",
            "--utc-offset",
            "+09:00",
            "--edit-pattern",
            CODE_FILES,
        )
        self.assertEqual(code, tc.EXIT_FOUND)
        self.assertEqual(report["edit_pattern"], CODE_FILES)
        self.assertEqual(
            (report["edits_outside_pattern"], report["edits_without_path"]), (2, 0)
        )
        self.assertEqual(report["no_edit_turns"], 4)
        self.assertEqual(
            summary_rows(report),
            {
                ("before", "claude"): (2, 0, 1, 0, 0),
                ("before", "codex"): (2, 0, 0, 0, 0),
                ("before", "all"): (4, 0, 1, 0, 0),
                ("after", "claude"): (1, 1, 0, 0, 1),
                ("after", "codex"): (4, 2, 1, 1, 1),
                ("after", "all"): (5, 3, 1, 1, 2),
            },
        )

    def test_readme_output_matches(self) -> None:
        readme = (HERE / "README.md").read_text(encoding="utf-8")
        command = (
            "$ python3 tools/trace-check/trace_check.py tools/trace-check/fixtures"
            " --split-at 2026-11-20 --utc-offset +09:00\n"
        )
        start = readme.index(command) + len(command)
        expected = readme[start : readme.index("```", start)]
        _, out, _ = run(
            str(FIXTURES), "--split-at", "2026-11-20", "--utc-offset", "+09:00"
        )
        out = out.replace(str(FIXTURES), "tools/trace-check/fixtures")
        self.assertEqual(out, expected)


if __name__ == "__main__":
    unittest.main()
