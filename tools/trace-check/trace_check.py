#!/usr/bin/env python3
"""編集したのに、最後の編集の後に検証のコマンドを流さずに終えたターンを数える。

Usage:
    python3 trace_check.py PATH [PATH ...] [--split-at YYYY-MM-DD] [--json]

Claude Code と Codex のセッションのログ（JSONL）を読み、人の依頼から次の依頼までを1つのターンにする。
編集の道具を1回以上呼んだターンのうち、最後の編集の後に検証のコマンドが1回も流れていないものを数える。
終了コードは、該当が無ければ0、あれば1、入力の誤りで数えられなければ2。
Python 3.9以降の標準ライブラリだけで動く。圧縮した Codex のログ（.jsonl.zst）は Python 3.14以降でだけ読む。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

try:
    from compression import zstd as _zstd
except ImportError:
    _zstd = None

NAME = "trace-check"
EXIT_OK = 0
EXIT_FOUND = 1
EXIT_ERROR = 2
MAX_LISTED = 20

DEFAULT_VERIFY_PATTERN = (
    r"\b(pytest"
    r"|go (test|vet)"
    r"|make (test|check|lint|all-ci|ci)"
    r"|(npm|pnpm|yarn|bun) (run )?test"
    r"|cargo (test|clippy)"
    r"|python3? -m (unittest|pytest)"
    r"|ruff check"
    r"|tsc"
    r"|golangci-lint)\b"
)

CLAUDE = "claude"
CODEX = "codex"
AGENT_LABELS = {CLAUDE: "Claude Code", CODEX: "Codex"}

CLAUDE_EDIT_TOOLS = frozenset({"Edit", "Write", "NotebookEdit", "MultiEdit"})
CLAUDE_SHELL_TOOLS = frozenset({"Bash"})
CLAUDE_FLAGS = (
    "isSidechain",
    "isMeta",
    "isCompactSummary",
    "isVisibleInTranscriptOnly",
)
CLAUDE_SLASH_COMMAND = re.compile(r"<command-(name|message)>")
CLAUDE_INTERRUPTED = "[Request interrupted by user"
LEADING_TAG = re.compile(r"<[A-Za-z][\w:-]*[\s/>]")

CODEX_RECORD_TYPES = frozenset(
    {"session_meta", "response_item", "event_msg", "turn_context", "compacted"}
)
CODEX_SHELL_TOOLS = frozenset(
    {"shell", "container.exec", "shell_command", "exec_command"}
)
CODEX_PATCH_TOOLS = frozenset({"apply_patch"})
# openai/codex の ContextualUserFragment と旧版の is_session_prefix が、依頼から除く user の文の始まり
CODEX_CONTEXT_PREFIXES = (
    "# agents.md instructions",
    "<user_instructions>",
    "<environment_context>",
    "<external_",
    "<agent_message_board_notification>",
    "<skill>",
    "<user_shell_command>",
    "<turn_aborted>",
    "<subagent_notification>",
    "<codex_internal_context",
    "<goal_context>",
    "<recommended_plugins>",
    "<hook_prompt",
    "warning: apply_patch was requested via ",
    "warning: the maximum number of unified exec processes",
    "warning: your account was flagged for potentially high-risk cyber activity",
)
WRAPPED_TAG = re.compile(r"<([A-Za-z][\w-]*)[^>]*>.*</\1>", re.DOTALL)
PATCH_IN_SHELL = re.compile(r"(?:^|&&\s*)(?:apply_patch|applypatch)\b")
SHELL_WRAPPERS = frozenset({"bash", "sh", "zsh"})
EXIT_CODE_PATTERNS = (
    re.compile(r"^Exit code: (-?\d+)", re.MULTILINE),
    re.compile(r"^Process exited with code (-?\d+)", re.MULTILINE),
)
# code mode の exec は JavaScript の文字列を受け、中から tools.<名前>(...) で道具を呼ぶ
CODE_MODE_TOOL = "exec"
NESTED_CALL = re.compile(r"\btools\s*\.\s*([A-Za-z_$][\w$]*)\s*\(")
CMD_KEY = re.compile(r"""["']?cmd["']?\s*:\s*""")
NESTED_EXIT_CODE = re.compile(r'"exit_code"\s*:\s*(-?\d+|null)')
# JavaScript の文字列に書いた patch は、改行が逆斜線と n の2文字のまま残る
PATCH_PATH = re.compile(
    r"\*\*\* (?:Add|Update|Delete) File: (.+?)(?=\\n|\\r|[\r\n\"'`]|$)"
)
JS_ESCAPES = {"n": "\n", "t": "\t", "r": "\r"}
PLAIN_SUFFIX = ".jsonl"
COMPRESSED_SUFFIX = ".jsonl.zst"
# 壊れた圧縮のファイルは ZstdError、途中で切れたファイルは EOFError を出す
READ_ERRORS = (OSError, EOFError, ValueError) + ((_zstd.ZstdError,) if _zstd else ())
# Codex の thread_source のうち、人が始めたスレッドとして数える値。None はキーの無い古い版
USER_THREAD_SOURCES = (None, "user")


class CheckError(Exception):
    pass


@dataclass
class Action:
    kind: str  # "edit" か "shell"
    tool: str
    command: str = ""
    call_id: str = ""
    background: bool = False
    paths: tuple[str, ...] = ()


@dataclass
class Turn:
    agent: str
    session: str
    time: datetime | None
    request: str
    actions: list[Action] = field(default_factory=list)
    aborted: bool = False
    uuid: str | None = None


@dataclass
class FileResult:
    path: Path
    kind: (
        str | None
    )  # CLAUDE / CODEX / None（形の分からないファイルか、読めない圧縮のファイル）
    subagent: bool = False
    compressed_unreadable: bool = False
    thread_source: str | None = None
    turns: list[Turn] = field(default_factory=list)
    results: dict[str, bool | None] = field(default_factory=dict)


@dataclass
class Judged:
    turn: Turn
    status: str  # no_edit / aborted / unverified / failed / unknown_result / passed
    last_edit_tool: str = ""


def parse_time(raw: object) -> datetime | None:
    if not isinstance(raw, str) or not raw:
        return None
    text = raw.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    # Python 3.9 の fromisoformat は小数の秒を3桁か6桁しか読まないので、6桁にそろえる
    match = re.match(r"^(.*T\d{2}:\d{2}:\d{2})(?:\.(\d+))?(.*)$", text)
    if match:
        head, frac, tail = match.groups()
        text = head + (("." + (frac + "000000")[:6]) if frac else "") + tail
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def is_compressed(path: Path) -> bool:
    return path.name.endswith(COMPRESSED_SUFFIX)


def log_stem(path: Path) -> str:
    for suffix in (COMPRESSED_SUFFIX, PLAIN_SUFFIX):
        if path.name.endswith(suffix):
            return path.name[: -len(suffix)]
    return path.stem


def open_log(path: Path):
    if is_compressed(path):
        return _zstd.open(path, "rt", encoding="utf-8", errors="replace")
    return path.open(encoding="utf-8", errors="replace")


def read_records(path: Path) -> list[dict]:
    records = []
    try:
        with open_log(path) as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                if isinstance(record, dict):
                    records.append(record)
    except READ_ERRORS:
        return []
    return records


def detect_kind(records: list[dict]) -> str | None:
    for record in records:
        kind = record.get("type")
        if kind in ("user", "assistant") and isinstance(record.get("message"), dict):
            return CLAUDE
        if kind in CODEX_RECORD_TYPES and "payload" in record:
            return CODEX
    return None


def as_text(value: object) -> str:
    """文字列か、text を持つブロックの配列を、1つの文にする"""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts = []
        for block in value:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and isinstance(block.get("text"), str):
                parts.append(block["text"])
        return "\n".join(parts)
    if isinstance(value, dict):
        for key in ("text", "content", "output"):
            if key in value:
                return as_text(value[key])
    return ""


# ---- Claude Code ----------------------------------------------------------


def claude_request_text(record: dict) -> str | None:
    """人が打った依頼なら本文を、そうでなければ None を返す"""
    if any(record.get(flag) is True for flag in CLAUDE_FLAGS):
        return None
    origin = record.get("origin")
    if isinstance(origin, dict) and origin.get("kind") != "human":
        return None
    if record.get("scheduledTaskId") or record.get("wakeupSource"):
        return None
    content = record["message"].get("content")
    if isinstance(content, list):
        if any(
            isinstance(block, dict) and block.get("type") == "tool_result"
            for block in content
        ):
            return None
    elif not isinstance(content, str):
        return None
    text = as_text(content).strip()
    if text.startswith(CLAUDE_INTERRUPTED):
        return None
    if LEADING_TAG.match(text) and not CLAUDE_SLASH_COMMAND.match(text):
        return None
    return text


def claude_is_interruption(record: dict) -> bool:
    return (
        as_text(record["message"].get("content")).strip().startswith(CLAUDE_INTERRUPTED)
    )


def parse_claude(path: Path, records: list[dict]) -> FileResult:
    result = FileResult(path, CLAUDE)
    current: Turn | None = None
    main_records = 0
    for record in records:
        kind = record.get("type")
        message = record.get("message")
        if kind not in ("user", "assistant") or not isinstance(message, dict):
            continue
        if record.get("isSidechain") is True:
            continue
        main_records += 1
        if kind == "user":
            content = message.get("content")
            if isinstance(content, list):
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "tool_result":
                        call_id = block.get("tool_use_id")
                        if isinstance(call_id, str):
                            result.results[call_id] = block.get("is_error") is not True
            if current is not None and claude_is_interruption(record):
                current.aborted = True
                continue
            text = claude_request_text(record)
            if text is None:
                continue
            session = record.get("sessionId")
            uuid = record.get("uuid")
            current = Turn(
                CLAUDE,
                session if isinstance(session, str) and session else log_stem(path),
                parse_time(record.get("timestamp")),
                text,
                uuid=uuid if isinstance(uuid, str) else None,
            )
            result.turns.append(current)
            continue
        if current is None:
            continue
        content = message.get("content")
        if not isinstance(content, list):
            continue
        for block in content:
            if not isinstance(block, dict) or block.get("type") != "tool_use":
                continue
            name = block.get("name")
            call_id = block.get("id") if isinstance(block.get("id"), str) else ""
            tool_input = (
                block.get("input") if isinstance(block.get("input"), dict) else {}
            )
            if name in CLAUDE_EDIT_TOOLS:
                path_value = tool_input.get(
                    "file_path", tool_input.get("notebook_path")
                )
                paths = (
                    (path_value,) if isinstance(path_value, str) and path_value else ()
                )
                current.actions.append(
                    Action("edit", name, call_id=call_id, paths=paths)
                )
            elif name in CLAUDE_SHELL_TOOLS:
                command = tool_input.get("command")
                current.actions.append(
                    Action(
                        "shell",
                        name,
                        command if isinstance(command, str) else "",
                        call_id,
                        tool_input.get("run_in_background") is True,
                    )
                )
    if main_records == 0:
        result.subagent = True
    return result


# ---- Codex ---------------------------------------------------------------


def codex_is_context(text: str) -> bool:
    stripped = text.strip()
    lowered = stripped.lower()
    if lowered.startswith(CODEX_CONTEXT_PREFIXES):
        return True
    return WRAPPED_TAG.fullmatch(stripped) is not None


def codex_request_text(payload: dict) -> str | None:
    if payload.get("type") != "message" or payload.get("role") != "user":
        return None
    content = payload.get("content")
    if isinstance(content, str):
        content = [{"type": "input_text", "text": content}]
    if not isinstance(content, list):
        return None
    texts = []
    for block in content:
        if not isinstance(block, dict):
            continue
        text = block.get("text")
        if block.get("type") in ("input_text", "output_text") and isinstance(text, str):
            if codex_is_context(text):
                return None
            texts.append(text)
    return "\n".join(texts).strip()


def load_arguments(raw: object) -> dict:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
        except ValueError:
            return {}
        if isinstance(parsed, dict):
            return parsed
    return {}


def shell_script(command: object) -> str:
    """シェルの道具の command を1つの文字列にする。bash -lc で包んだものは中身を返す"""
    if isinstance(command, str):
        return command
    if not isinstance(command, list) or not all(isinstance(c, str) for c in command):
        return ""
    if (
        len(command) >= 3
        and os.path.basename(command[0]) in SHELL_WRAPPERS
        and command[-2] in ("-c", "-lc")
    ):
        return command[-1]
    return " ".join(command)


def patch_paths(text: str) -> tuple[str, ...]:
    """apply_patch の patch の Add / Update / Delete の行から、ファイルのパスを取る"""
    found = []
    for match in PATCH_PATH.finditer(text):
        path = match.group(1).strip()
        if path and path not in found:
            found.append(path)
    return tuple(found)


def read_js_string(source: str, start: int) -> str | None:
    """start から始まる JavaScript の文字列の値を返す。文字列でなければ None"""
    if start >= len(source) or source[start] not in "\"'`":
        return None
    quote = source[start]
    out = []
    index = start + 1
    while index < len(source):
        char = source[index]
        if char == "\\" and index + 1 < len(source):
            nxt = source[index + 1]
            out.append(JS_ESCAPES.get(nxt, nxt))
            index += 2
            continue
        if char == quote:
            return "".join(out)
        out.append(char)
        index += 1
    return None


def code_mode_actions(source: str, call_id: str) -> tuple[list[Action], int]:
    """exec の JavaScript から、中で呼んだ apply_patch と exec_command を順に取り出す

    exec_command の数も返す。終了コードを1つに決められるかの判断に使う
    """
    calls = [(m.start(), m.end(), m.group(1)) for m in NESTED_CALL.finditer(source)]
    patches = [start for start, _, name in calls if name == "apply_patch"]
    paths = patch_paths(source)
    actions = []
    shells = 0
    for index, (start, end, name) in enumerate(calls):
        if name == "apply_patch":
            actions.append(
                Action("edit", "exec(apply_patch)", call_id=call_id, paths=paths)
            )
            continue
        if name != "exec_command":
            continue
        shells += 1
        limit = calls[index + 1][0] if index + 1 < len(calls) else len(source)
        key = CMD_KEY.search(source, end, limit)
        command = read_js_string(source, key.end()) if key else None
        if command is not None and PATCH_IN_SHELL.search(command.lstrip()):
            actions.append(
                Action(
                    "edit",
                    "exec(exec_command(apply_patch))",
                    call_id=call_id,
                    paths=patch_paths(command),
                )
            )
            continue
        if command is None:
            # cmd が変数のときは、前の編集から次の編集までの文に検証の正規表現を当てる
            before = [p for p in patches if p < start]
            after = [p for p in patches if p > start]
            command = source[
                before[-1] if before else 0 : after[0] if after else len(source)
            ]
        actions.append(Action("shell", "exec(exec_command)", command, call_id))
    return actions, shells


def codex_action(payload: dict) -> Action | None:
    kind = payload.get("type")
    call_id = payload.get("call_id") if isinstance(payload.get("call_id"), str) else ""
    name = payload.get("name")
    if kind == "custom_tool_call" and name in CODEX_PATCH_TOOLS:
        patch = payload.get("input")
        paths = patch_paths(patch) if isinstance(patch, str) else ()
        return Action("edit", name, call_id=call_id, paths=paths)
    if kind == "function_call" and name in CODEX_PATCH_TOOLS:
        patch = load_arguments(payload.get("arguments")).get("input")
        paths = patch_paths(patch) if isinstance(patch, str) else ()
        return Action("edit", name, call_id=call_id, paths=paths)
    command: object = None
    if kind == "function_call" and name in CODEX_SHELL_TOOLS:
        args = load_arguments(payload.get("arguments"))
        command = args.get("cmd") if name == "exec_command" else args.get("command")
    elif kind == "local_shell_call":
        name = "local_shell"
        action = payload.get("action")
        command = action.get("command") if isinstance(action, dict) else None
    else:
        return None
    script = shell_script(command)
    if PATCH_IN_SHELL.search(script.lstrip()):
        return Action(
            "edit", f"{name}(apply_patch)", call_id=call_id, paths=patch_paths(script)
        )
    return Action("shell", str(name), script, call_id)


def codex_exit_ok(output: object) -> bool | None:
    """道具の出力から終了コードを読む。0なら True、0以外なら False、読めなければ None"""
    text = as_text(output)
    try:
        parsed = json.loads(text)
    except ValueError:
        parsed = None
    if isinstance(parsed, dict) and isinstance(parsed.get("metadata"), dict):
        code = parsed["metadata"].get("exit_code")
        if type(code) is int:
            return code == 0
        text = as_text(parsed.get("output"))
    for pattern in EXIT_CODE_PATTERNS:
        match = pattern.search(text)
        if match:
            return int(match.group(1)) == 0
    return None


def code_mode_exit_ok(outputs: list[object], shells: int) -> bool | None:
    """exec の出力の "exit_code" から成否を読む

    exec_command が1つで、出力の exit_code も1つのときだけ決める。ほかは決めない
    """
    codes = NESTED_EXIT_CODE.findall("\n".join(as_text(out) for out in outputs))
    if shells != 1 or len(codes) != 1 or codes[0] == "null":
        return None
    return int(codes[0]) == 0


def codex_thread_source(payload: dict) -> str | None:
    value = payload.get("thread_source")
    if value is None or isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False)


