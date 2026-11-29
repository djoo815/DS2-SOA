"""JWT auth (custom claims), 4-role RBAC, REST endpoints, status codes and model constraints."""
import pytest
from django.db import IntegrityError
from rest_framework_simplejwt.tokens import AccessToken

from backend.tunisovereign_core.models import MarketCompetency, StakeholderUser, University

pytestmark = pytest.mark.django_db


def test_public_registration_always_creates_a_student(api):
    res = api().post("/api/auth/register/", {"username": "nour", "password": "Str0ng-Pass!2026",
                                             "role": "NATIONAL_ADMIN", "governorate": "Sfax"})
    assert res.status_code == 201
    assert StakeholderUser.objects.get(username="nour").role == "STUDENT"  # self-promotion blocked


def test_admin_can_create_a_mentor(demo, api):
    res = api("admin").post("/api/auth/register/", {"username": "prof", "password": "Str0ng-Pass!2026",
                                                    "role": "MENTOR_AUDITOR"})
    assert res.status_code == 201 and res.json()["role"] == "MENTOR_AUDITOR"


def test_registration_validates_password_and_wallet(api):
    res = api().post("/api/auth/register/", {"username": "x", "password": "123", "wallet_address": "abc"})
    assert res.status_code == 400
    assert {"password", "wallet_address"} <= res.json().keys()


def test_login_returns_jwt_with_custom_claims_and_refresh_works(demo, client):
    res = client.post("/api/auth/login/", {"username": "amira", "password": "Demo@2026!"})
    assert res.status_code == 200
    claims = AccessToken(res.json()["access"])
    assert (claims["role"], claims["governorate"], claims["university"]) == ("STUDENT", "Tunis", "ISG Tunis")
    assert claims["wallet_address"] == "0x70997970C51812dc3A010C7d01b50e0d17dc79C8"
    assert client.post("/api/auth/refresh/", {"refresh": res.json()["refresh"]}).status_code == 200


def test_wrong_password_is_401(demo, client):
    assert client.post("/api/auth/login/", {"username": "amira", "password": "nope"}).status_code == 401


def test_unauthenticated_request_is_401(api):
    assert api().get("/api/v1/projects/").status_code == 401


def test_projects_are_scoped_by_role(demo, api):
    codes = lambda user: sorted(p["project_code"] for p in api(user).get("/api/v1/projects/").json())  # noqa: E731
    assert codes("amira") == ["PRJ-TUN-001"]
    assert codes("mentor_tunis") == ["PRJ-TUN-001", "PRJ-TUN-002"]
    assert len(codes("admin")) == 6


def test_student_cannot_read_another_students_project(demo, api):
    other = api("admin").get("/api/v1/projects/?project_code=PRJ-TUN-002").json()[0]["id"]
    assert api("amira").get(f"/api/v1/projects/{other}/").status_code == 404


def test_student_creates_project_in_own_university(demo, api, tmp_path):
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("app.py", "def f():\n    return 1\n")
    buf.name = "code.zip"
    buf.seek(0)
    res = api("amira").post("/api/v1/projects/", {"project_code": "PRJ-TUN-099", "title": "Nouveau",
                                                  "source_archive": buf}, format="multipart")
    assert res.status_code == 201, res.content
    assert res.json()["owner"] == "amira"


def test_project_upload_rejects_non_zip(demo, api):
    import io

    fake = io.BytesIO(b"not a zip")
    fake.name = "code.zip"
    res = api("amira").post("/api/v1/projects/", {"project_code": "PRJ-TUN-098", "title": "x",
                                                  "source_archive": fake}, format="multipart")
    assert res.status_code == 400 and "source_archive" in res.json()


def test_mentor_cannot_create_projects_or_universities(demo, api):
    assert api("mentor_tunis").post("/api/v1/projects/", {"project_code": "X", "title": "x"}).status_code == 403
    assert api("mentor_tunis").post("/api/v1/universities/", {"name": "U", "governorate": "Tunis"}).status_code == 403


def test_admin_creates_university_and_threshold_is_validated(demo, api):
    assert api("admin").post("/api/v1/universities/", {"name": "ENIT", "governorate": "Tunis"}).status_code == 201
    with pytest.raises(IntegrityError):
        University.objects.create(name="Bad", governorate="Tunis", min_competency_threshold=150)


def test_students_cannot_list_anomalies(demo, api):
    assert api("amira").get("/api/v1/anomalies/").status_code == 403
    assert api("mentor_tunis").get("/api/v1/anomalies/").status_code == 200


def test_telemetry_rest_ingestion_and_filtering(demo, api):
    project = api("admin").get("/api/v1/projects/?project_code=PRJ-TUN-001").json()[0]["id"]
    res = api("agent").post("/api/v1/telemetry/", {"project": project, "timestamp": "2026-12-01T20:00:00Z",
                                                   "metric_type": "TEST_PASS", "value": 77.5})
    assert res.status_code == 201 and res.json()["ingestion_protocol"] == "REST"
    assert api("amira").post("/api/v1/telemetry/", {}).status_code == 403
    rows = api("amira").get("/api/v1/telemetry/?project__project_code=PRJ-TUN-001&metric_type=TEST_PASS").json()
    assert [r["value"] for r in rows] == [77.5]


def test_external_jobmarket_requires_service_token(demo, api, settings):
    settings.N8N_SERVICE_TOKEN = "n8n-secret"
    body = [{"skill": "Docker", "region": "EU", "demand_score": 0.7, "source": "remotive"}]
    assert api().post("/api/v1/external-jobmarket/", body, format="json").status_code == 401
    bad = api()
    bad.credentials(HTTP_X_SERVICE_TOKEN="wrong")
    assert bad.post("/api/v1/external-jobmarket/", body, format="json").status_code == 401
    n8n = api()
    n8n.credentials(HTTP_X_SERVICE_TOKEN="n8n-secret")
    res = n8n.post("/api/v1/external-jobmarket/", body, format="json")
    assert res.status_code == 200 and res.json() == {"updated": 1}
    assert MarketCompetency.objects.get(skill="Docker", region="EU").demand_score == 0.7
    assert api("mentor_tunis").post("/api/v1/external-jobmarket/", body, format="json").status_code == 403


def test_external_jobmarket_validates_scores(demo, api):
    res = api("admin").post("/api/v1/external-jobmarket/", [{"skill": "X", "region": "EU", "demand_score": 3}],
                            format="json")
    assert res.status_code == 400


def test_darja_intent_validation(demo, api):
    assert api("amira").post("/api/v1/darja-intent/", {"project_code": "PRJ-TUN-001"}).status_code == 400
    assert api("amira").post("/api/v1/darja-intent/", {"project_code": "PRJ-TUN-002", "text": "chouf"}).status_code == 404
    assert api("mentor_tunis").post("/api/v1/darja-intent/", {"project_code": "PRJ-TUN-001", "text": "x"}).status_code == 403
