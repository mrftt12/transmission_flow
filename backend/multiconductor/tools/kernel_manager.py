from __future__ import annotations

import ast
import io
import os
import pickle
import secrets
import sys
import tempfile
import threading
import time
import traceback
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd


MAX_RENDER_CHARS = 60_000
SESSION_TTL_SECONDS = 4 * 60 * 60
UPLOAD_TTL_SECONDS = 8 * 60 * 60


@dataclass
class RegisteredPkl:
    created_at: float
    display_name: str
    path: str
    token: str


@dataclass
class KernelSession:
    created_at: float
    id: str
    namespace: dict[str, Any] = field(default_factory=dict)
    pkl_token: str | None = None
    updated_at: float = field(default_factory=time.time)


class KernelManager:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._sessions: dict[str, KernelSession] = {}
        self._uploads: dict[str, RegisteredPkl] = {}

    def register_uploaded_pkl(self, contents: bytes, display_name: str) -> dict[str, str]:
        self._cleanup_expired()

        fd, path = tempfile.mkstemp(prefix="speed-kernel-", suffix=".pkl")
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(contents)
        except Exception:
            try:
                os.unlink(path)
            except OSError:
                pass
            raise

        token = secrets.token_urlsafe(24)
        upload = RegisteredPkl(
            created_at=time.time(),
            display_name=display_name,
            path=path,
            token=token,
        )
        with self._lock:
            self._uploads[token] = upload

        return {
            "displayName": display_name,
            "kind": "uploaded_pkl",
            "pklToken": token,
        }

    def unregister_uploaded_pkl(self, token: str) -> None:
        with self._lock:
            upload = self._uploads.pop(token, None)
        if upload:
            self._delete_file(upload.path)

    def get_upload_path(self, token: str) -> str:
        self._cleanup_expired()
        return self._get_upload(token).path

    def connect_uploaded_pkl(self, token: str) -> dict[str, str]:
        self._cleanup_expired()
        upload = self._get_upload(token)
        net = self._load_pickle(upload.path)

        session_id = secrets.token_urlsafe(24)
        now = time.time()
        session = KernelSession(
            created_at=now,
            id=session_id,
            namespace=self._build_namespace(net, upload),
            pkl_token=token,
            updated_at=now,
        )
        with self._lock:
            self._sessions[session_id] = session

        return {
            "displayName": upload.display_name,
            "message": f"Loaded {upload.display_name} into kernel as `net`.",
            "sessionId": session_id,
        }

    def disconnect(self, session_id: str) -> None:
        with self._lock:
            self._sessions.pop(session_id, None)

    def execute(self, session_id: str, code: str) -> dict[str, str | None]:
        if not code.strip():
            return {"error": None, "result": None, "stderr": "", "stdout": ""}

        self._cleanup_expired()
        session = self._get_session(session_id)
        session.updated_at = time.time()

        stdout_buffer = io.StringIO()
        stderr_buffer = io.StringIO()

        try:
            parsed = ast.parse(code, mode="exec")
        except SyntaxError:
            return {
                "error": self._clip_text(traceback.format_exc()),
                "result": None,
                "stderr": "",
                "stdout": "",
            }

        try:
            with redirect_stdout(stdout_buffer), redirect_stderr(stderr_buffer):
                result = self._execute_ast(parsed, session.namespace)
            return {
                "error": None,
                "result": self._format_result(result),
                "stderr": self._clip_text(stderr_buffer.getvalue()),
                "stdout": self._clip_text(stdout_buffer.getvalue()),
            }
        except Exception:
            return {
                "error": self._clip_text(traceback.format_exc()),
                "result": None,
                "stderr": self._clip_text(stderr_buffer.getvalue()),
                "stdout": self._clip_text(stdout_buffer.getvalue()),
            }

    def _build_namespace(self, net: Any, upload: RegisteredPkl) -> dict[str, Any]:
        repo_root = self._ensure_repo_root_on_sys_path()
        namespace: dict[str, Any] = {
            "__builtins__": __builtins__,
            "__name__": "__speed_kernel__",
            "net": net,
            "pd": pd,
            "pickle": pickle,
            "pkl_display_name": upload.display_name,
            "pkl_path": upload.path,
            "repo_root": repo_root,
        }
        for alias, module_name in (
            ("np", "numpy"),
            ("mc", "multiconductor"),
            ("pp", "pandapower"),
        ):
            try:
                namespace[alias] = __import__(module_name)
            except Exception:
                continue
        return namespace

    def _ensure_repo_root_on_sys_path(self) -> str:
        repo_root = str(Path(__file__).resolve().parent.parent)
        if repo_root not in sys.path:
            sys.path.insert(0, repo_root)
        return repo_root

    def _cleanup_expired(self) -> None:
        now = time.time()
        expired_session_ids: list[str] = []
        expired_uploads: list[RegisteredPkl] = []

        with self._lock:
            for session_id, session in self._sessions.items():
                if now - session.updated_at > SESSION_TTL_SECONDS:
                    expired_session_ids.append(session_id)
            for session_id in expired_session_ids:
                self._sessions.pop(session_id, None)

            for token, upload in self._uploads.items():
                if now - upload.created_at > UPLOAD_TTL_SECONDS:
                    expired_uploads.append(upload)
            for upload in expired_uploads:
                self._uploads.pop(upload.token, None)

        for upload in expired_uploads:
            self._delete_file(upload.path)

    def _execute_ast(self, parsed: ast.Module, namespace: dict[str, Any]) -> Any:
        if not parsed.body:
            return None

        last_node = parsed.body[-1]
        if isinstance(last_node, ast.Expr):
            prefix = ast.Module(body=parsed.body[:-1], type_ignores=[])
            if prefix.body:
                exec(compile(prefix, "<kernel>", "exec"), namespace, namespace)
            expression = ast.Expression(body=last_node.value)
            return eval(compile(expression, "<kernel>", "eval"), namespace, namespace)

        exec(compile(parsed, "<kernel>", "exec"), namespace, namespace)
        return None

    def _format_result(self, result: Any) -> str | None:
        if result is None:
            return None

        if isinstance(result, pd.DataFrame):
            with pd.option_context("display.max_columns", 50, "display.max_rows", 200):
                return self._clip_text(result.to_string())

        if isinstance(result, pd.Series):
            with pd.option_context("display.max_rows", 200):
                return self._clip_text(result.to_string())

        return self._clip_text(repr(result))

    def _get_session(self, session_id: str) -> KernelSession:
        with self._lock:
            session = self._sessions.get(session_id)
        if not session:
            raise KeyError("Kernel session not found or expired.")
        return session

    def _get_upload(self, token: str) -> RegisteredPkl:
        with self._lock:
            upload = self._uploads.get(token)
        if not upload:
            raise KeyError("Uploaded PKL was not found or has expired.")
        return upload

    def _load_pickle(self, path: str) -> Any:
        with open(path, "rb") as handle:
            return pickle.load(handle)

    def _clip_text(self, value: str) -> str:
        if len(value) <= MAX_RENDER_CHARS:
            return value
        return value[:MAX_RENDER_CHARS] + "\n... output truncated ..."

    def _delete_file(self, path: str) -> None:
        try:
            os.unlink(path)
        except OSError:
            pass


kernel_manager = KernelManager()