def codex_is_subagent(payload: dict) -> bool:
    source = payload.get("source")
    if isinstance(source, dict) and "subagent" in source:
        return True
    return payload.get("thread_source") == "subagent"


def parse_codex(path: Path, records: list[dict]) -> FileResult:
    result = FileResult(path, CODEX)
    session = log_stem(path)
    seen_meta = False
    current: Turn | None = None
    outputs: dict[str, list[object]] = {}
    code_mode_shells: dict[str, int] = {}
    for record in records:
        kind = record.get("type")
        payload = record.get("payload")
        if not isinstance(payload, dict):
            continue
        if kind == "session_meta":
            if isinstance(payload.get("id"), str) and payload["id"]:
                session = payload["id"]
            if codex_is_subagent(payload):
                result.subagent = True
            if not seen_meta:
                result.thread_source = codex_thread_source(payload)
            seen_meta = True
            continue
        if kind == "event_msg":
            if payload.get("type") == "turn_aborted" and current is not None:
                current.aborted = True
            continue
        if kind != "response_item":
            continue
        item_type = payload.get("type")
        if item_type in ("function_call_output", "custom_tool_call_output"):
            call_id = payload.get("call_id")
            if isinstance(call_id, str):
                outputs.setdefault(call_id, []).append(payload.get("output"))
            continue
        if item_type == "message" and payload.get("role") == "user":
            text = codex_request_text(payload)
            if text is None:
                if current is not None and "<turn_aborted>" in as_text(
                    payload.get("content")
                ):
                    current.aborted = True
                continue
            current = Turn(CODEX, session, parse_time(record.get("timestamp")), text)
            result.turns.append(current)
            continue
        if current is None:
            continue
        if item_type == "custom_tool_call" and payload.get("name") == CODE_MODE_TOOL:
            call_id = payload.get("call_id")
            source = payload.get("input")
            if isinstance(call_id, str) and isinstance(source, str):
                actions, shells = code_mode_actions(source, call_id)
                current.actions.extend(actions)
                code_mode_shells[call_id] = shells
            continue
        action = codex_action(payload)
        if action is not None:
            current.actions.append(action)
    for call_id, outs in outputs.items():
        if call_id in code_mode_shells:
            result.results[call_id] = code_mode_exit_ok(outs, code_mode_shells[call_id])
        else:
            result.results[call_id] = codex_exit_ok(outs[-1])
    for turn in result.turns:
        turn.session = session
    if result.subagent:
        result.turns = []
    return result


