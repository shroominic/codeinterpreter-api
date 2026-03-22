"""Integration tests for MiniMax provider.

These tests require a valid MINIMAX_API_KEY environment variable.
Run with: MINIMAX_API_KEY=your-key pytest tests/test_minimax_integration.py -v
"""

import os

import pytest

# Skip all tests in this module if MINIMAX_API_KEY is not set
pytestmark = pytest.mark.skipif(
    not os.environ.get("MINIMAX_API_KEY"),
    reason="MINIMAX_API_KEY not set",
)


class TestMiniMaxIntegration:
    """Integration tests that call the MiniMax API."""

    def test_minimax_llm_creation(self):
        """Test that a ChatOpenAI instance with MiniMax config can be created."""
        from langchain_openai import ChatOpenAI

        llm = ChatOpenAI(
            model="MiniMax-M2.5",
            api_key=os.environ["MINIMAX_API_KEY"],
            base_url="https://api.minimax.io/v1",
            temperature=0.5,
        )
        assert llm is not None
        assert llm.model_name == "MiniMax-M2.5"

    def test_minimax_simple_completion(self):
        """Test that MiniMax can generate a simple completion."""
        from langchain_openai import ChatOpenAI

        llm = ChatOpenAI(
            model="MiniMax-M2.5",
            api_key=os.environ["MINIMAX_API_KEY"],
            base_url="https://api.minimax.io/v1",
            temperature=0.5,
        )
        response = llm.invoke("What is 2+2? Answer with just the number.")
        assert response.content is not None
        assert "4" in response.content

    def test_minimax_session_choose_llm(self):
        """Test that CodeInterpreterSession selects MiniMax when configured."""
        from unittest.mock import patch, MagicMock

        from langchain_openai import ChatOpenAI

        from codeinterpreterapi.config import CodeInterpreterAPISettings

        with patch.dict(os.environ, {
            "MINIMAX_API_KEY": os.environ["MINIMAX_API_KEY"],
            "OPENAI_API_KEY": "",
        }, clear=False):
            from codeinterpreterapi.session import CodeInterpreterSession, settings

            old_openai = settings.OPENAI_API_KEY
            old_minimax = settings.MINIMAX_API_KEY
            try:
                settings.OPENAI_API_KEY = None
                settings.MINIMAX_API_KEY = os.environ["MINIMAX_API_KEY"]
                settings.MODEL = "MiniMax-M2.5"

                session = CodeInterpreterSession.__new__(CodeInterpreterSession)
                session.verbose = False
                llm = session._choose_llm()

                assert isinstance(llm, ChatOpenAI)
            finally:
                settings.OPENAI_API_KEY = old_openai
                settings.MINIMAX_API_KEY = old_minimax
