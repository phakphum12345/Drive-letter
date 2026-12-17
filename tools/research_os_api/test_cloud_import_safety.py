from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
API_ROOT = REPO_ROOT / "tools" / "research_os_api"


class CloudImportSafetyTests(unittest.TestCase):
    def _run_isolated(
        self, script: str, *, backend: str | None = None, home: str | None = None
    ) -> subprocess.CompletedProcess[str]:
        env = os.environ.copy()
        env["PYTHONPATH"] = os.pathsep.join(
            [str(API_ROOT), str(REPO_ROOT), env.get("PYTHONPATH", "")]
        ).rstrip(os.pathsep)
        env["RENDER"] = "true"
        if home is not None:
            env["HOME"] = home
            env["USERPROFILE"] = home
        env.pop("RESEARCH_OS_RUNTIME_MODE", None)
        env.pop("RESEARCH_OS_ORCHESTRATION_BACKEND", None)
        env.pop("RESEARCH_OS_DATABASE_URL", None)
        if backend is not None:
            env["RESEARCH_OS_ORCHESTRATION_BACKEND"] = backend
        return subprocess.run(
            [sys.executable, "-c", script],
            cwd=REPO_ROOT,
            env=env,
            text=True,
            capture_output=True,
            check=False,
            timeout=20,
        )

    def test_importing_cloud_handlers_does_not_initialize_backend(self) -> None:
        result = self._run_isolated(
            "import agent_server, render_server; "
            "assert agent_server.ORCHESTRATOR is None"
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_importing_cloud_handlers_does_not_create_legacy_runtime_storage(self) -> None:
        with tempfile.TemporaryDirectory() as home:
            result = self._run_isolated(
                "from pathlib import Path\n"
                "import agent_orchestrator, agent_runtime, agent_server, render_server\n"
                "assert agent_server.ORCHESTRATOR is None\n"
                "assert agent_orchestrator.ORCHESTRATOR is None\n"
                "assert agent_runtime.RUNTIME is None\n"
                "assert not (Path.home() / 'ResearchOSData' / 'agents').exists()",
                home=home,
            )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_cloud_startup_without_database_backend_fails_closed(self) -> None:
        result = self._run_isolated(
            "import agent_server\n"
            "try: agent_server.configure_orchestrator()\n"
            "except RuntimeError as exc:\n"
            " assert 'requires explicit RESEARCH_OS_ORCHESTRATION_BACKEND=database' in str(exc)\n"
            "else: raise AssertionError('Cloud startup unexpectedly accepted missing backend')\n"
            "assert agent_server.ORCHESTRATOR is None"
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_cloud_database_startup_failure_does_not_fall_back(self) -> None:
        result = self._run_isolated(
            "import agent_server\n"
            "try: agent_server.configure_orchestrator()\n"
            "except RuntimeError as exc:\n"
            " assert 'must point to PostgreSQL in cloud mode' in str(exc)\n"
            " assert agent_server.ORCHESTRATOR is None\n"
            "else: raise AssertionError('Cloud startup unexpectedly accepted unavailable database')",
            backend="database",
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