# ---- 判定と集計 ----------------------------------------------------------


def counts_as_edit(action: Action, edit_pattern: re.Pattern | None) -> bool:
    if action.kind != "edit":
        return False
    if edit_pattern is None:
        return True
    return any(edit_pattern.search(path) for path in action.paths)


def judge(
    turn: Turn,
    results: dict[str, bool | None],
    verify: re.Pattern,
    edit_pattern: re.Pattern | None = None,
) -> Judged:
    last_edit = -1
    for index, action in enumerate(turn.actions):
        if counts_as_edit(action, edit_pattern):
            last_edit = index
    if last_edit < 0:
        return Judged(turn, "no_edit")
    tool = turn.actions[last_edit].tool
    if turn.aborted:
        return Judged(turn, "aborted", tool)
    checks = [
        action
        for action in turn.actions[last_edit + 1 :]
        if action.kind == "shell" and verify.search(action.command)
    ]
    if not checks:
        return Judged(turn, "unverified", tool)
    last = checks[-1]
    outcome = None if last.background else results.get(last.call_id)
    if outcome is None:
        return Judged(turn, "unknown_result", tool)
    return Judged(turn, "passed" if outcome else "failed", tool)


def directory_logs(root: Path) -> list[Path]:
    """下の .jsonl と .jsonl.zst を返す。同じ名前の .jsonl があれば .jsonl.zst は読まない"""
    plain = {p for p in root.rglob("*" + PLAIN_SUFFIX) if p.is_file()}
    packed = {
        p
        for p in root.rglob("*" + COMPRESSED_SUFFIX)
        if p.is_file() and p.with_name(log_stem(p) + PLAIN_SUFFIX) not in plain
    }
    return sorted(plain | packed)


