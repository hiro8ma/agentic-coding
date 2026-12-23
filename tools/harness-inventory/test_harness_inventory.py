"""harness_inventory のテスト。

Usage:
    python3 -m unittest discover -s tools/harness-inventory
"""

from __future__ import annotations

import contextlib
import datetime
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import harness_inventory as hi

FIXTURES = HERE / "fixtures"
REPO = FIXTURES / "repo"
HOME = FIXTURES / "home"


def run(*args: str) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = hi.main(list(args))
    return code, out.getvalue()


def fixture_report(before: datetime.date | None = None) -> dict:
    roots = [hi.Root("~", HOME, True), hi.Root("repo", REPO, False)]
    return hi.build_report(roots, HOME, before)


def origins_of(text: str) -> list[hi.RuleOrigin]:
    return hi.rule_origins(hi.rule_loops.audit_text(text, "a.md"))


def cell_kinds(items: list[dict]) -> dict[str, int]:
    return {item["kind"]: item["count"] for item in items}


def write(base: Path, rel: str, text: str) -> Path:
    path = base / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def scan(base: Path, user: bool = False, home: Path | None = None) -> hi.Inventory:
    root = hi.Root("r", base, user)
    return hi.Scanner(root, home or base).scan()


def settings(hooks: dict) -> str:
    return json.dumps({"hooks": hooks})


def skill_md(fields: str, body: str) -> str:
    return f"---\n{fields}---\n\n{body}\n"


class QuadrantTest(unittest.TestCase):
    def test_fixture_parts_land_in_their_quadrant(self) -> None:
        quadrants = fixture_report()["quadrants"]
        testCases = {
            "guide / computational は文脈を足すイベントの hook": {
                "role": hi.GUIDE,
                "method": hi.COMPUTATIONAL,
                "want": {"hook": 1},
            },
            "guide / inferential は指示ファイル / skill / コマンド / サブエージェント": {
                "role": hi.GUIDE,
                "method": hi.INFERENTIAL,
                "want": {
                    "指示ファイル": 2,
                    "skill": 2,
                    "コマンド": 1,
                    "サブエージェント": 1,
                },
            },
            "sensor / computational は hook / 許可の確認 / PR の CI / 呼ばれる linter": {
                "role": hi.SENSOR,
                "method": hi.COMPUTATIONAL,
                "want": {
                    "hook": 3,
                    "permissions の ask と deny": 2,
                    "execpolicy の prompt と forbidden": 1,
                    "CI": 1,
                    "linter（ruff）": 1,
                },
            },
            "sensor / inferential は prompt の hook / AI の CI / auto モード / レビュー役": {
                "role": hi.SENSOR,
                "method": hi.INFERENTIAL,
                "want": {
                    "hook": 1,
                    "CI": 1,
                    "auto モードの分類器": 1,
                    "承認をモデルに任せる設定": 1,
                    "レビュー役のサブエージェント": 1,
                },
            },
        }
        for tn, tc in testCases.items():
            with self.subTest(tn):
                got = cell_kinds(quadrants[tc["role"]][tc["method"]])
                self.assertEqual(got, tc["want"])

    def test_fixture_outside_parts(self) -> None:
        got = cell_kinds(fixture_report()["outside"])
        self.assertEqual(
            got,
            {
                "検査を飛ばす許可（allow）": 5,
                "plugin": 1,
                "MCP サーバー": 2,
                "sandbox": 1,
                "PR で動かない CI": 1,
                "知らせる hook": 1,
            },
        )


