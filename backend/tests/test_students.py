from tests.conftest import create_student


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_create_and_get_student(client):
    created = create_student(client, "STU001", "Ahmed Ali")
    assert created["is_active"] is True
    fetched = client.get(f"/students/{created['id']}")
    assert fetched.status_code == 200
    assert fetched.json()["student_code"] == "STU001"


def test_whitespace_is_trimmed(client):
    created = create_student(client, "  STU002  ", "  Mona Samir  ")
    assert created["student_code"] == "STU002"
    assert created["full_name"] == "Mona Samir"


def test_arabic_name_is_supported(client):
    created = create_student(client, "STU003", "محمد أحمد")
    assert client.get(f"/students/{created['id']}").json()["full_name"] == "محمد أحمد"


def test_duplicate_student_code_is_rejected(client):
    create_student(client, "STU001")
    response = client.post("/students", json={"student_code": "STU001", "full_name": "Other"})
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "STUDENT_CODE_EXISTS"


def test_empty_name_is_rejected(client):
    response = client.post("/students", json={"student_code": "STU001", "full_name": "   "})
    assert response.status_code == 422


def test_list_students_and_active_filter(client):
    a = create_student(client, "STU001")
    create_student(client, "STU002")
    client.patch(f"/students/{a['id']}", json={"is_active": False})
    assert len(client.get("/students").json()) == 2
    active = client.get("/students", params={"active_only": True}).json()
    assert [s["student_code"] for s in active] == ["STU002"]


def test_get_unknown_student_returns_404(client):
    response = client.get("/students/999")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "STUDENT_NOT_FOUND"


def test_update_student(client):
    s = create_student(client)
    response = client.patch(f"/students/{s['id']}", json={"full_name": "New Name"})
    assert response.status_code == 200
    assert response.json()["full_name"] == "New Name"


def test_dashboard_is_served_and_root_redirects(client):
    page = client.get("/dashboard")
    assert page.status_code == 200 and page.headers["content-type"].startswith("text/html")
    assert "Attendance board" in page.text
    root = client.get("/", follow_redirects=False)
    assert root.status_code in (302, 307) and root.headers["location"] == "/dashboard"
