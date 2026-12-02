from unittest.mock import MagicMock

from routes import health


def test_liveness_does_not_touch_database(client, monkeypatch):
    db = MagicMock()
    monkeypatch.setattr(health, "public_client", db)
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json == {"status": "ok", "version": "dev", "environment": "test"}
    assert response.headers["Cache-Control"] == "no-store"
    db.assert_not_called()


def test_readiness_ok(client, monkeypatch, sb):
    db, q = sb([{"id": 1}])
    monkeypatch.setattr(health, "public_client", lambda: db)
    response = client.get("/healthz/ready")
    assert response.status_code == 200
    assert response.json["checks"] == {"supabase": "ok"}
    db.table.assert_called_once_with("categories")
    q.limit.assert_called_once_with(1)


def test_readiness_failure_hides_error_details(client, monkeypatch):
    def broken():
        raise RuntimeError("connection refused to db-interno:5432 senha=nao-mostrar")

    monkeypatch.setattr(health, "public_client", broken)
    response = client.get("/healthz/ready")
    body = response.get_data(as_text=True)
    assert response.status_code == 503
    assert response.json["status"] == "unavailable"
    assert "db-interno" not in body and "senha" not in body


def test_version_is_reported(app, client):
    app.config["APP_VERSION"] = "v1.2.3"
    assert client.get("/healthz").json["version"] == "v1.2.3"
