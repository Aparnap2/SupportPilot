"""Expose llm_free fixtures to pytest.

``pytest_plugins`` is only allowed in the top-level conftest, so importing the
fixture functions here (they become module attributes) is the supported way to
register them for tests in this directory.
"""

from tests.llm_free.fixtures import mock_llm_env, mock_llm_tools  # noqa: F401
