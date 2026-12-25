"""The weekly report may only contain what was really recorded in the last seven days."""

from datetime import datetime, timedelta, timezone

from app.models.care import Reminder
from app.models.safety import Alert


def new_patient(client):
    data = client.post(
        "/api/v1/auth/register",
        json={"email": "report@example.com", "password": "Password123!", "display_name": "Rita", "role": "ELDERLY"},
    ).json()
    return data["user"]["patient_profile"]["id"], {"Authorization": f"Bearer {data['access_token']}"}


def make_report(client, patient_id, headers):
    response = client.post(f"/api/v1/patients/{patient_id}/reports/generate", headers=headers)
    assert response.status_code == 201
    return response.json()


def test_an_empty_week_has_no_scores(client):
    report = make_report(client, *new_patient(client))
    metrics = report["metrics_snapshot"]
    assert metrics["adherence_percentage"] is None
    assert metrics["cognitive_composite_score"] is None
    assert "No reminders were due" in report["ai_narrative_summary"]


def test_only_the_last_seven_days_count(client, db_session):
    patient_id, headers = new_patient(client)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    for days_ago, status in ((1, "ACKNOWLEDGED"), (2, "MISSED"), (30, "MISSED")):
        db_session.add(
            Reminder(patient_id=patient_id, title="Pill", status=status, scheduled_for=now - timedelta(days=days_ago))
        )
    db_session.add(Alert(patient_id=patient_id, alert_type="SOS", status="OPEN", summary="Help"))
    db_session.commit()

    report = make_report(client, patient_id, headers)
    assert report["metrics_snapshot"]["total_reminders_scheduled"] == 2
    assert report["metrics_snapshot"]["adherence_percentage"] == 50.0
    assert "1 still open" in report["ai_narrative_summary"]