def collect_files(paths: list[str]) -> list[Path]:
    files: list[Path] = []
    for raw in paths:
        path = Path(raw).expanduser()
        if path.is_dir():
            files.extend(directory_logs(path))
        elif path.is_file():
            files.append(path)
        else:
            raise CheckError(f"パスが無い（{raw}）")
    unique = []
    seen = set()
    for path in files:
        key = os.path.realpath(path)
        if key not in seen:
            seen.add(key)
            unique.append(path)
    if not unique:
        raise CheckError("読む .jsonl / .jsonl.zst のファイルが無い")
    return unique


def parse_file(path: Path) -> FileResult:
    if is_compressed(path) and _zstd is None:
        return FileResult(path, None, compressed_unreadable=True)
    records = read_records(path)
    kind = detect_kind(records)
    if kind == CLAUDE:
        return parse_claude(path, records)
    if kind == CODEX:
        return parse_codex(path, records)
    return FileResult(path, None)


def parse_date(raw: str | None, flag: str) -> date | None:
    if raw is None:
        return None
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
        raise CheckError(f"{flag} は YYYY-MM-DD で書く（{raw}）")
    try:
        return date.fromisoformat(raw)
    except ValueError:
        raise CheckError(f"{flag} は YYYY-MM-DD で書く（{raw}）") from None


