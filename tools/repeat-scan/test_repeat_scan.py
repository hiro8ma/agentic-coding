"""repeat_scan のテスト。

Usage:
    python3 -m unittest discover -s tools/repeat-scan
"""

from __future__ import annotations

import contextlib
import io
import itertools
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(HERE))

import repeat_scan as rs

CLOCK = itertools.count()


def ts() -> str:
    n = next(CLOCK)
    return f"2026-11-01T{n // 3600 % 24:02d}:{n // 60 % 60:02d}:{n % 60:02d}.000Z"


def cu(content: object, session: str = "s-1", **extra: object) -> dict:
    """Claude Code の user のレコード"""
    record = {
        "type": "user",
        "message": {"role": "user", "content": content},
        "isSidechain": False,
        "sessionId": session,
        "uuid": f"u-{next(CLOCK)}",
        "timestamp": ts(),
    }
    record.update(extra)
    return record


def ca(*blocks: dict, session: str = "s-1", **extra: object) -> dict:
    """Claude Code の assistant のレコード"""
    record = {
        "type": "assistant",
        "message": {"role": "assistant", "content": list(blocks)},
        "isSidechain": False,
        "sessionId": session,
        "uuid": f"u-{next(CLOCK)}",
        "timestamp": ts(),
    }
    record.update(extra)
    return record


def skill_use(name: str) -> dict:
    return {
        "type": "tool_use",
        "id": f"t-{next(CLOCK)}",
        "name": "Skill",
        "input": {"skill": name},
    }


def xmeta(session: str, source: object = "cli", **extra: object) -> dict:
    """Codex の session_meta"""
    payload = {"id": session, "timestamp": ts(), "cwd": "/srv/app", "source": source}
    if source is None:
        del payload["source"]
    payload.update(extra)
    return {"timestamp": ts(), "type": "session_meta", "payload": payload}


BROWSER = (
    '<in-app-browser-context source="https://example.com/cart">\n'
    "<title>カート</title>\n"
    "</in-app-browser-context>\n"
)


def xmsg(*texts: str, role: str = "user") -> dict:
    content = [{"type": "input_text", "text": text} for text in texts]
    return {
        "timestamp": ts(),
        "type": "response_item",
        "payload": {"type": "message", "role": role, "content": content},
    }


def xcall(payload: dict) -> dict:
    return {"timestamp": ts(), "type": "response_item", "payload": payload}


def shell(command: str, name: str = "exec_command") -> dict:
    return xcall(
        {
            "type": "function_call",
            "name": name,
            "arguments": json.dumps({"cmd": command}),
            "call_id": f"c-{next(CLOCK)}",
        }
    )


class LogCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.home = self.tmp / "home"
        self.home.mkdir()
        # 既定の場所が利用者の本物のログを指さないように、HOME を空のディレクトリにする
        patcher = mock.patch.dict(os.environ, {"HOME": str(self.home)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.claude_root = self.tmp / "claude"
        self.codex_root = self.tmp / "codex"

    def write(self, path: Path, records: list[dict]) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records),
            encoding="utf-8",
        )
        return path

    def claude(self, name: str, records: list[dict]) -> Path:
        return self.write(self.claude_root / "-srv-app" / f"{name}.jsonl", records)

    def codex(self, name: str, records: list[dict]) -> Path:
        return self.write(
            self.codex_root
            / "2026"
            / "11"
            / "01"
            / f"rollout-2026-11-01T00-00-00-{name}.jsonl",
            records,
        )

    def scan(self, claude: bool = True, codex: bool = False) -> rs.Scan:
        return rs.scan_roots(
            {
                rs.CLAUDE: [(str(self.claude_root), False)] if claude else [],
                rs.CODEX: [(str(self.codex_root), False)] if codex else [],
            }
        )

    def main(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = rs.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def run_json(
        self, *extra: str, claude: bool = True, codex: bool = False
    ) -> tuple[int, dict]:
        argv = []
        if claude:
            argv += ["--claude", str(self.claude_root)]
        if codex:
            argv += ["--codex", str(self.codex_root)]
        code, out, err = self.main(*argv, *extra, "--json")
        self.assertEqual(err, "")
        return code, json.loads(out)


class ClaudeRequestTest(LogCase):
    def test_each_exclusion_rule_drops_the_record_and_counts_it(self) -> None:
        testCases = {
            "ツールの結果": {
                "record": cu(
                    [{"type": "tool_result", "tool_use_id": "t", "content": "ok"}]
                ),
                "rule": "tool_result",
            },
            "isMeta": {
                "record": cu("# release-notes\n\n手順の本文", isMeta=True),
                "rule": "meta",
            },
            "isCompactSummary": {
                "record": cu("前の会話の要約の本文", isCompactSummary=True),
                "rule": "compact_summary",
            },
            "isSidechain": {
                "record": cu("サブエージェントへの指示", isSidechain=True),
                "rule": "sidechain",
            },
            "isVisibleInTranscriptOnly": {
                "record": cu("画面にだけ出す文", isVisibleInTranscriptOnly=True),
                "rule": "transcript_only",
            },
            "origin が task-notification": {
                "record": cu(
                    "バックグラウンドの作業が終わった",
                    origin={"kind": "task-notification"},
                ),
                "rule": "non_human_origin",
            },
            "origin が peer": {
                "record": cu(
                    "別のセッションからの依頼", origin={"kind": "peer", "from": "x"}
                ),
                "rule": "non_human_origin",
            },
            "scheduledTaskId がある": {
                "record": cu("毎朝の確認を流して", scheduledTaskId="st-1"),
                "rule": "scheduled",
            },
            "wakeupSource がある": {
                "record": cu("続きを確かめて", wakeupSource="timer"),
                "rule": "scheduled",
            },
            "task-notification のタグで始まる": {
                "record": cu(
                    "<task-notification>\n<status>completed</status>\n</task-notification>"
                ),
                "rule": "tagged",
            },
            "system-reminder のタグで始まる": {
                "record": cu(
                    [
                        {
                            "type": "text",
                            "text": "<system-reminder>\n日付が変わった\n</system-reminder>",
                        }
                    ]
                ),
                "rule": "tagged",
            },
            "中断の印": {
                "record": cu(
                    [
                        {
                            "type": "text",
                            "text": "[Request interrupted by user for tool use]",
                        }
                    ]
                ),
                "rule": "interrupted",
            },
            "画像だけ": {
                "record": cu(
                    [{"type": "image", "source": {"type": "base64", "data": "AA=="}}]
                ),
                "rule": "no_text",
            },
        }
        for tn, tc in testCases.items():
            with self.subTest(tn):
                self.claude(
                    tn,
                    [
                        cu("リリースノートを書いて", origin={"kind": "human"}),
                        tc["record"],
                    ],
                )
                scan = self.scan()
                stats = scan.stats[rs.CLAUDE]
                self.assertEqual(
                    [r.text for r in scan.requests], ["リリースノートを書いて"]
                )
                self.assertEqual(dict(stats.excluded), {tc["rule"]: 1})
                (self.claude_root / "-srv-app" / f"{tn}.jsonl").unlink()

    def test_human_origin_and_missing_origin_and_unclosed_tag_are_requests(
        self,
    ) -> None:
        testCases = {
            "origin が human": cu("在庫の表を直して", origin={"kind": "human"}),
            "origin が無い古い版": cu("在庫の表を直して"),
            "閉じタグの無いタグで始まる": cu("<div> を中央に寄せて"),
        }
        for tn, tc in testCases.items():
            with self.subTest(tn):
                path = self.claude(tn, [tc])
                self.assertEqual(len(self.scan().requests), 1)
                path.unlink()

    def test_slash_command_is_a_request_that_used_a_skill(self) -> None:
        testCases = {
            "command-name が先": (
                "<command-name>/weekly-report</command-name>\n"
                "<command-message>weekly-report</command-message>\n"
                "<command-args>今週の分</command-args>"
            ),
            "command-message が先": (
                "<command-message>weekly-report is running…</command-message>\n"
                "<command-name>/weekly-report</command-name>\n"
                "<command-args>今週の分</command-args>"
            ),
        }
        for tn, tc in testCases.items():
            with self.subTest(tn):
                path = self.claude(tn, [cu(tc)])
                (request,) = self.scan().requests
                self.assertEqual(request.text, "/weekly-report 今週の分")
                self.assertEqual(request.signals, {rs.SLASH_COMMAND})
                self.assertEqual(request.skills, {"/weekly-report"})
                path.unlink()

    def test_skill_tool_use_marks_the_request_until_the_next_human_request(
        self,
    ) -> None:
        self.claude(
            "turns",
            [
                cu("週報を作って"),
                ca(skill_use("weekly-report")),
                cu("PR の説明を書いて"),
                cu([{"type": "tool_result", "tool_use_id": "t", "content": "ok"}]),
                cu(
                    "バックグラウンドの作業が終わった",
                    origin={"kind": "task-notification"},
                ),
                ca(skill_use("pr-description")),
                cu("README の誤字を直して"),
                ca(skill_use("typo-fix"), isSidechain=True),
            ],
        )
        requests = {r.text: r for r in self.scan().requests}
        self.assertEqual(requests["週報を作って"].skills, {"weekly-report"})
        self.assertEqual(requests["PR の説明を書いて"].skills, {"pr-description"})
        self.assertEqual(requests["PR の説明を書いて"].signals, {rs.SKILL_TOOL})
        self.assertEqual(requests["README の誤字を直して"].signals, set())


class CodexRequestTest(LogCase):
    def test_injected_context_is_not_a_request(self) -> None:
        testCases = {
            "AGENTS.md": "# AGENTS.md instructions for /srv/app\n\n<INSTRUCTIONS>\nテストを先に書く\n</INSTRUCTIONS>",
            "user_instructions": "<user_instructions>\nテストを先に書く\n</user_instructions>",
            "environment_context": "<environment_context>\n  <cwd>/srv/app</cwd>\n</environment_context>",
            "turn_aborted": "<turn_aborted>\nThe user interrupted the previous turn.\n</turn_aborted>",
            "user_shell_command": "<user_shell_command>\nls\n</user_shell_command>",
            "subagent_notification": "<subagent_notification>\n{}\n</subagent_notification>",
            "agent_message_board_notification": "<agent_message_board_notification>x</agent_message_board_notification>",
            "codex_internal_context": '<codex_internal_context source="goal">\nx\n</codex_internal_context>',
            "goal_context": "<goal_context>x</goal_context>",
            "recommended_plugins": "<recommended_plugins>x</recommended_plugins>",
            "hook_prompt": '<hook_prompt hook_run_id="h-1">続けて</hook_prompt>',
            "external_context": "<external_ticket>x</external_ticket>",
            "warning": "Warning: The maximum number of unified exec processes you can keep open is 8.",
            "大文字と小文字の違う印": "<ENVIRONMENT_CONTEXT>\n  <cwd>/srv/app</cwd>\n</ENVIRONMENT_CONTEXT>",
        }
        labels = {"大文字と小文字の違う印": "environment_context"}
        for tn, tc in testCases.items():
            with self.subTest(tn):
                path = self.codex(
                    tn, [xmeta(tn), xmsg(tc), xmsg("カートの合計を直して")]
                )
                scan = self.scan(claude=False, codex=True)
                self.assertEqual(
                    [r.text for r in scan.requests], ["カートの合計を直して"]
                )
                self.assertEqual(
                    dict(scan.stats[rs.CODEX].excluded),
                    {f"injected:{labels.get(tn, tn)}": 1},
                )
                path.unlink()

    def test_marker_needs_both_the_start_and_the_end(self) -> None:
        self.codex(
            "x", [xmeta("x"), xmsg("<environment_context> という語の意味を教えて")]
        )
        (request,) = self.scan(claude=False, codex=True).requests
        self.assertEqual(request.text, "<environment_context> という語の意味を教えて")

    def test_request_prefix_and_media_labels_are_cut(self) -> None:
        image = {
            "timestamp": ts(),
            "type": "response_item",
            "payload": {
                "type": "message",
                "role": "user",
                "content": [
                    {
                        "type": "input_text",
                        "text": '<image name=[Image #1] path="shot.png">',
                    },
                    {"type": "input_image", "image_url": "data:image/png;base64,AA=="},
                    {"type": "input_text", "text": "</image>"},
                    {"type": "input_text", "text": "この画面の崩れを直して"},
                ],
            },
        }
        self.codex(
            "x",
            [
                xmeta("x"),
                xmsg(
                    "# Context:\n\n## Active file: cart.py\n\n## My request for Codex:\nfix the cart total\n"
                ),
                image,
            ],
        )
        texts = [r.text for r in self.scan(claude=False, codex=True).requests]
        self.assertEqual(texts, ["fix the cart total", "この画面の崩れを直して"])

    def test_skill_signals_mark_the_preceding_request(self) -> None:
        self.codex(
            "x",
            [
                xmeta("x"),
                xmsg("週報を作って"),
                xmsg(
                    "<skill>\n<name>weekly-report</name>\n<path>/srv/skills/weekly-report/SKILL.md</path>\n本文\n</skill>"
                ),
                xmsg("README の誤字を直して"),
                shell("sed -n '1,80p' .agents/skills/typo-fix/SKILL.md"),
                xmsg("在庫の表を直して"),
                xcall(
                    {
                        "type": "local_shell_call",
                        "call_id": "c-1",
                        "action": {
                            "type": "exec",
                            "command": ["cat", "skills/stock/SKILL.md"],
                        },
                    }
                ),
                xmsg("PR の説明を書いて"),
                shell("*** Update File: skills/pr/SKILL.md", name="apply_patch"),
                xcall(
                    {
                        "type": "custom_tool_call",
                        "name": "apply_patch",
                        "input": "*** Update File: skills/pr/SKILL.md",
                    }
                ),
                shell("cat docs/SKILL.md.bak"),
            ],
        )
        scan = self.scan(claude=False, codex=True)
        requests = {r.text: r for r in scan.requests}
        self.assertEqual(len(requests), 4)
        self.assertEqual(requests["週報を作って"].signals, {rs.SKILL_FRAGMENT})
        self.assertEqual(requests["週報を作って"].skills, {"weekly-report"})
        self.assertEqual(requests["README の誤字を直して"].signals, {rs.SKILL_MD_READ})
        self.assertEqual(requests["README の誤字を直して"].skills, {"typo-fix"})
        self.assertEqual(requests["在庫の表を直して"].skills, {"stock"})
        self.assertEqual(requests["PR の説明を書いて"].signals, set())
        self.assertEqual(scan.stats[rs.CODEX].excluded["skill_fragment"], 1)

    def test_sessions_that_a_person_did_not_drive_are_not_read(self) -> None:
        testCases = {
            "cli": {"source": "cli", "label": "cli", "want": 1},
            "vscode": {"source": "vscode", "label": "vscode", "want": 1},
            "custom": {"source": {"custom": "desk"}, "label": "custom", "want": 1},
            "session_meta の source が無い": {
                "source": None,
                "label": "none",
                "want": 1,
            },
            "exec": {"source": "exec", "label": "exec", "want": 0},
            "mcp": {"source": "mcp", "label": "mcp", "want": 0},
            "subagent": {
                "source": {
                    "subagent": {"thread_spawn": {"parent_thread_id": "p", "depth": 1}}
                },
                "label": "subagent",
                "want": 0,
            },
            "internal": {
                "source": {"internal": "guardian"},
                "label": "internal",
                "want": 0,
            },
        }
        for tn, tc in testCases.items():
            with self.subTest(tn):
                path = self.codex(
                    tn, [xmeta(tn, tc["source"]), xmsg("カートの合計を直して")]
                )
                scan = self.scan(claude=False, codex=True)
                self.assertEqual(len(scan.requests), tc["want"])
                self.assertEqual(
                    dict(scan.stats[rs.CODEX].sessions_by_source), {tc["label"]: 1}
                )
                path.unlink()

    def test_threads_that_a_person_did_not_start_are_not_read(self) -> None:
        testCases = {
            "user": {"meta": {"thread_source": "user"}, "label": "user", "want": 1},
            "thread_source の無い古い版": {"meta": {}, "label": "none", "want": 1},
            "session_meta が無い": {"meta": None, "label": "none", "want": 1},
            "automation": {
                "meta": {"thread_source": "automation"},
                "label": "automation",
                "want": 0,
            },
            "guardian_review": {
                "meta": {"thread_source": "guardian_review"},
                "label": "guardian_review",
                "want": 0,
            },
            "subagent": {
                "meta": {"thread_source": "subagent"},
                "label": "subagent",
                "want": 0,
            },
            "memory_consolidation": {
                "meta": {"thread_source": "memory_consolidation"},
                "label": "memory_consolidation",
                "want": 0,
            },
            "未知の文字列": {
                "meta": {"thread_source": "some_feature"},
                "label": "some_feature",
                "want": 0,
            },
            "文字列でない値": {
                "meta": {"thread_source": {"feature": "x"}},
                "label": "other",
                "want": 0,
            },
        }
        for tn, tc in testCases.items():
            with self.subTest(tn):
                head = [] if tc["meta"] is None else [xmeta(tn, "vscode", **tc["meta"])]
                path = self.codex(tn, [*head, xmsg("カートの合計を直して")])
                scan = self.scan(claude=False, codex=True)
                self.assertEqual(len(scan.requests), tc["want"])
                self.assertEqual(
                    dict(scan.stats[rs.CODEX].sessions_by_thread_source),
                    {tc["label"]: 1},
                )
                path.unlink()

    def test_automation_threads_do_not_become_a_candidate(self) -> None:
        testCases = {
            "automation": {"thread_source": "automation", "want": 0},
            "比べるために user にする": {"thread_source": "user", "want": 1},
        }
        for tn, tc in testCases.items():
            with self.subTest(tn):
                report = "昨日のエラーの件数を表にまとめて"
                meta = {"thread_source": tc["thread_source"]}
                paths = [
                    self.codex(
                        "a1",
                        [xmeta("a1", "vscode", **meta), xmsg(report), xmsg(report)],
                    ),
                    self.codex("a2", [xmeta("a2", "vscode", **meta), xmsg(report)]),
                    self.codex(
                        "u",
                        [
                            xmeta("u", "vscode", thread_source="user"),
                            xmsg("カートの合計を直して"),
                        ],
                    ),
                ]
                code, data = self.run_json(claude=False, codex=True)
                self.assertEqual(len(data["candidates"]), tc["want"])
                self.assertEqual(code, rs.EXIT_FOUND if tc["want"] else rs.EXIT_NONE)
                by_thread = data["sources"]["codex"]["sessions_by_thread_source"]
                self.assertEqual(sum(by_thread.values()), 3)
                self.assertEqual(by_thread["user"], 1 + 2 * (tc["want"]))
                for path in paths:
                    path.unlink()

    def test_in_app_browser_context_is_cut_from_the_request(self) -> None:
        self.codex(
            "s1",
            [xmeta("s1"), xmsg(BROWSER + "カートの送料を直して"), xmsg(BROWSER)],
        )
        self.codex("s2", [xmeta("s2"), xmsg("カートの送料を直して")])
        self.codex("s3", [xmeta("s3"), xmsg("カートの送料を直して")])
        _, data = self.run_json(claude=False, codex=True)
        (candidate,) = data["candidates"]
        self.assertEqual(
            [m["text"] for m in candidate["members"]], ["カートの送料を直して"] * 3
        )
        codex = data["sources"]["codex"]
        self.assertEqual(codex["stripped"], {"in_app_browser_context": 1})
        self.assertEqual(codex["excluded"], {"injected:in_app_browser_context": 1})

    def test_in_app_browser_context_is_kept_unless_it_opens_and_closes_at_the_start(
        self,
    ) -> None:
        testCases = {
            "閉じタグが無い": '<in-app-browser-context source="x">\nカートの送料を直して',
            "要素の先頭に無い": "カートの送料を直して\n" + BROWSER.rstrip("\n"),
            "似た名前の札": '<in-app-browser-contextual source="x">y</in-app-browser-contextual>\n'
            "カートの送料を直して",
        }
        for tn, tc in testCases.items():
            with self.subTest(tn):
                path = self.codex(tn, [xmeta(tn), xmsg(tc)])
                scan = self.scan(claude=False, codex=True)
                self.assertEqual([r.text for r in scan.requests], [tc.strip()])
                self.assertEqual(dict(scan.stats[rs.CODEX].stripped), {})
                path.unlink()

    def test_compressed_rollouts(self) -> None:
        plain = self.codex("a", [xmeta("a"), xmsg("カートの合計を直して")])
        packed = plain.with_name("rollout-2026-11-01T00-00-00-b.jsonl.zst")
        body = "".join(
            json.dumps(r, ensure_ascii=False) + "\n"
            for r in [xmeta("b"), xmsg("在庫の表を直して")]
        )
        if rs._zstd is not None:
            with rs._zstd.open(packed, "wt", encoding="utf-8") as handle:
                handle.write(body)
            texts = sorted(r.text for r in self.scan(claude=False, codex=True).requests)
            self.assertEqual(texts, ["カートの合計を直して", "在庫の表を直して"])
            twin = plain.with_name(plain.name + ".zst")
            twin.write_bytes(packed.read_bytes())
            self.assertEqual(
                rs.log_files(rs.CODEX, self.codex_root), sorted([plain, packed])
            )
            twin.unlink()
        else:
            packed.write_bytes(b"\x28\xb5\x2f\xfd")
        with mock.patch.object(rs, "_zstd", None):
            scan = self.scan(claude=False, codex=True)
        self.assertEqual(scan.stats[rs.CODEX].compressed_unreadable, 1)
        self.assertEqual([r.text for r in scan.requests], ["カートの合計を直して"])


class ClusterTest(LogCase):
    def test_default_threshold_on_labeled_pairs(self) -> None:
        """既定の閾値で、同じ作業の言い換えをまとめ、違う作業を分ける。README の表と同じ組で、README に書いた近さも確かめる"""
        testCases = {
            "同じ作業 / PR の説明": {
                "a": "PR の説明を書いて",
                "b": "この PR の説明を書いてください",
                "want": True,
            },
            "同じ作業 / テストと修正": {
                "a": "テストを流して、落ちたら直して",
                "b": "テストを流して落ちたところを直して",
                "want": True,
            },
            "同じ作業 / 週報": {
                "a": "週報を作って",
                "b": "今週の週報を作ってください",
                "want": True,
                "score": 0.417,
            },
            "同じ作業 / ブランチのレビュー": {
                "a": "このブランチの変更をレビューして",
                "b": "ブランチの変更をレビューしてください",
                "want": True,
            },
            "同じ作業 / CI の原因": {
                "a": "PR #12 の CI が落ちた原因を調べて",
                "b": "PR #345 の CI が落ちている原因を調べて",
                "want": True,
            },
            "同じ作業 / 議事録": {
                "a": "議事録を要約して、次のアクションを箇条書きにして",
                "b": "議事録を要約して次のアクションを箇条書きで出して",
                "want": True,
            },
            "同じ作業 / パスと URL だけ違う": {
                "a": "src/app/main.py のログを調べて https://example.com/a を見て",
                "b": "lib/util.py のログを調べて https://example.com/b を見て",
                "want": True,
            },
            "同じ作業 / lint": {
                "a": "lint を流して直して",
                "b": "lint を流して、エラーを直してください",
                "want": True,
            },
            "同じ作業 / エラーの原因": {
                "a": "このエラーの原因を調べて",
                "b": "このエラーの原因を調べてください",
                "want": True,
            },
            "同じ作業 / tests": {
                "a": "run the tests and fix any failures",
                "b": "please run the tests and fix the failures",
                "want": True,
            },
            "同じ作業 / PR description": {
                "a": "write the PR description",
                "b": "write a PR description for this branch",
                "want": True,
            },
            "同じ作業 / meeting notes": {
                "a": "summarize the meeting notes into action items",
                "b": "summarize these meeting notes as action items",
                "want": True,
            },
            "同じ作業 / lint errors": {
                "a": "fix the lint errors",
                "b": "fix all lint errors in this file",
                "want": True,
            },
            "違う作業 / 説明とレビュー": {
                "a": "PR の説明を書いて",
                "b": "PR のレビューをして",
                "want": False,
            },
            "違う作業 / 流すと書く": {
                "a": "テストを流して、落ちたら直して",
                "b": "テストを書いて",
                "want": False,
            },
            "違う作業 / 週報と日報を書く": {
                "a": "週報を作って",
                "b": "日報を書いて",
                "want": False,
            },
            "違う作業 / 誤字と使い方": {
                "a": "README の誤字を直して",
                "b": "README に使い方を足して",
                "want": False,
            },
            "違う作業 / レビューとマージ": {
                "a": "このブランチの変更をレビューして",
                "b": "このブランチを main にマージして",
                "want": False,
            },
            "違う作業 / 要約と誤字": {
                "a": "議事録を要約して",
                "b": "議事録の誤字を直して",
                "want": False,
            },
            "違う作業 / lint と設定": {
                "a": "lint を流して直して",
                "b": "lint の設定を見直して",
                "want": False,
                "score": 0.333,
            },
            "違う作業 / 原因と翻訳": {
                "a": "このエラーの原因を調べて",
                "b": "このエラーメッセージを日本語にして",
                "want": False,
            },
            "違う作業 / tests write": {
                "a": "run the tests and fix any failures",
                "b": "write tests for the parser",
                "want": False,
            },
            "違う作業 / description review": {
                "a": "write the PR description",
                "b": "review the PR",
                "want": False,
            },
            "違う作業 / lint と test": {
                "a": "fix the lint errors",
                "b": "fix the failing test",
                "want": False,
            },
            "限界 / 語が1つ違うだけの違う作業はまとまる": {
                "a": "summarize the meeting notes",
                "b": "translate the meeting notes",
                "want": True,
                "score": 0.444,
            },
            "限界 / 1文字違うだけの違う作業はまとまる": {
                "a": "週報を作って",
                "b": "日報を作って",
                "want": True,
                "score": 0.667,
            },
            "限界 / 書き方の揺れはまとまらない": {
                "a": "変更をコミットして push して",
                "b": "コミットしてプッシュして",
                "want": False,
                "score": 0.278,
            },
        }
        for tn, tc in testCases.items():
            with self.subTest(tn):
                score = rs.jaccard(
                    rs.bigrams(rs.normalize(tc["a"])), rs.bigrams(rs.normalize(tc["b"]))
                )
                self.assertEqual(
                    score >= rs.DEFAULT_THRESHOLD, tc["want"], f"{score:.3f}"
                )
                if "score" in tc:
                    self.assertEqual(round(score, 3), tc["score"])

    def test_normalization_drops_urls_numbers_code_paths_and_symbols(self) -> None:
        testCases = {
            "URL": {
                "a": "https://example.com/pull/1 を見て",
                "b": "http://example.org/x?y=2 を見て",
            },
            "数字": {"a": "PR #12 を直して", "b": "PR #3456 を直して"},
            "全角の数字": {"a": "１２件を消して", "b": "3件を消して"},
            "全角の英字": {"a": "ＰＲ の説明を書いて", "b": "PR の説明を書いて"},
            "インラインのコード": {
                "a": "`npm test` を流して",
                "b": "`go test ./...` を流して",
            },
            "フェンスのコード": {
                "a": "これを直して\n```\nprint(1)\n```",
                "b": "これを直して\n```go\nfmt.Println()\n```",
            },
            "パス": {
                "a": "/srv/app/cart.py のログを見て",
                "b": "~/work/stock/main.go のログを見て",
            },
            "和文のパスの後ろの文字は残す": {
                "a": "src/cart.pyを直して",
                "b": "lib/stock.goを直して",
            },
            "記号と空白と大文字": {"a": "  Fix   the Cart!! ", "b": "fix the cart"},
            "和文の句読点": {
                "a": "テストを流して、直して。",
                "b": "テストを流して直して",
            },
        }
        for tn, tc in testCases.items():
            with self.subTest(tn):
                self.assertEqual(rs.normalize(tc["a"]), rs.normalize(tc["b"]))
                self.assertNotEqual(rs.normalize(tc["a"]), "")

    def test_japanese_paraphrases_across_sessions_form_one_candidate(self) -> None:
        self.claude(
            "a",
            [cu("PR の説明を書いて", session="a"), cu("在庫の表を直して", session="a")],
        )
        self.claude("b", [cu("この PR の説明を書いてください", session="b")])
        self.codex(
            "c", [xmeta("c"), xmsg("PR の説明を書いて https://example.com/pull/12")]
        )
        code, data = self.run_json(codex=True)
        self.assertEqual(code, 1)
        (candidate,) = data["candidates"]
        self.assertEqual((candidate["count"], candidate["sessions"]), (3, 3))
        self.assertEqual(candidate["by_source"], {"claude": 2, "codex": 1})
        self.assertEqual(candidate["representative"], "PR の説明を書いて")
        self.assertEqual(
            [m["text"] for m in candidate["members"]],
            [
                "PR の説明を書いて",
                "この PR の説明を書いてください",
                "PR の説明を書いて https://example.com/pull/12",
            ],
        )

    def test_count_sessions_and_skill_use_decide_the_column(self) -> None:
        testCases = {
            "3回で2つのセッション、スキルなしは候補": {
                "files": {
                    "a": ["PR の説明を書いて", "PR の説明を書いて"],
                    "b": ["PR の説明を書いて"],
                },
                "skill": False,
                "want": {
                    "candidates": 1,
                    "skill_used_clusters": 0,
                    "single_session_clusters": 0,
                },
            },
            "3回で2つのセッション、1回でもスキルがあれば別の欄": {
                "files": {
                    "a": ["PR の説明を書いて", "PR の説明を書いて"],
                    "b": ["PR の説明を書いて"],
                },
                "skill": True,
                "want": {
                    "candidates": 0,
                    "skill_used_clusters": 1,
                    "single_session_clusters": 0,
                },
            },
            "3回でも1つのセッションだけなら候補にしない": {
                "files": {"a": ["PR の説明を書いて"] * 3},
                "skill": False,
                "want": {
                    "candidates": 0,
                    "skill_used_clusters": 0,
                    "single_session_clusters": 1,
                },
            },
            "2回なら数えない": {
                "files": {"a": ["PR の説明を書いて"], "b": ["PR の説明を書いて"]},
                "skill": False,
                "want": {
                    "candidates": 0,
                    "skill_used_clusters": 0,
                    "single_session_clusters": 0,
                },
            },
        }
        for tn, tc in testCases.items():
            with self.subTest(tn):
                paths = []
                for session, texts in tc["files"].items():
                    records = [cu(text, session=session) for text in texts]
                    if tc["skill"] and session == "b":
                        records.append(ca(skill_use("pr-description"), session=session))
                    paths.append(self.claude(session, records))
                code, data = self.run_json()
                self.assertEqual(data["summary"], tc["want"])
                self.assertEqual(code, 1 if tc["want"]["candidates"] else 0)
                for path in paths:
                    path.unlink()

    def test_min_count_moves_the_boundary(self) -> None:
        self.claude("a", [cu("PR の説明を書いて", session="a")])
        self.claude("b", [cu("PR の説明を書いて", session="b")])
        testCases = {
            "既定の3回": {"argv": [], "want": 0},
            "--min-count 2": {"argv": ["--min-count", "2"], "want": 1},
        }
        for tn, tc in testCases.items():
            with self.subTest(tn):
                _, data = self.run_json(*tc["argv"])
                self.assertEqual(data["summary"]["candidates"], tc["want"])

    def test_threshold_is_inclusive(self) -> None:
        a, b = "update the readme", "update the readme file"
        score = rs.jaccard(rs.bigrams(rs.normalize(a)), rs.bigrams(rs.normalize(b)))
        self.claude("a", [cu(a, session="a")])
        self.claude("b", [cu(b, session="b")])
        _, data = self.run_json("--threshold", repr(score), "--min-count", "2")
        self.assertEqual(data["summary"]["candidates"], 1)

    def test_request_joins_the_closest_cluster(self) -> None:
        """代表どうしは閾値より遠く、後の依頼は両方の代表に閾値以上で近い"""
        self.claude("a", [cu("カートの合計を直して", session="a")])
        self.claude("b", [cu("カートの送料を直して", session="b")])
        self.claude("c", [cu("カートの合計の送料を直して", session="c")])
        _, data = self.run_json("--threshold", "0.55", "--min-count", "2")
        (candidate,) = data["candidates"]
        self.assertEqual(
            [m["text"] for m in candidate["members"]],
            ["カートの送料を直して", "カートの合計の送料を直して"],
        )

    def test_short_requests_are_dropped_and_counted(self) -> None:
        self.claude("a", [cu("はい", session="a"), cu("続けて", session="a")])
        self.claude("b", [cu("はい", session="b"), cu("はい", session="b")])
        testCases = {
            "既定の4文字未満は外す": {"argv": [], "short": 4, "candidates": 0},
            "--min-chars 1 なら数える": {
                "argv": ["--min-chars", "1"],
                "short": 0,
                "candidates": 1,
            },
        }
        for tn, tc in testCases.items():
            with self.subTest(tn):
                _, data = self.run_json(*tc["argv"])
                self.assertEqual(
                    data["sources"]["claude"]["excluded"].get("short", 0), tc["short"]
                )
                self.assertEqual(data["summary"]["candidates"], tc["candidates"])

    def test_record_copied_into_another_file_is_counted_once(self) -> None:
        original = cu("PR の説明を書いて", session="a")
        self.claude("a", [original])
        self.claude("b", [dict(original, sessionId="b")])
        self.claude("c", [cu("PR の説明を書いて", session="c")])
        code, data = self.run_json()
        self.assertEqual(code, 0)
        self.assertEqual(data["sources"]["claude"]["excluded"], {"duplicate": 1})
        self.assertEqual(data["sources"]["claude"]["requests"], 2)

    def test_result_does_not_depend_on_file_order(self) -> None:
        """時刻の順に代表を決める。ファイルの名前の順は時刻の逆にしてある"""
        texts = [
            "カートの合計を直して",
            "カートの合計の送料を直して",
            "カートの送料を直して",
        ]
        for name, text in zip(("z", "m", "a"), texts):
            self.claude(name, [cu(text, session=name)])
        _, data = self.run_json("--threshold", "0.55", "--min-count", "2")
        (candidate,) = data["candidates"]
        self.assertEqual(candidate["representative"], texts[0])
        self.assertEqual([m["text"] for m in candidate["members"]], texts[:2])

    def test_bigrams_are_made_inside_each_word(self) -> None:
        self.assertEqual(
            rs.bigrams(rs.normalize("Fix the cart")),
            {"fi", "ix", "th", "he", "ca", "ar", "rt"},
        )
        self.assertEqual(
            rs.bigrams(rs.normalize("PR を直して")),
            {"pr", "rを", "を直", "直し", "して"},
        )


class ShapeTest(LogCase):
    def test_file_without_recognized_records_is_counted_as_unknown_shape(self) -> None:
        self.claude("a", [cu("PR の説明を書いて")])
        self.write(
            self.claude_root / "-srv-app" / "export.jsonl", [{"title": "下書き"}]
        )
        (self.claude_root / "-srv-app" / "broken.jsonl").write_text(
            "not json\n", encoding="utf-8"
        )
        code, data = self.run_json()
        self.assertEqual(code, 0)
        self.assertEqual(data["sources"]["claude"]["unknown_shape_files"], 2)
        self.assertEqual(data["sources"]["claude"]["bad_lines"], 1)

    def test_only_unknown_shape_files_is_an_error(self) -> None:
        testCases = {
            "Claude Code の形でない": {
                "write": lambda: self.write(
                    self.claude_root / "p" / "x.jsonl", [{"title": "下書き"}]
                ),
                "argv": ["--claude", "claude"],
            },
            "Codex の封筒の無い古い形": {
                "write": lambda: self.write(
                    self.codex_root / "rollout-2025-01-01T00-00-00-x.jsonl",
                    [{"type": "message", "role": "user", "content": []}],
                ),
                "argv": ["--codex", "codex"],
            },
        }
        for tn, tc in testCases.items():
            with self.subTest(tn):
                tc["write"]()
                argv = [
                    str(self.tmp / a) if a in ("claude", "codex") else a
                    for a in tc["argv"]
                ]
                code, out, err = self.main(*argv)
                self.assertEqual((code, out), (2, ""))
                self.assertIn("をどれも読めなかった", err)


class InputTest(LogCase):
    def test_input_errors_exit_2_without_a_count(self) -> None:
        self.claude("a", [cu("PR の説明を書いて")])
        (self.tmp / "empty").mkdir()
        only_excluded = self.tmp / "excluded"
        self.write(only_excluded / "p" / "x.jsonl", [cu("手順の本文", isMeta=True)])
        root = str(self.claude_root)
        testCases = {
            "--claude の場所が無い": ["--claude", str(self.tmp / "missing")],
            "--claude の場所にファイルが無い": ["--claude", str(self.tmp / "empty")],
            "--codex の場所にファイルが無い（--claude にはある）": [
                "--claude",
                root,
                "--codex",
                str(self.tmp / "empty"),
            ],
            "人の依頼が1件も無い": ["--claude", str(only_excluded)],
            "閾値が0": ["--claude", root, "--threshold", "0"],
            "閾値が1を超える": ["--claude", root, "--threshold", "1.5"],
            "閾値が数でない": ["--claude", root, "--threshold", "half"],
            "--min-count が1": ["--claude", root, "--min-count", "1"],
            "--max-chars が0": ["--claude", root, "--max-chars", "0"],
            "--min-chars が0": ["--claude", root, "--min-chars", "0"],
            "知らない引数": ["--claude", root, "--days", "7"],
        }
        for tn, tc in testCases.items():
            with self.subTest(tn):
                code, out, err = self.main(*tc)
                self.assertEqual((code, out), (2, ""))
                self.assertIn("repeat-scan: 数えられない\n- 理由: ", err)

    def test_default_locations_come_from_home(self) -> None:
        testCases = {
            "どちらも無ければ、読むファイルが無い誤り": {"make": [], "code": 2},
            "Claude Code だけあれば、Codex は注記にして読む": {
                "make": ["claude"],
                "code": 0,
            },
            "どちらもあれば両方を読む": {"make": ["claude", "codex"], "code": 0},
        }
        for tn, tc in testCases.items():
            with self.subTest(tn):
                home = Path(tempfile.mkdtemp(dir=self.tmp))
                if "claude" in tc["make"]:
                    self.write(
                        home / ".claude" / "projects" / "-srv-app" / "a.jsonl",
                        [cu("PR の説明を書いて")],
                    )
                if "codex" in tc["make"]:
                    self.write(
                        home
                        / ".codex"
                        / "sessions"
                        / "2026"
                        / "rollout-2026-11-01T00-00-00-a.jsonl",
                        [xmeta("a"), xmsg("在庫の表を直して")],
                    )
                with mock.patch.dict(os.environ, {"HOME": str(home)}):
                    code, out, err = self.main("--json")
                self.assertEqual(code, tc["code"], err)
                if code == 2:
                    self.assertIn("読むログのファイルが1件も無い", err)
                    continue
                data = json.loads(out)
                self.assertEqual(
                    data["sources"]["claude"]["roots"], ["~/.claude/projects"]
                )
                self.assertEqual(data["sources"]["claude"]["requests"], 1)
                self.assertEqual(
                    data["sources"]["codex"]["requests"],
                    1 if "codex" in tc["make"] else 0,
                )
                self.assertEqual(
                    data["sources"]["codex"]["notes"],
                    []
                    if "codex" in tc["make"]
                    else ["既定の場所 ~/.codex/sessions が無いので読まなかった"],
                )

    def test_a_root_flag_replaces_both_defaults(self) -> None:
        for session in ("a", "b", "c"):
            self.write(
                self.home / ".claude" / "projects" / "p" / f"{session}.jsonl",
                [cu("PR の説明を書いて", session=session)],
            )
        self.codex("x", [xmeta("x"), xmsg("在庫の表を直して")])
        code, data = self.run_json(claude=False, codex=True)
        self.assertEqual(code, 0)
        self.assertEqual(data["sources"]["claude"]["roots"], [])
        self.assertEqual(data["sources"]["claude"]["files"], 0)


class OutputTest(LogCase):
    def test_max_chars_cuts_text_and_json(self) -> None:
        long = "カートの合計を税込で計算し直して、送料の表と合わせて、" * 3
        for session in ("a", "b", "c"):
            self.claude(session, [cu(long, session=session)])
        _, data = self.run_json("--max-chars", "10")
        (candidate,) = data["candidates"]
        self.assertEqual(candidate["representative"], long[:10] + "…")
        self.assertEqual({m["text"] for m in candidate["members"]}, {long[:10] + "…"})
        code, out, _ = self.main("--claude", str(self.claude_root), "--max-chars", "10")
        self.assertEqual(code, 1)
        self.assertIn(f"| {long[:10]}… |", out)
        self.assertNotIn(long[:11], out)

    def test_readme_example_matches_the_fixture_output(self) -> None:
        readme = (HERE / "README.md").read_text(encoding="utf-8")
        block = re.search(
            r"```text\n(\$ python3 tools/repeat-scan/repeat_scan\.py[^\n]*)\n(.*?)\n```",
            readme,
            re.DOTALL,
        )
        self.assertIsNotNone(block)
        argv = block.group(1).split()[2:]
        proc = subprocess.run(
            [sys.executable, *argv],
            cwd=REPO,
            env={**os.environ, "HOME": str(self.home)},
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertEqual(proc.stdout.rstrip("\n"), block.group(2))

    def test_exit_code_reaches_the_caller(self) -> None:
        self.claude("a", [cu("在庫の表を直して")])
        testCases = {
            "候補があれば1": {
                "argv": [
                    "--claude",
                    str(HERE / "fixtures" / "claude"),
                    "--codex",
                    str(HERE / "fixtures" / "codex"),
                ],
                "want": 1,
            },
            "候補が無ければ0": {"argv": ["--claude", str(self.claude_root)], "want": 0},
        }
        for tn, tc in testCases.items():
            with self.subTest(tn):
                proc = subprocess.run(
                    [sys.executable, str(HERE / "repeat_scan.py"), *tc["argv"]],
                    env={**os.environ, "HOME": str(self.home)},
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(proc.returncode, tc["want"], proc.stderr)
                self.assertEqual(proc.stderr, "")


if __name__ == "__main__":
    unittest.main()
