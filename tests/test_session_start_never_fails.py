"""D-225, achado da auditoria do PR #111: o hook SessionStart nunca falha.

Com o estado preso por muito tempo, `read_json` desiste com SystemExit (como a
escrita), que nao e Exception: o hook saia com 1 e quebrava a promessa dele.
"""

from __future__ import annotations

import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from conftest_paths import ensure_core_importable

ensure_core_importable()

import _cleanup  # noqa: E402
import _constants  # noqa: E402
import session_start  # noqa: E402


class SessionStartNeverFailsTests(unittest.TestCase):
    def _run(self, error: BaseException) -> tuple[int, str]:
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(_constants, "GUIA_DIR", Path(tmp)), \
                mock.patch.object(_cleanup, "scan", side_effect=error), contextlib.redirect_stdout(out):
            return session_start.main(), out.getvalue()

    def test_state_held_past_the_deadline_is_silent_success(self) -> None:
        self.assertEqual(self._run(SystemExit("tasks.json bloqueado por outro processo")), (0, ""))

    def test_any_other_error_is_still_silent_success(self) -> None:
        self.assertEqual(self._run(ValueError("json ruim")), (0, ""))

    def test_the_user_can_still_interrupt_it(self) -> None:
        with self.assertRaises(KeyboardInterrupt):
            self._run(KeyboardInterrupt())


if __name__ == "__main__":
    unittest.main()
