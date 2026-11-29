from __future__ import annotations
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

class APISpineContractTests(unittest.TestCase):
    def read(self, path):
        return (ROOT / path).read_text(encoding="utf-8")

    def test_app_shell_launches_before_background_startup_probe(self):
        main = self.read("owner_special/flutter_app/lib/main.dart")
        self.assertIn("runApp(OwnerFriendApp(api: api));", main)
        probe_call = "unawaited(_probeStartupInBackground(api, baseUrl));"
        self.assertIn(probe_call, main)
        self.assertLess(main.index("runApp(OwnerFriendApp(api: api));"), main.index(probe_call))

    def test_native_client_uses_one_api_base_url(self):
        main = self.read("owner_special/flutter_app/lib/main.dart")
        client = self.read("owner_special/flutter_app/lib/src/owner_api.dart")
        self.assertIn("RESEARCH_OS_API_BASE_URL", main)
        self.assertNotIn("RESEARCH_OS_FRIEND_URL", main)
        self.assertNotIn("researchOsBaseUrl", client)
        self.assertIn("$baseUrl/v1/ai/generate", client)

    def test_windows_service_passes_the_installed_friend_service_endpoint(self):
        service_host = self.read("tools/research_os_service/Program.cs")
        service_installer = self.read("scripts/research-os-service.ps1")
        api = self.read("tools/research_os_api/render_server.py")
        owner_installer = self.read("installer/research-os.iss")
        self.assertIn('Environment.GetEnvironmentVariable("RESEARCH_OS_FRIEND_URL") ?? "http://127.0.0.1:8790"', service_host)
        self.assertIn('RESEARCH_OS_FRIEND_URL=http://127.0.0.1:8790', service_installer)
        self.assertIn('os.getenv("RESEARCH_OS_FRIEND_URL", "http://127.0.0.1:8790")', api)
        self.assertIn("-Port 8790", owner_installer)
        self.assertNotIn("http://127.0.0.1:0", api)


    def test_windows_service_uses_v2_gateway_and_bootstraps_python_import_paths(self):
        service_host = self.read("tools/research_os_service/Program.cs")
        self.assertIn('Path.Combine(apiDir, "render_server.py")', service_host)
        self.assertIn('Path.Combine(packagedRoot, "tools", "research_os_api", "render_server.py")', service_host)
        self.assertIn('Path.Combine(configuredRoot, "tools", "research_os_api", "render_server.py")', service_host)
        self.assertIn('startInfo.Environment["RESEARCH_OS_REPO_ROOT"] = repoRoot;', service_host)
        self.assertIn('startInfo.Environment["PYTHONPATH"]', service_host)
        self.assertIn('Path.Combine(repoRoot, "owner_special")', service_host)
        self.assertNotIn('Path.Combine(apiDir, "server.py")', service_host)

    def test_friend_routes_are_gateway_proxied(self):
        server = self.read("tools/research_os_api/server.py")
        self.assertIn('if path.startswith("/owner/"):', server)
        self.assertIn("self._proxy_friend", server)
        self.assertIn('path == "/v1/launch-desk/run"', server)

    def test_google_and_qr_use_canonical_public_base(self):
        server = self.read("tools/research_os_api/server.py")
        identity = self.read("tools/research_os_api/google_identity.py")
        workspace = self.read("tools/research_os_api/google_oauth.py")
        for source in (server, identity, workspace):
            self.assertIn("RESEARCH_OS_API_BASE_URL", source)
            self.assertNotIn("RENDER_EXTERNAL_URL", source)

    def test_email_otp_is_disabled_from_active_auth_surfaces(self):
        api = self.read("tools/research_os_api/server.py")
        auth_routes = self.read("tools/research_os_api/server_auth_routes.py")
        web = self.read("apps/research_os_web/app.js")
        native = self.read("owner_special/flutter_app/lib/src/google_identity_page.dart")
        native_api = self.read("owner_special/flutter_app/lib/src/owner_api.dart")
        blueprint = self.read("render.yaml")
        env_example = self.read("tools/research_os_api/.env.example")
        docs = self.read("tools/research_os_api/README.md")
        self.assertNotIn("/v1/auth/email-otp/", api)
        self.assertNotIn("start_email_otp", api)
        self.assertNotIn("verify_email_otp", api)
        self.assertNotIn("email_otp", auth_routes)
        self.assertNotIn("Email OTP", web)
        self.assertNotIn("email-otp", web)
        self.assertNotIn("Email OTP", native)
        self.assertNotIn("_otp", native)
        self.assertNotIn("EmailOtp", native_api)
        self.assertNotIn("RESEARCH_OS_EMAIL_", blueprint)
        self.assertNotIn("RESEARCH_OS_EMAIL_", env_example)
        self.assertIn("Email OTP ถูกพักการใช้งานชั่วคราว", docs)
        self.assertIn("Google Sign-in", docs)
        self.assertIn("RESEARCH_OS_GEMINI_API_KEY", blueprint)
        self.assertIn("GEMINI_API_KEY", blueprint)
        self.assertIn("RESEARCH_OS_API_BASE_URL", self.read("owner_special/flutter_app/lib/main.dart"))

    def test_local_launcher_uses_loopback_and_dynamic_default_ports(self):
        launcher = self.read("scripts/start-research-os-local.ps1")
        self.assertIn('[string]$HostAddress = "127.0.0.1"', launcher)
        self.assertIn("[int]$Port = 0", launcher)
        self.assertIn("[int]$FriendPort = 0", launcher)
        self.assertIn("Get-FreeLoopbackPort", launcher)
        self.assertNotIn("[int]$Port = 8787", launcher)
        self.assertNotIn("[int]$FriendPort = 8790", launcher)

    def test_owner_desktop_startup_e2e_uses_the_api_gateway(self):
        workflow = self.read(".github/workflows/owner-special-friend.yml")
        self.assertIn("Start Friend service + API Spine and prove Owner Desktop startup", workflow)
        self.assertIn("tools/research_os_api/render_server.py", workflow)
        self.assertIn("$env:RESEARCH_OS_API_BASE_URL = $apiBase", workflow)
        self.assertIn("$env:RESEARCH_OS_FRIEND_URL = $friendUrl", workflow)
        self.assertIn("$apiBase/owner/health", workflow)
        self.assertIn("$apiBase/owner/status", workflow)
        self.assertIn("$apiBase/owner/provider", workflow)
        self.assertIn("OWNER_DESKTOP_STARTUP_E2E=PASS", workflow)
        self.assertIn("finally", workflow)
        self.assertIn("Stop-Process -Id $gateway.Id", workflow)
        self.assertIn("Stop-Process -Id $service.Id", workflow)

    def test_runtime_entrypoints_support_ephemeral_ports(self):
        api = self.read("tools/research_os_api/server.py")
        friend = self.read("owner_special/scripts/run_friend_service.py")
        self.assertIn('default=int(os.getenv("RESEARCH_OS_API_PORT", "0"))', api)
        self.assertIn('default=0)', friend)
        self.assertIn("server.server_address[1]", api)

    def test_native_uses_tailscale_while_public_web_uses_render_api(self):
        native_endpoint = "https://phakphumwir.tail4b06c9.ts.net"
        public_endpoint = "https://research-os-api-phakphoum-v0wf.onrender.com"
        native = self.read("owner_special/flutter_app/lib/main.dart")
        web = self.read("apps/research_os_web/app.js")
        self.assertIn(native_endpoint, native)
        self.assertNotIn("onrender.com", native.lower())
        self.assertIn(public_endpoint, web)
        self.assertNotIn(".ts.net", web)

    def test_local_launcher_automatically_updates_and_verifies_tailscale_serve(self):
        launcher = self.read("scripts/start-research-os-local.ps1")
        serve = self.read("scripts/configure-research-os-tailscale-serve.ps1")
        self.assertIn("configure-research-os-tailscale-serve.ps1", launcher)
        self.assertIn("-ApiPort $Port", launcher)
        self.assertIn("Get-FreeLoopbackPort", launcher)
        self.assertIn("$tailscalePath serve --bg", serve)
        self.assertIn("status --json", serve)
        self.assertIn("serve status", serve)
        self.assertIn("phakphumwir.tail4b06c9.ts.net", serve)
        self.assertIn("127.0.0.1:$ApiPort", serve)
        self.assertNotIn("point its local backend", launcher)

if __name__ == "__main__":
    unittest.main()
