"""
Sandbox backends for CodeInterpreterAPI sessions.

Historically the only sandbox was CodeBox (`codeboxapi.CodeBox`), and
`session.py` talked to it directly. This module keeps that exact call
surface (`start`, `run`, `upload`, `download`, `install`, `list_files`,
`status`, `stop`, plus the `a*` async variants) behind a small factory so a
session can run on a different sandbox provider without changing the rest
of the code:

- ``codebox`` (default): the original `codeboxapi.CodeBox`, unchanged.
- ``floo``: a Floo sandbox, via the `floo-sandbox` Python SDK
  (https://pypi.org/project/floo-sandbox/). Floo runs isolated
  code-execution sandboxes through its API; get a key at
  https://getfloo.com and set `FLOO_KEY` (the SDK reads it as
  `FLOO_API_KEY`, which `FlooBox` sets from `FLOO_KEY` when present).

Select the backend with the `SANDBOX_BACKEND` setting / env var.
"""

import asyncio
import json
import os
from typing import Any, Optional
from uuid import UUID

from codeboxapi import CodeBox  # type: ignore
from codeboxapi.schema import CodeBoxFile, CodeBoxOutput, CodeBoxStatus  # type: ignore

from codeinterpreterapi.config import settings

# In-sandbox helper script used by FlooBox. A Floo sandbox runs one-off
# commands (`Sandbox.exec`) rather than a persistent Jupyter kernel like
# CodeBox, so this runner keeps the kernel feel CodeInterpreterAPI expects:
# it execs the submitted code in a namespace dict, captures stdout, and
# pickles back every namespace value that can be pickled, so variables
# survive between `run()` calls. Files survive naturally in the sandbox
# filesystem. IPython magics and automatic image output are not reproduced.
_RUNNER = '''
import io
import json
import pickle
import sys
import traceback
from contextlib import redirect_stderr, redirect_stdout

code_path, result_path, state_path = sys.argv[1], sys.argv[2], sys.argv[3]

try:
    with open(state_path, "rb") as f:
        namespace = pickle.load(f)
except Exception:
    namespace = {"__builtins__": __builtins__}

with open(code_path) as f:
    code = f.read()

buffer = io.StringIO()
try:
    with redirect_stdout(buffer), redirect_stderr(buffer):
        exec(compile(code, "<floo>", "exec"), namespace)
    output = {"type": "result", "content": buffer.getvalue()}
except Exception:
    output = {
        "type": "error",
        "content": buffer.getvalue() + traceback.format_exc(),
    }

saved = {}
for key, value in namespace.items():
    if key == "__builtins__":
        continue
    try:
        pickle.dumps(value)
        saved[key] = value
    except Exception:
        pass
try:
    with open(state_path, "wb") as f:
        pickle.dump(saved, f)
except Exception:
    pass

with open(result_path, "w") as f:
    json.dump(output, f)
'''

_RUNNER_PATH = "_floo_runner.py"
_CODE_PATH = "_floo_code.py"
_RESULT_PATH = "_floo_result.json"
_STATE_PATH = "_floo_state.pkl"


