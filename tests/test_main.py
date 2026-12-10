from fastapi.testclient import TestClient

import app.main as main


def test_home_serves_the_built_page(tmp_path, monkeypatch):
    (tmp_path / "index.html").write_text("<html>built page</html>")
    monkeypatch.setattr(main, "DIST", tmp_path)
    response = TestClient(main.app).get("/")
    assert response.status_code == 200 and "built page" in response.text


def test_home_explains_when_the_frontend_is_not_built(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DIST", tmp_path)
    assert TestClient(main.app).get("/").status_code == 503