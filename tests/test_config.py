import os
import unittest
from unittest.mock import patch

from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from config import get_llm


class GroqConfigurationTests(unittest.TestCase):
    def test_groq_model_can_invoke_without_global_langchain_errors(self):
        with patch.dict(
            os.environ,
            {
                "LLM_PROVIDER": "groq",
                "GROQ_MODEL": "openai/gpt-oss-120b",
                "GROQ_API_KEY": "test-key",
            },
        ):
            model = get_llm(temperature=0)

        result = ChatResult(
            generations=[ChatGeneration(message=AIMessage(content="OK"))]
        )
        with patch.object(type(model), "_generate", return_value=result):
            response = model.invoke("Reply with OK.")

        self.assertEqual(response.content, "OK")
        self.assertEqual(model.default_headers["User-Agent"], "curl/8.7.1")
        self.assertEqual(model.max_retries, 2)


class GoogleConfigurationTests(unittest.TestCase):
    def test_google_model_fails_fast_on_slow_requests(self):
        with patch.dict(
            os.environ,
            {
                "LLM_PROVIDER": "google",
                "GOOGLE_MODEL": "gemini-test",
                "GOOGLE_API_KEY": "test-key",
            },
        ):
            model = get_llm(temperature=0)

        self.assertEqual(model.timeout, 30)
        self.assertEqual(model.max_retries, 1)


if __name__ == "__main__":
    unittest.main()