def parse_offset(raw: str | None) -> timezone | None:
    if raw is None:
        return None
    match = re.fullmatch(r"([+-])(\d{2}):(\d{2})", raw)
    if not match:
        raise CheckError(f"--utc-offset は +09:00 のように書く（{raw}）")
    sign, hours, minutes = match.groups()
    delta = timedelta(hours=int(hours), minutes=int(minutes))
    if delta > timedelta(hours=14):
        raise CheckError(f"--utc-offset が大きすぎる（{raw}）")
    return timezone(-delta if sign == "-" else delta)


def local_time(moment: datetime, tz: timezone | None) -> datetime:
    return moment.astimezone(tz) if tz is not None else moment.astimezone()


@dataclass
class Options:
    verify: re.Pattern
    edit: re.Pattern | None
    tz: timezone | None
    since: date | None
    until: date | None
    split_at: date | None
    include_non_user_threads: bool = False


def is_non_user_thread(result: FileResult) -> bool:
    """サブエージェントのファイルは別に数えるので、ここには入れない"""
    return (
        result.kind == CODEX
        and not result.subagent
        and result.thread_source not in USER_THREAD_SOURCES
    )


def period_of(turn: Turn, opts: Options) -> str | None:
    """集計に入れる期間の名前を返す。期間の外か、時刻が無くて決められなければ None"""
    filtering = opts.since or opts.until or opts.split_at
    if turn.time is None:
        return None if filtering else "all"
    day = local_time(turn.time, opts.tz).date()
    if opts.since and day < opts.since:
        return None
    if opts.until and day > opts.until:
        return None
    if opts.split_at:
        return "before" if day < opts.split_at else "after"
    return "all"


