import os, unittest
from unittest.mock import patch
from tools.research_os_ai_provider_connection import inspect, _configured

class AIProviderConnectionTests(unittest.TestCase):
 def test_openai_not_connected_is_secret_safe(self):
  with patch.dict(os.environ,{},clear=True):
   item=_configured("openai")
  self.assertEqual(item.state,"NOT_CONNECTED")
  self.assertFalse(item.secret_exposed)
  self.assertFalse(item.api_fallback_available)

 def test_gemini_configured_when_secret_and_model_exist(self):
  with patch.dict(os.environ,{"RESEARCH_OS_GEMINI_API_KEY":"secret","RESEARCH_OS_GEMINI_MODEL":"gemini-test"},clear=True):
   item=_configured("gemini")
  self.assertEqual(item.state,"CONFIGURED")
  self.assertFalse(item.secret_exposed)

 def test_gemini_accepts_render_secret_alias(self):
  with patch.dict(os.environ,{"GEMINI_API_KEY":"secret","RESEARCH_OS_GEMINI_MODEL":"gemini-3-flash-preview"},clear=True):
   item=_configured("gemini")
  # Credentials and model prove configuration only; no live health check is performed.
  self.assertEqual(item.state,"CONFIGURED")
  self.assertTrue(item.endpoint_configured)
  self.assertTrue(item.api_fallback_available)
  self.assertFalse(item.secret_exposed)

 def test_inspect_never_contains_secret(self):
  with patch.dict(os.environ,{"RESEARCH_OS_OPENAI_API_KEY":"TOP-SECRET","RESEARCH_OS_OPENAI_MODEL":"gpt-test"},clear=True):
   report=inspect()
  self.assertNotIn("TOP-SECRET",str(report))
  self.assertTrue(report["safe"])

if __name__=="__main__":
 unittest.main()
