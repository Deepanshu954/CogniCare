# CogniCare Architecture & Technical Design

## 1. Principles

1. **Simple screens for older people.** Large buttons, one task at a time, and answers that can be read aloud.
2. **Scores come from a formula.** No AI model calculates or changes a score.
3. **The assistant is not a doctor.** It must not give a diagnosis or change a dose.
4. **Caregivers only see patients they are linked to.** The server checks this on every request.
5. **Missing data stays missing.** The app shows "–" and never a stand-in number.

---

## 2. Layered Component Architecture

```mermaid
flowchart TD
    subgraph UI["Next.js 14 Frontend"]
        A["Elderly Companion Portal (/app/*)"]
        B["Caregiver Control Tower (/caregiver/*)"]
    end

    subgraph Middleware["Network & Security"]
        C["Rate Limiter (20 req/min)"]
        D["Security Headers Middleware"]
        E["JWT Auth Dependency"]
    end

    subgraph Controllers["FastAPI Routing Layer"]
        F["Auth Controller"]
        G["Patient Controller"]
        H["Care Controller"]
        I["Cognition Controller"]
        J["Assistant Controller"]
        K["Safety Controller"]
        L["Reports Controller"]
    end

    subgraph Services["Domain Service Layer"]
        M["AuthService"]
        N["PatientService"]
        O["CareService"]
        P["CognitionService"]
        Q["AssistantService"]
        R["SafetyService"]
        S["ReportService"]
    end

    subgraph Repositories["Data Access Layer"]
        T["UserRepository"]
        U["PatientRepository"]
        V["CareRepository"]
        W["CognitionRepository"]
        X["SafetyRepository"]
    end

    subgraph Storage["Database & AI Services"]
        Y[("PostgreSQL 16 / SQLite")]
        Z["Google Gemini (optional)"]
    end

    UI --> Middleware
    Middleware --> Controllers
    Controllers --> Services
    Services --> Repositories
    Repositories --> Storage
    Services --> Storage
```

---

## 3. How an exercise is scored

```text
speed        = max(0, 1 - average answer time in ms / 10000)
completion   = min(1, number of answers / 4)
difficulty   = 1 + 0.15 x (level - 1)

score = (0.50 x accuracy + 0.30 x speed + 0.20 x completion) x difficulty x 100
```

The result is limited to 10-100. The code is in `CognitionService.complete_session`.
The weights have not been tested in a medical study.

![How a session becomes a score](images/cognitive-scoring.png)

## 4. Reminder states

![States of a reminder](images/reminder-states.png)

The diagram also shows the planned step "missed, then escalated". That step is not built yet.
