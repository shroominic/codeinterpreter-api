"""Unit tests for MiniMax provider integration."""

import os
from unittest.mock import MagicMock, patch

import pytest


class TestMiniMaxConfig:
    """Test MiniMax API key configuration in settings."""

    def test_minimax_api_key_default_none(self):
        """MINIMAX_API_KEY should default to None."""
        with patch.dict(os.environ, {}, clear=True):
            from codeinterpreterapi.config import CodeInterpreterAPISettings

            s = CodeInterpreterAPISettings()
            assert s.MINIMAX_API_KEY is None

    def test_minimax_api_key_from_env(self):
        """MINIMAX_API_KEY should be loadable from environment."""
        with patch.dict(os.environ, {"MINIMAX_API_KEY": "test-key-123"}, clear=False):
            from codeinterpreterapi.config import CodeInterpreterAPISettings

            s = CodeInterpreterAPISettings()
            assert s.MINIMAX_API_KEY == "test-key-123"


class TestMiniMaxLLMSelection:
    """Test _choose_llm selects MiniMax when MINIMAX_API_KEY is set."""

    def _make_session(self):
        from codeinterpreterapi.session import CodeInterpreterSession

        session = CodeInterpreterSession.__new__(CodeInterpreterSession)
        session.verbose = False
        return session

    def _setup_minimax_settings(self, mock_settings, **overrides):
        mock_settings.AZURE_OPENAI_API_KEY = None
        mock_settings.AZURE_API_BASE = None
        mock_settings.AZURE_API_VERSION = None
        mock_settings.AZURE_DEPLOYMENT_NAME = None
        mock_settings.OPENAI_API_KEY = None
        mock_settings.ANTHROPIC_API_KEY = None
        mock_settings.MINIMAX_API_KEY = "test-minimax-key"
        mock_settings.MODEL = "gpt-3.5-turbo"
        mock_settings.TEMPERATURE = 0.03
        mock_settings.REQUEST_TIMEOUT = 180
        mock_settings.MAX_RETRY = 3
        mock_settings.DEBUG = False
        mock_settings.CUSTOM_PACKAGES = []
        mock_settings.SYSTEM_MESSAGE = MagicMock()
        for k, v in overrides.items():
            setattr(mock_settings, k, v)

    @patch("codeinterpreterapi.session.settings")
    def test_choose_llm_minimax_default_model(self, mock_settings):
        """When MINIMAX_API_KEY is set, _choose_llm should return ChatOpenAI with MiniMax config."""
        self._setup_minimax_settings(mock_settings)
        session = self._make_session()

        llm = session._choose_llm()

        from langchain_openai import ChatOpenAI

        assert isinstance(llm, ChatOpenAI)
        assert llm.model_name == "MiniMax-M2.5"
        assert str(llm.openai_api_base) == "https://api.minimax.io/v1"

    @patch("codeinterpreterapi.session.settings")
    def test_choose_llm_minimax_custom_model(self, mock_settings):
        """When MODEL contains 'minimax', it should be used directly."""
        self._setup_minimax_settings(mock_settings, MODEL="MiniMax-M2.5-highspeed")
        session = self._make_session()

        llm = session._choose_llm()

        assert llm.model_name == "MiniMax-M2.5-highspeed"

    @patch("codeinterpreterapi.session.settings")
    def test_choose_llm_minimax_model_with_MiniMax_prefix(self, mock_settings):
        """When MODEL starts with 'MiniMax', it should be used directly."""
        self._setup_minimax_settings(mock_settings, MODEL="MiniMax-M2.5")
        session = self._make_session()

        llm = session._choose_llm()

        assert llm.model_name == "MiniMax-M2.5"

    @patch("codeinterpreterapi.session.settings")
    def test_choose_llm_minimax_temperature_clamping_low(self, mock_settings):
        """Temperature below 0.01 should be clamped to 0.01 for MiniMax."""
        self._setup_minimax_settings(mock_settings, MODEL="MiniMax-M2.5", TEMPERATURE=0.0)
        session = self._make_session()

        llm = session._choose_llm()

        assert llm.temperature == 0.01

    @patch("codeinterpreterapi.session.settings")
    def test_choose_llm_minimax_temperature_clamping_high(self, mock_settings):
        """Temperature above 1.0 should be clamped to 1.0 for MiniMax."""
        self._setup_minimax_settings(mock_settings, MODEL="MiniMax-M2.5", TEMPERATURE=2.0)
        session = self._make_session()

        llm = session._choose_llm()

        assert llm.temperature == 1.0

    @patch("codeinterpreterapi.session.settings")
    def test_choose_llm_minimax_temperature_passthrough(self, mock_settings):
        """Temperature within range should pass through unchanged."""
        self._setup_minimax_settings(mock_settings, MODEL="MiniMax-M2.5", TEMPERATURE=0.5)
        session = self._make_session()

        llm = session._choose_llm()

        assert llm.temperature == 0.5

    @patch("codeinterpreterapi.session.settings")
    def test_choose_llm_minimax_not_chosen_when_openai_set(self, mock_settings):
        """MiniMax should not be chosen when OpenAI key is also set (OpenAI takes priority)."""
        self._setup_minimax_settings(mock_settings, OPENAI_API_KEY="sk-openai-key", MODEL="gpt-3.5-turbo")
        session = self._make_session()

        llm = session._choose_llm()

        from langchain_openai import ChatOpenAI

        assert isinstance(llm, ChatOpenAI)
        # OpenAI does not set base_url to MiniMax endpoint
        base_url = str(llm.openai_api_base) if llm.openai_api_base else ""
        assert "minimax" not in base_url.lower()

    @patch("codeinterpreterapi.session.settings")
    def test_choose_llm_raises_without_any_key(self, mock_settings):
        """Should raise ValueError when no API key is configured."""
        self._setup_minimax_settings(mock_settings, MINIMAX_API_KEY=None)
        session = self._make_session()

        with pytest.raises(ValueError, match="API key"):
            session._choose_llm()

    @patch("codeinterpreterapi.session.settings")
    def test_minimax_uses_chatopenai_for_agent_compat(self, mock_settings):
        """MiniMax returns ChatOpenAI instance, compatible with OpenAIFunctionsAgent."""
        self._setup_minimax_settings(mock_settings, MODEL="MiniMax-M2.5", TEMPERATURE=0.5)
        session = self._make_session()

        from langchain_openai import ChatOpenAI

        llm = session._choose_llm()
        assert isinstance(llm, ChatOpenAI)

    @patch("codeinterpreterapi.session.settings")
    def test_minimax_timeout_and_retries(self, mock_settings):
        """MiniMax should pass through timeout and max_retries settings."""
        self._setup_minimax_settings(
            mock_settings,
            MODEL="MiniMax-M2.5",
            TEMPERATURE=0.5,
            REQUEST_TIMEOUT=300,
            MAX_RETRY=5,
        )
        session = self._make_session()

        llm = session._choose_llm()

        assert llm.request_timeout == 300
        assert llm.max_retries == 5
