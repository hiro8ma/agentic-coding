"""Claude Code の設定がクラウドのセッションに届くかの判定の表。

公式文書を読み直したら、判定と CHECKED を一緒に直す。
"""

from __future__ import annotations

from dataclasses import dataclass

CHECKED = "2026-12-24"

REACHES = "届く"
MISSING = "届かない"
UNDOCUMENTED = "公式文書に記載なし"

NEVER_STOPS = "止めない"
CANNOT_TELL = "判定できない"

_DOCS = "https://code.claude.com/docs/en/"
_THREAD = _DOCS + "claude-projects#what-threads-pick-up-from-your-repositories"
_THREAD_START = _DOCS + "claude-projects#how-a-project-is-organized"
_CARRY = _DOCS + "cloud-environments#what-carries-over-from-your-setup"
_SETTINGS = _DOCS + "settings#settings-in-cloud-sessions"
_AGENTS_MD = _DOCS + "memory#agents-md"
HOOK_EVENTS_URL = _DOCS + "hooks#exit-code-2-behavior-per-event"

_ONE_REPOSITORY = "セッションの途中でリポジトリを足すと届かない"


@dataclass(frozen=True)
class Reach:
    thread: str
    session: str
    note: str
    sources: tuple[str, ...]


REACH: dict[str, Reach] = {
    "claude-md": Reach(REACHES, REACHES, "", (_THREAD, _CARRY)),
    "rules": Reach(
        REACHES,
        REACHES,
        "パスを指定した rules は、スレッドの始めには読まれない",
        (_THREAD, _CARRY),
    ),
    "skills": Reach(
        REACHES,
        REACHES,
        "2026-10-01より前に始まったスレッドや self-hosted の環境のスレッドなどには届かない",
        (_THREAD, _CARRY),
    ),
    "hooks": Reach(MISSING, REACHES, _ONE_REPOSITORY, (_THREAD, _CARRY)),
    "ask-deny": Reach(MISSING, REACHES, _ONE_REPOSITORY, (_THREAD, _CARRY)),
    "allow": Reach(
        MISSING,
        MISSING,
        "additionalDirectories も同じ。クラウドセッションの判定は、Anthropic がホストする環境のもの",
        (_THREAD, _CARRY),
    ),
    "env": Reach(
        MISSING,
        REACHES,
        _ONE_REPOSITORY + "。proxy と TLS の変数は届かない",
        (_THREAD, _SETTINGS, _CARRY),
    ),
    "mcp": Reach(MISSING, REACHES, _ONE_REPOSITORY, (_THREAD, _CARRY)),
    "other-settings": Reach(
        UNDOCUMENTED,
        UNDOCUMENTED,
        "リポジトリ1つのセッションは settings.json を読むが、この設定が効くかは書かれていない",
        (_THREAD, _SETTINGS),
    ),
    "local-settings": Reach(
        MISSING, MISSING, "手元に残り、clone に入らない", (_SETTINGS,)
    ),
    "user": Reach(MISSING, MISSING, "手元のマシンに残る", (_THREAD_START, _CARRY)),
    "agents-md": Reach(
        UNDOCUMENTED,
        UNDOCUMENTED,
        "手元の Claude Code が読む条件だけが書かれている",
        (_AGENTS_MD,),
    ),
    "other-instructions": Reach(
        UNDOCUMENTED,
        UNDOCUMENTED,
        "下の階層の CLAUDE.md と CLAUDE.local.md は、クラウドでの扱いが書かれていない",
        (_THREAD, _CARRY),
    ),
}

CAN_BLOCK_EVENTS = {
    "PreToolUse",
    "PermissionRequest",
    "UserPromptSubmit",
    "UserPromptExpansion",
    "PreSkillShellCommand",
    "TaskCreated",
    "TaskCompleted",
    "ConfigChange",
    "PostToolBatch",
    "PreCompact",
    "PreModelSwitch",
    "Elicitation",
    "ElicitationResult",
    "WorktreeCreate",
    "WorktreeRemove",
}
HOLD_EVENTS = {"Stop", "SubagentStop", "TeammateIdle"}
NO_BLOCK_EVENTS = {
    "StopFailure",
    "Interrupt",
    "PostToolUse",
    "PostToolUseFailure",
    "PermissionDenied",
    "Notification",
    "SubagentStart",
    "SessionStart",
    "Setup",
    "SessionEnd",
    "CwdChanged",
    "DirectoryAdded",
    "FileChanged",
    "PostCompact",
    "PostModelSwitch",
    "InstructionsLoaded",
    "MessageDisplay",
}


def hook_stops(event: str, kind: str, background: bool) -> tuple[str, str]:
    """hook が操作を止めるかと、その理由を返す。中身は読まないので「止める」とは言わない"""
    if background:
        return NEVER_STOPS, "裏で走る hook は止められない"
    if event in NO_BLOCK_EVENTS:
        return NEVER_STOPS, f"{event} は止められないイベント"
    if event == "PermissionRequest" and kind in ("prompt", "agent"):
        return NEVER_STOPS, f"PermissionRequest の {kind} の hook は拒否できない"
    if event in HOLD_EVENTS:
        return (
            CANNOT_TELL,
            f"{event} は終わるのを引き止められるイベントだが、hook の中身は読まない",
        )
    if event in CAN_BLOCK_EVENTS:
        return CANNOT_TELL, f"{event} は止められるイベントだが、hook の中身は読まない"
    return CANNOT_TELL, f"{event} は判定の表に無いイベント"
