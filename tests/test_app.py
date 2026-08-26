from datetime import date

import pytest

from app import create_app


@pytest.fixture()
def client(tmp_path):
    app = create_app({"TESTING": True, "DATABASE": str(tmp_path / "test.sqlite3")})
    test_client = app.test_client()
    response = test_client.post("/api/auth/register", json={"name": "Test Student", "email": "student@example.com", "password": "password123"})
    assert response.status_code == 201
    return test_client


def report(report_type="lost", name="Black Wallet"):
    return {
        "itemName": name,
        "category": "Wallet",
        "location": "Main Library",
        "eventDate": date.today().isoformat(),
        "description": "Black leather wallet with cards",
        "reportType": report_type,
    }


def test_health_and_empty_items(client):
    assert client.get("/api/health").get_json() == {"status": "ok"}
    assert client.get("/api/items").get_json() == []
    dashboard = client.get("/dashboard")
    assert dashboard.status_code == 200
    assert b"Campus overview" in dashboard.data


def test_create_update_and_delete_report(client):
    created = client.post("/api/items", json=report()).get_json()
    assert created["status"] == "open"
    updated = client.put(
        f"/api/items/{created['id']}", json=report(name="Updated Wallet")
    ).get_json()
    assert updated["itemName"] == "Updated Wallet"
    assert client.delete(f"/api/items/{created['id']}").status_code == 204
    assert client.get("/api/items").get_json() == []


def test_rejects_future_date(client):
    payload = report()
    payload["eventDate"] = "2999-01-01"
    response = client.post("/api/items", json=payload)
    assert response.status_code == 400
    assert "future" in response.get_json()["error"]


def test_match_and_return_workflow(client):
    lost = client.post("/api/items", json=report()).get_json()
    found = client.post("/api/items", json=report("found", "Wallet")).get_json()
    suggestions = client.get("/api/matches").get_json()
    assert suggestions[0]["score"] == 100
    response = client.post(
        "/api/matches", json={"lostId": lost["id"], "foundId": found["id"]}
    )
    assert response.status_code == 200
    response = client.patch(
        f"/api/items/{lost['id']}/status", json={"status": "returned"}
    )
    assert response.status_code == 200
    items = client.get("/api/items").get_json()
    assert {item["status"] for item in items} == {"returned"}


def test_deleting_matched_report_reopens_partner(client):
    lost = client.post("/api/items", json=report()).get_json()
    found = client.post("/api/items", json=report("found", "Wallet")).get_json()
    client.post("/api/matches", json={"lostId": lost["id"], "foundId": found["id"]})

    assert client.delete(f"/api/items/{lost['id']}").status_code == 204
    remaining = client.get("/api/items").get_json()
    assert len(remaining) == 1
    assert remaining[0]["status"] == "open"
    assert remaining[0]["matchedWith"] is None


def test_reopening_match_updates_both_reports(client):
    lost = client.post("/api/items", json=report()).get_json()
    found = client.post("/api/items", json=report("found", "Wallet")).get_json()
    client.post("/api/matches", json={"lostId": lost["id"], "foundId": found["id"]})

    response = client.patch(f"/api/items/{lost['id']}/status", json={"status": "open"})
    assert response.status_code == 200
    items = client.get("/api/items").get_json()
    assert {item["status"] for item in items} == {"open"}
    assert all(item["matchedWith"] is None for item in items)


def test_chatbot_local_help_and_validation(client):
    response = client.post("/api/chat", json={"message": "How do I report a lost item?"})
    assert response.status_code == 200
    assert response.get_json()["mode"] == "local"
    assert "Report Lost Item" in response.get_json()["reply"]
    matching = client.post("/api/chat", json={"message": "How does matching work?"})
    assert "category" in matching.get_json()["reply"]
    assert client.post("/api/chat", json={"message": ""}).status_code == 400


def test_reports_require_authentication(tmp_path):
    app = create_app({"TESTING": True, "DATABASE": str(tmp_path / "anonymous.sqlite3")})
    anonymous = app.test_client()
    assert anonymous.post("/api/items", json=report()).status_code == 401
    assert anonymous.get("/dashboard").status_code == 302


def test_private_report_is_visible_only_to_owner(client, tmp_path):
    payload = report()
    payload["isPrivate"] = True
    created = client.post("/api/items", json=payload)
    assert created.status_code == 201
    app = create_app({"TESTING": True, "DATABASE": client.application.config["DATABASE"]})
    anonymous = app.test_client()
    assert anonymous.get("/api/items").get_json() == []
    assert client.get("/api/items").get_json()[0]["isOwner"] is True


def test_admin_account_and_overview(tmp_path, monkeypatch):
    monkeypatch.setenv("CAMPUSCONNECT_ADMIN_EMAIL", "admin@example.com")
    app = create_app({"TESTING": True, "DATABASE": str(tmp_path / "admin.sqlite3")})
    admin = app.test_client()
    response = admin.post("/api/auth/register", json={"name": "Admin", "email": "admin@example.com", "password": "password123"})
    assert response.get_json()["user"]["role"] == "admin"
    assert admin.get("/api/admin/overview").status_code == 200
