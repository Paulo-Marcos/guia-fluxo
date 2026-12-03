"""D-225: a leitura espera a troca do arquivo, e o log do executor sai na hora.

- No Windows a leitura de `queue.json`/`tasks.json` devolve PermissionError
  enquanto outro processo faz o `os.replace`: contencao passageira, como a da
  escrita (D-132). Sem repetir, um `queue add` morria no meio (CI do PR #108).
- O executor destacado escrevia o log no buffer: o texto so chegava ao disco no
  fim do processo, depois de o lease sumir (main vermelha em e92c226).
- `_thaw` gravava a fila a cada integracao verde, mesmo sem congelamento.
"""

from __future__ import annotations

import json
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from conftest_paths import ensure_core_importable

ensure_core_importable()

import _executor  # noqa: E402
import _executor_spawn  # noqa: E402
import _merge_queue  # noqa: E402
import _state  # noqa: E402


class _TempDirTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)


def _busy(method: str, times: int) -> Any:
    """`Path.<method>` nega acesso nas primeiras `times` chamadas, como o Windows no meio da troca."""
    real = getattr(Path, method)
    left = [times]

    def flaky(path: Path, *args: Any, **kwargs: Any) -> Any:
        if path.suffix == ".json" and left[0] > 0:
            left[0] -= 1
            raise PermissionError(13, "Permission denied", str(path))
        return real(path, *args, **kwargs)

    return mock.patch.object(Path, method, flaky)


class ReadWaitsForTheSwapTests(_TempDirTest):
    def setUp(self) -> None:
        super().setUp()
        self.queue = self.dir / "queue.json"
        self.queue.write_text(json.dumps({"items": [{"id": "D-001"}]}), encoding="utf-8")
        for name, value in (("QUEUE_FILE", self.queue), ("LOCK_FILE", self.dir / "queue.lock")):
            patcher = mock.patch.object(_merge_queue, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_queue_load_waits_while_the_file_is_being_swapped(self) -> None:
        with _busy("read_text", 2):
            self.assertEqual(_merge_queue.load()["items"], [{"id": "D-001"}])

    def test_queue_load_waits_when_even_the_existence_check_is_denied(self) -> None:
        with _busy("exists", 1):
            self.assertEqual(_merge_queue.load()["items"], [{"id": "D-001"}])

    def test_read_json_waits_while_the_file_is_being_swapped(self) -> None:
        with _busy("read_text", 2):
            self.assertEqual(_state.read_json(self.queue, {})["items"], [{"id": "D-001"}])

    def test_read_json_waits_when_even_the_existence_check_is_denied(self) -> None:
        with _busy("exists", 1):
            self.assertEqual(_state.read_json(self.queue, {})["items"], [{"id": "D-001"}])

    def test_a_denial_that_never_ends_is_refused_naming_the_file(self) -> None:
        with _busy("read_text", 10_000), mock.patch.object(_state, "LOCK_TIMEOUT_SECONDS", 0.05), \
                mock.patch.object(_merge_queue, "LOCK_TIMEOUT_SECONDS", 0.05):
            with self.assertRaisesRegex(SystemExit, "queue.json"):
                _state.read_json(self.queue, {})
            with self.assertRaisesRegex(SystemExit, "ler a fila"):
                _merge_queue.load()

    def test_missing_files_still_read_as_the_default(self) -> None:
        self.queue.unlink()
        self.assertEqual(_merge_queue.load()["items"], [])
        self.assertEqual(_state.read_json(self.queue, {"padrao": 1}), {"padrao": 1})


class ExecutorLogIsWrittenAsItHappensTests(_TempDirTest):
    def test_the_line_is_on_disk_while_the_executor_is_still_running(self) -> None:
        """Um executor de mentira imprime, solta o lease e fica vivo ate o teste mandar sair."""
        engine = self.dir / "core" / "src" / "guia.py"
        engine.parent.mkdir(parents=True)
        (self.dir / "lease").write_text("x", encoding="utf-8")
        engine.write_text(textwrap.dedent("""
            import time
            from pathlib import Path
            print("D-001: integrada (PR #1).")
            Path("lease").unlink()
            limite = time.monotonic() + 60
            while not Path("pode-sair").exists() and time.monotonic() < limite:
                time.sleep(0.02)
        """), encoding="utf-8")
        process, _engine = _executor_spawn.spawn_executor(self.dir, Path("executor.log"))
        try:
            limit = time.monotonic() + 30
            while (self.dir / "lease").exists() and time.monotonic() < limit:
                time.sleep(0.02)
            self.assertFalse((self.dir / "lease").exists(), "o executor de mentira nao rodou")
            self.assertIsNone(process.poll(), "o processo ainda esta vivo")
            self.assertIn("D-001: integrada", (self.dir / "executor.log").read_text(encoding="utf-8"))
        finally:
            (self.dir / "pode-sair").write_text("x", encoding="utf-8")
            process.wait(timeout=60)


class ThawWritesOnlyWhenFrozenTests(_TempDirTest):
    def setUp(self) -> None:
        super().setUp()
        self.queue = self.dir / "queue.json"
        for name, value in (("QUEUE_FILE", self.queue), ("LOCK_FILE", self.dir / "queue.lock")):
            patcher = mock.patch.object(_merge_queue, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_green_main_without_a_freeze_does_not_write_the_queue(self) -> None:
        _executor._thaw("a" * 40, "verde")
        self.assertFalse(self.queue.exists(), "nada a descongelar: a fila nao e gravada")

    def test_a_freeze_from_before_d216_is_not_written_either(self) -> None:
        self.queue.write_text(json.dumps({"frozenReason": "antigo"}), encoding="utf-8")
        before = self.queue.read_bytes()
        _executor._thaw("a" * 40, "verde")
        self.assertEqual(self.queue.read_bytes(), before)

    def test_a_freeze_by_the_main_ci_is_still_thawed(self) -> None:
        self.queue.write_text(json.dumps({"frozenReason": "main vermelha", "frozen": {"by": "main-ci"}}),
                              encoding="utf-8")
        _executor._thaw("a" * 40, "verde")
        data = _merge_queue.load()
        self.assertIsNone(data["frozenReason"])
        self.assertIsNone(data["frozen"])


if __name__ == "__main__":
    unittest.main()
