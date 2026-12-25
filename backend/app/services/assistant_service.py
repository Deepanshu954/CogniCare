from typing import List, Optional, Dict, Any
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.assistant import Conversation, Message, MemoryItem
from app.models.user import User
from app.repositories.patient_repository import PatientRepository
from app.schemas.assistant import (
    ConversationResponse,
    MessageResponse,
    MemoryItemCreate,
    MemoryItemResponse,
    AssistantStatusResponse,
)
from app.ai.gemini_provider import GeminiProvider
from app.ai.context_builder import build_system_prompt
from app.core.exceptions import NotFoundException, ForbiddenException


class AssistantService:
    def __init__(self, db: Session):
        self.db = db
        self.patient_repo = PatientRepository(db)
        self.gemini_provider = GeminiProvider()

    def _check_access(self, current_user: User, patient_id: str):
        if not self.patient_repo.check_access(current_user, patient_id):
            raise ForbiddenException(message="Access denied to patient assistant.")

    def get_or_create_conversation(self, patient_id: str, current_user: User) -> ConversationResponse:
        self._check_access(current_user, patient_id)

        conv = (
            self.db.query(Conversation)
            .filter(Conversation.patient_id == patient_id, Conversation.status == "ACTIVE")
            .order_by(Conversation.created_at.desc())
            .first()
        )
        if not conv:
            conv = Conversation(
                patient_id=patient_id,
                started_by_user_id=current_user.id,
                title="Daily Care Companion",
                status="ACTIVE",
            )
            self.db.add(conv)
            self.db.commit()
            self.db.refresh(conv)

        return self._to_conversation_response(conv)

    def list_conversations(self, patient_id: str, current_user: User) -> List[ConversationResponse]:
        self._check_access(current_user, patient_id)
        convs = (
            self.db.query(Conversation)
            .filter(Conversation.patient_id == patient_id)
            .order_by(Conversation.created_at.desc())
            .all()
        )
        return [self._to_conversation_response(c) for c in convs]

    def send_message(
        self,
        patient_id: str,
        conversation_id: str,
        user_content: str,
        current_user: User,
        mode: str = "normal",
        attachment: Optional[Dict[str, Any]] = None,
    ) -> MessageResponse:
        self._check_access(current_user, patient_id)

        conv = self.db.query(Conversation).filter(Conversation.id == conversation_id).first()
        if not conv or conv.patient_id != patient_id:
            raise NotFoundException(message="Conversation not found.")

        user_tool_calls = {}
        if attachment and (attachment.get("attachment_url") or attachment.get("attachment_data_url") or attachment.get("attachment_name")):
            user_tool_calls["attachment"] = {
                "url": attachment.get("attachment_url"),
                "name": attachment.get("attachment_name"),
                "type": attachment.get("attachment_type"),
                "data_url": attachment.get("attachment_data_url"),
            }

        # 1. Save user message
        display_content = user_content.strip() if user_content else ""
        if not display_content and attachment and attachment.get("attachment_name"):
            display_content = f"Uploaded {attachment['attachment_name']}"

        user_msg = Message(
            conversation_id=conv.id,
            role="USER",
            content=display_content or "Hello",
            content_type="ATTACHMENT" if user_tool_calls.get("attachment") else "TEXT",
            tool_calls=user_tool_calls if user_tool_calls else None,
        )
        self.db.add(user_msg)
        self.db.commit()

        # 2. Build Rich Dual Context (Public Geriatric + Private Patient Data)
        system_prompt = build_system_prompt(patient_id, self.db, mode=mode)

        # 3. Call Multi-Mode Gemini Provider
        ai_res = self.gemini_provider.generate_assistant_reply(
            system_prompt=system_prompt,
            user_message=user_content,
            mode=mode,
            attachment=attachment,
        )

        metadata = {
            "active_model": ai_res.get("active_model"),
            "mode": mode,
            "provider": ai_res.get("provider"),
        }

        # 4. Save assistant reply
        assist_msg = Message(
            conversation_id=conv.id,
            role="ASSISTANT",
            content=ai_res["reply"],
            content_type="TEXT",
            tool_calls=metadata,
        )
        self.db.add(assist_msg)
        self.db.commit()
        self.db.refresh(assist_msg)

        return self._to_message_response(assist_msg)

    def list_memory_items(self, patient_id: str, current_user: User) -> List[MemoryItemResponse]:
        self._check_access(current_user, patient_id)
        items = (
            self.db.query(MemoryItem)
            .filter(MemoryItem.patient_id == patient_id, MemoryItem.is_active == True)
            .all()
        )
        return [MemoryItemResponse.model_validate(i) for i in items]

    def create_memory_item(self, patient_id: str, data: MemoryItemCreate, current_user: User) -> MemoryItemResponse:
        self._check_access(current_user, patient_id)
        item = MemoryItem(
            patient_id=patient_id,
            memory_type=data.memory_type,
            content=data.content,
            sensitivity=data.sensitivity,
            is_active=True,
        )
        self.db.add(item)
        self.db.commit()
        self.db.refresh(item)
        return MemoryItemResponse.model_validate(item)

    def _to_message_response(self, m: Message) -> MessageResponse:
        res = MessageResponse.model_validate(m)
        if m.tool_calls and isinstance(m.tool_calls, dict):
            res.active_model = m.tool_calls.get("active_model")
            att = m.tool_calls.get("attachment")
            if att and isinstance(att, dict):
                res.attachment_url = att.get("url")
                res.attachment_name = att.get("name")
                res.attachment_type = att.get("type")
                res.attachment_data_url = att.get("data_url")
        return res

    def _to_conversation_response(self, conv: Conversation) -> ConversationResponse:
        messages = (
            self.db.query(Message)
            .filter(Message.conversation_id == conv.id)
            .order_by(Message.created_at.asc())
            .all()
        )
        return ConversationResponse(
            id=conv.id,
            patient_id=conv.patient_id,
            title=conv.title,
            status=conv.status,
            messages=[self._to_message_response(m) for m in messages],
            created_at=conv.created_at,
        )

    def get_status(self, patient_id: str, current_user: User) -> AssistantStatusResponse:
        self._check_access(current_user, patient_id)
        connected = bool(self.gemini_provider.api_key) and not settings.USE_MOCK_AI
        return AssistantStatusResponse(
            ai_connected=connected,
            active_model=f"Google Gemini ({settings.GEMINI_LIVE_MODEL})" if connected else "Offline replies (no AI)",
        )
