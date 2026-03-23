from pathlib import Path


def test_no_deprecated_on_event_hooks_remain() -> None:
    project_root = Path(__file__).resolve().parent.parent
    app_factory = (project_root / "aster" / "app_factory.py").read_text()
    indexer = (project_root / "indexer.py").read_text()

    assert ".on_event(" not in app_factory
    assert ".on_event(" not in indexer


def test_fastapi_apps_use_lifespan() -> None:
    project_root = Path(__file__).resolve().parent.parent
    app_factory = (project_root / "aster" / "app_factory.py").read_text()
    indexer = (project_root / "indexer.py").read_text()

    assert "lifespan=lifespan" in app_factory
    assert "lifespan=lifespan" in indexer
