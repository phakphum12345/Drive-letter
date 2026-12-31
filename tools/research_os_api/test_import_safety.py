from __future__ import annotations

import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

API_DIR = Path(__file__).resolve().parent


class ImportSafetyTests(unittest.TestCase):
    def test_server_modules_import_in_cloud_mode_without_initializing_backend(self) -> None:
        env = os.environ.copy()
        env.update({
            "RENDER": "true",
            "RESEARCH_OS_RUNTIME_MODE": "local",
            "RESEARCH_OS_ORCHESTRATION_BACKEND": "",
            "RESEARCH_OS_DATABASE_URL": "",
        })
        for module in ("agent_server", "render_server", "v2_server"):
            result = subprocess.run(
                [sys.executable, "-c", f"import {module}"],
                cwd=API_DIR,
                env=env,
                text=True,
                capture_output=True,
            )
            self.assertEqual(
                result.returncode,
                0,
                f"importing {module} in cloud mode raised: {result.stderr}",
            )

    def test_cloud_startup_still_fails_closed_before_serving(self) -> None:
        import agent_server

        with patch.dict(os.environ, {
            "RENDER": "true",
            "RESEARCH_OS_RUNTIME_MODE": "local",
            "RESEARCH_OS_ORCHESTRATION_BACKEND": "",
            "RESEARCH_OS_DATABASE_URL": "",
        }, clear=False):
            with self.assertRaisesRegex(RuntimeError, "explicit RESEARCH_OS_ORCHESTRATION_BACKEND"):
                agent_server._initialize_orchestrator()

    def test_render_main_fails_closed_before_binding_server_in_cloud_mode(self) -> None:
        import render_server
        import agent_server

        with patch.dict(os.environ, {
            "RENDER": "true",
            "RESEARCH_OS_RUNTIME_MODE": "local",
            "RESEARCH_OS_ORCHESTRATION_BACKEND": "",
            "RESEARCH_OS_DATABASE_URL": "",
        }, clear=False):
            with patch.object(agent_server, "ORCHESTRATOR", agent_server._LazyOrchestrator()):
                with patch.object(render_server, "ThreadingHTTPServer") as server_factory:
                    with self.assertRaisesRegex(RuntimeError, "explicit RESEARCH_OS_ORCHESTRATION_BACKEND"):
                        render_server.main()
                    server_factory.assert_not_called()


if __name__ == "__main__":
    unittest.main()
