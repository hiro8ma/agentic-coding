#!/usr/bin/env python3
"""変更が触ったパスと変更の量から、人に回す変更かを決める。

Usage:
    python3 escalation_check.py --config .github/escalation/config.json --base origin/main --head HEAD

base と head の merge base から head までの差分を git で数え、設定の規則と上限に照らす。
規則は base の側の設定のファイルから読み、設定のファイルそのものの変更は常に人に回す。
終了コードは、人に回さないなら0、人に回すなら1、設定や git の失敗で判定できないなら2。
Python 3.9以降の標準ライブラリだけで動く。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass

NAME = "escalation-check"
EXIT_AUTO = 0
EXIT_HUMAN = 1
EXIT_ERROR = 2
MAX_LISTED = 20
SELF_RULE = "この道具の設定（設定から外せない）"
LIMIT_KEYS = ("max_changed_files", "max_changed_lines", "max_binary_files")
CONFIG_KEYS = ("rules", *LIMIT_KEYS)
UNSUPPORTED = frozenset("[]\\")


class CheckError(Exception):
    pass


@dataclass(frozen=True)
class Pattern:
    text: str
    regex: re.Pattern
    dir_only: bool

    def matches(self, path: str) -> bool:
        """パスそのものか、パスの親のディレクトリのどれかに当たれば当たりとする"""
        parts = path.split("/")
        for end in range(1, len(parts) + 1):
            if self.dir_only and end == len(parts):
                continue
            if self.regex.fullmatch("/".join(parts[:end])):
                return True
        return False


@dataclass(frozen=True)
class Rule:
    name: str
    patterns: tuple[Pattern, ...]

    def matches(self, path: str) -> bool:
        return any(pattern.matches(path) for pattern in self.patterns)


@dataclass(frozen=True)
class Config:
    rules: tuple[Rule, ...]
    max_changed_files: int
    max_changed_lines: int
    max_binary_files: int


@dataclass(frozen=True)
class Change:
    paths: tuple[str, ...]
    added: int
    deleted: int
    binary: bool

    @property
    def label(self) -> str:
        return " → ".join(self.paths)


@dataclass(frozen=True)
class Hit:
    reason: str
    files: tuple[str, ...]


def _segment(segment: str) -> str:
    out = []
    for char in segment:
        if char == "*":
            out.append("[^/]*")
        elif char == "?":
            out.append("[^/]")
        else:
            out.append(re.escape(char))
    return "".join(out)


def compile_pattern(raw: object, where: str = "パターン") -> Pattern:
    """.gitignore の書き方の一部を、リポジトリの根からのパスに当てる正規表現にする"""
    if not isinstance(raw, str) or not raw or raw != raw.strip():
        raise CheckError(
            f"{where} のパターンは、前後に空白の無い空でない文字列にする（{raw!r}）"
        )
    if raw.startswith("!"):
        raise CheckError(
            f"{where} の {raw!r} は使えない（否定の ! には対応していない）"
        )
    if UNSUPPORTED & set(raw):
        raise CheckError(
            f"{where} の {raw!r} は使えない（[ ] と \\ には対応していない）"
        )
    dir_only = raw.endswith("/")
    body = raw[:-1] if dir_only else raw
    anchored = "/" in body
    segments = body.removeprefix("/").split("/")
    if any(segment in ("", ".", "..") for segment in segments):
        raise CheckError(
            f"{where} の {raw!r} は使えない（空の区切りと . と .. は書かない）"
        )
    regex = "" if anchored else "(?:.*/)?"
    for index, segment in enumerate(segments):
        last = index == len(segments) - 1
        if segment == "**":
            regex += ".*" if last else "(?:.*/)?"
        else:
            regex += _segment(segment) + ("" if last else "/")
    return Pattern(raw, re.compile(regex, re.DOTALL), dir_only)


def exact_pattern(path: str) -> Pattern:
    return Pattern(path, re.compile(re.escape(path), re.DOTALL), False)


def parse_rule(index: int, data: object) -> Rule:
    where = f"rules[{index}]"
    if not isinstance(data, dict) or set(data) != {"name", "paths"}:
        raise CheckError(f"{where} は name と paths だけを持つオブジェクトにする")
    name, paths = data["name"], data["paths"]
    if not isinstance(name, str) or not name.strip():
        raise CheckError(f"{where}.name は空でない文字列にする")
    if not isinstance(paths, list) or not paths:
        raise CheckError(f"{where}.paths は空でないリストにする")
    return Rule(name, tuple(compile_pattern(p, f"{where}.paths") for p in paths))


def parse_config(data: object) -> Config:
    if not isinstance(data, dict):
        raise CheckError("設定が JSON のオブジェクトでない")
    unknown = sorted(set(data) - set(CONFIG_KEYS))
    if unknown:
        raise CheckError(f"設定に知らないキーがある（{', '.join(unknown)}）")
    missing = [key for key in CONFIG_KEYS if key not in data]
    if missing:
        raise CheckError(f"設定に必要なキーが無い（{', '.join(missing)}）")
    limits = {}
    for key in LIMIT_KEYS:
        value = data[key]
        # JSON の true は Python では int の一種なので、型そのものを比べる
        if type(value) is not int or value < 0:
            raise CheckError(f"{key} は0以上の整数にする（{value!r}）")
        limits[key] = value
    if not isinstance(data["rules"], list):
        raise CheckError("rules はリストにする")
    rules = tuple(parse_rule(index, rule) for index, rule in enumerate(data["rules"]))
    return Config(rules, **limits)


def run_git(top: str, *args: str) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            ["git", "-C", top, *args],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            check=False,
        )
    except OSError as exc:
        raise CheckError(f"git を起動できない（{exc.strerror}）") from None


def git_out(top: str, *args: str) -> bytes:
    proc = run_git(top, *args)
    if proc.returncode != 0:
        detail = proc.stderr.decode("utf-8", "replace").strip().splitlines()
        last = detail[-1] if detail else f"終了コード{proc.returncode}"
        raise CheckError(f"git {args[0]} が失敗した（{last}）")
    return proc.stdout


def toplevel(repo: str) -> str:
    if not os.path.isdir(repo):
        raise CheckError(f"--repo のディレクトリが無い（{repo}）")
    return git_out(repo, "rev-parse", "--show-toplevel").decode("utf-8").strip()


def repo_relative(top: str, repo: str, config: str) -> str:
    full = os.path.realpath(os.path.join(repo, config))
    rel = os.path.relpath(full, os.path.realpath(top))
    if rel == os.curdir or rel == os.pardir or rel.startswith(os.pardir + os.sep):
        raise CheckError(f"設定のファイルはリポジトリの中に置く（{config}）")
    return rel.replace(os.sep, "/")


def resolve(top: str, ref: str, flag: str) -> str:
    proc = run_git(
        top, "rev-parse", "--verify", "--quiet", "--end-of-options", f"{ref}^{{commit}}"
    )
    if proc.returncode != 0:
        raise CheckError(f"{flag} の {ref!r} を commit として読めない")
    return proc.stdout.decode("utf-8").strip()


def merge_base(top: str, base: str, head: str) -> str:
    proc = run_git(top, "merge-base", base, head)
    if proc.returncode != 0:
        raise CheckError(
            "base と head の merge base が無い（浅い clone か、つながっていない履歴）"
        )
    return proc.stdout.decode("utf-8").strip()


def load_config(top: str, base: str, path: str) -> Config:
    proc = run_git(top, "show", f"{base}:{path}")
    if proc.returncode != 0:
        raise CheckError(f"base（{base[:12]}）に設定のファイル {path} が無い")
    try:
        data = json.loads(proc.stdout.decode("utf-8"))
    except ValueError as exc:
        raise CheckError(
            f"設定のファイル {path} を JSON として読めない（{exc}）"
        ) from None
    return parse_config(data)


def parse_numstat(out: bytes) -> list[Change]:
    """git diff-tree --numstat -z の出力を読む。リネームは元と先の2つのパスを持つ"""
    tokens = out.split(b"\0")
    changes = []
    index = 0
    while index < len(tokens):
        record = tokens[index]
        index += 1
        if not record:
            continue
        added, deleted, path = record.split(b"\t", 2)
        if path:
            raw_paths = (path,)
        else:
            raw_paths = (tokens[index], tokens[index + 1])
            index += 2
        binary = added == b"-" and deleted == b"-"
        changes.append(
            Change(
                tuple(p.decode("utf-8", "replace") for p in raw_paths),
                0 if binary else int(added),
                0 if binary else int(deleted),
                binary,
            )
        )
    return changes


def diff_changes(top: str, start: str, head: str) -> list[Change]:
    out = git_out(
        top,
        "diff-tree",
        "-r",
        "-z",
        "--numstat",
        "--find-renames",
        "--no-relative",
        start,
        head,
    )
    return parse_numstat(out)


def evaluate(config: Config, config_path: str, changes: list[Change]) -> list[Hit]:
    hits = []
    rules = (Rule(SELF_RULE, (exact_pattern(config_path),)), *config.rules)
    for rule in rules:
        matched = tuple(
            change.label
            for change in changes
            if any(rule.matches(path) for path in change.paths)
        )
        if matched:
            hits.append(Hit(rule.name, matched))
    files = len(changes)
    if files > config.max_changed_files:
        hits.append(
            Hit(
                f"変更したファイルの数が上限を超えた（{files}件 / 上限{config.max_changed_files}件）",
                (),
            )
        )
    lines = sum(change.added + change.deleted for change in changes)
    if lines > config.max_changed_lines:
        hits.append(
            Hit(
                f"変更した行の数が上限を超えた（{lines}行 / 上限{config.max_changed_lines}行）",
                (),
            )
        )
    binaries = tuple(change.label for change in changes if change.binary)
    if len(binaries) > config.max_binary_files:
        hits.append(
            Hit(
                "行の数を測れないバイナリのファイルが上限を超えた"
                f"（{len(binaries)}件 / 上限{config.max_binary_files}件）",
                binaries,
            )
        )
    return hits


def listed(files: tuple[str, ...]) -> list[str]:
    lines = [f"  - {path}" for path in files[:MAX_LISTED]]
    if len(files) > MAX_LISTED:
        lines.append(f"  - ほか{len(files) - MAX_LISTED}件")
    return lines


def report(
    args: argparse.Namespace,
    start: str,
    head: str,
    changes: list[Change],
    hits: list[Hit],
) -> str:
    added = sum(change.added for change in changes)
    deleted = sum(change.deleted for change in changes)
    binaries = sum(change.binary for change in changes)
    lines = [
        f"{NAME}: {'人に回す' if hits else '人に回さない'}",
        f"- 比べた範囲: {args.base}...{args.head}（{start[:12]}..{head[:12]}）",
        (
            f"- 変更: ファイル{len(changes)}件（うちバイナリ{binaries}件）"
            f" / 行 +{added} -{deleted}"
        ),
    ]
    if not hits:
        lines.append("- 当たった規則はない")
        return "\n".join(lines)
    lines.append("当たった規則:")
    for hit in hits:
        lines.append(f"- {hit.reason}")
        lines.extend(listed(hit.files))
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(__doc__ or "").splitlines()[0], allow_abbrev=False
    )
    parser.add_argument(
        "--config",
        required=True,
        help="設定のファイル。--repo からの相対パスか絶対パス",
    )
    parser.add_argument(
        "--base", required=True, help="比べる元の ref。規則もここから読む"
    )
    parser.add_argument("--head", required=True, help="比べる先の ref")
    parser.add_argument(
        "--repo", default=".", help="リポジトリのディレクトリ（既定は今のディレクトリ）"
    )
    return parser


def run(args: argparse.Namespace) -> int:
    top = toplevel(args.repo)
    config_path = repo_relative(top, args.repo, args.config)
    base = resolve(top, args.base, "--base")
    head = resolve(top, args.head, "--head")
    start = merge_base(top, base, head)
    config = load_config(top, base, config_path)
    changes = diff_changes(top, start, head)
    hits = evaluate(config, config_path, changes)
    print(report(args, start, head, changes, hits))
    return EXIT_HUMAN if hits else EXIT_AUTO


def fail(reason: str) -> int:
    print(f"{NAME}: 判定できないので人に回す\n- 理由: {reason}", file=sys.stderr)
    return EXIT_ERROR


def main(argv: list[str] | None = None) -> int:
    try:
        args = build_parser().parse_args(argv)
    except SystemExit as exc:
        if exc.code in (0, None):
            raise
        return fail("引数が誤っている")
    try:
        return run(args)
    except CheckError as exc:
        return fail(str(exc))
    except Exception as exc:  # noqa: BLE001
        return fail(f"内部の誤り（{type(exc).__name__}: {exc}）")


if __name__ == "__main__":
    sys.exit(main())
