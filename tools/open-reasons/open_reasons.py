#!/usr/bin/env python3
"""決まりや判断の記録から、理由が抜けている行と推測のままの行を拾って一覧にする。

Usage:
    python3 open_reasons.py AGENTS.md decisions/
    python3 open_reasons.py --json AGENTS.md
    python3 open_reasons.py --marker 要確認 AGENTS.md
    python3 open_reasons.py --no-default-markers --marker 要確認 AGENTS.md
    pbpaste | python3 open_reasons.py -

「理由は未確認」「こちらの解釈」のような目印の語がある行と、理由の欄があるのに中身が空の行を拾う。
1行に目印がいくつあっても1件にする。
コードブロックとインラインコードの中、「」で語だけを囲んだ引用は拾わない。
LLM は使わない。
終了コードは、読めれば0（0件でも0）、読めない入力か引数の誤りがあれば2。
Python 3.9以降の標準ライブラリだけで動く。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "decision-log-check"))

import decision_log_check as dlc

aic = dlc.aic
dbc = dlc.dbc

UNKNOWN = "unknown"
GUESS = "guess"
EMPTY = "empty"
CUSTOM = "custom"
KIND_LABELS = {
    UNKNOWN: "理由が未確認",
    GUESS: "推測のまま",
    EMPTY: "欄が空",
    CUSTOM: "足した目印",
}
DEFAULT_MARKERS: tuple[tuple[str, str], ...] = (
    (UNKNOWN, "理由は未確認"),
    (UNKNOWN, "理由が未確認"),
    (UNKNOWN, "理由は不明"),
    (UNKNOWN, "理由が不明"),
    (GUESS, "こちらの解釈"),
    (GUESS, "私の解釈"),
    (GUESS, "と読んだ"),
    (GUESS, "こちらは読んだ"),
)
EMPTY_MARKER = (EMPTY, "理由の欄")
OPEN_VALUES = aic._PLACEHOLDERS | {"未確認", "不明", "要確認", "?", "？"}

CONTEXT_WIDTH = 30
LINE_WIDTH = 60

_COMMENT = re.compile(r"<!--.*?-->")
_RULE = re.compile(r"^ {0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*$")
# 時刻（12:30）と URL を、次の欄の名前と読まない
_OTHER_LABEL = re.compile(r"^[^\d。、:：—―|]{1,20}(?:[:：](?!//)|[—―])")


@dataclass(frozen=True)
class Finding:
    line: int
    heading: str
    markers: tuple[tuple[str, str], ...]
    excerpts: tuple[str, ...]


@dataclass(frozen=True)
class FileReport:
    path: str
    findings: tuple[Finding, ...]
    unclosed_fence: int | None


def blank_fences(text: str) -> tuple[list[str], int | None]:
    """コードブロックの中を空の行にする。始まりの行は、欄の中身があると分かるように残す"""
    lines: list[str] = []
    fence = ""
    opened = 0
    for no, raw in enumerate(text.split("\n"), 1):
        line = raw.expandtabs(4)
        if fence:
            stripped = line.strip()
            if stripped.startswith(fence) and set(stripped) == {fence[0]}:
                fence = ""
            lines.append("")
            continue
        found = dbc._FENCE.match(line)
        if found and not (found.group(1)[0] == "`" and "`" in line[found.end() :]):
            fence = found.group(1)
            opened = no
            line = line[: found.end()]
        lines.append(line)
    return lines, opened if fence else None


def _is_open(value: str) -> bool:
    return dlc.strip_marks(value).strip(" 　。.()（）").casefold() in OPEN_VALUES


def _written_below(lines: list[str], label: str) -> bool:
    """字下げのない続きの行に、理由の中身があるかを見る"""
    listed = dlc._LIST_MARK.match(label.strip()) is not None
    for line in lines:
        if not line.strip():
            if listed:
                return False
            continue
        if dbc.parse_heading(line) is not None or _RULE.match(line):
            return False
        if dlc._LIST_MARK.match(line.strip()):
            return not listed and dlc.field_of(line) is None and not _is_open(line)
        return not _OTHER_LABEL.match(dlc.strip_marks(line)) and not _is_open(line)
    return False


def empty_reasons(lines: list[str]) -> list[int]:
    """理由の欄があるのに、中身が無いか未定などだけの行（0始まり）を返す"""
    lines = [_COMMENT.sub(" ", line) for line in lines]
    found: list[int] = []
    for field in dlc.collect_fields(lines, 0, len(lines)):
        if field.kind != dlc.RATIONALE:
            continue
        index = field.line - 1
        values = field.text.split("\n")
        heading = dbc.parse_heading(lines[index])
        if heading is not None:
            named = dlc.field_of(heading.text)
            values[0] = named[1] if named else ""
        elif not re.search("[—―:：]", lines[index]):
            continue
        if not all(_is_open(value) for value in values):
            continue
        below = index + len(values)
        while not lines[below - 1].strip():
            below -= 1
        if heading is None and _written_below(lines[below:], lines[index]):
            continue
        found.append(index)
    return found


def _marker_spans(
    line: str, markers: tuple[tuple[str, str], ...]
) -> list[tuple[int, int, tuple[str, str]]]:
    prose = dbc._CODE_SPAN.sub(lambda m: " " * len(m.group(0)), line)
    spans = []
    for marker in markers:
        for found in re.finditer(re.escape(marker[1]), prose):
            start, end = found.span()
            if prose[start - 1 : start] == "「" and prose[end : end + 1] == "」":
                continue
            spans.append((start, end, marker))
    return sorted(spans)


def _plain(text: str) -> str:
    return dlc._LIST_MARK.sub("", text.strip())


def _excerpts(
    line: str, spans: list[tuple[int, int, tuple[str, str]]]
) -> tuple[str, ...]:
    windows: list[list[int]] = []
    for start, end, _ in spans:
        left = max(0, start - CONTEXT_WIDTH)
        right = min(len(line), end + CONTEXT_WIDTH)
        if windows and left <= windows[-1][1]:
            windows[-1][1] = max(windows[-1][1], right)
        else:
            windows.append([left, right])
    return tuple(
        ("…" if left else "")
        + _plain(line[left:right])
        + ("…" if right < len(line) else "")
        for left, right in windows
    )


def _shorten(line: str) -> str:
    line = _plain(line)
    return line if len(line) <= LINE_WIDTH else line[: LINE_WIDTH - 1] + "…"


def analyze(
    text: str, path: str, markers: tuple[tuple[str, str], ...] = DEFAULT_MARKERS
) -> FileReport:
    lines, unclosed = blank_fences(text)
    empties = set(empty_reasons(lines))
    findings: list[Finding] = []
    heading = ""
    before = ""
    for index, line in enumerate(lines):
        spans = _marker_spans(line, markers)
        hits = [marker for _, _, marker in spans]
        if index in empties:
            hits.append(EMPTY_MARKER)
        if hits:
            excerpts = _excerpts(line, spans) or (
                " / ".join(_shorten(part) for part in (before, line) if part),
            )
            findings.append(
                Finding(index + 1, heading, tuple(dict.fromkeys(hits)), excerpts)
            )
        found = dbc.parse_heading(line)
        if found is not None:
            heading = found.text
        if line.strip():
            before = line
    return FileReport(path, tuple(findings), unclosed)


def to_json(
    reports: list[FileReport], markers: tuple[tuple[str, str], ...]
) -> dict[str, object]:
    findings = [(report.path, found) for report in reports for found in report.findings]
    return {
        "summary": {
            "files": len(reports),
            "lines": len(findings),
            "by_marker": [
                {
                    "kind": marker[0],
                    "marker": marker[1],
                    "lines": sum(marker in found.markers for _, found in findings),
                }
                for marker in (*markers, EMPTY_MARKER)
            ],
        },
        "files": [
            {
                "path": report.path,
                "lines": len(report.findings),
                "unclosed_fence": report.unclosed_fence,
            }
            for report in reports
        ],
        "findings": [
            {
                "path": path,
                "line": found.line,
                "heading": found.heading,
                "markers": [
                    {"kind": kind, "marker": word} for kind, word in found.markers
                ],
                "excerpts": list(found.excerpts),
            }
            for path, found in findings
        ],
    }


def _cell(text: str) -> str:
    return text.replace("|", "\\|")


def render_markdown(
    reports: list[FileReport], markers: tuple[tuple[str, str], ...]
) -> str:
    total = sum(len(report.findings) for report in reports)
    out = [
        "# open-reasons",
        "",
        f"読んだファイル{len(reports)}件 / 理由が抜けているか推測のままの行{total}件",
        "",
        "## 目印ごとの行",
        "",
        "1行に目印が2つあれば両方に数えるので、足すと行の件数より多くなることがある",
        "",
        "| 種類 | 目印 | 行 |",
        "|---|---|---|",
    ]
    for marker in (*markers, EMPTY_MARKER):
        count = sum(
            marker in found.markers for report in reports for found in report.findings
        )
        out.append(f"| {KIND_LABELS[marker[0]]} | {_cell(marker[1])} | {count} |")
    for report in reports:
        if not report.findings:
            continue
        out += ["", f"## {report.path}（{len(report.findings)}件）", ""]
        for found in report.findings:
            names = " / ".join(
                f"{KIND_LABELS[kind]}「{word}」" for kind, word in found.markers
            )
            where = f"（見出し {found.heading}）" if found.heading else ""
            out.append(f"- {found.line}行目 {names}{where}")
            out += [f"  - {excerpt}" for excerpt in found.excerpts]
    empty = [report.path for report in reports if not report.findings]
    out += ["", f"## 読んで0件だったファイル（{len(empty)}件）", ""]
    out += [f"- {path}" for path in empty] or ["なし"]
    unclosed = [report for report in reports if report.unclosed_fence is not None]
    if unclosed:
        out += ["", "## 閉じていないコードブロックの後ろを読んでいないファイル", ""]
        out += [
            f"- {report.path} {report.unclosed_fence}行目から" for report in unclosed
        ]
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument(
        "paths",
        nargs="+",
        metavar="PATH",
        help="読む Markdown のファイルかディレクトリ（- で標準入力）",
    )
    parser.add_argument("--json", action="store_true", help="JSON で出す")
    parser.add_argument(
        "--marker",
        action="append",
        default=[],
        metavar="WORD",
        help="拾う目印の語を足す。何度でも付けられる",
    )
    parser.add_argument(
        "--no-default-markers",
        action="store_true",
        help="既定の目印の語を使わない（空の欄は拾う）",
    )
    args = parser.parse_args(argv)
    if not all(word.strip() for word in args.marker):
        parser.error("--marker に空の語は渡せない")
    defaults = () if args.no_default_markers else DEFAULT_MARKERS
    known = {word for _, word in defaults}
    markers = defaults + tuple(
        (CUSTOM, word) for word in dict.fromkeys(args.marker) if word not in known
    )
    files, errors = aic.expand(args.paths)
    errors += [
        f"読む Markdown が無い: {given}"
        for given in args.paths
        if Path(given).is_dir() and not aic.expand([given])[0]
    ]
    reports: list[FileReport] = []
    for name, path in files:
        try:
            reports.append(analyze(aic.read_input(path), name, markers))
        except (OSError, UnicodeDecodeError) as error:
            errors.append(f"読めない: {name}: {error}")
    if errors:
        for error in errors:
            print(f"open-reasons: {error}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(to_json(reports, markers), ensure_ascii=False, indent=2))
    else:
        sys.stdout.write(render_markdown(reports, markers))
    return 0


if __name__ == "__main__":
    sys.exit(main())
