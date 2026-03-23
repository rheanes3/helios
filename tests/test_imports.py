import importlib.util
import pytest


def test_import_app():
    import app  # noqa: F401


def test_import_ui():
    if importlib.util.find_spec('gi') is None:
        pytest.skip('GTK gi bindings not installed in test environment')
    import main  # noqa: F401


def test_import_indexer():
    import indexer  # noqa: F401


def test_import_config():
    import config_manager  # noqa: F401
