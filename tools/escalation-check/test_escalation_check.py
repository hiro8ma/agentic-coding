"""escalation_check のテスト。

Usage:
    python3 -m unittest discover -s tools/escalation-check
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import escalation_check as ec

CONFIG_PATH = ".github/escalation/config.json"
GIT_ENV = {
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "test",
    "GIT_AUTHOR_EMAIL": "test@example.com",
    "GIT_COMMITTER_NAME": "test",
    "GIT_COMMITTER_EMAIL": "test@example.com",
}
BINARY = bytes(range(256)) * 4


def config(**overrides: object) -> dict:
    data: dict = {
        "rules": [{"name": "DB の移行", "paths": ["migrations/"]}],
        "max_changed_files": 10,
        "max_changed_lines": 100,
        "max_binary_files": 0,
    }
    data.update(overrides)
    return data


def lines(count: int) -> str:
    return "".join(f"line {i}\n" for i in range(count))


class Repo:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.git("init", "-q", "-b", "main")
        # 利用者の設定でリネームの数え方が変わらないことを確かめるため、既定と逆にする
        self.git("config", "diff.renames", "false")
        self.git("config", "commit.gpgsign", "false")

    def git(self, *args: str) -> str:
        return subprocess.run(
            ["git", "-C", str(self.root), *args],
            check=True,
            capture_output=True,
            text=True,
        ).stdout

    def write(self, path: str, content: str | bytes) -> None:
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            target.write_bytes(content)
        else:
            target.write_text(content, encoding="utf-8")

    def move(self, src: str, dst: str) -> None:
        (self.root / dst).parent.mkdir(parents=True, exist_ok=True)
        self.git("mv", src, dst)

    def commit(self, message: str = "change") -> None:
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)

    def check(
        self, *extra: str, base: str = "main", head: str = "work"
    ) -> tuple[int, str, str]:
        argv = [
            f"--repo={self.root}",
            f"--config={CONFIG_PATH}",
            f"--base={base}",
            f"--head={head}",
            *extra,
        ]
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = ec.main(argv)
        return code, out.getvalue(), err.getvalue()


class RepoCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        patcher = mock.patch.dict(os.environ, GIT_ENV)
        patcher.start()
        self.addCleanup(patcher.stop)

    def repo(self, cfg: dict | None = None, files: dict | None = None) -> Repo:
        """main に設定と files を commit し、work のブランチに移った状態で返す"""
        repo = Repo(Path(tempfile.mkdtemp(dir=self.tmp)))
        repo.write(CONFIG_PATH, json.dumps(cfg or config(), ensure_ascii=False))
        for path, content in (files or {}).items():
            repo.write(path, content)
        repo.commit("base")
        repo.git("switch", "-q", "-c", "work")
        return repo


class PatternTest(unittest.TestCase):
    def test_matches_like_gitignore(self) -> None:
        testCases = {
            "スラッシュの無いパターンはどの深さにも当たる": {
                "pattern": "AGENTS.md",
                "path": "services/api/AGENTS.md",
                "want": True,
            },
            "名前の一部には当たらない": {
                "pattern": "AGENTS.md",
                "path": "docs/AGENTS.md.bak",
                "want": False,
            },
            "点は文字そのものとして当てる": {
                "pattern": "go.mod",
                "path": "goXmod",
                "want": False,
            },
            "* は区切りをまたがない": {
                "pattern": ".github/*.yml",
                "path": ".github/workflows/ci.yml",
                "want": False,
            },
            "** は区切りをまたぐ": {
                "pattern": ".github/**/*.yml",
                "path": ".github/workflows/ci.yml",
                "want": True,
            },
            "**/ は0個のディレクトリにも当たる": {
                "pattern": "**/go.mod",
                "path": "go.mod",
                "want": True,
            },
            "/** は似た名前のファイルに当たらない": {
                "pattern": "migrations/**",
                "path": "migrations_old.md",
                "want": False,
            },
            "途中にスラッシュがあれば根から当てる": {
                "pattern": "db/migrate/",
                "path": "services/db/migrate/001.rb",
                "want": False,
            },
            "先頭のスラッシュは根に固定する": {
                "pattern": "/CLAUDE.md",
                "path": "docs/CLAUDE.md",
                "want": False,
            },
            "末尾のスラッシュは、どの深さでもその下のファイルに当たる": {
                "pattern": "migrations/",
                "path": "app/migrations/0001.sql",
                "want": True,
            },
            "末尾のスラッシュは、同じ名前のファイルに当たらない": {
                "pattern": "migrations/",
                "path": "docs/migrations",
                "want": False,
            },
            "ディレクトリの名前は、その下の全部に当たる": {
                "pattern": ".claude",
                "path": ".claude/agents/reviewer.md",
                "want": True,
            },
            "? は区切りに当たらない": {
                "pattern": "a?b",
                "path": "a/b",
                "want": False,
            },
        }
        for tn, tc in testCases.items():
            with self.subTest(tn):
                pattern = ec.compile_pattern(tc["pattern"])
                self.assertEqual(pattern.matches(tc["path"]), tc["want"])

    def test_rejects_patterns_that_would_never_match_as_written(self) -> None:
        testCases = {
            "否定": "!migrations/",
            "文字の範囲": "[ab].sql",
            "逆スラッシュ": "a\\b",
            "前後の空白": "go.mod ",
            "空": "",
            "文字列でない": 3,
            "点で始まる区切り": "./go.mod",
            "親を指す区切り": "a/../b",
            "空の区切り": "a//b",
            "スラッシュだけ": "/",
        }
        for tn, tc in testCases.items():
            with self.subTest(tn), self.assertRaises(ec.CheckError):
                ec.compile_pattern(tc)


class ConfigTest(unittest.TestCase):
    def test_rejects_configs_that_would_loosen_the_check(self) -> None:
        without_binary = config()
        del without_binary["max_binary_files"]
        testCases = {
            "上限の名前の打ち間違い": {**config(), "max_changed_line": 10},
            "上限が無い": without_binary,
            "負の上限": config(max_changed_lines=-1),
            "真偽値の上限": config(max_changed_files=True),
            "小数の上限": config(max_changed_lines=1.5),
            "文字列の上限": config(max_binary_files="0"),
            "rules がリストでない": config(rules={"name": "x", "paths": ["a"]}),
            "規則に paths が無い": config(rules=[{"name": "x"}]),
            "paths が空": config(rules=[{"name": "x", "paths": []}]),
            "name が空": config(rules=[{"name": " ", "paths": ["a"]}]),
            "規則に知らないキー": config(
                rules=[{"name": "x", "paths": ["a"], "skip": True}]
            ),
            "設定が配列": [config()],
        }
        for tn, tc in testCases.items():
            with self.subTest(tn), self.assertRaises(ec.CheckError):
                ec.parse_config(tc)

    def test_example_config_routes_each_kind_of_path_to_a_human(self) -> None:
        data = json.loads((HERE / "config.example.json").read_text(encoding="utf-8"))
        example = ec.parse_config(data)
        testCases = {
            "下のディレクトリの依存の定義": {"path": "web/package.json", "want": True},
            "Python の依存の定義": {"path": "requirements-dev.txt", "want": True},
            "DB の移行": {
                "path": "services/api/migrations/0001_init.sql",
                "want": True,
            },
            "CI の設定": {"path": ".github/workflows/ci.yml", "want": True},
            "エージェントの設定": {"path": ".claude/settings.json", "want": True},
            "下のディレクトリの AGENTS.md": {
                "path": "services/api/AGENTS.md",
                "want": True,
            },
            "この道具の実体": {
                "path": ".github/escalation/escalation_check.py",
                "want": True,
            },
            "文書": {"path": "docs/guide.md", "want": False},
            "コード": {"path": "src/app.py", "want": False},
        }
        for tn, tc in testCases.items():
            with self.subTest(tn):
                hit = any(rule.matches(tc["path"]) for rule in example.rules)
                self.assertEqual(hit, tc["want"])


class DiffTest(RepoCase):
    def test_change_outside_the_rules_and_limits_is_not_routed(self) -> None:
        repo = self.repo()
        repo.write("docs/a.md", lines(3))
        repo.commit()
        code, out, err = repo.check()
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.splitlines()[0], "escalation-check: 人に回さない")
        self.assertIn("- 変更: ファイル1件（うちバイナリ0件） / 行 +3 -0", out)

    def test_lists_the_rule_and_only_the_files_it_hit(self) -> None:
        repo = self.repo()
        repo.write("migrations/001.sql", lines(2))
        repo.write("docs/a.md", lines(2))
        repo.commit()
        code, out, _ = repo.check()
        self.assertEqual(code, 1)
        self.assertEqual(out.splitlines()[0], "escalation-check: 人に回す")
        self.assertIn("当たった規則:\n- DB の移行\n  - migrations/001.sql\n", out)
        self.assertNotIn("  - docs/a.md", out)

    def test_rename_matches_both_paths_and_counts_as_one_file(self) -> None:
        testCases = {
            "規則のディレクトリの外へ動かす": {
                "src": "migrations/001.sql",
                "dst": "archive/001.sql",
            },
            "規則のディレクトリの中へ動かす": {
                "src": "archive/002.sql",
                "dst": "migrations/002.sql",
            },
        }
        for tn, tc in testCases.items():
            with self.subTest(tn):
                repo = self.repo(files={tc["src"]: lines(5)})
                repo.move(tc["src"], tc["dst"])
                repo.commit()
                code, out, _ = repo.check()
                self.assertEqual(code, 1)
                self.assertIn(f"- DB の移行\n  - {tc['src']} → {tc['dst']}\n", out)
                self.assertIn("- 変更: ファイル1件（うちバイナリ0件） / 行 +0 -0", out)

    def test_deletion_is_routed_by_its_path(self) -> None:
        repo = self.repo(files={"migrations/001.sql": lines(5)})
        repo.git("rm", "-q", "migrations/001.sql")
        repo.commit()
        code, out, _ = repo.check()
        self.assertEqual(code, 1)
        self.assertIn("- DB の移行\n  - migrations/001.sql\n", out)

    def test_deleted_lines_count_toward_the_line_limit(self) -> None:
        repo = self.repo(config(max_changed_lines=4), {"docs/old.md": lines(5)})
        repo.git("rm", "-q", "docs/old.md")
        repo.commit()
        code, out, _ = repo.check()
        self.assertEqual(code, 1)
        self.assertIn("- 変更した行の数が上限を超えた（5行 / 上限4行）", out)

    def test_line_limit_boundary_counts_added_and_deleted_lines(self) -> None:
        testCases = {
            "上限と同じ行の数なら回さない": {"limit": 4, "want": 0},
            "上限を1行超えたら回す": {"limit": 3, "want": 1},
        }
        for tn, tc in testCases.items():
            with self.subTest(tn):
                repo = self.repo(
                    config(max_changed_lines=tc["limit"]), {"notes.md": "a\nb\nc\n"}
                )
                repo.write("notes.md", "A\nB\nc\n")
                repo.commit()
                code, out, _ = repo.check()
                self.assertEqual(code, tc["want"])
                self.assertIn("行 +2 -2", out)

    def test_file_limit_boundary(self) -> None:
        testCases = {
            "上限と同じファイルの数なら回さない": {"limit": 2, "want": 0},
            "上限を1件超えたら回す": {"limit": 1, "want": 1},
        }
        for tn, tc in testCases.items():
            with self.subTest(tn):
                repo = self.repo(config(max_changed_files=tc["limit"]))
                repo.write("docs/a.md", "a\n")
                repo.write("docs/b.md", "b\n")
                repo.commit()
                code, _, _ = repo.check()
                self.assertEqual(code, tc["want"])

    def test_binary_files_are_counted_by_their_own_limit(self) -> None:
        testCases = {
            "上限0ならバイナリを回す": {
                "cfg": config(max_binary_files=0),
                "want": 1,
                "line": "- 行の数を測れないバイナリのファイルが上限を超えた（1件 / 上限0件）\n  - assets/logo.png",
            },
            "上限の内なら回さず、行の数に入れない": {
                "cfg": config(max_binary_files=1, max_changed_lines=0),
                "want": 0,
                "line": "- 変更: ファイル1件（うちバイナリ1件） / 行 +0 -0",
            },
        }
        for tn, tc in testCases.items():
            with self.subTest(tn):
                repo = self.repo(tc["cfg"])
                repo.write("assets/logo.png", BINARY)
                repo.commit()
                code, out, _ = repo.check()
                self.assertEqual(code, tc["want"])
                self.assertIn(tc["line"], out)

    def test_counts_only_what_head_changed_since_the_merge_base(self) -> None:
        cfg = config(rules=[{"name": "依存の定義", "paths": ["go.mod"]}])
        repo = self.repo(cfg, {"go.mod": "module example\n"})
        repo.git("switch", "-q", "main")
        repo.write("go.mod", "module example\n\nrequire other v1.0.0\n")
        repo.commit("base moves on")
        repo.git("switch", "-q", "work")
        repo.write("docs/a.md", "a\n")
        repo.commit()
        code, out, _ = repo.check()
        self.assertEqual(code, 0)
        self.assertIn("- 変更: ファイル1件", out)

    def test_rules_come_from_base_even_when_head_rewrites_them(self) -> None:
        repo = self.repo()
        repo.write(CONFIG_PATH, json.dumps(config(rules=[])))
        repo.write("migrations/002.sql", "select 1;\n")
        repo.commit()
        code, out, _ = repo.check()
        self.assertEqual(code, 1)
        self.assertIn(f"- {ec.SELF_RULE}\n  - {CONFIG_PATH}\n", out)
        self.assertIn("- DB の移行\n  - migrations/002.sql\n", out)

    def test_config_file_is_routed_without_a_rule_for_it(self) -> None:
        testCases = {
            "書き換える": lambda repo: repo.write(
                CONFIG_PATH, json.dumps(config(rules=[]), indent=2)
            ),
            "消す": lambda repo: repo.git("rm", "-q", CONFIG_PATH),
            "動かす": lambda repo: repo.move(CONFIG_PATH, "config.json"),
        }
        for tn, tc in testCases.items():
            with self.subTest(tn):
                repo = self.repo(config(rules=[]))
                tc(repo)
                repo.commit()
                code, out, _ = repo.check()
                self.assertEqual(code, 1)
                self.assertIn(f"- {ec.SELF_RULE}\n  - {CONFIG_PATH}", out)

    def test_paths_with_spaces_and_non_ascii_letters_are_matched(self) -> None:
        repo = self.repo()
        repo.write("migrations/初期 データ.sql", "select 1;\n")
        repo.commit()
        code, out, _ = repo.check()
        self.assertEqual(code, 1)
        self.assertIn("  - migrations/初期 データ.sql\n", out)

    def test_long_file_lists_are_cut(self) -> None:
        repo = self.repo(config(max_changed_files=100))
        for i in range(ec.MAX_LISTED + 5):
            repo.write(f"migrations/{i:03d}.sql", "select 1;\n")
        repo.commit()
        _, out, _ = repo.check()
        listed = [
            line for line in out.splitlines() if line.startswith("  - migrations/")
        ]
        self.assertEqual(len(listed), ec.MAX_LISTED)
        self.assertIn("  - ほか5件", out)


class FailureTest(RepoCase):
    def test_failures_route_to_a_human_with_exit_code_2(self) -> None:
        repo = self.repo()
        repo.write("docs/a.md", "a\n")
        repo.commit()
        for branch, content in {"bad-json": "{", "bad-config": '{"rules": []}'}.items():
            repo.git("switch", "-q", "-c", branch, "main")
            repo.write(CONFIG_PATH, content)
            repo.commit()
        repo.git("switch", "-q", "--orphan", "orphan")
        repo.write("other.md", "x\n")
        repo.commit()
        repo.git("switch", "-q", "work")
        (self.tmp / "plain").mkdir()
        marker = self.tmp / "injected"
        testCases = {
            "base の ref が無い": {"--base": "no-such-branch"},
            "head の ref が無い": {"--head": "no-such-branch"},
            "オプションに見える ref": {"--base": f"--output={marker}"},
            "merge base が無い": {"--head": "orphan"},
            "base に設定のファイルが無い": {"--config": "missing.json"},
            "設定が JSON でない": {"--base": "bad-json"},
            "設定の中身が誤っている": {"--base": "bad-config"},
            "設定がリポジトリの外": {"--config": "../outside.json"},
            "git のリポジトリでない": {"--repo": str(self.tmp / "plain")},
            "--repo のディレクトリが無い": {"--repo": str(self.tmp / "missing")},
            "--head が無い": {"--head": None},
            "知らない引数": {"--max-lines": "5"},
        }
        base = {
            "--repo": str(repo.root),
            "--config": CONFIG_PATH,
            "--base": "main",
            "--head": "work",
        }
        for tn, tc in testCases.items():
            with self.subTest(tn):
                flags = {**base, **tc}
                argv = [f"{k}={v}" for k, v in flags.items() if v is not None]
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    code = ec.main(argv)
                self.assertEqual(code, 2)
                self.assertEqual(out.getvalue(), "")
                self.assertIn(
                    "escalation-check: 判定できないので人に回す\n- 理由: ",
                    err.getvalue(),
                )
        self.assertFalse(marker.exists())

    def test_internal_error_routes_to_a_human(self) -> None:
        repo = self.repo()
        with mock.patch.object(ec, "diff_changes", side_effect=RuntimeError("boom")):
            code, out, err = repo.check()
        self.assertEqual((code, out), (2, ""))
        self.assertIn("RuntimeError: boom", err)


class CommandTest(RepoCase):
    def test_exit_code_reaches_the_caller(self) -> None:
        repo = self.repo()
        repo.write("migrations/001.sql", "select 1;\n")
        repo.commit()
        repo.git("switch", "-q", "-c", "docs-only", "main")
        repo.write("docs/a.md", "a\n")
        repo.commit()
        script = str(HERE / "escalation_check.py")
        testCases = {
            "人に回す変更は終了コード1": {"head": "work", "want": 1},
            "人に回さない変更は終了コード0": {"head": "docs-only", "want": 0},
        }
        for tn, tc in testCases.items():
            with self.subTest(tn):
                proc = subprocess.run(
                    [
                        sys.executable,
                        script,
                        "--config",
                        CONFIG_PATH,
                        "--base",
                        "main",
                        "--head",
                        tc["head"],
                    ],
                    cwd=repo.root,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(proc.returncode, tc["want"])
                self.assertEqual(proc.stderr, "")


if __name__ == "__main__":
    unittest.main()
