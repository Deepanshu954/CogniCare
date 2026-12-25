# CogniCare

A web app that helps an older person through the day and keeps their family informed. The older person gets large, simple screens: today's reminders, short memory exercises, an assistant to talk to and an SOS button. The caregiver gets a dashboard and a weekly report.

[Live demo](https://cognicare-frontend-xi.vercel.app) · [Architecture](docs/architecture.md) · [Changelog](CHANGELOG.md)

| Caregiver dashboard | The older person's day |
| :--: | :--: |
| ![Dashboard with today's reminders, scores over two weeks and medicines](docs/images/caregiver-dashboard.png) | ![One large reminder card with the buttons "I Did This!" and "Remind in 15 Min"](docs/images/my-day.png) |

All people and records in the demo are invented.

## What it does

- **Reminders** are created every day from the medicine and routine plans. One tap confirms a reminder or moves it by 15 minutes.
- **Four exercises** cover memory, working memory, attention and orientation. A [fixed formula](docs/architecture.md#3-how-an-exercise-is-scored) scores them. The dashboard compares the scores with the person's own average of the last 30 days.
- **The assistant** uses Google Gemini and knows the person's plan for the day. Its instructions forbid diagnoses and dose changes. Without an API key it gives simple fixed answers and says so.
- **The SOS button** opens an alert on the caregiver's dashboard, with five seconds to cancel.
- **The weekly report** counts reminders, exercises and alerts from the last seven days. Missing data is shown as missing.

## How it is built

```mermaid
flowchart LR
    B["Browser<br/>Next.js 14, TypeScript"] -->|"REST, JWT"| A["API routes<br/>FastAPI"]
    A --> S["Services<br/>rules and scoring"]
    S --> R["Repositories<br/>SQLAlchemy"]
    R --> D[("PostgreSQL<br/>or SQLite")]
    S -->|"optional"| G["Google Gemini"]
```

| Folder | Content |
| --- | --- |
| `backend/app/api` | Routes, grouped by topic |
| `backend/app/services` | Access checks, scoring, reminders, reports |
| `backend/app/ai` | The prompt, the Gemini call and the offline answers |
| `frontend/src/app/(elderly)` | Screens for the older person |
| `frontend/src/app/(caregiver)` | Dashboard and reports |

## Run it

With Docker:

```bash
git clone https://github.com/Deepanshu954/CogniCare.git
cd CogniCare
cp .env.example .env
docker compose up --build -d
docker compose exec backend python -m app.db.seed   # demo data
```

Without Docker (Python 3.13, Node 20 or newer):

```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m app.db.seed
uvicorn app.main:app --reload
```

```bash
# in a second terminal
cd frontend
npm ci
npm run dev
```

Open <http://localhost:3000> and choose one of the two demo buttons. The API describes itself at <http://localhost:8000/docs>.

## Tests

```bash
PYTHONPATH=backend pytest backend/tests
npm --prefix frontend test -- --run
```

The 35 backend tests include who may see which patient, which roles people can register with, and that reports contain no invented numbers. The 28 frontend tests cover the main components. Both run on every pull request.

## Limits

- This is a student project, not a medical device. The scoring formula has not been tested in a medical study.
- A missed reminder does not raise an alert yet. Only the SOS button does, and alerts appear on the dashboard only, not as a phone message.
- Reminder times are stored in UTC, with no time zone for each person.
- The limit on login attempts is kept in memory, so it only works for a single server.

## License

[Apache 2.0](LICENSE)
