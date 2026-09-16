import enum
from datetime import datetime
from zoneinfo import ZoneInfo
from app import db

class TransferStatus(enum.Enum):
    pendente  = "pendente"
    aceite    = "aceite"
    rejeitado = "rejeitado"

class TransferRequest(db.Model):
    __tablename__ = "transfer_requests"

    id              = db.Column(db.Integer, primary_key=True)
    vehicle_id      = db.Column(db.Integer, db.ForeignKey("vehicles.id"), nullable=False)
    remetente_id    = db.Column(db.Integer, db.ForeignKey("users.id"),    nullable=False)
    destinatario_id = db.Column(db.Integer, db.ForeignKey("users.id"),    nullable=False)
    estado          = db.Column(db.Enum(TransferStatus), default=TransferStatus.pendente, nullable=False)
    mensagem        = db.Column(db.String(255), nullable=True)
    criado_em       = db.Column(db.DateTime, default=lambda: datetime.now(ZoneInfo("Europe/Lisbon")).replace(tzinfo=None))
    respondido_em   = db.Column(db.DateTime, nullable=True)

    vehicle      = db.relationship("Vehicle", foreign_keys=[vehicle_id], overlaps="transfer_requests")
    remetente    = db.relationship("User",    foreign_keys=[remetente_id])
    destinatario = db.relationship("User",    foreign_keys=[destinatario_id])