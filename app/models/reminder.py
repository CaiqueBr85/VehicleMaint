from app import db
from datetime import datetime
from zoneinfo import ZoneInfo


class Reminder(db.Model):
    __tablename__ = "reminders"
    __table_args__ = {'extend_existing': True} 

    id            = db.Column(db.Integer, primary_key=True)
    plan_id       = db.Column(db.Integer, db.ForeignKey("maintenance_plans.id"), nullable=False)
    agendado_para = db.Column(db.Date, nullable=False)
    estado        = db.Column(db.String(20), default="pendente")
    enviado_em    = db.Column(db.DateTime)
    criado_em     = db.Column(db.DateTime, default=datetime.now)

    def mark_as_sent(self):
        self.estado     = "enviado"
        self.enviado_em = datetime.now(ZoneInfo("Europe/Lisbon")).replace(tzinfo=None)

    def mark_as_failed(self):
        self.estado = "pendente"

    def mark_as_cancelled(self):
        self.estado = "cancelado"