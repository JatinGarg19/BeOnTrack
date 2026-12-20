from sqlalchemy.orm import Session

from .models import AuditLog


def record(db: Session, actor_id: int | None, action: str, entity_type: str, entity_id: int | None, **detail) -> None:
    db.add(AuditLog(actor_id=actor_id, action=action, entity_type=entity_type, entity_id=entity_id, detail=detail))
