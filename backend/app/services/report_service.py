from typing import List, Optional, Dict, Any
from datetime import date, datetime, timedelta, timezone
from sqlalchemy.orm import Session

from app.models.report import Report
from app.models.care import Reminder
from app.models.cognition import ActivitySession
from app.models.safety import Alert
from app.models.user import User
from app.repositories.patient_repository import PatientRepository
from app.schemas.report import ReportResponse, ReportMetricsSnapshot
from app.core.exceptions import NotFoundException, ForbiddenException


def _average(values: List[Any]) -> Optional[float]:
    known = [v for v in values if v is not None]
    return round(sum(known) / len(known), 1) if known else None


def _summary_text(name: str, start: date, end: date, metrics: Dict[str, Any]) -> str:
    """Plain sentences built from the numbers. No AI model is involved."""
    if metrics["total_reminders_scheduled"]:
        care = (
            f"{metrics['reminders_acknowledged']} of {metrics['total_reminders_scheduled']} reminders "
            f"were confirmed ({metrics['adherence_percentage']}%)."
        )
    else:
        care = "No reminders were due."

    if metrics["cognitive_sessions_completed"]:
        exercises = (
            f"{metrics['cognitive_sessions_completed']} finished, average score "
            f"{metrics['cognitive_composite_score']}/100, accuracy {metrics['average_accuracy_percentage']}%, "
            f"average answer time {metrics['average_latency_ms']} ms."
        )
    else:
        exercises = "None were finished."

    if metrics["alerts_triggered_count"]:
        safety = (
            f"{metrics['alerts_triggered_count']} alert(s), {metrics['sos_events_count']} from the SOS button, "
            f"{metrics['alerts_unresolved_count']} still open."
        )
    else:
        safety = "No alerts."

    return (
        f"Weekly summary for {name}, {start.strftime('%B %d, %Y')} to {end.strftime('%B %d, %Y')}\n\n"
        f"Reminders: {care}\n"
        f"Exercises: {exercises}\n"
        f"Safety: {safety}\n\n"
        "Note: this report does not constitute a clinical diagnosis."
    )


class ReportService:
    def __init__(self, db: Session):
        self.db = db
        self.patient_repo = PatientRepository(db)

    def _check_access(self, current_user: User, patient_id: str):
        if not self.patient_repo.check_access(current_user, patient_id, required_permission="VIEW_REPORTS" if current_user.role != "ELDERLY" else None):
            raise ForbiddenException(message="Access denied to patient reports.")

    def list_reports(self, patient_id: str, current_user: User) -> List[ReportResponse]:
        self._check_access(current_user, patient_id)
        reports = (
            self.db.query(Report)
            .filter(Report.patient_id == patient_id)
            .order_by(Report.created_at.desc())
            .all()
        )
        return [self._to_report_response(r) for r in reports]

    def get_report(self, patient_id: str, report_id: str, current_user: User) -> ReportResponse:
        self._check_access(current_user, patient_id)
        report = self.db.query(Report).filter(Report.id == report_id).first()
        if not report or report.patient_id != patient_id:
            raise NotFoundException(message="Report not found.")
        return self._to_report_response(report)

    def generate_weekly_report(self, patient_id: str, current_user: User) -> ReportResponse:
        self._check_access(current_user, patient_id)
        patient = self.patient_repo.get_by_id(patient_id)
        name = patient.user.profile.display_name if patient and patient.user and patient.user.profile else "Patient"

        now = datetime.now(timezone.utc).replace(tzinfo=None)
        start = now - timedelta(days=7)
        start_date, today = start.date(), now.date()

        reminders = (
            self.db.query(Reminder)
            .filter(Reminder.patient_id == patient_id, Reminder.scheduled_for >= start, Reminder.scheduled_for <= now)
            .all()
        )
        sessions = (
            self.db.query(ActivitySession)
            .filter(
                ActivitySession.patient_id == patient_id,
                ActivitySession.status == "COMPLETED",
                ActivitySession.completed_at >= start,
            )
            .all()
        )
        alerts = self.db.query(Alert).filter(Alert.patient_id == patient_id, Alert.created_at >= start).all()

        done = sum(1 for r in reminders if r.status == "ACKNOWLEDGED")
        unresolved = sum(1 for a in alerts if a.status in ("OPEN", "ESCALATED"))
        latency = _average([s.avg_response_time_ms for s in sessions])

        # None means "nothing was recorded". A made-up number would look like a real result.
        metrics: Dict[str, Any] = {
            "adherence_percentage": round(done / len(reminders) * 100.0, 1) if reminders else None,
            "total_reminders_scheduled": len(reminders),
            "reminders_acknowledged": done,
            "cognitive_composite_score": _average([s.total_score for s in sessions]),
            "cognitive_sessions_completed": len(sessions),
            "average_accuracy_percentage": _average([s.accuracy_rate for s in sessions]),
            "average_latency_ms": int(latency) if latency is not None else None,
            "alerts_triggered_count": len(alerts),
            "alerts_unresolved_count": unresolved,
            "sos_events_count": sum(1 for a in alerts if a.alert_type == "SOS"),
        }
        narrative = _summary_text(name, start_date, today, metrics)

        report = Report(
            patient_id=patient_id,
            period_start=start_date.strftime("%Y-%m-%d"),
            period_end=today.strftime("%Y-%m-%d"),
            metrics_snapshot=metrics,
            ai_narrative_summary=narrative,
            status="FINAL",
        )
        self.db.add(report)
        self.db.commit()
        self.db.refresh(report)

        return self._to_report_response(report)

    def _to_report_response(self, r: Report) -> ReportResponse:
        return ReportResponse(
            id=r.id,
            patient_id=r.patient_id,
            period_start=r.period_start,
            period_end=r.period_end,
            metrics_snapshot=r.metrics_snapshot or {},
            ai_narrative_summary=r.ai_narrative_summary,
            status=r.status,
            created_at=r.created_at,
        )