class FlooBox:
    """
    A CodeBox-shaped wrapper around a Floo sandbox.

    Implements the subset of the `codeboxapi.CodeBox` interface that
    `CodeInterpreterSession` (and `CodeBoxChatMessageHistory`) use, backed
    by `floo_sandbox.Sandbox`. The `floo-sandbox` package is imported lazily
    so it stays an optional dependency (`codeinterpreterapi[floo]`).
    """

    def __init__(self, requirements: Optional[list[str]] = None) -> None:
        if settings.FLOO_KEY and not os.environ.get("FLOO_API_KEY"):
            # The floo-sandbox SDK reads its key from FLOO_API_KEY.
            os.environ["FLOO_API_KEY"] = settings.FLOO_KEY
        self.requirements = requirements or []
        self._sandbox: Any = None
        self._session_id: Optional[str] = None

    @classmethod
    def from_id(cls, session_id: Any) -> "FlooBox":
        from floo_sandbox import Sandbox

        box = cls()
        box._sandbox = Sandbox.from_id(str(session_id))
        box._session_id = str(session_id)
        return box

    @property
    def session_id(self) -> Optional[Any]:
        if self._session_id is not None:
            return self._session_id
        if self._sandbox is not None:
            return self._sandbox.object_id
        return None

    # lifecycle ---------------------------------------------------------

    def start(self) -> CodeBoxStatus:
        from floo_sandbox import App, Sandbox

        app = App.lookup(settings.FLOO_APP_NAME, create_if_missing=True)
        self._sandbox = Sandbox.create(app=app)
        self._session_id = self._sandbox.object_id
        self._sandbox.filesystem.write_text(_RUNNER, _RUNNER_PATH)
        return CodeBoxStatus(status="running")

    async def astart(self) -> CodeBoxStatus:
        return await asyncio.to_thread(self.start)

    def stop(self) -> CodeBoxStatus:
        if self._sandbox is not None:
            self._sandbox.terminate()
            self._sandbox = None
        return CodeBoxStatus(status="stopped")

    async def astop(self) -> CodeBoxStatus:
        return await asyncio.to_thread(self.stop)

    def status(self) -> str:
        if self._sandbox is None:
            return "stopped"
        return "running" if self._sandbox.poll() is None else "stopped"

    async def astatus(self) -> str:
        return await asyncio.to_thread(self.status)

    # execution ---------------------------------------------------------

    def _exec_collect(self, *args: str) -> str:
        process = self._sandbox.exec(*args)
        process.wait()
        out = process.stdout.read() or ""
        err = process.stderr.read() or ""
        return out + err

    def run(self, code: str) -> CodeBoxOutput:
        if self._sandbox is None:
            self.start()
        stripped = code.strip()
        if stripped.startswith("!"):
            # IPython shell escape, e.g. the session's `!pip install ...`.
            content = self._exec_collect("bash", "-c", stripped[1:])
            return CodeBoxOutput(type="result", content=content)
        self._sandbox.filesystem.write_text(code, _CODE_PATH)
        self._exec_collect(
            "python3", _RUNNER_PATH, _CODE_PATH, _RESULT_PATH, _STATE_PATH
        )
        result = json.loads(self._sandbox.filesystem.read_text(_RESULT_PATH))
        return CodeBoxOutput(type=result["type"], content=result["content"])

    async def arun(self, code: str) -> CodeBoxOutput:
        return await asyncio.to_thread(self.run, code)

    def install(self, package: str) -> None:
        if self._sandbox is None:
            self.start()
        self._exec_collect("python3", "-m", "pip", "install", "-q", package)

    async def ainstall(self, package: str) -> None:
        await asyncio.to_thread(self.install, package)

    # files -------------------------------------------------------------

    def upload(self, filename: str, content: bytes) -> None:
        if self._sandbox is None:
            self.start()
        self._sandbox.filesystem.write_bytes(content, filename)

    async def aupload(self, filename: str, content: bytes) -> None:
        await asyncio.to_thread(self.upload, filename, content)

    def download(self, filename: str) -> CodeBoxFile:
        content = self._sandbox.filesystem.read_bytes(filename)
        return CodeBoxFile(name=filename, content=content)

    async def adownload(self, filename: str) -> CodeBoxFile:
        return await asyncio.to_thread(self.download, filename)

    def list_files(self) -> list[Any]:
        if self._sandbox is None:
            return []
        return self._sandbox.filesystem.list_files("/")


def create_sandbox(requirements: Optional[list[str]] = None) -> Any:
    """Return the sandbox object for the configured backend."""
    if settings.SANDBOX_BACKEND == "floo":
        return FlooBox(requirements=requirements)
    if settings.SANDBOX_BACKEND == "codebox":
        return CodeBox(requirements=requirements)
    raise ValueError(
        f"Unknown SANDBOX_BACKEND {settings.SANDBOX_BACKEND!r}, "
        "expected 'codebox' or 'floo'."
    )


def sandbox_from_id(session_id: UUID) -> Any:
    """Reconnect to an existing sandbox for the configured backend."""
    if settings.SANDBOX_BACKEND == "floo":
        return FlooBox.from_id(session_id)
    return CodeBox.from_id(session_id)