def offset_text(tz: timezone | None) -> str | None:
    if tz is None:
        return None
    total = int(tz.utcoffset(None).total_seconds()) // 60
    sign = "-" if total < 0 else "+"
    hours, minutes = divmod(abs(total), 60)
    return f"{sign}{hours:02d}:{minutes:02d}"


def summarize(
    judged: list[tuple[str, Judged]], periods: list[str], agents: list[str]
) -> list[dict]:
    rows = []
    for period in periods:
        for agent in (*agents, "all"):
            row = {
                "period": period,
                "agent": agent,
                "edit_turns": 0,
                "unverified": 0,
                "rate": None,
                "failed": 0,
                "unknown_result": 0,
                "aborted": 0,
            }
            for turn_period, item in judged:
                if turn_period != period or item.status == "no_edit":
                    continue
                if agent != "all" and item.turn.agent != agent:
                    continue
                if item.status == "aborted":
                    row["aborted"] += 1
                    continue
                row["edit_turns"] += 1
                if item.status in ("unverified", "failed", "unknown_result"):
                    row[item.status] += 1
            if row["edit_turns"]:
                row["rate"] = round(row["unverified"] / row["edit_turns"], 4)
            rows.append(row)
    return rows


def clip(text: str, limit: int) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[:limit] + "…"


def turn_entry(
    item: Judged, period: str, opts: Options, args: argparse.Namespace
) -> dict:
    moment = item.turn.time
    entry = {
        "agent": item.turn.agent,
        "session": item.turn.session,
        "time": (
            local_time(moment, opts.tz).isoformat(timespec="seconds")
            if moment
            else None
        ),
        "last_edit_tool": item.last_edit_tool,
        "period": period,
    }
    if args.show_request:
        entry["request"] = clip(item.turn.request, args.max_chars)
    return entry


def build_report(
    parsed: list[FileResult], opts: Options, args: argparse.Namespace
) -> dict:
    judged: list[tuple[str, Judged]] = []
    seen_requests: set[str] = set()
    duplicates = 0
    undated = 0
    pathless = 0
    outside = 0
    for result in parsed:
        if is_non_user_thread(result) and not opts.include_non_user_threads:
            continue
        for turn in result.turns:
            if turn.uuid is not None:
                if turn.uuid in seen_requests:
                    duplicates += 1
                    continue
                seen_requests.add(turn.uuid)
            period = period_of(turn, opts)
            if period is None:
                if turn.time is None:
                    undated += 1
                continue
            judged.append((period, judge(turn, result.results, opts.verify, opts.edit)))
            if opts.edit is not None:
                for action in turn.actions:
                    if action.kind != "edit":
                        continue
                    if not action.paths:
                        pathless += 1
                    elif not counts_as_edit(action, opts.edit):
                        outside += 1
    agents = [a for a in (CLAUDE, CODEX) if any(r.kind == a for r in parsed)]
    periods = ["before", "after"] if opts.split_at else ["all"]
    non_user: dict[str, int] = {}
    for result in parsed:
        if is_non_user_thread(result):
            non_user[result.thread_source] = non_user.get(result.thread_source, 0) + 1
    return {
        "verify_pattern": opts.verify.pattern,
        "edit_pattern": opts.edit.pattern if opts.edit else None,
        "include_non_user_threads": opts.include_non_user_threads,
        "utc_offset": offset_text(opts.tz),
        "since": args.since,
        "until": args.until,
        "split_at": args.split_at,
        "files": {
            "total": len(parsed),
            "claude": sum(r.kind == CLAUDE for r in parsed),
            "codex": sum(r.kind == CODEX for r in parsed),
            "unknown": sum(
                r.kind is None and not r.compressed_unreadable for r in parsed
            ),
            "compressed_unreadable": sum(r.compressed_unreadable for r in parsed),
            "compressed": sum(
                is_compressed(r.path) and not r.compressed_unreadable for r in parsed
            ),
            "subagent": sum(r.subagent for r in parsed),
            "codex_non_user_threads": dict(sorted(non_user.items())),
            "unknown_paths": [
                str(r.path)
                for r in parsed
                if r.kind is None and not r.compressed_unreadable
            ],
        },
        "turns": len(judged),
        "no_edit_turns": sum(item.status == "no_edit" for _, item in judged),
        "duplicate_turns": duplicates,
        "undated_turns": undated,
        "edits_outside_pattern": outside if opts.edit else None,
        "edits_without_path": pathless if opts.edit else None,
        "summary": summarize(judged, periods, agents),
        "unverified": [
            turn_entry(item, period, opts, args)
            for period, item in judged
            if item.status == "unverified"
        ],
        "failed": [
            turn_entry(item, period, opts, args)
            for period, item in judged
            if item.status == "failed"
        ],
    }


