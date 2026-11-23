#!/usr/bin/env python3
"""判断の記録から、前提 / 根拠 / 再判断の条件 / 結果が残る割合と、過去の判断を参照する割合を数える。

Usage:
    python3 decision_log_check.py decisions/
    python3 decision_log_check.py d-001.md log.md
    python3 decision_log_check.py --json decisions/
    python3 decision_log_check.py --report-only decisions/
    pbpaste | python3 decision_log_check.py -

ID（D-012 など）か日付で始まる見出しが1つのファイルに2つ以上あれば、その見出しごとに判断を分け、
そうでなければファイルの全体を1つの判断として読む。
欄は、欄の名前の見出しか「欄名 — 中身」の行で読み、中身が空 / 未定 / TBD / - なら無しとする。
参照は、入力の中で定義された ID と、入力の中のファイルへの相対リンクで判定し、
より前の日付の判断への参照だけを再利用に数える。
LLM は使わない。
終了コードは、欠けが無ければ0、どれかの判断に欠けがあれば1（--report-only なら0）、
パスが無いか読めないか、同じ ID を2つの判断が持てば2。
Python 3.9以降の標準ライブラリだけで動く。
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from urllib.parse import unquote

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "action-item-check"))

import action_item_check as aic

dbc = aic.dbc

PREMISE = "premise"
RATIONALE = "rationale"
REVISIT = "revisit_condition"
OUTCOME = "outcome"
KINDS = (PREMISE, RATIONALE, REVISIT, OUTCOME)
COMPLETE_KINDS = (PREMISE, RATIONALE, OUTCOME)
LABELS = {
    PREMISE: "前提",
    RATIONALE: "根拠",
    REVISIT: "再判断の条件",
    OUTCOME: "結果",
}
DATE = "date"
ID = "id"
FIELD_NAMES: dict[str, tuple[str, ...]] = {
    PREMISE: (
        "前提",
        "前提条件",
        "仮定",
        "premise",
        "premises",
        "assumption",
        "assumptions",
    ),
    RATIONALE: (
        "根拠",
        "理由",
        "判断の根拠",
        "決めた理由",
        "rationale",
        "reason",
        "reasons",
        "why",
    ),
    REVISIT: (
        "再判断の条件",
        "見直す条件",
        "見直しの条件",
        "再検討の条件",
        "revisit",
        "revisit when",
    ),
    OUTCOME: ("結果", "outcome", "outcomes", "result", "results"),
    DATE: ("日付", "判断日", "決めた日", "決定日", "date"),
    ID: ("id",),
}
_KIND_OF = {
    name.casefold(): kind for kind, names in FIELD_NAMES.items() for name in names
}

ID_REF = "id"
LINK_REF = "link"

_ID = re.compile(r"(?<![A-Za-z0-9_-])[A-Z][A-Z0-9]*-[0-9]+(?![A-Za-z0-9_])")
_ID_START = re.compile(r"^[\[［(（]?([A-Z][A-Z0-9]*-[0-9]+)(?![A-Za-z0-9_])")
_DATE = re.compile(
    r"(?<![0-9])([0-9]{4})(?:[-/]([0-9]{1,2})[-/]([0-9]{1,2})|年([0-9]{1,2})月([0-9]{1,2})日)(?![0-9])"
)
_LIST_MARK = re.compile(r"^(?:[-*+]|\d{1,3}[.)])[ \t]+")
_BOLD = re.compile(r"^(\*\*|__)(?P<inner>.+?)\1")
_LABEL = re.compile(r"^(?P<label>.+?)[ \t]*(?:[—―:：][ \t]*(?P<value>.*))?$")
_PAREN = re.compile(r"[ \t]*[(（][^()（）]*[)）]$")
_LINK = re.compile(r"\[[^\]]*\]\((?P<dest>[^()\s]+)(?:[ \t]+(?:\"[^\"]*\"|'[^']*'))?\)")
_SLUG_DROP = re.compile(r"[^\w\- ]")
TITLE_WIDTH = 60


class InputError(ValueError):
    pass


@dataclass(frozen=True)
class Field:
    kind: str
    line: int
    present: bool
    text: str


@dataclass(frozen=True, eq=False)
class Decision:
    path: str
    key: Path | None
    base: Path
    start: int
    end: int
    title: str
    slug: str
    id: str | None
    decided: date | None
    fields: tuple[Field, ...]
    lines: tuple[str, ...]

    def present(self, kind: str) -> bool:
        return any(f.present for f in self.fields if f.kind == kind)

    def missing(self) -> list[str]:
        return [kind for kind in KINDS if not self.present(kind)]

    def complete(self) -> bool:
        return all(self.present(kind) for kind in COMPLETE_KINDS)

    def result_date(self) -> date | None:
        for found in self.fields:
            if found.kind == OUTCOME and found.present:
                when = first_date(found.text)
                if when is not None:
                    return when
        return None

    def days_to_result(self) -> int | None:
        result = self.result_date()
        if self.decided is None or result is None:
            return None
        return (result - self.decided).days

    def label(self) -> str:
        title = self.title
        if len(title) > TITLE_WIDTH:
            title = title[:TITLE_WIDTH] + "…"
        return f"{title}（{self.path} {self.start}行目）"


@dataclass(frozen=True)
class Reference:
    target: Decision
    via: str
    match: str
    line: int


def first_date(text: str) -> date | None:
    """年 / 月 / 日のそろった最初の日付を返す。暦に無い日は飛ばす"""
    for found in _DATE.finditer(text):
        parts = [int(part) for part in found.groups() if part is not None]
        try:
            return date(*parts)
        except ValueError:
            continue
    return None


def strip_marks(text: str) -> str:
    text = _LIST_MARK.sub("", text.strip())
    bold = _BOLD.match(text)
    if bold:
        text = bold.group("inner") + text[bold.end() :]
    return text.strip()


def field_of(text: str) -> tuple[str, str] | None:
    """行か見出しの文が欄なら、欄の種類と、区切りの後ろの中身を返す"""
    found = _LABEL.match(strip_marks(text))
    if found is None:
        return None
    name = " ".join(_PAREN.sub("", found.group("label")).split()).casefold()
    kind = _KIND_OF.get(name)
    if kind is None:
        return None
    return kind, (found.group("value") or "").strip()


def filled(lines: list[str]) -> bool:
    return any(strip_marks(line).casefold() not in aic._PLACEHOLDERS for line in lines)


def slug(text: str) -> str:
    return _SLUG_DROP.sub("", text.strip().lower()).replace(" ", "-")


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def collect_fields(lines: list[str], start: int, end: int) -> list[Field]:
    fields: list[Field] = []
    for index in range(start, end):
        line = lines[index]
        heading = dbc.parse_heading(line)
        if heading is not None:
            found = field_of(heading.text)
            if found is None:
                continue
            stop = index + 1
            while stop < end:
                following = dbc.parse_heading(lines[stop])
                if following is not None and following.level <= heading.level:
                    break
                stop += 1
            body = lines[index + 1 : stop]
            kind, value = found
            fields.append(
                Field(
                    kind,
                    index + 1,
                    filled([value, *body]),
                    "\n".join([heading.text, *body]),
                )
            )
            continue
        found = field_of(line)
        if found is None:
            continue
        stop = index + 1
        while stop < end:
            following = lines[stop]
            if following.strip() and (
                dbc.parse_heading(following) is not None
                or _indent(following) <= _indent(line)
            ):
                break
            stop += 1
        kind, value = found
        body = [value, *lines[index + 1 : stop]]
        fields.append(Field(kind, index + 1, filled(body), "\n".join(body)))
    return fields


def _starts_decision(text: str) -> bool:
    return bool(_ID_START.match(text) or _DATE.match(text))


def decision_spans(lines: list[str]) -> list[tuple[int, int, int | None]]:
    """判断ごとに、始まりの行 / 終わりの次の行 / 見出しの行（0始まり）を返す"""
    if not any(line.strip() for line in lines):
        return []
    headings = [
        (index, heading)
        for index, heading in enumerate(dbc.parse_heading(line) for line in lines)
        if heading is not None
    ]
    starts = []
    field_level = None
    for index, heading in headings:
        if field_level is not None and heading.level > field_level:
            continue
        field_level = heading.level if field_of(heading.text) is not None else None
        if _starts_decision(heading.text):
            starts.append((index, heading))
    if not starts:
        return [(0, len(lines), headings[0][0] if headings else None)]
    level = min(h.level for _, h in starts)
    tops = [i for i, h in starts if h.level == level]
    if len(tops) == 1:
        return [(0, len(lines), tops[0])]
    spans: list[tuple[int, int, int | None]] = []
    for start in tops:
        end = next(
            (
                i
                for i, h in headings
                if i > start and h.level <= level and field_of(h.text) is None
            ),
            len(lines),
        )
        spans.append((start, end, start))
    return spans


def analyze(text: str, path: str, key: Path | None, base: Path) -> list[Decision]:
    lines = [line.expandtabs(4) for line in dbc.mask(text.splitlines())]
    decisions: list[Decision] = []
    for start, end, head in decision_spans(lines):
        heading = dbc.parse_heading(lines[head]) if head is not None else None
        title = heading.text if heading is not None else Path(path).stem
        fields = collect_fields(lines, start, end)
        ident = _ID_START.match(title) if heading is not None else None
        decision_id = ident.group(1) if ident else None
        if decision_id is None:
            for found in fields:
                if found.kind == ID:
                    match = _ID.search(found.text)
                    if match:
                        decision_id = match.group(0)
                        break
        decided = None
        for found in fields:
            if found.kind == DATE:
                decided = first_date(found.text)
                if decided is not None:
                    break
        if decided is None and heading is not None and _DATE.match(title):
            decided = first_date(title)
        decisions.append(
            Decision(
                path,
                key,
                base,
                (head if head is not None else start) + 1,
                end,
                title,
                slug(title),
                decision_id,
                decided,
                tuple(fields),
                tuple(lines[start:end]),
            )
        )
    return decisions


def index_ids(decisions: list[Decision]) -> dict[str, Decision]:
    by_id: dict[str, Decision] = {}
    errors: list[str] = []
    for decision in decisions:
        if decision.id is None:
            continue
        other = by_id.get(decision.id)
        if other is not None:
            errors.append(
                f"ID「{decision.id}」が2つの判断にある: "
                f"{other.path} {other.start}行目 / {decision.path} {decision.start}行目"
            )
            continue
        by_id[decision.id] = decision
    if errors:
        raise InputError("\n".join(errors))
    return by_id


def resolve_link(
    dest: str, source: Decision, by_file: dict[Path | None, list[Decision]]
) -> Decision | None:
    path, _, fragment = dest.partition("#")
    key = (source.base / unquote(path)).resolve() if path else source.key
    candidates = by_file.get(key, [])
    if fragment:
        wanted = unquote(fragment).lower()
        for candidate in candidates:
            if candidate.slug == wanted:
                return candidate
    return candidates[0] if len(candidates) == 1 else None


def find_references(
    source: Decision,
    by_id: dict[str, Decision],
    by_file: dict[Path | None, list[Decision]],
) -> list[Reference]:
    found: list[Reference] = []
    seen: set[Decision] = set()

    def add(target: Decision | None, via: str, match: str, line: int) -> None:
        if target is None or target is source or target in seen:
            return
        seen.add(target)
        found.append(Reference(target, via, match, line))

    for offset, line in enumerate(source.lines):
        hits = [
            (match.start(), by_id.get(match.group(0)), ID_REF, match.group(0))
            for match in _ID.finditer(line)
        ]
        hits += [
            (
                match.start(),
                resolve_link(match.group("dest"), source, by_file),
                LINK_REF,
                match.group("dest"),
            )
            for match in _LINK.finditer(line)
        ]
        for _, target, via, text in sorted(hits, key=lambda hit: hit[0]):
            add(target, via, text, source.start + offset)
    return found


def counted(source: Decision, target: Decision) -> bool:
    if source.decided is None or target.decided is None:
        return False
    return target.decided < source.decided


@dataclass(frozen=True)
class Report:
    files: int
    decisions: tuple[Decision, ...]
    references: dict[Decision, tuple[Reference, ...]]

    def eligible(self, decision: Decision) -> bool:
        if decision.decided is None:
            return False
        return any(
            other.decided is not None and other.decided < decision.decided
            for other in self.decisions
        )

    def reuses(self, decision: Decision) -> bool:
        return any(counted(decision, r.target) for r in self.references[decision])

    def referenced_by(self, target: Decision) -> list[Decision]:
        return [
            source
            for source in self.decisions
            if any(
                r.target is target and counted(source, target)
                for r in self.references[source]
            )
        ]

    def unreferenced(self) -> list[Decision]:
        return [
            decision
            for decision in self.decisions
            if decision.decided is not None and not self.referenced_by(decision)
        ]

    def undated(self) -> list[Decision]:
        return [decision for decision in self.decisions if decision.decided is None]

    def lags(self) -> tuple[list[int], int]:
        days = [d.days_to_result() for d in self.decisions]
        known = [day for day in days if day is not None]
        return [day for day in known if day >= 0], sum(1 for day in known if day < 0)


def build_report(files: list[tuple[str, Path | None, Path, str]]) -> Report:
    decisions: list[Decision] = []
    by_file: dict[Path | None, list[Decision]] = {}
    for path, key, base, text in files:
        found = analyze(text, path, key, base)
        decisions.extend(found)
        by_file.setdefault(key, []).extend(found)
    by_id = index_ids(decisions)
    references = {
        decision: tuple(find_references(decision, by_id, by_file))
        for decision in decisions
    }
    return Report(len(files), tuple(decisions), references)


def _rate(count: int, total: int) -> float | None:
    return round(count / total, 4) if total else None


def _median(days: list[int]) -> float | int | None:
    if not days:
        return None
    middle = statistics.median(days)
    return int(middle) if float(middle).is_integer() else middle


def summarize(report: Report) -> dict:
    decisions = report.decisions
    total = len(decisions)
    eligible = [d for d in decisions if report.eligible(d)]
    reusing = [d for d in eligible if report.reuses(d)]
    lags, before = report.lags()
    fields = {}
    for kind in KINDS:
        count = sum(1 for d in decisions if d.present(kind))
        fields[kind] = {"present": count, "rate": _rate(count, total)}
    complete = sum(1 for d in decisions if d.complete())
    return {
        "files": report.files,
        "decisions": total,
        "fields": fields,
        "complete": {"present": complete, "rate": _rate(complete, total)},
        "reuse": {
            "reusing": len(reusing),
            "eligible": len(eligible),
            "rate": _rate(len(reusing), len(eligible)),
        },
        "unreferenced": len(report.unreferenced()),
        "undated": len(report.undated()),
        "days_to_result": {
            "count": len(lags),
            "median": _median(lags),
            "before_decision": before,
        },
    }


def _where(decision: Decision) -> dict:
    return {
        "path": decision.path,
        "line": decision.start,
        "id": decision.id,
        "title": decision.title,
    }


def _iso(when: date | None) -> str | None:
    return when.isoformat() if when is not None else None


def decision_json(report: Report, decision: Decision) -> dict:
    fields = {}
    for kind in KINDS:
        found = [f for f in decision.fields if f.kind == kind]
        shown = next((f for f in found if f.present), found[0] if found else None)
        fields[kind] = {
            "present": decision.present(kind),
            "line": shown.line if shown is not None else None,
        }
    return {
        **_where(decision),
        "end_line": decision.end,
        "date": _iso(decision.decided),
        "fields": fields,
        "missing": decision.missing(),
        "complete": decision.complete(),
        "result_date": _iso(decision.result_date()),
        "days_to_result": decision.days_to_result(),
        "eligible": report.eligible(decision),
        "reuses": report.reuses(decision),
        "references": [
            {
                **_where(r.target),
                "via": r.via,
                "match": r.match,
                "from_line": r.line,
                "counted": counted(decision, r.target),
            }
            for r in report.references[decision]
        ],
        "referenced_by": [_where(d) for d in report.referenced_by(decision)],
    }


def to_json(report: Report) -> dict:
    return {
        "summary": summarize(report),
        "decisions": [decision_json(report, d) for d in report.decisions],
        "unreferenced": [_where(d) for d in report.unreferenced()],
        "undated": [_where(d) for d in report.undated()],
    }


def _ratio(count: int, total: int) -> str:
    return (
        f"{count}/{total}（{count / total:.0%}）" if total else f"{count}/{total}（-）"
    )


def render_markdown(report: Report) -> str:
    summary = summarize(report)
    total = summary["decisions"]
    lines = [
        "# decision-log-check",
        "",
        f"読んだファイル{summary['files']}件 / 判断{total}件",
        "",
        "## 記録率",
        "",
        "| 欄 | 埋まった判断 |",
        "|---|---|",
    ]
    for kind in COMPLETE_KINDS:
        lines.append(
            f"| {LABELS[kind]} | {_ratio(summary['fields'][kind]['present'], total)} |"
        )
    complete = " / ".join(LABELS[kind] for kind in COMPLETE_KINDS)
    lines.append(
        f"| {complete}の3つがそろう | {_ratio(summary['complete']['present'], total)} |"
    )
    lines.append(
        f"| {LABELS[REVISIT]} | {_ratio(summary['fields'][REVISIT]['present'], total)} |"
    )
    reuse = summary["reuse"]
    lines += [
        "",
        "## 再利用率",
        "",
        "過去の判断を参照した判断 / 参照できる過去の判断がある判断 "
        + _ratio(reuse["reusing"], reuse["eligible"]),
        f"日付の無い判断{summary['undated']}件（再利用率に数えない）",
    ]
    for heading, decisions in (
        ("参照されていない判断", report.unreferenced()),
        ("日付の無い判断", report.undated()),
    ):
        if decisions:
            lines += ["", f"### {heading}", ""]
            lines += [f"- {d.label()}" for d in decisions]
    days = summary["days_to_result"]
    lines += ["", "## 判断から結果までの日数", ""]
    if days["median"] is None:
        lines.append("判断と結果の日付がそろう判断が無い")
    else:
        lines.append(f"中央値{days['median']}日（{days['count']}件）")
    lines.append(
        f"結果の日付が判断の日付より前で数えない判断{days['before_decision']}件"
    )
    lacking = [d for d in report.decisions if d.missing()]
    if lacking:
        lines += ["", "## 欠けた判断", ""]
        for decision in lacking:
            lines.append(f"- {decision.label()}")
            lines.append(
                "  - 欠け " + " / ".join(LABELS[kind] for kind in decision.missing())
            )
    return "\n".join(lines) + "\n"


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
        "--report-only", action="store_true", help="欠けがあっても終了コード0を返す"
    )
    args = parser.parse_args(argv)
    files, errors = aic.expand(args.paths)
    texts: list[tuple[str, Path | None, Path, str]] = []
    for name, path in files:
        try:
            text = aic.read_input(path)
        except (OSError, UnicodeDecodeError) as error:
            errors.append(f"読めない: {name}: {error}")
            continue
        if path is None:
            texts.append((name, None, Path.cwd(), text))
        else:
            resolved = path.resolve()
            texts.append((name, resolved, resolved.parent, text))
    report = None
    if not errors:
        try:
            report = build_report(texts)
        except InputError as error:
            errors.extend(str(error).splitlines())
    if report is None:
        for error in errors:
            print(f"decision-log-check: {error}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(to_json(report), ensure_ascii=False, indent=2))
    else:
        sys.stdout.write(render_markdown(report))
    if args.report_only:
        return 0
    return 1 if any(d.missing() for d in report.decisions) else 0


if __name__ == "__main__":
    sys.exit(main())
