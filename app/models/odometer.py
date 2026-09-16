from app import db
from datetime import datetime
from zoneinfo import ZoneInfo

class OdometerLog(db.Model):
    __tablename__ = "odometer_logs"

    id = db.Column(db.Integer, primary_key=True)
    vehicle_id = db.Column(db.Integer, db.ForeignKey("vehicles.id"), nullable=False)
    km = db.Column(db.Float, nullable=False)
    data = db.Column(db.Date, nullable=False)
    criado_em = db.Column(db.DateTime, default=lambda: datetime.now(ZoneInfo("Europe/Lisbon")).replace(tzinfo=None))
    origem = db.Column(db.String(20), nullable=False, default="manual")