def period_label(period: str, opts: Options) -> str:
    if period == "before":
        return f"{opts.split_at} より前"
    if period == "after":
        return f"{opts.split_at} 以降"
    return "すべて"


def percent(rate: float | None) -> str:
    return "-" if rate is None else f"{rate * 100:.1f}%"


def listed_turns(title: str, entries: list[dict], show_request: bool) -> list[str]:
    if not entries:
        return []
    header = "| エージェント | セッション | 時刻 | 最後の編集 |"
    rule = "|---|---|---|---|"
    if show_request:
        header += " 依頼 |"
        rule += "---|"
    lines = ["", f"## {title}", "", header, rule]
    for entry in entries[:MAX_LISTED]:
        row = (
            f"| {AGENT_LABELS[entry['agent']]} | {entry['session']}"
            f" | {entry['time'] or '-'} | {entry['last_edit_tool']} |"
        )
        if show_request:
            row += f" {entry['request'].replace('|', '｜')} |"
        lines.append(row)
    if len(entries) > MAX_LISTED:
        lines += ["", f"ほか{len(entries) - MAX_LISTED}件（--json ですべて出す）"]
    return lines


def render_text(report: dict, opts: Options, args: argparse.Namespace) -> str:
    files = report["files"]
    offset = report["utc_offset"]
    lines = [
        f"# {NAME}",
        "",
        (
            f"読んだファイル{files['total']}件（Claude Code {files['claude']}"
            f" / Codex {files['codex']} / 形の分からない{files['unknown']}"
            + (
                f" / 読めない圧縮{files['compressed_unreadable']}"
                if files["compressed_unreadable"]
                else ""
            )
            + "）"
        ),
        f"サブエージェントのファイル{files['subagent']}件は数えない",
        f"依頼のターン{report['turns']}件（うち編集の無いターン{report['no_edit_turns']}件）",
        f"検証のコマンドの正規表現 {opts.verify.pattern}",
        (
            f"編集のパスの正規表現 {opts.edit.pattern}（当たらない編集"
            f"{report['edits_outside_pattern']}件と、パスの取れない編集"
            f"{report['edits_without_path']}件は数えない）"
            if opts.edit
            else "編集のパスの正規表現 なし（すべての編集を数える）"
        ),
        f"日付は{'UTC' + offset if offset else 'この端末のタイムゾーン'}で切る",
    ]
    if files["compressed"]:
        lines.append(f"圧縮された記録{files['compressed']}ファイルを読んだ")
    if files["compressed_unreadable"]:
        lines.append(
            f"圧縮された記録{files['compressed_unreadable']}ファイルは、"
            "この Python では読めない（3.14以降で流す）"
        )
    non_user = files["codex_non_user_threads"]
    if non_user:
        breakdown = " / ".join(f"{name} {count}" for name, count in non_user.items())
        lines.append(
            f"Codex の人が始めていないスレッド{sum(non_user.values())}件（{breakdown}）"
            + (
                "も数える"
                if report["include_non_user_threads"]
                else "は数えない（--include-non-user-threads で数える）"
            )
        )
    if report["duplicate_turns"]:
        lines.append(
            f"別のファイルと同じ依頼（uuid が同じ）のターン{report['duplicate_turns']}件は1回だけ数える"
        )
    if report["undated_turns"]:
        lines.append(
            f"時刻が無く、期間を決められないターン{report['undated_turns']}件は数えない"
        )
    lines += [
        "",
        "## 集計",
        "",
        (
            "| 期間 | エージェント | 編集のあるターン | 検証なしで終えた | 率"
            " | 失敗のまま終えた | 結果の分からない | 中断（数えない） |"
        ),
        "|---|---|---|---|---|---|---|---|",
    ]
    for row in report["summary"]:
        agent = AGENT_LABELS.get(row["agent"], "合計")
        lines.append(
            f"| {period_label(row['period'], opts)} | {agent} | {row['edit_turns']}"
            f" | {row['unverified']} | {percent(row['rate'])} | {row['failed']}"
            f" | {row['unknown_result']} | {row['aborted']} |"
        )
    lines += [
        "",
        "率は、検証なしで終えたターンを、編集のあるターンで割ったもの",
        "率の差が偶然かどうかは判定しない",
    ]
    lines += listed_turns(
        "最後の編集の後に検証のコマンドを流さずに終えたターン",
        report["unverified"],
        args.show_request,
    )
    lines += listed_turns(
        "最後の検証のコマンドが失敗したまま終えたターン",
        report["failed"],
        args.show_request,
    )
    if files["unknown_paths"]:
        lines += ["", "## 形の分からないファイル", ""]
        lines += [f"- {path}" for path in files["unknown_paths"][:MAX_LISTED]]
        if len(files["unknown_paths"]) > MAX_LISTED:
            lines.append(f"- ほか{len(files['unknown_paths']) - MAX_LISTED}件")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(__doc__ or "").splitlines()[0], allow_abbrev=False
    )
    parser.add_argument(
        "paths",
        nargs="+",
        metavar="PATH",
        help=(
            "セッションのログ（.jsonl / .jsonl.zst）か、その上のディレクトリ。"
            "ディレクトリは下の .jsonl と .jsonl.zst をすべて読む"
        ),
    )
    parser.add_argument(
        "--verify-pattern",
        default=DEFAULT_VERIFY_PATTERN,
        help="検証のコマンドに当てる正規表現。既定は例にすぎない",
    )
    parser.add_argument(
        "--edit-pattern",
        help="編集したファイルのパスに当てる正規表現。当たる編集だけを数える。既定はすべての編集",
    )
    parser.add_argument("--since", help="この日（YYYY-MM-DD）以降のターンだけを数える")
    parser.add_argument("--until", help="この日（YYYY-MM-DD）までのターンだけを数える")
    parser.add_argument(
        "--split-at", help="この日（YYYY-MM-DD）より前と、この日以降に分けて並べる"
    )
    parser.add_argument(
        "--utc-offset",
        help="日付を切るときの UTC からの差（+09:00 など）。既定はこの端末のタイムゾーン",
    )
    parser.add_argument(
        "--include-non-user-threads",
        action="store_true",
        help="Codex の thread_source が user でないスレッド（automation など）も数える",
    )
    parser.add_argument("--json", action="store_true", help="JSON で出す")
    parser.add_argument(
        "--show-request", action="store_true", help="該当のターンの依頼の本文も出す"
    )
    parser.add_argument(
        "--max-chars",
        type=int,
        default=60,
        help="--show-request で出す依頼の文字数の上限（既定は60）",
    )
    return parser


