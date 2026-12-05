# ruff: noqa: INP001
"""Which directory an agent may tie a thread to, and how the tie names it."""

from __future__ import annotations

import errno
import os
import stat
from pathlib import Path, PurePosixPath
from typing import Any

from mindroom.plugin_api import open_directory_within_root

from .state import has_control_chars, worktree_path_error

UNRESTRICTED = "unrestricted"
_WALK_ONLY = getattr(os, "O_PATH", 0)

WORKSPACE_ROOT_ERROR = (
    "Cannot tie the workspace root itself as a worktree; "
    "specify a subdirectory such as 'worktrees/<name>'."
)
_SYMLINK_ERROR = (
    "Worktree path must not traverse or point to a symbolic link when file "
    "access is restricted to the workspace."
)
_NOT_A_DIRECTORY_ERROR = "Worktree path is not a directory."
_NOT_ACCESSIBLE_DIRECTORY_ERROR = (
    "Worktree path is not an accessible directory (symlinks are not allowed "
    "when file access is restricted to the workspace)."
)


class WorktreePathError(ValueError):
    """Raised with an actionable message when a directory may not be tied."""


def file_access(config: Any, agent_name: str) -> str:  # noqa: ANN401 - MindRoom's config, read by two attributes.
    """Return the agent's `file_access`, `workspace` or `unrestricted`: its own setting, else the default."""
    agent = config.agents.get(agent_name)
    own = agent.file_access if agent is not None else None
    return own if own is not None else config.defaults.file_access


def _inside(root: Path, path: str) -> str:
    """Return `path` relative to `root` without filesystem access, or raise `WorktreePathError`.

    Nothing is asked of the filesystem: an absolute path counts when it starts with the root as MindRoom spells it.
    """
    written = PurePosixPath(path)
    if written.is_absolute():
        if not written.is_relative_to(root):
            raise WorktreePathError(
                "Worktree path is outside your workspace; only agents with unrestricted "
                "file access may tie directories outside the workspace."
            )
        written = written.relative_to(root)
    # The workspace itself is no directory to tie, and a `..` part is not followed.
    if not written.parts:
        raise WorktreePathError(WORKSPACE_ROOT_ERROR)
    if ".." in written.parts:
        raise WorktreePathError(
            "Worktree path must not contain '..' parent-directory segments."
        )
    relative = written.as_posix()
    if (error := worktree_path_error(relative)) is not None:
        raise WorktreePathError(error)
    return relative


def _diagnose_not_a_dir(root: Path, relative: str) -> str:
    """Distinguish a symlink from a non-directory entry along `root`/`relative` without following any link."""
    walk_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | _WALK_ONLY
    fd: int | None = None
    try:
        root_mode = os.lstat(root).st_mode
        if stat.S_ISLNK(root_mode):
            return _SYMLINK_ERROR
        if not stat.S_ISDIR(root_mode):
            return _NOT_A_DIRECTORY_ERROR
        fd = os.open(root, walk_flags)
        parts = PurePosixPath(relative).parts
        for index, part in enumerate(parts, start=1):
            mode = os.stat(part, dir_fd=fd, follow_symlinks=False).st_mode
            if stat.S_ISLNK(mode):
                return _SYMLINK_ERROR
            if not stat.S_ISDIR(mode):
                return _NOT_A_DIRECTORY_ERROR
            if index < len(parts):
                child = os.open(part, walk_flags, dir_fd=fd)
                os.close(fd)
                fd = child
    except OSError as exc:
        return (
            _SYMLINK_ERROR
            if exc.errno == errno.ELOOP
            else _NOT_ACCESSIBLE_DIRECTORY_ERROR
        )
    finally:
        if fd is not None:
            os.close(fd)
    return _NOT_ACCESSIBLE_DIRECTORY_ERROR


def _os_error_message(exc: OSError, *, symlink_message: str) -> str:
    if exc.errno == errno.ELOOP:
        return symlink_message
    if exc.errno == errno.ENAMETOOLONG:
        return "Worktree path is too long for the filesystem."
    return "Worktree directory could not be opened."


def resolve_tied_path(root: Path, path: str, access: str) -> str:
    """Return how a tie names the existing directory `path`, or raise `WorktreePathError`.

    `path` is relative to the workspace `root` or absolute. A directory inside the workspace is named relative to
    it. One outside is named by its absolute path, and only for an agent whose file access is unrestricted.

    This runs in MindRoom's primary process, and the worker of a confined agent controls every file of its
    workspace. So a confined agent's path is walked from the root without following a link, in one pass that a
    swapped directory cannot redirect: it then says nothing about what is outside the workspace. The walk opens each
    directory, so MindRoom must be allowed to read the one it ends in. An agent with unrestricted file access may
    read any path, so its path is resolved, links included.
    """
    if not path:
        raise WorktreePathError("Worktree path must not be empty.")
    if has_control_chars(path):
        raise WorktreePathError(
            worktree_path_error(path) or "Worktree path contains control characters."
        )
    if access != UNRESTRICTED:
        relative = _inside(root, path)
        try:
            with open_directory_within_root(root, relative):
                return relative
        except FileNotFoundError as exc:
            raise WorktreePathError(
                "Worktree directory does not exist in your workspace."
            ) from exc
        except PermissionError as exc:
            raise WorktreePathError(
                "Worktree directory is not readable by MindRoom (permission denied)."
            ) from exc
        except NotADirectoryError as exc:
            raise WorktreePathError(_diagnose_not_a_dir(root, relative)) from exc
        except OSError as exc:
            raise WorktreePathError(
                _os_error_message(exc, symlink_message=_SYMLINK_ERROR)
            ) from exc
        except ValueError as exc:
            raise WorktreePathError("Worktree directory could not be opened.") from exc

    try:
        base = root.resolve()
        resolved = (base / path).resolve()
        if resolved == base:
            raise WorktreePathError(WORKSPACE_ROOT_ERROR)
        entry = resolved.stat()
    except WorktreePathError:
        raise
    except FileNotFoundError as exc:
        raise WorktreePathError("Worktree directory does not exist.") from exc
    except NotADirectoryError as exc:
        raise WorktreePathError(_NOT_A_DIRECTORY_ERROR) from exc
    except PermissionError as exc:
        raise WorktreePathError(
            "Worktree directory is not accessible (permission denied)."
        ) from exc
    except OSError as exc:
        raise WorktreePathError(
            _os_error_message(
                exc, symlink_message="Worktree path contains a symbolic link loop."
            )
        ) from exc
    except ValueError as exc:
        raise WorktreePathError("Worktree directory could not be opened.") from exc
    if not stat.S_ISDIR(entry.st_mode):
        raise WorktreePathError(_NOT_A_DIRECTORY_ERROR)
    inside = resolved.is_relative_to(base)
    tied = (resolved.relative_to(base) if inside else resolved).as_posix()
    subject = "Worktree path" if tied == path else "Resolved worktree path"
    if (error := worktree_path_error(tied, subject=subject)) is not None:
        raise WorktreePathError(error)
    return tied


def tied_path(root: Path, path: str, access: str) -> str | None:
    """Return how a tie names the existing directory `path`, or None when it may not be tied."""
    try:
        return resolve_tied_path(root, path, access)
    except WorktreePathError:
        return None
