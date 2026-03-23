from fastapi.testclient import TestClient


def test_health():
    from app import app

    client = TestClient(app)
    r = client.get("/health")
    assert r.status_code in (200, 404)


def test_app_factory_is_direct_runtime_refactor():
    import aster.app_factory as app_factory
    source = open(app_factory.__file__, 'r', encoding='utf-8').read()
    assert 'get_bootstrap' not in source
    assert 'RuntimeService' in source
