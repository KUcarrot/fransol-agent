"""기본 모델 구성, 모델별 선택, .env 우선순위를 검증한다."""

import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import config


class ConfigTest(unittest.TestCase):
    @patch.dict(os.environ, clear=True)
    def test_default_and_independent_provider_switches(self):
        for intent, llm in (
            ("jeff", "ollama"),
            ("jev", "ollama"),
            ("jeff", "claude"),
            ("jev", "claude"),
            ("none", "none"),
        ):
            overrides = {}
            if intent != "jeff":
                overrides["INTENT_PROVIDER"] = intent
            if llm != "ollama":
                overrides["LLM_PROVIDER"] = llm
            with self.subTest(intent=intent, llm=llm), patch.dict(os.environ, overrides):
                self.assertEqual(config.intent_provider(), intent)
                self.assertEqual(config.llm_provider(), llm)

    @patch.dict(os.environ, clear=True)
    def test_each_provider_uses_its_own_model_unless_overridden(self):
        self.assertEqual(config.llm_model("claude"), "claude-sonnet-5-5")
        self.assertEqual(config.llm_timeout(), 30)
        os.environ.update(OLLAMA_MODEL="local-model", CLAUDE_MODEL="claude-model")
        self.assertEqual(config.llm_model("ollama"), "local-model")
        self.assertEqual(config.llm_model("claude"), "claude-model")
        os.environ["LLM_MODEL"] = "explicit-model"
        self.assertEqual(config.llm_model("claude"), "explicit-model")
        os.environ["LLM_TIMEOUT"] = "45"
        self.assertEqual(config.llm_timeout(), 45)

    def test_process_environment_overrides_dotenv(self):
        with TemporaryDirectory() as temporary:
            directory = Path(temporary)
            (directory / "config.py").write_bytes(Path(config.__file__).read_bytes())
            (directory / ".env").write_text(
                "INTENT_PROVIDER=jeff\nLLM_PROVIDER=claude\n", encoding="utf-8-sig"
            )
            env = {**os.environ, "INTENT_PROVIDER": "jev"}
            for name in ("LLM_PROVIDER", "AGENT_MODE", "PYTHON_DOTENV_DISABLED"):
                env.pop(name, None)
            command = "import config; print(config.intent_provider(), config.llm_provider())"
            process = subprocess.run(
                [sys.executable, "-c", command],
                cwd=directory,
                env=env,
                check=True,
                capture_output=True,
                encoding="utf-8",
            )
        self.assertEqual(process.stdout.strip(), "jev claude")


if __name__ == "__main__":
    unittest.main()
