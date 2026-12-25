"""Rules that protect patient data: who may become what, and who may see what."""

import pytest
from pydantic import ValidationError

from app.ai.gemini_provider import GeminiProvider
from app.core.config import Settings

PASSWORD = "Password123!"


def register(client, email, role):
    return client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": PASSWORD, "display_name": "Test Person", "role": role},
    )


@pytest.mark.parametrize("role", ["ADMIN", "admin", "REVIEWER", "something"])
def test_nobody_can_sign_up_with_a_privileged_role(client, role):
    assert register(client, f"{role}@example.com", role).status_code == 422


def test_a_caregiver_without_a_link_cannot_see_a_patient(client):
    patient = register(client, "patient@example.com", "ELDERLY").json()
    stranger = register(client, "stranger@example.com", "CAREGIVER").json()
    patient_id = patient["user"]["patient_profile"]["id"]
    headers = {"Authorization": f"Bearer {stranger['access_token']}"}

    for path in ("", "/summary", "/reports", "/medications", "/assistant/status"):
        response = client.get(f"/api/v1/patients/{patient_id}{path}", headers=headers)
        assert response.status_code == 403, path


def test_users_cannot_replace_the_servers_gemini_key(client):
    patient = register(client, "keys@example.com", "ELDERLY").json()
    patient_id = patient["user"]["patient_profile"]["id"]
    headers = {"Authorization": f"Bearer {patient['access_token']}"}

    response = client.post(
        f"/api/v1/patients/{patient_id}/assistant/api-key", headers=headers, json={"api_key": "someone-elses-key"}
    )
    assert response.status_code == 404


def test_production_needs_its_own_secret_key():
    with pytest.raises(ValidationError, match="SECRET_KEY"):
        Settings(_env_file=None, APP_ENV="production")
    assert Settings(_env_file=None, APP_ENV="production", SECRET_KEY="x" * 40).SECRET_KEY == "x" * 40


@pytest.mark.parametrize(
    "question, forbidden",
    [
        ("where am i", "safe at home"),
        ("where is sarah", "close by"),
        ("did i take my pill", "scheduled with breakfast"),
        ("is it raining", "calm and comfortable"),
    ],
)
def test_offline_replies_do_not_claim_what_they_cannot_know(question, forbidden):
    answer = GeminiProvider(api_key="").generate_assistant_reply("", question)
    assert forbidden not in answer["reply"].lower()
    assert answer["provider"] == "offline"


def test_offline_replies_say_that_a_file_was_not_read():
    answer = GeminiProvider(api_key="").generate_assistant_reply(
        "", "what does my brain scan show", attachment={"attachment_name": "mri.png"}
    )
    assert "cannot read files" in answer["reply"]
