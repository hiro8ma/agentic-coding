#!/usr/bin/env python3
"""Claude Code と Codex のセッションのログから、人が繰り返し打った依頼のうち、スキルが使われなかったものを数える。

Usage:
    python3 repeat_scan.py
    python3 repeat_scan.py --claude ~/.claude/projects --codex ~/.codex/sessions --json

人が打った依頼だけを拾い、文字の bigram の Jaccard で近い依頼をまとめる。
--min-count 回以上で、2つ以上のセッションに出て、スキルが1回も使われなかったまとまりを候補にする。
LLM は使わず、同じログには毎回同じ答えを返す。
終了コードは、候補が無ければ0、あれば1、入力の誤りか数えられるログが無ければ2。
Python 3.9以降の標準ライブラリだけで動く。圧縮した Codex のログ（.jsonl.zst）は Python 3.14以降でだけ読む。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

try:
    from compression import zstd as _zstd
except ImportError:
    _zstd = None

NAME = "repeat-scan"
EXIT_NONE = 0
EXIT_FOUND = 1
EXIT_ERROR = 2
CLAUDE = "claude"
CODEX = "codex"
SOURCES = (CLAUDE, CODEX)
LABELS = {CLAUDE: "Claude Code", CODEX: "Codex"}
DEFAULT_ROOTS = {CLAUDE: "~/.claude/projects", CODEX: "~/.codex/sessions"}
DEFAULT_THRESHOLD = 0.4
DEFAULT_MIN_COUNT = 3
DEFAULT_MIN_CHARS = 4
DEFAULT_MAX_CHARS = 60
MIN_SESSIONS = 2
MAX_LISTED = 10

RULES = {
    "duplicate": "同じレコードを2回読んだ（uuid か時刻と本文が同じ）",
    "tool_result": "content が tool_result のブロック",
    "meta": "isMeta が true",
    "compact_summary": "isCompactSummary が true",
    "sidechain": "isSidechain が true",
    "transcript_only": "isVisibleInTranscriptOnly が true",
    "non_human_origin": "origin.kind が human 以外",
    "scheduled": "scheduledTaskId か wakeupSource がある",
    "tagged": "タグで始まる本文（<system-reminder> など）",
    "interrupted": "中断の印（[Request interrupted by user）",
    "skill_fragment": "<skill> の注入（直前の依頼にスキルの印を付けた）",
    "no_text": "文字が無い（画像だけなど）",
    "short": "正規化した後の文字が --min-chars 未満",
}

SKILL_TOOL = "skill_tool"
SLASH_COMMAND = "slash_command"
SKILL_FRAGMENT = "skill_fragment"
SKILL_MD_READ = "skill_md_read"

TAG_START = re.compile(r"<([A-Za-z][\w.:-]*)(?=[\s>/])")
COMMAND_LEAD = ("<command-name>", "<command-message>")
COMMAND_NAME = re.compile(r"<command-name>\s*([^<]*?)\s*</command-name>")
COMMAND_ARGS = re.compile(r"<command-args>(.*?)</command-args>", re.DOTALL)
INTERRUPTED = "[Request interrupted by user"

# openai/codex の CONTEXTUAL_USER_FRAGMENT_MATCHERS に合わせる。始まりと終わりの両方が合えば注入とみなす
CODEX_MARKERS = (
    ("AGENTS.md", "# AGENTS.md instructions", "</INSTRUCTIONS>"),
    ("user_instructions", "<user_instructions>", "</user_instructions>"),
    ("environment_context", "<environment_context>", "</environment_context>"),
    (
        "agent_message_board_notification",
        "<agent_message_board_notification>",
        "</agent_message_board_notification>",
    ),
    ("user_shell_command", "<user_shell_command>", "</user_shell_command>"),
    ("turn_aborted", "<turn_aborted>", "</turn_aborted>"),
    ("subagent_notification", "<subagent_notification>", "</subagent_notification>"),
    ("codex_internal_context", "<codex_internal_context", "</codex_internal_context>"),
    ("goal_context", "<goal_context>", "</goal_context>"),
    ("recommended_plugins", "<recommended_plugins>", "</recommended_plugins>"),
    ("hook_prompt", "<hook_prompt", "</hook_prompt>"),
)
CODEX_WARNINGS = (
    "Warning: apply_patch was requested via ",
    "Warning: Your account was flagged for potentially high-risk cyber activity",
    "Warning: The maximum number of unified exec processes you can keep open is",
)
CODEX_SKILL = ("<skill>", "</skill>")
CODEX_SKILL_NAME = re.compile(r"<name>\s*(.*?)\s*</name>", re.DOTALL)
CODEX_REQUEST_BEGIN = "## My request for Codex:"
CODEX_EXCLUDED_SOURCES = frozenset({"exec", "mcp", "subagent", "internal"})
CODEX_HUMAN_THREAD_SOURCE = "user"
# Codex のデスクトップアプリが依頼の先頭に付ける札。公開のソースに無いので、ログで見た形に合わせる
IN_APP_BROWSER = re.compile(
    r"\s*<in-app-browser-context[\s>].*?</in-app-browser-context>", re.DOTALL
)
IN_APP_BROWSER_LABEL = "in_app_browser_context"
SKILL_MD = re.compile(r"([^\s\"'/\\]+)[/\\]+SKILL\.md(?![\w.])")

FENCE = re.compile(r"```.*?(?:```|\Z)", re.DOTALL)
INLINE_CODE = re.compile(r"`[^`\n]*`")
URL = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://\S+")
PATH = re.compile(r"(?:[A-Za-z]:)?[\w.~+@-]*(?:[/\\]+[\w.~+@-]+)+[/\\]?", re.ASCII)
DIGITS = re.compile(r"\d+")
NON_ASCII_SPACE = re.compile(r"(?<=[^\x00-\x7f]) | (?=[^\x00-\x7f])")


class ScanError(Exception):
    pass


@dataclass
class Request:
    source: str
    session: str
    timestamp: str
    order: tuple[int, int]
    text: str
    signals: set[str] = field(default_factory=set)
    skills: set[str] = field(default_factory=set)
    norm: str = ""

    def mark(self, signal: str, skill: str | None) -> None:
        self.signals.add(signal)
        if skill:
            self.skills.add(skill)


@dataclass
class SourceStats:
    roots: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    files: int = 0
    unknown_files: int = 0
    compressed_unreadable: int = 0
    unreadable_files: int = 0
    bad_lines: int = 0
    excluded: Counter = field(default_factory=Counter)
    sessions_by_source: Counter = field(default_factory=Counter)
    sessions_by_thread_source: Counter = field(default_factory=Counter)
    stripped: Counter = field(default_factory=Counter)


@dataclass
class Cluster:
    members: list[Request]

    @property
    def count(self) -> int:
        return len(self.members)

    @property
    def sessions(self) -> int:
        return len({(m.source, m.session) for m in self.members})

    @property
    def skill_used(self) -> int:
        return sum(1 for m in self.members if m.signals)


@dataclass
class Result:
    stats: dict[str, SourceStats]
    requests: list[Request]
    candidates: list[Cluster]
    skill_used_clusters: int
    single_session_clusters: int


class Scan:
    def __init__(self) -> None:
        self.stats = {source: SourceStats() for source in SOURCES}
        self.requests: list[Request] = []
        self.seen: dict[tuple, Request] = {}
        self.file_index = 0

    def add(self, key: tuple | None, request: Request) -> Request:
        """同じレコードを2回読んだら、最初に読んだ依頼を返す"""
        if key is not None and key in self.seen:
            self.stats[request.source].excluded["duplicate"] += 1
            return self.seen[key]
        if key is not None:
            self.seen[key] = request
        self.requests.append(request)
        return request


def one_line(text: str) -> str:
    return " ".join(text.split())


def truncate(text: str, limit: int) -> str:
    text = one_line(text)
    return text if len(text) <= limit else text[:limit] + "…"


def normalize(text: str) -> str:
    """URL / 数字 / コードのスパン / ファイルのパス / 記号を落とし、比べる文字だけを残す"""
    text = unicodedata.normalize("NFKC", text)
    text = FENCE.sub(" ", text)
    text = INLINE_CODE.sub(" ", text)
    text = URL.sub(" ", text)
    text = PATH.sub(" ", text)
    text = DIGITS.sub(" ", text)
    text = text.casefold()
    text = "".join(ch if ch.isalnum() else " " for ch in text)
    # 和文は空白で語を区切らないので、記号から生まれた空白を和文の文字の隣では詰める
    return NON_ASCII_SPACE.sub("", " ".join(text.split()))


def bigrams(norm: str) -> frozenset[str]:
    """空白で区切った語ごとに、隣り合う2文字の組を作る。1文字の語はその文字を使う"""
    grams = set()
    for word in norm.split():
        if len(word) < 2:
            grams.add(word)
        else:
            grams.update(word[i : i + 2] for i in range(len(word) - 1))
    return frozenset(grams)


def jaccard(a: frozenset[str], b: frozenset[str]) -> float:
    if not a and not b:
        return 1.0
    inter = len(a & b)
    return inter / (len(a) + len(b) - inter)


def has_marker(text: str, start: str, end: str) -> bool:
    head = text.lstrip()
    tail = text.rstrip()
    return (
        head[: len(start)].lower() == start.lower()
        and tail[len(tail) - len(end) :].lower() == end.lower()
    )


def starts_with_tag(text: str) -> bool:
    match = TAG_START.match(text.lstrip())
    return bool(match) and f"</{match.group(1)}>" in text


# Claude Code


def claude_text(content: object) -> tuple[str, bool]:
    if isinstance(content, str):
        return content, False
    if not isinstance(content, list):
        return "", False
    parts = []
    tool_result = False
    for block in content:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "tool_result":
            tool_result = True
        elif block.get("type") == "text" and isinstance(block.get("text"), str):
            parts.append(block["text"])
    return "\n".join(parts), tool_result


def slash_command(text: str) -> str | None:
    head = text.lstrip()
    if not head.startswith(COMMAND_LEAD):
        return None
    name = COMMAND_NAME.search(head)
    if not name or not name.group(1):
        return None
    command = name.group(1) if name.group(1).startswith("/") else "/" + name.group(1)
    args = COMMAND_ARGS.search(head)
    return f"{command} {args.group(1).strip()}".strip() if args else command


def claude_exclusion(record: dict, tool_result: bool) -> str | None:
    if tool_result:
        return "tool_result"
    for key, rule in (
        ("isMeta", "meta"),
        ("isCompactSummary", "compact_summary"),
        ("isSidechain", "sidechain"),
        ("isVisibleInTranscriptOnly", "transcript_only"),
    ):
        if record.get(key) is True:
            return rule
    origin = record.get("origin")
    if isinstance(origin, dict) and origin.get("kind", "human") != "human":
        return "non_human_origin"
    if (
        record.get("scheduledTaskId") is not None
        or record.get("wakeupSource") is not None
    ):
        return "scheduled"
    return None


def claude_user(scan: Scan, path: Path, lineno: int, record: dict) -> Request | None:
    stats = scan.stats[CLAUDE]
    message = record.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    text, tool_result = claude_text(content)
    rule = claude_exclusion(record, tool_result)
    if rule:
        stats.excluded[rule] += 1
        return None
    command = slash_command(text)
    if command is None:
        if starts_with_tag(text):
            stats.excluded["tagged"] += 1
            return None
        if text.lstrip().startswith(INTERRUPTED):
            stats.excluded["interrupted"] += 1
            return None
        if not text.strip():
            stats.excluded["no_text"] += 1
            return None
    timestamp = (
        record.get("timestamp") if isinstance(record.get("timestamp"), str) else ""
    )
    session = record.get("sessionId")
    request = Request(
        source=CLAUDE,
        session=session if isinstance(session, str) and session else path.stem,
        timestamp=timestamp,
        order=(scan.file_index, lineno),
        text=command if command is not None else text,
    )
    uuid = record.get("uuid")
    key = (
        (CLAUDE, uuid) if isinstance(uuid, str) and uuid else (CLAUDE, timestamp, text)
    )
    request = scan.add(key, request)
    if command is not None:
        request.mark(SLASH_COMMAND, command.split()[0])
    return request


def claude_skill_uses(record: dict) -> list[str]:
    message = record.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, list):
        return []
    names = []
    for block in content:
        if (
            isinstance(block, dict)
            and block.get("type") == "tool_use"
            and block.get("name") == "Skill"
        ):
            skill_input = block.get("input")
            skill = skill_input.get("skill") if isinstance(skill_input, dict) else None
            names.append(skill if isinstance(skill, str) else "")
    return names


def scan_claude(scan: Scan, path: Path, records: list[tuple[int, object]]) -> int:
    recognized = 0
    current: Request | None = None
    for lineno, record in records:
        if not isinstance(record, dict) or not isinstance(record.get("type"), str):
            continue
        recognized += 1
        kind = record["type"]
        if kind == "user":
            request = claude_user(scan, path, lineno, record)
            if request is not None:
                current = request
        elif kind == "assistant" and record.get("isSidechain") is not True:
            for skill in claude_skill_uses(record):
                if current is not None:
                    current.mark(SKILL_TOOL, skill)
    return recognized


# Codex


def codex_injection(text: str) -> str | None:
    for label, start, end in CODEX_MARKERS:
        if has_marker(text, start, end):
            return label
    stripped = text.strip()
    if stripped.startswith("<external_"):
        key, _, rest = stripped[len("<external_") :].partition(">")
        if rest.endswith(f"</external_{key}>"):
            return "external_context"
    for prefix in CODEX_WARNINGS:
        if stripped.startswith(prefix):
            return "warning"
    return None


def is_media_label(text: str) -> bool:
    stripped = text.strip()
    if stripped in ("<image>", "</image>"):
        return True
    return (
        stripped.startswith("<image name=")
        and stripped.endswith(">")
        and "\n" not in stripped
    )


def codex_texts(content: object) -> list[str]:
    if not isinstance(content, list):
        return []
    texts = []
    for block in content:
        if (
            isinstance(block, dict)
            and block.get("type") == "input_text"
            and isinstance(block.get("text"), str)
            and not is_media_label(block["text"])
        ):
            texts.append(block["text"])
    return texts


def codex_source_label(source: object) -> str:
    if source is None:
        return "none"
    if isinstance(source, str):
        return source
    if isinstance(source, dict) and len(source) == 1:
        return str(next(iter(source)))
    return "other"


def codex_thread_source_label(thread_source: object) -> str:
    if thread_source is None:
        return "none"
    if isinstance(thread_source, str) and thread_source:
        return thread_source
    return "other"


def strip_browser_context(texts: list[str]) -> tuple[list[str], bool]:
    kept = []
    stripped = False
    for text in texts:
        match = IN_APP_BROWSER.match(text)
        if match:
            stripped = True
            text = text[match.end() :]
        kept.append(text)
    return kept, stripped


def codex_skill_reads(payload: dict) -> list[str]:
    kind = payload.get("type")
    if kind == "function_call" and payload.get("name") != "apply_patch":
        blob = payload.get("arguments")
    elif kind == "local_shell_call":
        blob = json.dumps(payload.get("action"), ensure_ascii=False)
    else:
        return []
    if not isinstance(blob, str):
        return []
    return [match.group(1) for match in SKILL_MD.finditer(blob)]


def scan_codex(scan: Scan, path: Path, records: list[tuple[int, object]]) -> int:
    stats = scan.stats[CODEX]
    recognized = 0
    session = path.name.split(".jsonl")[0]
    source_seen = False
    excluded_session = False
    current: Request | None = None
    for lineno, record in records:
        if (
            not isinstance(record, dict)
            or not isinstance(record.get("type"), str)
            or not isinstance(record.get("payload"), dict)
        ):
            continue
        recognized += 1
        kind = record["type"]
        payload = record["payload"]
        if kind == "session_meta" and not source_seen:
            source_seen = True
            if isinstance(payload.get("id"), str) and payload["id"]:
                session = payload["id"]
            label = codex_source_label(payload.get("source"))
            stats.sessions_by_source[label] += 1
            thread_source = payload.get("thread_source")
            stats.sessions_by_thread_source[
                codex_thread_source_label(thread_source)
            ] += 1
            excluded_session = label in CODEX_EXCLUDED_SOURCES or thread_source not in (
                None,
                CODEX_HUMAN_THREAD_SOURCE,
            )
            continue
        if excluded_session or kind != "response_item":
            continue
        if payload.get("type") == "message" and payload.get("role") == "user":
            texts, stripped = strip_browser_context(codex_texts(payload.get("content")))
            skills = [t for t in texts if has_marker(t, *CODEX_SKILL)]
            if skills:
                stats.excluded["skill_fragment"] += 1
                if current is not None:
                    for fragment in skills:
                        name = CODEX_SKILL_NAME.search(fragment)
                        current.mark(SKILL_FRAGMENT, name.group(1) if name else "")
                continue
            injected = next(
                (label for t in texts if (label := codex_injection(t))), None
            )
            if injected:
                stats.excluded[f"injected:{injected}"] += 1
                continue
            text = "\n".join(texts)
            if CODEX_REQUEST_BEGIN in text:
                text = text.split(CODEX_REQUEST_BEGIN, 1)[1]
            if not text.strip():
                rule = f"injected:{IN_APP_BROWSER_LABEL}" if stripped else "no_text"
                stats.excluded[rule] += 1
                continue
            timestamp = (
                record.get("timestamp")
                if isinstance(record.get("timestamp"), str)
                else ""
            )
            request = Request(
                source=CODEX,
                session=session,
                timestamp=timestamp,
                order=(scan.file_index, lineno),
                text=text.strip(),
            )
            key = (CODEX, timestamp, request.text) if timestamp else None
            current = scan.add(key, request)
            if stripped and current is request:
                stats.stripped[IN_APP_BROWSER_LABEL] += 1
        elif current is not None:
            for skill in codex_skill_reads(payload):
                current.mark(SKILL_MD_READ, skill)
    if not source_seen:
        stats.sessions_by_source["none"] += 1
        stats.sessions_by_thread_source["none"] += 1
    return recognized


# 読む


def open_log(path: Path):
    if path.name.endswith(".zst"):
        return _zstd.open(path, "rt", encoding="utf-8", errors="replace")
    return open(path, encoding="utf-8", errors="replace")


def read_records(path: Path, stats: SourceStats) -> list[tuple[int, object]] | None:
    if path.name.endswith(".zst") and _zstd is None:
        stats.compressed_unreadable += 1
        return None
    records = []
    try:
        with open_log(path) as handle:
            for lineno, line in enumerate(handle, 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    records.append((lineno, json.loads(line)))
                except ValueError:
                    stats.bad_lines += 1
    except Exception:  # noqa: BLE001
        # 壊れた圧縮のファイルは zstd の独自の例外を出すので、型で分けずに読めないファイルに数える
        stats.unreadable_files += 1
        return None
    return records


def log_files(source: str, root: Path) -> list[Path]:
    if source == CLAUDE:
        return sorted(p for p in root.rglob("*.jsonl") if p.is_file())
    plain = {p for p in root.rglob("rollout-*.jsonl") if p.is_file()}
    packed = {
        p
        for p in root.rglob("rollout-*.jsonl.zst")
        if p.is_file() and p.with_name(p.name[: -len(".zst")]) not in plain
    }
    return sorted(plain | packed)


def scan_roots(roots: dict[str, list[tuple[str, bool]]]) -> Scan:
    """roots は道具ごとの（書いたとおりのパス, 既定の場所か）の並び"""
    scan = Scan()
    for source in SOURCES:
        stats = scan.stats[source]
        for shown, default in roots[source]:
            stats.roots.append(shown)
            root = Path(os.path.expanduser(shown))
            if not root.is_dir():
                if default:
                    stats.notes.append(f"既定の場所 {shown} が無いので読まなかった")
                    continue
                raise ScanError(f"--{source} のディレクトリが無い（{shown}）")
            files = log_files(source, root)
            if not files and not default:
                raise ScanError(f"--{source} の場所にログのファイルが無い（{shown}）")
            for path in files:
                scan.file_index += 1
                stats.files += 1
                records = read_records(path, stats)
                if records is None:
                    continue
                reader = scan_claude if source == CLAUDE else scan_codex
                if reader(scan, path, records) == 0:
                    stats.unknown_files += 1
    return scan


# 数える


def chronological(request: Request) -> tuple:
    return (request.timestamp, request.source, request.order)


def cluster(requests: list[Request], threshold: float) -> list[Cluster]:
    """最初に出た依頼を代表にし、代表との近さが閾値以上なら同じまとまりに入れる"""
    groups: dict[str, list[Request]] = {}
    for request in sorted(requests, key=chronological):
        groups.setdefault(request.norm, []).append(request)
    reps: list[frozenset[str]] = []
    clusters: list[Cluster] = []
    index: dict[str, list[int]] = {}
    for norm, members in groups.items():
        grams = bigrams(norm)
        overlap: Counter = Counter()
        for gram in grams:
            for position in index.get(gram, ()):
                overlap[position] += 1
        best, best_score = -1, -1.0
        for position, inter in sorted(overlap.items()):
            score = inter / (len(grams) + len(reps[position]) - inter)
            if score >= threshold and score > best_score:
                best, best_score = position, score
        if best < 0:
            reps.append(grams)
            clusters.append(Cluster(list(members)))
            for gram in grams:
                index.setdefault(gram, []).append(len(clusters) - 1)
        else:
            clusters[best].members.extend(members)
    for group in clusters:
        group.members.sort(key=chronological)
    return clusters


def analyze(scan: Scan, threshold: float, min_count: int, min_chars: int) -> Result:
    kept = []
    for request in scan.requests:
        request.norm = normalize(request.text)
        if len(request.norm.replace(" ", "")) < min_chars:
            scan.stats[request.source].excluded["short"] += 1
            continue
        kept.append(request)
    candidates = []
    skill_used = 0
    single = 0
    for group in cluster(kept, threshold):
        if group.count < min_count:
            continue
        if group.sessions < MIN_SESSIONS:
            single += 1
        elif group.skill_used:
            skill_used += 1
        else:
            candidates.append(group)
    candidates.sort(key=lambda c: (-c.count, -c.sessions, c.members[0].timestamp))
    return Result(scan.stats, kept, candidates, skill_used, single)


# 出す


def cell(text: str) -> str:
    return text.replace("|", "\\|")


def by_source(members: list[Request]) -> Counter:
    return Counter(m.source for m in members)


def source_counts(counter: Counter) -> str:
    return " / ".join(f"{LABELS[s]} {counter[s]}" for s in SOURCES if counter[s])


def rule_label(rule: str) -> str:
    if rule.startswith("injected:"):
        return f"注入された文脈（{rule.split(':', 1)[1]}）"
    return RULES.get(rule, rule)


def rule_order(rule: str) -> tuple[int, str]:
    order = list(RULES)
    return (order.index(rule), "") if rule in RULES else (len(order), rule)


def excluded_rows(stats: dict[str, SourceStats]) -> list[tuple[str, str, int]]:
    rows = []
    for source in SOURCES:
        for rule in sorted(stats[source].excluded, key=rule_order):
            rows.append((source, rule, stats[source].excluded[rule]))
    return rows


def requests_of(result: Result, source: str) -> list[Request]:
    return [r for r in result.requests if r.source == source]


def breakdown(counter: Counter) -> str:
    return " / ".join(f"{label} {count}" for label, count in sorted(counter.items()))


def report_text(result: Result, args: argparse.Namespace) -> str:
    stats = result.stats
    lines = [
        f"# {NAME}",
        "",
        "| 道具 | 場所 | ファイル | 形の分からないファイル | 読めない圧縮のファイル | 読めないファイル | 数えた依頼 | スキルが使われた依頼 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for source in SOURCES:
        s = stats[source]
        mine = requests_of(result, source)
        lines.append(
            f"| {LABELS[source]} | {cell(' / '.join(s.roots)) or 'なし'} | {s.files}"
            f" | {s.unknown_files} | {s.compressed_unreadable} | {s.unreadable_files}"
            f" | {len(mine)} | {sum(1 for r in mine if r.signals)} |"
        )
    notes = [note for source in SOURCES for note in stats[source].notes]
    codex = stats[CODEX]
    if codex.sessions_by_source:
        notes.append(
            f"Codex のセッションの source は {breakdown(codex.sessions_by_source)}"
            "（exec / mcp / subagent / internal のセッションの依頼は数えない）"
        )
        notes.append(
            f"Codex のセッションの thread_source は {breakdown(codex.sessions_by_thread_source)}"
            "（user と、thread_source の無いセッションの依頼だけを数える）"
        )
    if codex.stripped[IN_APP_BROWSER_LABEL]:
        notes.append(
            "先頭の in-app-browser-context の札を取り除いて数えた Codex の依頼は"
            f"{codex.stripped[IN_APP_BROWSER_LABEL]}件"
        )
    if notes:
        lines.append("")
        lines.extend(f"- {note}" for note in notes)
    lines.extend(
        [
            "",
            f"近い依頼は、文字の bigram の Jaccard {args.threshold}以上でまとめる",
            f"{args.min_count}回以上で、{MIN_SESSIONS}つ以上のセッションに出たまとまりのうち",
            f"- スキルが1回も使われなかったまとまり（候補）は{len(result.candidates)}件",
            f"- スキルが使われたまとまりは{result.skill_used_clusters}件",
            f"{args.min_count}回以上で、1つのセッションだけに出たまとまりは{result.single_session_clusters}件",
            "",
            "決まった規則で数え、依頼の意味は見ない",
        ]
    )
    rows = excluded_rows(stats)
    if rows:
        lines.extend(
            [
                "",
                "## 依頼から外したレコード",
                "",
                "| 道具 | 理由 | 件数 |",
                "|---|---|---|",
            ]
        )
        for source, rule, count in rows:
            lines.append(f"| {LABELS[source]} | {cell(rule_label(rule))} | {count} |")
    if not result.candidates:
        return "\n".join(lines)
    lines.extend(
        [
            "",
            "## 候補",
            "",
            "| # | 回数 | セッション | 道具 | 最初 | 最後 | 代表の文 |",
            "|---|---|---|---|---|---|---|",
        ]
    )
    for number, group in enumerate(result.candidates, 1):
        members = group.members
        lines.append(
            f"| {number} | {group.count} | {group.sessions} | {source_counts(by_source(members))}"
            f" | {members[0].timestamp[:10]} | {max(m.timestamp for m in members)[:10]}"
            f" | {cell(truncate(members[0].text, args.max_chars))} |"
        )
    lines.extend(["", "## 候補の依頼"])
    for number, group in enumerate(result.candidates, 1):
        lines.extend(["", f"### {number}", ""])
        for member in group.members[:MAX_LISTED]:
            lines.append(
                f"- {member.timestamp[:10]} {LABELS[member.source]} {member.session[:8]}"
                f" {truncate(member.text, args.max_chars)}"
            )
        if group.count > MAX_LISTED:
            lines.append(f"- ほか{group.count - MAX_LISTED}件")
    return "\n".join(lines)


def report_json(result: Result, args: argparse.Namespace) -> str:
    sources = {}
    for source in SOURCES:
        s = result.stats[source]
        mine = requests_of(result, source)
        sources[source] = {
            "roots": s.roots,
            "notes": s.notes,
            "files": s.files,
            "unknown_shape_files": s.unknown_files,
            "compressed_unreadable_files": s.compressed_unreadable,
            "unreadable_files": s.unreadable_files,
            "bad_lines": s.bad_lines,
            "requests": len(mine),
            "skill_used_requests": sum(1 for r in mine if r.signals),
            "excluded": dict(sorted(s.excluded.items())),
        }
        if source == CODEX:
            sources[source]["sessions_by_source"] = dict(
                sorted(s.sessions_by_source.items())
            )
            sources[source]["sessions_by_thread_source"] = dict(
                sorted(s.sessions_by_thread_source.items())
            )
            sources[source]["stripped"] = dict(sorted(s.stripped.items()))
    data = {
        "settings": {
            "threshold": args.threshold,
            "min_count": args.min_count,
            "min_sessions": MIN_SESSIONS,
            "min_chars": args.min_chars,
            "max_chars": args.max_chars,
        },
        "sources": sources,
        "summary": {
            "candidates": len(result.candidates),
            "skill_used_clusters": result.skill_used_clusters,
            "single_session_clusters": result.single_session_clusters,
        },
        "candidates": [
            {
                "count": group.count,
                "sessions": group.sessions,
                "by_source": dict(by_source(group.members)),
                "first": group.members[0].timestamp,
                "last": max(m.timestamp for m in group.members),
                "representative": truncate(group.members[0].text, args.max_chars),
                "members": [
                    {
                        "source": m.source,
                        "session": m.session,
                        "timestamp": m.timestamp,
                        "text": truncate(m.text, args.max_chars),
                    }
                    for m in group.members
                ],
            }
            for group in result.candidates
        ],
    }
    return json.dumps(data, ensure_ascii=False, indent=2)


# 引数


def unit_float(raw: str) -> float:
    try:
        value = float(raw)
    except ValueError:
        raise argparse.ArgumentTypeError(f"数でない（{raw}）") from None
    if not 0 < value <= 1:
        raise argparse.ArgumentTypeError(f"0より大きく1以下にする（{raw}）")
    return value


def int_at_least(minimum: int):
    def parse(raw: str) -> int:
        try:
            value = int(raw)
        except ValueError:
            raise argparse.ArgumentTypeError(f"整数でない（{raw}）") from None
        if value < minimum:
            raise argparse.ArgumentTypeError(f"{minimum}以上にする（{raw}）")
        return value

    return parse


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(__doc__ or "").splitlines()[0], allow_abbrev=False
    )
    parser.add_argument(
        "--claude",
        action="append",
        metavar="DIR",
        help=f"Claude Code のセッションのディレクトリ。何度でも付けられる（既定は {DEFAULT_ROOTS[CLAUDE]}）",
    )
    parser.add_argument(
        "--codex",
        action="append",
        metavar="DIR",
        help=f"Codex のセッションのディレクトリ。何度でも付けられる（既定は {DEFAULT_ROOTS[CODEX]}）",
    )
    parser.add_argument(
        "--threshold",
        type=unit_float,
        default=DEFAULT_THRESHOLD,
        help=f"同じ依頼とみなす文字の bigram の Jaccard の下限（既定 {DEFAULT_THRESHOLD}）",
    )
    parser.add_argument(
        "--min-count",
        type=int_at_least(2),
        default=DEFAULT_MIN_COUNT,
        help=f"候補にする回数の下限（既定 {DEFAULT_MIN_COUNT}）",
    )
    parser.add_argument(
        "--min-chars",
        type=int_at_least(1),
        default=DEFAULT_MIN_CHARS,
        help=f"正規化した後の文字がこれより少ない依頼を外す（既定 {DEFAULT_MIN_CHARS}）",
    )
    parser.add_argument(
        "--max-chars",
        type=int_at_least(1),
        default=DEFAULT_MAX_CHARS,
        help=f"出す文を切る長さ（既定 {DEFAULT_MAX_CHARS}）",
    )
    parser.add_argument("--json", action="store_true", help="JSON で出す")
    return parser


def roots_from(args: argparse.Namespace) -> dict[str, list[tuple[str, bool]]]:
    """--claude か --codex を1つでも付けたら、付けた場所だけを読む"""
    if args.claude is None and args.codex is None:
        return {source: [(DEFAULT_ROOTS[source], True)] for source in SOURCES}
    return {
        CLAUDE: [(root, False) for root in args.claude or []],
        CODEX: [(root, False) for root in args.codex or []],
    }


def check_readable(scan: Scan) -> None:
    stats = scan.stats
    if sum(s.files for s in stats.values()) == 0:
        raise ScanError("読むログのファイルが1件も無い")
    for source in SOURCES:
        s = stats[source]
        if (
            s.files
            and s.unknown_files + s.compressed_unreadable + s.unreadable_files
            == s.files
        ):
            raise ScanError(
                f"{LABELS[source]} のファイル{s.files}件をどれも読めなかった"
                f"（形の分からないファイル{s.unknown_files}件 / 読めない圧縮のファイル{s.compressed_unreadable}件"
                f" / 読めないファイル{s.unreadable_files}件）"
            )
    if not scan.requests:
        excluded = sum(sum(s.excluded.values()) for s in stats.values())
        raise ScanError(f"人の依頼を1件も拾えなかった（外したレコード{excluded}件）")


def run(args: argparse.Namespace) -> int:
    scan = scan_roots(roots_from(args))
    check_readable(scan)
    result = analyze(scan, args.threshold, args.min_count, args.min_chars)
    print(report_json(result, args) if args.json else report_text(result, args))
    return EXIT_FOUND if result.candidates else EXIT_NONE


def fail(reason: str) -> int:
    print(f"{NAME}: 数えられない\n- 理由: {reason}", file=sys.stderr)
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
    except ScanError as exc:
        return fail(str(exc))


if __name__ == "__main__":
    sys.exit(main())