class HookTest(unittest.TestCase):
    def test_event_and_type_decide_the_quadrant(self) -> None:
        testCases = {
            "PreToolUse の command は sensor / computational": {
                "event": "PreToolUse",
                "type": "command",
                "want": (hi.SENSOR, hi.COMPUTATIONAL),
            },
            "Stop の prompt は sensor / inferential": {
                "event": "Stop",
                "type": "prompt",
                "want": (hi.SENSOR, hi.INFERENTIAL),
            },
            "SubagentStop の agent は sensor / inferential": {
                "event": "SubagentStop",
                "type": "agent",
                "want": (hi.SENSOR, hi.INFERENTIAL),
            },
            "SessionStart の command は guide / computational": {
                "event": "SessionStart",
                "type": "command",
                "want": (hi.GUIDE, hi.COMPUTATIONAL),
            },
            "UserPromptSubmit の http は guide / computational": {
                "event": "UserPromptSubmit",
                "type": "http",
                "want": (hi.GUIDE, hi.COMPUTATIONAL),
            },
            "Notification は知らせる": {
                "event": "Notification",
                "type": "command",
                "want": ("notice", hi.COMPUTATIONAL),
            },
            "知らないイベントはその他": {
                "event": "SomethingNew",
                "type": "command",
                "want": ("other", hi.COMPUTATIONAL),
            },
        }
        for tn, tc in testCases.items():
            with self.subTest(tn):
                hook = hi.Hook("s", tc["event"], None, tc["type"], "x")
                self.assertEqual((hook.role, hook.method), tc["want"])

    def test_matcher_problems(self) -> None:
        testCases = {
            "空は全件": {"event": "PreToolUse", "matcher": "", "want": False},
            "* は全件": {"event": "PreToolUse", "matcher": "*", "want": False},
            "道具の名前": {"event": "PreToolUse", "matcher": "Bash", "want": False},
            "| で並べた名前": {
                "event": "PostToolUse",
                "matcher": "Edit|Write",
                "want": False,
            },
            "空白と , で並べた名前": {
                "event": "PostToolUse",
                "matcher": "Edit, Write",
                "want": False,
            },
            "正規表現": {"event": "PreToolUse", "matcher": "mcp__.*", "want": False},
            "式の形は一致しない": {
                "event": "PostToolUse",
                "matcher": 'tool == "Bash"',
                "want": True,
            },
            "|| の式も一致しない": {
                "event": "PostToolUse",
                "matcher": 'tool == "Write" || tool == "Edit"',
                "want": True,
            },
            "matcher を読まないイベントは無視される": {
                "event": "Stop",
                "matcher": "Bash",
                "want": True,
            },
            "SessionStart の matcher は読まれる": {
                "event": "SessionStart",
                "matcher": "startup|resume",
                "want": False,
            },
        }
        for tn, tc in testCases.items():
            with self.subTest(tn):
                self.assertEqual(
                    bool(hi.matcher_problem(tc["event"], tc["matcher"])), tc["want"]
                )

    def test_labels_and_scripts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "repo"
            home = Path(tmp) / "home"
            write(base, ".claude/hooks/guard.py", "")
            write(base, "tools/push-guard/push_guard.py", "")
            write(home, ".claude/hooks/notify.sh", "")
            testCases = {
                "CLAUDE_PROJECT_DIR のスクリプト": {
                    "command": 'python3 "$CLAUDE_PROJECT_DIR/.claude/hooks/guard.py"',
                    "user": False,
                    "want": ("guard", True, ["guard"]),
                },
                "相対のパスはルートから": {
                    "command": "bash -c 'cd \"${CLAUDE_PROJECT_DIR:-.}\" && .claude/hooks/guard.py'",
                    "user": False,
                    "want": ("guard", True, ["guard"]),
                },
                "tools の下はディレクトリ名も名前にする": {
                    "command": 'python3 "$CLAUDE_PROJECT_DIR/tools/push-guard/push_guard.py"',
                    "user": False,
                    "want": ("push_guard", True, ["push-guard"]),
                },
                "HOME のスクリプト": {
                    "command": 'f="${HOME-}/.claude/hooks/notify.sh"; [ -f "$f" ] && sh "$f"',
                    "user": True,
                    "want": ("notify", True, ["notify"]),
                },
                "見つからないスクリプト": {
                    "command": "python3 ~/.claude/hooks/gone.py",
                    "user": True,
                    "want": ("gone", False, ["gone"]),
                },
                "利用者の設定の相対のパスは確かめられない": {
                    "command": "python3 hooks/guard.py",
                    "user": True,
                    "want": ("guard", None, ["guard"]),
                },
                "存在するほうのスクリプトを名前にする": {
                    "command": "if win; then ~/.claude/hooks/notify.cmd; else ~/.claude/hooks/notify.sh; fi",
                    "user": True,
                    "want": ("notify", True, ["notify"]),
                },
                "npx は版を除いたパッケージの名前": {
                    "command": "npx -y sample-formatter@1.2.0 --hook",
                    "user": False,
                    "want": ("sample-formatter", None, ["sample-formatter"]),
                },
                "スクリプトがなければ最初の語": {
                    "command": "afplay /System/Library/Sounds/Ping.aiff",
                    "user": True,
                    "want": ("afplay", None, ["afplay"]),
                },
                "複数行はインラインのスクリプト": {
                    "command": '#!/bin/bash\ninput=$(cat)\necho "$input"',
                    "user": False,
                    "want": ("（インラインのスクリプト）", None, []),
                },
            }
            for tn, tc in testCases.items():
                with self.subTest(tn):
                    root = hi.Root("r", home if tc["user"] else base, tc["user"])
                    scanner = hi.Scanner(root, home)
                    hook = hi.Hook("s", "PreToolUse", None, "command", "")
                    scanner.label_command(hook, tc["command"])
                    self.assertEqual(
                        (hook.label, hook.script_found, hook.keys), tc["want"]
                    )

    def test_if_on_non_tool_event_is_reported(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            hook = {"type": "command", "command": "echo x", "if": "Bash(git *)"}
            write(
                base, ".claude/settings.json", settings({"Stop": [{"hooks": [hook]}]})
            )
            findings = [f.message for f in scan(base).findings]
            self.assertTrue(any("if は道具のイベント" in m for m in findings), findings)


class PermissionTest(unittest.TestCase):
    def test_permission_keys(self) -> None:
        testCases = {
            "Bash の :* を外す": {
                "entry": "Bash(gh pr merge:*)",
                "want": ["gh pr merge"],
            },
            "Bash の * を外す": {
                "entry": "Bash(git push --force *)",
                "want": ["git push --force"],
            },
            "パスの ./ を外す": {"entry": "Read(./.env.local)", "want": [".env.local"]},
            "括弧のない道具は道具の名前": {"entry": "WebFetch", "want": ["webfetch"]},
            "* だけは名前にしない": {"entry": "Bash(*)", "want": []},
            "短すぎる名前は使わない": {"entry": "Bash(ls:*)", "want": []},
        }
        for tn, tc in testCases.items():
            with self.subTest(tn):
                self.assertEqual(hi.permission_keys(tc["entry"]), tc["want"])

    def test_auto_mode_by_scope(self) -> None:
        testCases = {
            "利用者の設定の auto は分類器の sensor": {
                "user": True,
                "want_sensor": True,
                "want_finding": False,
            },
            "プロジェクトの auto は効かないと出す": {
                "user": False,
                "want_sensor": True,
                "want_finding": True,
            },
        }
        for tn, tc in testCases.items():
            with self.subTest(tn), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                write(
                    base,
                    ".claude/settings.json",
                    json.dumps({"permissions": {"defaultMode": "auto"}}),
                )
                inv = scan(base, user=tc["user"])
                kinds = [p.kind for p in inv.parts]
                self.assertEqual("auto モードの分類器" in kinds, tc["want_sensor"])
                self.assertEqual(
                    any("効かない" in f.message for f in inv.findings),
                    tc["want_finding"],
                )


class ParserTest(unittest.TestCase):
    def test_read_toml(self) -> None:
        text = (
            'model = "m"  # comment\n'
            "approval_policy = 'never'\n"
            "notify = [\n"
            '  "a",\n'
            '  ["nested", "array"]\n'
            "]\n"
            'note = """\n'
            "[not_a_table]\n"
            '"""\n'
            'sandbox_mode = "read-only"\n'
            "[mcp_servers.docs]\n"
            'sandbox_mode = "inside-a-table"\n'
            "[mcp_servers.docs.tools.search]\n"
            '[projects."/srv/a.b"]\n'
        )
        top, tables = hi.read_toml(text)
        self.assertEqual(
            {k: top[k] for k in ("model", "approval_policy", "sandbox_mode")},
            {"model": "m", "approval_policy": "never", "sandbox_mode": "read-only"},
        )
        self.assertEqual(
            tables,
            [
                ["mcp_servers", "docs"],
                ["mcp_servers", "docs", "tools", "search"],
                ["projects", "/srv/a.b"],
            ],
        )

    def test_parse_exec_rules(self) -> None:
        text = (
            'prefix_rule(pattern=["git", "status"], decision="allow")\n'
            'prefix_rule(pattern=["git", "log"])\n'
            '# prefix_rule(pattern=["rm"], decision="forbidden")\n'
            "prefix_rule(\n"
            '    pattern = ["gh", "pr", ["merge", "close"]],\n'
            '    decision = "prompt",\n'
            ")\n"
            "prefix_rule(pattern=['rm', '-rf'], decision='forbidden')\n"
        )
        self.assertEqual(
            hi.parse_exec_rules(text),
            [
                ("allow", ["git", "status"]),
                ("allow", ["git", "log"]),
                ("prompt", ["gh", "pr"]),
                ("forbidden", ["rm", "-rf"]),
            ],
        )

    def test_workflow_triggers(self) -> None:
        testCases = {
            "1行の on": {"text": "on: push\n", "want": "push のたび"},
            "配列の on": {"text": "on: [push, pull_request]\n", "want": hi.ON_PR},
            "ブロックの on": {
                "text": "on:\n  schedule:\n    - cron: '0 0 * * 1'\n  workflow_dispatch:\njobs:\n  a:\n",
                "want": "定期",
            },
            "引用符の on と merge_group": {
                "text": '"on":\n  merge_group:\n  push:\n    branches: [main]\n',
                "want": hi.ON_PR,
            },
            "手動だけ": {"text": "on:\n  workflow_dispatch:\n", "want": "手動"},
            "ほかの workflow から呼ばれる": {
                "text": "on:\n  workflow_call:\n    inputs:\n      a:\n",
                "want": "ほかの workflow から呼ばれる",
            },
            "on がない": {"text": "name: x\n", "want": "起動の条件が読めない"},
        }
        for tn, tc in testCases.items():
            with self.subTest(tn):
                triggers = hi.parse_workflow(tc["text"])
                self.assertEqual(hi.trigger_class(triggers), tc["want"])

    def test_ai_steps(self) -> None:
        testCases = {
            "claude-code-action": {
                "text": "- uses: anthropics/claude-code-action@v1",
                "want": True,
            },
            "codex exec": {"text": "- run: codex exec 'review'", "want": True},
            "claude -p": {"text": "- run: claude -p 'review'", "want": True},
            "名前の一部は数えない": {
                "text": "- run: ./claude-pipeline.sh",
                "want": False,
            },
            "LLM を使わない手順": {"text": "- run: ruff check .", "want": False},
        }
        for tn, tc in testCases.items():
            with self.subTest(tn):
                self.assertEqual(bool(hi._AI_STEP.search(tc["text"])), tc["want"])


class RuleBackingTest(unittest.TestCase):
    def test_fixture_rule_summary(self) -> None:
        rules = fixture_report()["rules"]
        self.assertEqual(
            {
                k: rules[k]
                for k in (
                    "total",
                    "backed",
                    "mentioned_without_sensor",
                    "recurring",
                    "recurring_backed",
                )
            },
            {
                "total": 7,
                "backed": 4,
                "mentioned_without_sensor": 1,
                "recurring": 3,
                "recurring_backed": 1,
            },
        )
        backed = {r["title"].split()[0]: r["sensors"] for r in rules["backed_rules"]}
        self.assertEqual(backed["Do"], ["hook（PreToolUse）「secret_guard」"])
        self.assertEqual(backed["Lint"], ["linter「ruff」"])
        self.assertEqual(backed["Ask"], backed["gh"])
        self.assertEqual(
            backed["gh"],
            [
                "execpolicy の prompt「gh pr merge」",
                "permissions の ask「Bash(gh pr merge:*)」",
            ],
        )

    def test_names_match_rules(self) -> None:
        sensor = hi.Sensor(
            "hook（PreToolUse）", "push_guard", "s", hi.name_keys("push_guard")
        )
        testCases = {
            "名前がそのまま出る": {
                "text": "- Stop pushes with push_guard\n",
                "want": True,
            },
            "_ と - を同じに読む": {"text": "- `push-guard` が止める\n", "want": True},
            "大文字と小文字を問わない": {
                "text": "- Push-Guard stops it\n",
                "want": True,
            },
            "和文に続く名前": {"text": "- push-guardで止める\n", "want": True},
            "Why の中の名前も数える": {
                "text": "- push しない\n  - **Why:** 2025-01-02 push-guard を入れた\n",
                "want": True,
            },
            "長い語の一部は数えない": {
                "text": "- push-guardian に任せる\n",
                "want": False,
            },
            "hook と書くだけでは数えない": {
                "text": "- push は hook で止める\n",
                "want": False,
            },
        }
        for tn, tc in testCases.items():
            with self.subTest(tn):
                rules = hi.rule_loops.audit_text(tc["text"], "a.md")
                hits = hi.match_rules(rules, [sensor])
                self.assertEqual(bool(hits[0]), tc["want"])

    def test_section_rule_does_not_count_its_items(self) -> None:
        text = "## A\n\nSection prose\n\n- use push-guard\n- other rule\n"
        rules = hi.rule_loops.audit_text(text, "a.md")
        sensor = hi.Sensor("hook", "push-guard", "s", ["push-guard"])
        hits = dict(zip((r.title for r in rules), hi.match_rules(rules, [sensor])))
        self.assertEqual(
            {title: bool(found) for title, found in hits.items()},
            {"A": False, "use push-guard": True, "other rule": False},
        )

    def test_only_sensor_hooks_back_rules(self) -> None:
        hooks = [
            hi.Hook(
                "s",
                "SessionStart",
                None,
                "command",
                "load-context",
                keys=["load-context"],
            ),
            hi.Hook("s", "Stop", None, "prompt", "prompt: x", keys=["prompt-x"]),
            hi.Hook(
                "s", "Stop", None, "command", "answer-check", keys=["answer-check"]
            ),
            hi.Hook(
                "s",
                "SubagentStop",
                None,
                "command",
                "answer-check",
                keys=["answer-check"],
            ),
        ]
        self.assertEqual([s.name for s in hi.hook_sensors(hooks)], ["answer-check"])

    def test_linter_needs_a_caller_to_be_a_sensor(self) -> None:
        testCases = {
            "CI が呼ぶ linter は sensor": {
                "files": {
                    ".github/workflows/ci.yml": "on: pull_request\njobs:\n  a:\n    steps:\n      - run: ruff check .\n"
                },
                "want": ["ruff"],
            },
            "pre-commit が呼ぶ linter は sensor": {
                "files": {
                    ".pre-commit-config.yaml": (
                        "repos:\n  - repo: https://github.com/astral-sh/ruff-pre-commit\n"
                        "    hooks:\n      - id: ruff\n"
                    )
                },
                "want": ["ruff"],
            },
            "どこからも呼ばれない linter は sensor にしない": {"files": {}, "want": []},
        }
        for tn, tc in testCases.items():
            with self.subTest(tn), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                write(base, "ruff.toml", "line-length = 100\n")
                for rel, text in tc["files"].items():
                    write(base, rel, text)
                inv = scan(base)
                self.assertEqual(
                    [s.name for s in inv.sensors if s.kind == "linter"], tc["want"]
                )

    def test_only_pr_workflows_are_ci_sensors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            write(base, ".github/workflows/test.yml", "on: [pull_request]\n")
            write(base, ".github/workflows/deploy.yml", "on:\n  push:\n")
            write(
                base,
                ".github/workflows/review.yml",
                "on: pull_request\nsteps:\n  - uses: openai/codex-action@v1\n",
            )
            inv = scan(base)
            self.assertEqual(
                [s.name for s in inv.sensors if s.kind == "CI"], ["test.yml"]
            )
            got = {(p.role, p.method, p.note) for p in inv.parts if "CI" in p.kind}
            self.assertEqual(
                got,
                {
                    (hi.SENSOR, hi.COMPUTATIONAL, ""),
                    (hi.SENSOR, hi.INFERENTIAL, ""),
                    (hi.OUTSIDE, "", "push のたび"),
                },
            )


class DiscoveryTest(unittest.TestCase):
    def test_project_walk_skips_noise_directories(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            for rel in (
                "AGENTS.md",
                "pkg/AGENTS.md",
                "pkg/CLAUDE.md",
                ".claude/CLAUDE.md",
                ".claude/rules/go.md",
                "node_modules/x/AGENTS.md",
                "tools/fixtures/AGENTS.md",
                ".hidden/AGENTS.md",
            ):
                write(base, rel, "- rule\n")
            shown = sorted(name for name, _ in scan(base).instructions)
            self.assertEqual(
                shown,
                [
                    "r/.claude/CLAUDE.md",
                    "r/.claude/rules/go.md",
                    "r/AGENTS.md",
                    "r/pkg/AGENTS.md",
                    "r/pkg/CLAUDE.md",
                ],
            )

    def test_linked_instruction_file_is_read_once(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            write(home, ".claude/CLAUDE.md", "- one\n- two\n")
            (home / ".codex").mkdir()
            (home / ".codex" / "AGENTS.md").symlink_to(home / ".claude" / "CLAUDE.md")
            report = hi.build_report([hi.Root("~", home, True)], home)
            self.assertEqual(report["rules"]["total"], 2)
            self.assertEqual(
                report["instruction_files"],
                [
                    {"file": "~/.claude/CLAUDE.md", "same_as": ""},
                    {"file": "~/.codex/AGENTS.md", "same_as": "~/.claude/CLAUDE.md"},
                ],
            )

    def test_skills_without_skill_md_are_reported(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            write(base, ".claude/skills/good/SKILL.md", "x")
            write(base, ".claude/skills/loose.md", "x")
            write(base, ".claude/skills/empty/README.md", "x")
            write(base, ".claude/skills/.system/SKILL.md", "x")
            inv = scan(base)
            self.assertEqual(
                [(p.kind, p.count) for p in inv.parts if p.kind == "skill"],
                [("skill", 1)],
            )
            self.assertEqual(
                [f.message for f in inv.findings],
                ["SKILL.md の無い項目2件は skill として読まれない（empty / loose.md）"],
            )

    def test_broken_json_is_reported(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            write(base, ".claude/settings.json", "{not json")
            self.assertEqual(
                [f.message for f in scan(base).findings], ["JSON として読めない"]
            )


class AgentTest(unittest.TestCase):
    def test_reviewer_that_can_write_is_reported(self) -> None:
        inherited = "レビュー役のサブエージェントが {} でファイルを書ける（tools の指定がなく、すべての道具を受け継ぐ）"
        listed = (
            "レビュー役のサブエージェントが {} でファイルを書ける（tools に書いてある）"
        )
        testCases = {
            "tools の指定がないレビュー役は書く道具を全部受け継ぐ": {
                "file": "code-reviewer.md",
                "fields": "",
                "want": [inherited.format("Edit / Write / NotebookEdit")],
            },
            "tools に Edit を書いたレビュー役は書ける": {
                "file": "code-reviewer.md",
                "fields": "tools: Read, Grep, Edit\n",
                "want": [listed.format("Edit")],
            },
            "YAML のブロックの配列の tools も読む": {
                "file": "code-reviewer.md",
                "fields": "tools:\n  - Read\n  - Write\n",
                "want": [listed.format("Write")],
            },
            "YAML の1行の配列の tools も読む": {
                "file": "code-reviewer.md",
                "fields": 'tools: [Read, "NotebookEdit"]\n',
                "want": [listed.format("NotebookEdit")],
            },
            "読む道具と Bash だけのレビュー役は出さない": {
                "file": "code-reviewer.md",
                "fields": "tools: Read, Grep, Glob, Bash\n",
                "want": [],
            },
            "disallowedTools で書く道具を全部外したレビュー役は出さない": {
                "file": "code-reviewer.md",
                "fields": "disallowedTools: Edit, Write, NotebookEdit\n",
                "want": [],
            },
            "disallowedTools で外し残した書く道具を出す": {
                "file": "code-reviewer.md",
                "fields": "disallowedTools: Write, Edit\n",
                "want": [inherited.format("NotebookEdit")],
            },
            "disallowedTools は tools に書いた道具も外す": {
                "file": "code-reviewer.md",
                "fields": "tools: Read, Edit\ndisallowedTools: Edit\n",
                "want": [],
            },
            "指定子の付いた disallowedTools も道具ごと外す": {
                "file": "code-reviewer.md",
                "fields": "disallowedTools: Edit(src/**), Write, NotebookEdit\n",
                "want": [],
            },
            "綴りの違うキーは読まれず、tools の指定がないのと同じ": {
                "file": "code-reviewer.md",
                "fields": "allowed-tools: Read, Grep\n",
                "want": [inherited.format("Edit / Write / NotebookEdit")],
            },
            "frontmatter の後の本文の tools は読まない": {
                "file": "code-reviewer.md",
                "fields": "---\ntools: Read\n",
                "want": [inherited.format("Edit / Write / NotebookEdit")],
            },
            "レビュー役でないサブエージェントは出さない": {
                "file": "planner.md",
                "fields": "",
                "want": [],
            },
        }
        for tn, tc in testCases.items():
            with self.subTest(tn), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                write(
                    base,
                    f".claude/agents/{tc['file']}",
                    f"---\nname: x\ndescription: x\n{tc['fields']}---\n\nBody\n",
                )
                self.assertEqual([f.message for f in scan(base).findings], tc["want"])

    def test_unreadable_agent_entry_is_counted_without_reading(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / ".claude/agents/code-reviewer.md").mkdir(parents=True)
            (base / ".claude/agents/qa.md").symlink_to(base / "gone.md")
            inv = scan(base)
            self.assertEqual(
                [(p.kind, p.count) for p in inv.parts if "エージェント" in p.kind],
                [("レビュー役のサブエージェント", 2)],
            )
            self.assertEqual(inv.findings, [])

    def test_agent_definition_tools_counts(self) -> None:
        testCases = {
            "tools の無い定義は省いているに数え、書く道具を受け継ぐので書けるに数える": {
                "fields": "",
                "want": {"tools_listed": 0, "tools_omitted": 1, "writable": 1},
            },
            "値の空の tools は省いているに数える": {
                "fields": "tools:\n",
                "want": {"tools_listed": 0, "tools_omitted": 1, "writable": 1},
            },
            "tools に読む道具だけを書いた定義は書けるに数えない": {
                "fields": "tools: Read, Grep\n",
                "want": {"tools_listed": 1, "tools_omitted": 0, "writable": 0},
            },
            "tools に Write を書いた定義は書けるに数える": {
                "fields": "tools: Read, Write\n",
                "want": {"tools_listed": 1, "tools_omitted": 0, "writable": 1},
            },
            "disallowedTools で書く道具をすべて外した定義は書けるに数えない": {
                "fields": "disallowedTools: Edit, Write, NotebookEdit\n",
                "want": {"tools_listed": 0, "tools_omitted": 1, "writable": 0},
            },
        }
        for tn, tc in testCases.items():
            with self.subTest(tn), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                write(
                    base,
                    ".claude/agents/planner.md",
                    f"---\nname: planner\ndescription: x\n{tc['fields']}---\n\nBody\n",
                )
                agents = scan(base).agents
                self.assertEqual(agents.total, 1)
                self.assertEqual(
                    {k: getattr(agents, k) for k in tc["want"]}, tc["want"]
                )

    def test_agent_model_counts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            for name, model in (
                ("a", "model: haiku\n"),
                ("b", "model: sonnet\n"),
                ("c", 'model: "opus"\n'),
                ("d", "model: inherit\n"),
                ("e", "model: example-model-id\n"),
                ("f", 'model: ""\n'),
                ("g", ""),
            ):
                write(
                    base,
                    f".claude/agents/{name}.md",
                    f"---\nname: {name}\ndescription: x\n{model}---\n\nBody\n",
                )
            report = hi.build_report([hi.Root("r", base, False)], base)
            agents = report["agents"]
            self.assertEqual((agents["total"], agents["model_listed"]), (7, 5))
            self.assertEqual(
                agents["models"],
                {"haiku": 1, "sonnet": 1, "opus": 1, "inherit": 1, "other": 1},
            )
            self.assertIn(
                "model を書いているもの5件（haiku 1件 / sonnet 1件 / opus 1件 / inherit 1件 / その他1件）",
                hi.render_markdown(report),
            )

    def test_agent_description_findings(self) -> None:
        missing = "サブエージェント「planner」に description が無く、Claude Code はこの定義を読み込まない"
        empty = "サブエージェント「planner」の description が空で、Claude が委譲するかを決める手がかりが無い"
        testCases = {
            "description の無い定義は出す": {
                "text": "---\nname: planner\n---\n\nBody\n",
                "want": ([missing], 1),
            },
            "値の空の description は無いとして出す": {
                "text": "---\nname: planner\ndescription:\n---\n\nBody\n",
                "want": ([missing], 1),
            },
            "空の文字列の description は空として出す": {
                "text": '---\nname: planner\ndescription: ""\n---\n\nBody\n',
                "want": ([empty], 1),
            },
            "description のある定義は出さない": {
                "text": "---\nname: planner\ndescription: Plan tasks\n---\n\nBody\n",
                "want": ([], 1),
            },
            "折り返しの記号で始まる description は出さない": {
                "text": "---\nname: planner\ndescription: >-\n  Plan tasks\n  in order\n---\n\nBody\n",
                "want": ([], 1),
            },
            "name の無いファイルは説明の文書として数えず、出さない": {
                "text": "# Agents\n\nNotes for the team\n",
                "want": ([], 0),
            },
        }
        for tn, tc in testCases.items():
            with self.subTest(tn), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                write(base, ".claude/agents/planner.md", tc["text"])
                inv = scan(base)
                self.assertEqual(
                    ([f.message for f in inv.findings], inv.agents.total), tc["want"]
                )

    def test_agent_counts_add_up_across_roots(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            repo = Path(tmp) / "repo"
            write(
                home,
                ".claude/agents/planner.md",
                "---\nname: planner\ndescription: x\nmodel: haiku\n---\n",
            )
            write(
                repo,
                ".claude/agents/researcher.md",
                "---\nname: researcher\ndescription: x\ntools: Read\n---\n",
            )
            roots = [hi.Root("~", home, True), hi.Root("repo", repo, False)]
            report = hi.build_report(roots, home)
            self.assertEqual(
                report["agents"],
                {
                    "total": 2,
                    "tools_listed": 1,
                    "tools_omitted": 1,
                    "model_listed": 1,
                    "models": {
                        "haiku": 1,
                        "sonnet": 0,
                        "opus": 0,
                        "inherit": 0,
                        "other": 0,
                    },
                    "writable": 1,
                },
            )

    def test_fixture_agent_definitions_section(self) -> None:
        out = hi.render_markdown(fixture_report())
        self.assertIn("## サブエージェントの定義", out)
        self.assertIn(".claude/agents の定義2件", out)
        self.assertIn("省いて、すべての道具を受け継ぐもの2件", out)

    def test_codex_agent_session_keys_are_reported(self) -> None:
        message = (
            "custom agent のファイルの {} は効かず、親のセッションの設定を受け継ぐ"
        )
        testCases = {
            "sandbox_mode は効かない": {
                "file": "reviewer.toml",
                "text": 'name = "reviewer"\nsandbox_mode = "read-only"\n',
                "want": [message.format("sandbox_mode")],
            },
            "レビュー役でなくても出す": {
                "file": "researcher.toml",
                "text": 'approval_policy = "never"\nmodel_provider = "p"\n',
                "want": [message.format("approval_policy / model_provider")],
            },
            "mcp_servers の表も出す": {
                "file": "reviewer.toml",
                "text": '[mcp_servers.docs]\ncommand = "x"\n',
                "want": [message.format("mcp_servers")],
            },
            "model の設定は出さない": {
                "file": "reviewer.toml",
                "text": 'model = "m"\nmodel_reasoning_effort = "high"\n',
                "want": [],
            },
            "developer_instructions の中の文字は読まない": {
                "file": "reviewer.toml",
                "text": 'developer_instructions = """\nsandbox_mode = "read-only"\n"""\n',
                "want": [],
            },
        }
        for tn, tc in testCases.items():
            with self.subTest(tn), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                write(base, f".codex/agents/{tc['file']}", tc["text"])
                self.assertEqual([f.message for f in scan(base).findings], tc["want"])


class SkillTest(unittest.TestCase):
    def test_skill_invocation_findings(self) -> None:
        side = "skill「sample」の本文に {} があり、disable-model-invocation: true が無いので、モデルが自分の判断で起動できる"
        both = (
            "skill「sample」に disable-model-invocation: true と user-invocable: false の両方があり、"
            "モデルは自分の判断で起動せず、利用者の /sample でも動かない"
        )
        testCases = {
            "副作用の操作があり、disable-model-invocation の無い skill は出す": {
                "fields": "",
                "body": "Run `git push origin main` after the build",
                "want": [side.format("git push")],
            },
            "disable-model-invocation: false の skill も出す": {
                "fields": "disable-model-invocation: false\n",
                "body": "terraform apply -auto-approve",
                "want": [side.format("terraform apply")],
            },
            "disable-model-invocation: true の skill は出さない": {
                "fields": "disable-model-invocation: true\n",
                "body": "git push",
                "want": [],
            },
            "true の別の書き方の Yes も読む": {
                "fields": "disable-model-invocation: Yes\n",
                "body": "npm publish",
                "want": [],
            },
            "副作用の操作の無い skill は出さない": {
                "fields": "",
                "body": "Summarize the diff with git log and gh pr view",
                "want": [],
            },
            "単語の一部の deploy は拾わない": {
                "fields": "",
                "body": "Read the deployment notes and deploy_config",
                "want": [],
            },
            "行をまたぐ語は1つの操作として拾わない": {
                "fields": "",
                "body": "Read the notes in git\npush notifications are off",
                "want": [],
            },
            "大文字の Deploy も拾う": {
                "fields": "",
                "body": "Deploy the service",
                "want": [side.format("deploy")],
            },
            "複数の操作は定数の順に並べる": {
                "fields": "",
                "body": "gh pr merge 12\nthen git push",
                "want": [side.format("git push / gh pr merge")],
            },
            "frontmatter の中の語は本文として拾わない": {
                "fields": "description: Explains git push and deploy rules\n",
                "body": "Summarize the diff",
                "want": [],
            },
            "両方ある skill は、副作用の操作が無くても出す": {
                "fields": "disable-model-invocation: true\nuser-invocable: false\n",
                "body": "Summarize the diff",
                "want": [both],
            },
        }
        for tn, tc in testCases.items():
            with self.subTest(tn), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                write(
                    base,
                    ".claude/skills/sample/SKILL.md",
                    skill_md(tc["fields"], tc["body"]),
                )
                self.assertEqual([f.message for f in scan(base).findings], tc["want"])

    def test_skill_counts_add_up_across_roots(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            repo = Path(tmp) / "repo"
            write(
                home,
                ".claude/skills/a/SKILL.md",
                skill_md("disable-model-invocation: true\n", "x"),
            )
            write(
                repo,
                ".claude/skills/b/SKILL.md",
                skill_md("user-invocable: false\n", "x"),
            )
            write(
                repo,
                ".claude/skills/c/SKILL.md",
                skill_md("disable-model-invocation: no\nuser-invocable: true\n", "x"),
            )
            write(
                repo,
                ".claude/skills/d/SKILL.md",
                skill_md("disable-model-invocation: on\nuser-invocable: OFF\n", "x"),
            )
            write(
                repo,
                ".agents/skills/e/SKILL.md",
                skill_md("disable-model-invocation: true\n", "git push"),
            )
            roots = [hi.Root("~", home, True), hi.Root("repo", repo, False)]
            report = hi.build_report(roots, home)
            self.assertEqual(
                report["skills"], {"total": 4, "user_only": 2, "background": 2}
            )

    def test_fixture_deploy_skill_is_reported(self) -> None:
        report = fixture_report()
        self.assertEqual(
            report["skills"], {"total": 2, "user_only": 0, "background": 0}
        )
        self.assertIn(
            {
                "where": "repo/.claude/skills/deploy-sample/SKILL.md",
                "message": "skill「deploy-sample」の本文に deploy があり、disable-model-invocation: true が無いので、モデルが自分の判断で起動できる",
            },
            report["findings"],
        )
        self.assertIn(".claude/skills の skill 2件", hi.render_markdown(report))


class OriginTest(unittest.TestCase):
    def test_newest_why_date_and_scope(self) -> None:
        testCases = {
            "自分の Why の新しいほうの日付を取る": {
                "text": "- 規則\n  - **Why:** 2025-03-04 起きた。2025-06-02 また起きた\n",
                "want": ("rule", "2025-06-02", False),
            },
            "Why が日付の順に並んでいなくても新しいほうを取る": {
                "text": "- 規則\n  - **Why:** 2025-06-02 起きた\n  - **Why:** 2025-03-04 前にも起きた\n",
                "want": ("rule", "2025-06-02", False),
            },
            "Why が無い": {"text": "- 規則\n", "want": ("none", None, False)},
            "年の無い日付だけの Why は、年まで読める日付が無いとする": {
                "text": "- 規則\n  - **Why:** 3/4 起きた\n",
                "want": ("rule", None, True),
            },
            "日付の無い Why が混ざる": {
                "text": "- 規則\n  - **Why:** 2025-01-02 起きた\n  - **Why:** 決まりだから\n",
                "want": ("rule", "2025-01-02", True),
            },
            "節の Why を受け継ぐ": {
                "text": "## 節\n\n**Why:** 2025-02-03 起きた\n\n- 規則\n",
                "want": ("section", "2025-02-03", False),
            },
        }
        for tn, tc in testCases.items():
            with self.subTest(tn):
                origin = origins_of(tc["text"])[-1]
                self.assertEqual(
                    (origin.why_scope, origin.newest_why_date, origin.undated_why),
                    tc["want"],
                )

    def test_candidate_words(self) -> None:
        testCases = {
            "必ず は強調": {"text": "- 必ず PR を確かめる\n", "want": ["強調"]},
            "必ずしも は拾わない": {"text": "- 必ずしも全部は読まない\n", "want": []},
            "絶対に は強調": {"text": "- 絶対に鍵を書かない\n", "want": ["強調"]},
            "絶対パス は拾わない": {"text": "- 絶対パスで書く\n", "want": []},
            "【重要】は強調": {"text": "- 【重要】鍵を書かない\n", "want": ["強調"]},
            "太字の 重要: も強調": {
                "text": "- **重要**: 鍵を書かない\n",
                "want": ["強調"],
            },
            "全部が大文字の MUST は強調": {
                "text": "- You MUST run the tests\n",
                "want": ["強調"],
            },
            "小文字の must は拾わない": {
                "text": "- You must run the tests\n",
                "want": [],
            },
            "理由と一緒に書く禁止は拾わない": {
                "text": "- 鍵の直書きは禁止。漏れると取り消せないため\n",
                "want": [],
            },
            "念のため再確認は検証の儀式": {
                "text": "- 答える前に念のため再確認する\n",
                "want": ["検証の儀式"],
            },
            "二重に確かめるは検証の儀式": {
                "text": "- 結果を二重に確かめる\n",
                "want": ["検証の儀式"],
            },
            "double-check は検証の儀式": {
                "text": "- Double-check your work\n",
                "want": ["検証の儀式"],
            },
            "ステップごとに考えては推論の足場": {
                "text": "- ステップごとに考えてから答える\n",
                "want": ["推論の足場"],
            },
            "step by step は推論の足場": {
                "text": "- Think step by step\n",
                "want": ["推論の足場"],
            },
            "必ず〜に任せるは強調と委任の強制": {
                "text": "- 調査は必ずサブエージェントに任せる\n",
                "want": ["強調", "委任の強制"],
            },
            "常に〜に委ねるは委任の強制": {
                "text": "- 検索は常に別のエージェントに委ねる\n",
                "want": ["委任の強制"],
            },
            "always delegate は委任の強制": {
                "text": "- Always delegate searches\n",
                "want": ["委任の強制"],
            },
            "インラインのコードの中は拾わない": {
                "text": "- `MUST` と書かない\n",
                "want": [],
            },
            "Why の中の語は拾わない": {
                "text": "- 鍵を書かない\n  - **Why:** 2025-01-02 必ずと書いても漏れた\n",
                "want": [],
            },
        }
        for tn, tc in testCases.items():
            with self.subTest(tn):
                self.assertEqual(origins_of(tc["text"])[-1].candidates, tc["want"])

    def test_section_rule_does_not_count_its_items(self) -> None:
        text = "## 節\n\n節の説明\n\n- 必ず PR を確かめる\n- ほかの規則\n"
        got = {o.line: o.candidates for o in origins_of(text)}
        self.assertEqual(got, {1: [], 5: ["強調"], 6: []})

    def test_before_lists_rules_with_only_older_reasons(self) -> None:
        text = (
            "- 古い理由だけ\n  - **Why:** 2025-01-02 起きた\n"
            "- 新しい理由もある\n  - **Why:** 2025-01-02 起きた。2025-08-09 また起きた\n"
            "- 日付の無い理由もある\n"
            "  - **Why:** 2025-01-02 起きた\n  - **Why:** 決まりだから\n"
            "- 理由が無い\n"
            "- 境の日の理由\n  - **Why:** 2025-06-01 起きた\n"
            "\n## 節\n\n**Why:** 2025-02-03 起きた\n\n- 節の理由だけ\n"
        )
        rules = hi.rule_loops.audit_text(text, "a.md")
        listed = {
            rule.title
            for rule, origin in zip(rules, hi.rule_origins(rules))
            if hi.dated_before(origin, datetime.date(2025, 6, 1))
        }
        self.assertEqual(listed, {"古い理由だけ", "節", "節の理由だけ"})

    def test_fixture_origins(self) -> None:
        origins = fixture_report(datetime.date(2025, 6, 1))["origins"]
        self.assertEqual(
            {
                k: origins[k]
                for k in (
                    "rules_with_why",
                    "rules_with_section_why_only",
                    "rules_without_why",
                    "dated",
                    "undated",
                    "candidate_rules",
                )
            },
            {
                "rules_with_why": 3,
                "rules_with_section_why_only": 0,
                "rules_without_why": 4,
                "dated": 3,
                "undated": 0,
                "candidate_rules": 0,
            },
        )
        self.assertEqual(
            [(o["file"], o["line"]) for o in origins["before_only"]],
            [("repo/AGENTS.md", 5)],
        )
        self.assertIsNone(fixture_report()["origins"]["before"])
        self.assertEqual(fixture_report()["origins"]["before_only"], [])

    def test_output_has_positions_and_kinds_but_no_rule_text(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            write(
                base,
                "AGENTS.md",
                "- 必ず PR を確かめる\n  - **Why:** 2025-01-02 起きた\n",
            )
            report = hi.build_report(
                [hi.Root("r", base, False)], base, datetime.date(2025, 6, 1)
            )
        origins = report["origins"]
        self.assertEqual(
            set(origins["rules"][0]),
            {
                "file",
                "line",
                "why_scope",
                "newest_why_date",
                "undated_why",
                "candidates",
            },
        )
        self.assertEqual(origins["candidate_kinds"]["強調"], 1)
        section = hi.render_markdown(report).split("## 規則の由来と強調などの候補")[1]
        section = section.split("\n## ")[0]
        self.assertIn("| r/AGENTS.md:1 | あり | 2025-01-02 | 強調 |", section)
        self.assertIn("より前の日付の Why しか無い規則1件", section)
        self.assertNotIn("PR を確かめる", section)


class CloudTest(unittest.TestCase):
    def test_reach_by_part(self) -> None:
        hook = {"type": "command", "command": "python3 guard.py"}
        config = json.dumps(
            {
                "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [hook]}]},
                "permissions": {"allow": ["Bash(ls:*)"], "deny": ["Bash(rm:*)"]},
                "env": {"SAMPLE_MODE": "sample-value"},
                "sandbox": {"enabled": True},
            }
        )
        servers = json.dumps({"mcpServers": {"docs": {}}})
        skill = skill_md("name: s\ndescription: d\n", "x")
        yes, no, unknown = "届く", "届かない", "公式文書に記載なし"
        with tempfile.TemporaryDirectory() as tmp:
            base, home = Path(tmp) / "repo", Path(tmp) / "home"
            for rel, text in {
                "CLAUDE.md": "x",
                "sub/CLAUDE.md": "x",
                "CLAUDE.local.md": "x",
                "AGENTS.md": "x",
                "GEMINI.md": "x",
                ".claude/rules/go.md": "x",
                ".claude/skills/s/SKILL.md": skill,
                ".agents/skills/s/SKILL.md": skill,
                ".claude/settings.json": config,
                ".claude/settings.local.json": config,
                ".mcp.json": servers,
            }.items():
                write(base, rel, text)
            for rel, text in {
                ".claude/CLAUDE.md": "x",
                ".claude/rules/go.md": "x",
                ".claude/skills/s/SKILL.md": skill,
                ".claude/settings.json": config,
                ".claude.json": servers,
                ".codex/AGENTS.md": "x",
            }.items():
                write(home, rel, text)
            roots = [hi.Root("~", home, True), hi.Root("r", base, False)]
            report = hi.build_report(roots, home, cloud=True)
        got = {
            (i["kind"], i["where"]): (i["project_thread"], i["single_session"])
            for i in report["cloud"]["items"]
        }
        allow, deny = "検査を飛ばす許可（allow）", "permissions の ask と deny"
        settings_kinds = ("hook", allow, deny, "env の変数", "sandbox")
        self.assertEqual(
            got,
            {
                ("指示ファイル", "r/CLAUDE.md"): (yes, yes),
                ("指示ファイル", "r/.claude/rules/go.md"): (yes, yes),
                ("skill", "r/.claude/skills"): (yes, yes),
                ("hook", "r/.claude/settings.json"): (no, yes),
                (deny, "r/.claude/settings.json"): (no, yes),
                (allow, "r/.claude/settings.json"): (no, no),
                ("env の変数", "r/.claude/settings.json"): (no, yes),
                ("sandbox", "r/.claude/settings.json"): (unknown, unknown),
                ("MCP サーバー", "r/.mcp.json"): (no, yes),
                ("指示ファイル", "r/AGENTS.md"): (unknown, unknown),
                ("指示ファイル", "r/sub/CLAUDE.md"): (unknown, unknown),
                ("指示ファイル", "r/CLAUDE.local.md"): (unknown, unknown),
                **{
                    (kind, where): (no, no)
                    for kind in settings_kinds
                    for where in (
                        "r/.claude/settings.local.json",
                        "~/.claude/settings.json",
                    )
                },
                ("指示ファイル", "~/.claude/CLAUDE.md"): (no, no),
                ("指示ファイル", "~/.claude/rules/go.md"): (no, no),
                ("skill", "~/.claude/skills"): (no, no),
                ("MCP サーバー", "~/.claude.json"): (no, no),
            },
        )
        self.assertEqual(
            cell_kinds(report["cloud"]["skipped"]), {"指示ファイル": 2, "skill": 1}
        )
        self.assertNotIn("SAMPLE_MODE", json.dumps(report))
        self.assertNotIn("sample-value", json.dumps(report))

    def test_hook_that_may_stop(self) -> None:
        testCases = {
            "PreToolUse の command は中身を読まないので決めない": {
                "event": "PreToolUse",
                "entry": {"type": "command", "command": "guard"},
                "want": "判定できない",
            },
            "UserPromptSubmit は guide でも止められる": {
                "event": "UserPromptSubmit",
                "entry": {"type": "command", "command": "guard"},
                "want": "判定できない",
            },
            "PostToolUse は sensor でも止められない": {
                "event": "PostToolUse",
                "entry": {"type": "command", "command": "guard"},
                "want": "止めない",
            },
            "async の hook は止められない": {
                "event": "PreToolUse",
                "entry": {"type": "command", "command": "guard", "async": True},
                "want": "止めない",
            },
            "PermissionRequest の prompt は拒否できない": {
                "event": "PermissionRequest",
                "entry": {"type": "prompt", "prompt": "check"},
                "want": "止めない",
            },
            "PermissionRequest の command は拒否できる": {
                "event": "PermissionRequest",
                "entry": {"type": "command", "command": "guard"},
                "want": "判定できない",
            },
            "知らないイベントは決めない": {
                "event": "SomethingNew",
                "entry": {"type": "command", "command": "guard"},
                "want": "判定できない",
            },
        }
        for tn, tc in testCases.items():
            with self.subTest(tn), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                hooks = {tc["event"]: [{"hooks": [tc["entry"]]}]}
                write(base, ".claude/settings.json", settings(hooks))
                roots = [hi.Root("r", base, False)]
                items = hi.build_report(roots, base, cloud=True)["cloud"]["items"]
                self.assertEqual([i["stops"] for i in items], [tc["want"]])

    def test_fixture_lists_missing_hooks_first(self) -> None:
        args = ("--cloud", "--home", str(HOME), "--user", str(REPO))
        code, out = run(*args)
        self.assertEqual(code, 0)
        rows = [line for line in out.splitlines() if line.startswith("| ")][1:]
        want = [
            "hook PreToolUse「secret_guard」",
            "hook Stop「missing-check」",
            "hook Stop「prompt:",
            "hook SessionStart",
            "hook PostToolUse",
            "hook Notification",
            "指示ファイル | ~/",
        ]
        for row, start in zip(rows, want):
            self.assertTrue(row.startswith(f"| {start}"), row)
        verdicts = [row.split(" | ")[3] for row in rows]
        self.assertEqual(
            verdicts,
            sorted(verdicts, key=["届かない", "公式文書に記載なし", "届く"].index),
        )
        self.assertIn(f"{hi.cloud_reach.CHECKED}に読んだ", out)
        self.assertIn("- [1] https://code.claude.com/docs/en/claude-projects#", out)
        code, out = run("--json", *args)
        self.assertEqual(json.loads(out)["cloud"]["checked"], hi.cloud_reach.CHECKED)

    def test_cloud_is_opt_in(self) -> None:
        self.assertNotIn("cloud", fixture_report())


class MainTest(unittest.TestCase):
    def test_before_needs_a_dash_separated_date(self) -> None:
        testCases = {
            "スラッシュ区切りは2": {"value": "2025/06/01"},
            "区切りの無い形は2": {"value": "20250601"},
            "無い日は2": {"value": "2025-02-30"},
        }
        for tn, tc in testCases.items():
            with self.subTest(tn):
                with self.assertRaises(SystemExit) as raised:
                    run("--home", str(HOME), "--user", "--before", tc["value"])
                self.assertEqual(raised.exception.code, 2)

    def test_exit_codes(self) -> None:
        testCases = {
            "fixture は0": {
                "args": ["--home", str(HOME), "--user", str(REPO)],
                "want": 0,
            },
            "ないディレクトリは2": {"args": [str(HERE / "no-such-dir")], "want": 2},
            "ルートも --user もなければ2": {"args": [], "want": 2},
        }
        for tn, tc in testCases.items():
            with self.subTest(tn):
                code, _ = run(*tc["args"])
                self.assertEqual(code, tc["want"])

    def test_json_and_markdown(self) -> None:
        code, out = run("--json", "--home", str(HOME), "--user", str(REPO))
        self.assertEqual(code, 0)
        report = json.loads(out)
        self.assertEqual(report["rules"]["backed_ratio"], round(4 / 7, 4))
        code, out = run("--home", str(HOME), "--user", str(REPO))
        self.assertEqual(code, 0)
        self.assertIn("本文か Why に出る規則4件（57.1%）", out)
        self.assertIn("## 確かめること", out)
        self.assertNotIn("より前の日付の Why しか無い規則", out)
        code, out = run(
            "--json", "--home", str(HOME), "--user", "--before", "2025-06-01", str(REPO)
        )
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["origins"]["before"], "2025-06-01")


if __name__ == "__main__":
    unittest.main()
