from app import db
from datetime import datetime
from zoneinfo import ZoneInfo

class ActivityLog(db.Model):
    __tablename__ = "activity_logs"

    id         = db.Column(db.Integer, primary_key=True)
    admin_id   = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    acao       = db.Column(db.String(255), nullable=False)
    criado_em  = db.Column(db.DateTime,
                    default=lambda: datetime.now(ZoneInfo("Europe/Lisbon")).replace(tzinfo=None))

    admin = db.relationship("User", foreign_keys=[admin_id])