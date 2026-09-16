from app import db

class FuelLog(db.Model):
    __tablename__ = "fuel_logs"

    id = db.Column(db.Integer, primary_key=True)
    vehicle_id = db.Column(db.Integer, db.ForeignKey("vehicles.id"), nullable=False)
    data = db.Column(db.Date, nullable=False)
    km = db.Column(db.Float, nullable=False)
    litros = db.Column(db.Numeric(8, 2), nullable=False)
    custo_total = db.Column(db.Numeric(8, 2), nullable=False)
    local = db.Column(db.String(100))