def options(args: argparse.Namespace) -> Options:
    if not args.verify_pattern:
        raise CheckError("--verify-pattern が空")
    try:
        verify = re.compile(args.verify_pattern)
    except re.error as exc:
        raise CheckError(
            f"--verify-pattern を正規表現として読めない（{exc}）"
        ) from None
    if args.max_chars < 1:
        raise CheckError("--max-chars は1以上にする")
    edit = None
    if args.edit_pattern is not None:
        if not args.edit_pattern:
            raise CheckError("--edit-pattern が空")
        try:
            edit = re.compile(args.edit_pattern)
        except re.error as exc:
            raise CheckError(
                f"--edit-pattern を正規表現として読めない（{exc}）"
            ) from None
    since = parse_date(args.since, "--since")
    until = parse_date(args.until, "--until")
    if since and until and since > until:
        raise CheckError("--since が --until より後になっている")
    return Options(
        verify,
        edit,
        parse_offset(args.utc_offset),
        since,
        until,
        parse_date(args.split_at, "--split-at"),
        args.include_non_user_threads,
    )


def run(args: argparse.Namespace) -> int:
    opts = options(args)
    parsed = [parse_file(path) for path in collect_files(args.paths)]
    if all(result.kind is None for result in parsed):
        packed = sum(result.compressed_unreadable for result in parsed)
        if packed:
            raise CheckError(
                f"{len(parsed)}件のファイルのうち、圧縮された記録{packed}ファイルは"
                "この Python では読めず（3.14以降で流す）、ほかは Claude Code と Codex のログの形でない"
            )
        raise CheckError(
            f"読んだ{len(parsed)}件のファイルのどれも、Claude Code と Codex のログの形でない"
        )
    report = build_report(parsed, opts, args)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(render_text(report, opts, args))
    return EXIT_FOUND if report["unverified"] or report["failed"] else EXIT_OK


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
    except CheckError as exc:
        return fail(str(exc))


if __name__ == "__main__":
    sys.exit(main())
