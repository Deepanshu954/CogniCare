from typing import List, Dict, Any, Optional
from datetime import datetime, timezone, timedelta
from sqlalchemy.orm import Session

from app.repositories.cognition_repository import CognitionRepository
from app.repositories.patient_repository import PatientRepository
from app.models.user import User
from app.models.cognition import ActivitySession, CognitiveActivity
from app.schemas.cognition import (
    CognitiveActivityResponse,
    CognitiveActivityVersionResponse,
    ActivitySessionResponse,
    SessionAnswerRequest,
    SessionAnswerResponse,
    CognitiveOverviewResponse,
    CognitiveTrendPoint,
    SupportSignalResponse,
)
from app.core.exceptions import NotFoundException, ForbiddenException, BadRequestException

BASELINE_DAYS = 30
MIN_SESSIONS_FOR_TREND = 5


def _average(values: List[float]) -> Optional[float]:
    return sum(values) / len(values) if values else None


def _rounded(value: Optional[float]) -> Optional[float]:
    return round(value, 1) if value is not None else None


class CognitionService:
    def __init__(self, db: Session):
        self.db = db
        self.repo = CognitionRepository(db)
        self.patient_repo = PatientRepository(db)

    def _check_access(self, current_user: User, patient_id: str, write: bool = False):
        perm = "MANAGE_REMINDERS" if write else "VIEW_COGNITION"
        if not self.patient_repo.check_access(current_user, patient_id, required_permission=perm if current_user.role != "ELDERLY" else None):
            raise ForbiddenException(message="Access denied to cognitive health data.")

    def list_activities(self) -> List[CognitiveActivityResponse]:
        activities = self.repo.list_activities()
        res = []
        for a in activities:
            cur_ver = a.versions[-1] if a.versions else None
            ver_resp = CognitiveActivityVersionResponse.model_validate(cur_ver) if cur_ver else None
            res.append(
                CognitiveActivityResponse(
                    id=a.id,
                    activity_type=a.activity_type,
                    title=a.title,
                    category=a.category,
                    description=a.description,
                    is_active=a.is_active,
                    current_version=ver_resp,
                )
            )
        return res

    def start_session(
        self,
        patient_id: str,
        activity_id: str,
        difficulty: int,
        current_user: User,
    ) -> ActivitySessionResponse:
        self._check_access(current_user, patient_id, write=True)
        activity = self.repo.get_activity(activity_id)
        if not activity:
            raise NotFoundException(message="Cognitive activity not found.")

        version = activity.versions[-1] if activity.versions else None
        session = self.repo.create_session(
            patient_id=patient_id,
            activity_id=activity_id,
            version_id=version.id if version else None,
            difficulty=difficulty or 1,
        )

        return self._to_session_response(session)

    def submit_answer(
        self,
        session_id: str,
        data: SessionAnswerRequest,
        current_user: User,
    ) -> SessionAnswerResponse:
        session = self.repo.get_session(session_id)
        if not session or session.status != "IN_PROGRESS":
            raise BadRequestException(message="Session not found or already completed.")

        self._check_access(current_user, session.patient_id, write=True)

        answer = self.repo.add_answer(
            session_id=session.id,
            question_id=data.question_id,
            user_answer=data.user_answer,
            is_correct=data.is_correct,
            response_time_ms=data.response_time_ms,
            attempt_number=data.attempt_number,
            difficulty=session.difficulty,
        )
        return SessionAnswerResponse.model_validate(answer)

    def complete_session(
        self,
        session_id: str,
        current_user: User,
    ) -> ActivitySessionResponse:
        session = self.repo.get_session(session_id)
        if not session:
            raise NotFoundException(message="Session not found.")

        self._check_access(current_user, session.patient_id, write=True)

        answers = session.answers
        total_answers = len(answers)

        if total_answers > 0:
            correct_count = sum(1 for a in answers if a.is_correct)
            accuracy = float(correct_count) / float(total_answers)
            avg_latency = int(sum(a.response_time_ms for a in answers) / total_answers)

            # Mathematical reproducible scoring formula
            speed_efficiency = max(0.0, 1.0 - (avg_latency / 10000.0))
            completion_consistency = min(1.0, total_answers / 4.0)
            difficulty_multiplier = 1.0 + (0.15 * (session.difficulty - 1))

            composite = (
                (0.50 * accuracy)
                + (0.30 * speed_efficiency)
                + (0.20 * completion_consistency)
            ) * difficulty_multiplier * 100.0

            raw_score = min(100.0, max(10.0, composite))
        else:
            accuracy = 0.0
            avg_latency = 0
            raw_score = 50.0

        session.status = "COMPLETED"
        session.accuracy_rate = round(accuracy * 100.0, 1)
        session.avg_response_time_ms = avg_latency
        session.total_score = round(raw_score, 1)
        session.completed_at = datetime.now(timezone.utc)
        self.db.commit()
        self.db.refresh(session)

        # Baseline & Support Signal Processing
        self._evaluate_baseline_and_signals(session.patient_id)

        resp = self._to_session_response(session)
        resp.feedback_message = (
            "Wonderful job! Consistency is the greatest exercise for the mind."
            if session.total_score >= 70
            else "Great effort! Taking time to engage each day keeps you sharp."
        )
        return resp

    def _recent_sessions(self, patient_id: str) -> List[ActivitySession]:
        """Finished sessions of the last 30 days, newest first."""
        since = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=BASELINE_DAYS)
        return (
            self.db.query(ActivitySession)
            .filter(
                ActivitySession.patient_id == patient_id,
                ActivitySession.status == "COMPLETED",
                ActivitySession.started_at >= since,
            )
            .order_by(ActivitySession.started_at.desc())
            .all()
        )

    @staticmethod
    def _latest_against_earlier(sessions: List[ActivitySession]) -> Optional[float]:
        """Average of the last three sessions divided by the average of the earlier ones."""
        if len(sessions) < MIN_SESSIONS_FOR_TREND:
            return None
        earlier = _average([s.total_score for s in sessions[3:]])
        return _average([s.total_score for s in sessions[:3]]) / earlier if earlier else None

    def _evaluate_baseline_and_signals(self, patient_id: str):
        sessions = self._recent_sessions(patient_id)
        if not sessions:
            return

        baseline = _average([s.total_score for s in sessions])
        self.repo.set_baseline(patient_id, "OVERALL_SCORE", baseline, len(sessions))

        ratio = self._latest_against_earlier(sessions)
        if ratio is not None and ratio < 0.75:
            self.repo.create_signal(
                patient_id=patient_id,
                signal_type="PERFORMANCE_VARIATION",
                severity="ATTENTION",
                description="The last three exercises scored clearly lower than the earlier ones.",
                evidence={
                    "earlier_score": round(_average([s.total_score for s in sessions[3:]]), 1),
                    "recent_score": round(_average([s.total_score for s in sessions[:3]]), 1),
                    "window_sessions": 3,
                },
            )

    def get_overview(self, patient_id: str, current_user: User) -> CognitiveOverviewResponse:
        self._check_access(current_user, patient_id, write=False)
        sessions = self._recent_sessions(patient_id)
        latest = sessions[:5]

        by_category: Dict[str, List[float]] = {}
        for s in sessions:
            by_category.setdefault(s.activity.category, []).append(s.total_score)

        ratio = self._latest_against_earlier(sessions)
        direction = None
        if ratio is not None:
            direction = "IMPROVING" if ratio > 1.05 else "VARIABLE" if ratio < 0.90 else "STABLE"

        latency = _average([s.avg_response_time_ms for s in latest])
        return CognitiveOverviewResponse(
            current_composite_score=_rounded(_average([s.total_score for s in latest])),
            baseline_score=_rounded(_average([s.total_score for s in sessions])),
            total_sessions_completed=len(sessions),
            recent_accuracy_rate=_rounded(_average([s.accuracy_rate for s in latest])),
            recent_avg_latency_ms=int(latency) if latency is not None else None,
            trend_direction=direction,
            category_scores={name: round(_average(scores), 1) for name, scores in sorted(by_category.items())},
        )

    def get_trends(self, patient_id: str, current_user: User) -> List[CognitiveTrendPoint]:
        """The newest 14 sessions, oldest first."""
        self._check_access(current_user, patient_id, write=False)
        sessions = self._recent_sessions(patient_id)
        baseline = _rounded(_average([s.total_score for s in sessions]))
        return [
            CognitiveTrendPoint(
                date=s.started_at.strftime("%b %d"),
                score=s.total_score,
                accuracy=s.accuracy_rate,
                avg_latency_ms=s.avg_response_time_ms,
                baseline_score=baseline,
            )
            for s in reversed(sessions[:14])
        ]

    def get_signals(self, patient_id: str, current_user: User) -> List[SupportSignalResponse]:
        self._check_access(current_user, patient_id, write=False)
        signals = self.repo.list_signals(patient_id)
        return [SupportSignalResponse.model_validate(s) for s in signals]

    def _to_session_response(self, session: ActivitySession) -> ActivitySessionResponse:
        activity_title = session.activity.title if session.activity else None
        return ActivitySessionResponse(
            id=session.id,
            patient_id=session.patient_id,
            activity_id=session.activity_id,
            activity_title=activity_title,
            status=session.status,
            difficulty=session.difficulty,
            total_score=session.total_score,
            accuracy_rate=session.accuracy_rate,
            avg_response_time_ms=session.avg_response_time_ms,
            started_at=session.started_at,
            completed_at=session.completed_at,
            answers_count=len(session.answers),
        )
