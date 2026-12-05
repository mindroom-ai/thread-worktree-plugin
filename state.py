# ruff: noqa: INP001
"""The worktree directory of a thread, backed by Matrix room state."""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any

THREAD_WORKTREE_EVENT_TYPE = "com.mindroom.thread.worktree"

type RoomStateQuerier = Callable[
    [str, str, str | None], Awaitable[dict[str, Any] | None]
]
type RoomStatePutter = Callable[[str, str, str, dict[str, Any]], Awaitable[bool]]


@dataclass(frozen=True, slots=True)
class ThreadWorktree:
    """The directory a thread works in: relative to the workspace of the agent that tied it, or absolute."""

    path: str
    branch: str
    set_by: str
    set_at: str
    repo: str = ""


# The path and the branch go into the agent's system prompt, so they hold only plain path characters and no prose or
# markup; the repository's name, which clients show beside the branch, holds the same.
_PLAIN_PATH = re.compile(r"[A-Za-z0-9._/-]+")
_ALLOWED_CHARS = "A-Z a-z 0-9 . _ - and /"
MAX_PATH_LENGTH = 200
MAX_BRANCH_LENGTH = 100


def has_control_chars(value: str) -> bool:
    """Return whether `value` contains any non-printable or control character."""
    return any(not ch.isprintable() for ch in value)


def worktree_path_error(
    path: object,
    *,
    subject: str = "Worktree path",
) -> str | None:
    """Return why `path` is not a valid worktree path, or None when it is valid."""
    if not isinstance(path, str):
        return f"{subject} must be a string."
    if not path:
        return f"{subject} must not be empty."
    if path == "/":
        return "Cannot tie the filesystem root directory '/' as a worktree."
    if has_control_chars(path):
        return (
            f"{subject} must not contain control characters; "
            f"only {_ALLOWED_CHARS} are allowed."
        )
    if _PLAIN_PATH.fullmatch(path) is None:
        return (
            f"{subject} contains invalid characters; "
            f"only {_ALLOWED_CHARS} are allowed (no spaces or shell metacharacters)."
        )
    if len(path) > MAX_PATH_LENGTH:
        return f"{subject} exceeds the {MAX_PATH_LENGTH}-character limit."
    # An empty, `.` or `..` segment or a path without parts names no one directory; one leading slash makes the path
    # absolute.
    segments = path.removeprefix("/").split("/")
    if ".." in segments:
        return f"{subject} must not contain '..' parent-directory segments."
    if "." in segments:
        return f"{subject} must not contain '.' segments."
    if "" in segments:
        return f"{subject} must not contain empty path segments (such as '//')."
    return None


def valid_worktree_path(path: object) -> bool:
    """Return whether `path` names a directory, inside the workspace or absolute, that the instruction can quote."""
    return worktree_path_error(path) is None


def shell_path(path: str) -> str:
    """Return a worktree's path as a shell command names it: as it is when absolute, else below the workspace."""
    return path if path.startswith("/") else f"$MINDROOM_AGENT_WORKSPACE/{path}"


def valid_branch(branch: object) -> bool:
    """Return whether `branch`, or a repository's name, is empty or holds only plain path characters, at most 100."""
    return (
        isinstance(branch, str)
        and len(branch) <= MAX_BRANCH_LENGTH
        and (not branch or _PLAIN_PATH.fullmatch(branch) is not None)
    )


async def read_thread_worktree(
    query_room_state: RoomStateQuerier,
    room_id: str,
    thread_id: str,
) -> ThreadWorktree | None:
    """Read the thread's worktree, or None when there is none or it is invalid."""
    content = await query_room_state(room_id, THREAD_WORKTREE_EVENT_TYPE, thread_id)
    if not isinstance(content, Mapping) or not valid_worktree_path(content.get("path")):
        return None
    branch = content.get("branch")
    set_by = content.get("set_by")
    set_at = content.get("set_at")
    repo = content.get("repo")
    return ThreadWorktree(
        content["path"],
        branch if valid_branch(branch) else "",
        set_by if isinstance(set_by, str) else "",
        set_at if isinstance(set_at, str) else "",
        repo if valid_branch(repo) else "",
    )


async def write_thread_worktree(
    put_room_state: RoomStatePutter,
    room_id: str,
    thread_id: str,
    worktree: ThreadWorktree,
) -> bool:
    """Write the thread's worktree."""
    return await put_room_state(
        room_id,
        THREAD_WORKTREE_EVENT_TYPE,
        thread_id,
        {
            "path": worktree.path,
            "branch": worktree.branch,
            "set_by": worktree.set_by,
            "set_at": worktree.set_at,
            "repo": worktree.repo,
        },
    )


async def clear_thread_worktree(
    put_room_state: RoomStatePutter, room_id: str, thread_id: str
) -> bool:
    """Clear the thread's worktree by writing an empty payload."""
    return await put_room_state(room_id, THREAD_WORKTREE_EVENT_TYPE, thread_id, {})
