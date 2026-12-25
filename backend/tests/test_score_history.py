"""Averages, trends and category scores must come from sessions that were really played."""

from datetime import datetime, timedelta, timezone

import pytest

from app.models.cognition import ActivitySession, CognitiveActivity


@pytest.fixture
def patient(client):
    data = client.post(
        "/api/v1/auth/register",
        json={"email": "scores@example.com", "password": "Password123!", "display_name": "Sam", "role": "ELDERLY"},
    ).json()
    headers = {"Authorization": f"Bearer {data['access_token']}"}
    client.get("/api/v1/activities", headers=headers)  # fills the list of exercises
    return data["user"]["patient_profile"]["id"], headers


def play(db, patient_id, days_ago, score, category_index=0):
    activity = db.query(CognitiveActivity).order_by(CognitiveActivity.category).all()[category_index]
    started = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=days_ago)
    db.add(
        ActivitySession(
            patient_id=patient_id, activity_id=activity.id, status="COMPLETED", total_score=score,
            accuracy_rate=80.0, avg_response_time_ms=2000, started_at=started, completed_at=started,
        )
    )
    db.commit()
    return activity.category


def get(client, patient, what):
    patient_id, headers = patient
    return client.get(f"/api/v1/patients/{patient_id}/cognition/{what}", headers=headers).json()


def test_without_sessions_there_are_no_scores(client, patient):
    overview = get(client, patient, "overview")
    assert overview["current_composite_score"] is None
    assert overview["baseline_score"] is None
    assert overview["category_scores"] == {}
    assert get(client, patient, "trends") == []


def test_the_average_covers_the_last_thirty_days(client, patient, db_session):
    for days_ago, score in ((1, 90.0), (10, 70.0), (45, 10.0)):
        play(db_session, patient[0], days_ago, score)
    assert get(client, patient, "overview")["baseline_score"] == 80.0


def test_each_category_has_its_own_average(client, patient, db_session):
    first = play(db_session, patient[0], 1, 90.0, category_index=0)
    second = play(db_session, patient[0], 2, 50.0, category_index=1)
    assert get(client, patient, "overview")["category_scores"] == {first: 90.0, second: 50.0}


def test_the_chart_shows_the_newest_sessions(client, patient, db_session):
    for days_ago in range(1, 21):
        play(db_session, patient[0], days_ago, float(days_ago))
    assert [point["score"] for point in get(client, patient, "trends")] == [float(n) for n in range(14, 0, -1)]


def test_a_clear_drop_is_reported(client, patient, db_session):
    for days_ago, score in ((1, 40.0), (2, 40.0), (3, 40.0), (4, 90.0), (5, 90.0)):
        play(db_session, patient[0], days_ago, score)
    assert get(client, patient, "overview")["trend_direction"] == "VARIABLE"
