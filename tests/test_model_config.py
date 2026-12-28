"""Local inference and credential isolation."""
import asyncio
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from model_config import resolve
from llm_client import answer_text
from translator import Translator


@patch.dict(os.environ, {"OPENAI_API_KEY": "cloud-secret"}, clear=True)
class ModelTests(unittest.TestCase):
    def test_presets_ignore_cloud_credentials(self):
        for provider, port in (("ollama", 11434), ("lmstudio", 1234), ("vllm", 8001)):
            config = resolve(provider, model="my-model")
            self.assertEqual(config.url, f"http://127.0.0.1:{port}/v1")
            self.assertEqual(config.key, "local")
            self.assertTrue(config.local)
            with config.client() as client:
                self.assertFalse(client._client.follow_redirects)
                self.assertFalse(client._client.trust_env)

    def test_configured_local_server(self):
        os.environ.update(LLM_PROVIDER="ollama", OPENAI_MODEL="default",
                          LLM_API_KEY="private-key", LLM_LOCAL_HOST="host.docker.internal")
        self.assertEqual(resolve().model, "default")
        config = resolve(model="other")
        self.assertEqual(config.model, "other")
        self.assertEqual(config.key, "private-key")
        self.assertNotIn(config.key, repr(config))
        self.assertEqual(config.url, "http://host.docker.internal:11434/v1")
        self.assertEqual(resolve("ollama", "http://localhost:11434", model="x").url, config.url)

    def test_no_inherited_credentials_for_custom_endpoints(self):
        self.assertEqual(resolve().key, "cloud-secret")
        with self.assertRaises(ValueError):
            resolve(base_url="https://example.org/v1")
        self.assertEqual(resolve("custom", "http://localhost:1234", model="x").key, "local")

    def test_local_validation(self):
        self.assertTrue(resolve("ollama", discovery=True).local)
        for url, model in [("", ""), ("", "x:cloud"), ("", "x-cloud"),
                           ("https://example.org", "x"), ("http://localhost@other", "x"),
                           ("http://localhost:1234?key=test", "x")]:
            with self.assertRaises(ValueError):
                resolve("ollama", url, model=model)

    def test_local_failure_is_visible(self):
        translator = Translator(config=resolve("ollama", model="test"))
        with patch("translator.complete_text", side_effect=RuntimeError("offline")) as call:
            with self.assertRaisesRegex(RuntimeError, "offline"):
                asyncio.run(translator.translate_text("Hello, how are you?", "zh", "en"))
            call.assert_called_once()
        translator.client.close()

    def test_reasoning_is_not_an_answer(self):
        self.assertEqual(answer_text(" <think>unfinished"), "")
        self.assertEqual(answer_text("<think>reasoning</think>\nOK"), "OK")
