from app import db

class MaintenanceRecord(db.Model):
    __tablename__ = "maintenance_records"

    id = db.Column(db.Integer, primary_key=True)
    plan_id = db.Column(db.Integer, db.ForeignKey("maintenance_plans.id"), nullable=True)
    nome = db.Column(db.String(100), nullable=True)
    data = db.Column(db.Date, nullable=False)
    km = db.Column(db.Float, nullable=False)
    custo = db.Column(db.Numeric(10, 2))
    notas = db.Column(db.String(500), nullable=True)