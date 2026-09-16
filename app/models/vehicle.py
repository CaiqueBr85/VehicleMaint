from app import db

class Vehicle(db.Model):
    __tablename__ = "vehicles"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    marca = db.Column(db.String(100), nullable=False)
    modelo = db.Column(db.String(100), nullable=False)
    ano = db.Column(db.Integer, nullable=False)
    matricula = db.Column(db.String(20))
    combustivel = db.Column(db.String(30))
    cor = db.Column(db.String(30))
    tipo = db.Column(db.String(20), default="outro")
    ativo = db.Column(db.Boolean, default=True)

    odometer_logs = db.relationship("OdometerLog", backref="vehicle", lazy=True, cascade="all, delete-orphan")
    maintenance_plans = db.relationship("MaintenancePlan", backref="vehicle", lazy=True, cascade="all, delete-orphan")
    fuel_logs = db.relationship("FuelLog", backref="vehicle", lazy=True, cascade="all, delete-orphan")
    transfer_requests = db.relationship("TransferRequest", foreign_keys="TransferRequest.vehicle_id", lazy=True, cascade="all, delete-orphan")
        
    def get_odometer_current(self):
        from app.models.odometer import OdometerLog
        log = OdometerLog.query.filter_by(vehicle_id=self.id).order_by(OdometerLog.data.desc(), OdometerLog.criado_em.desc()).first()
        return log.km if log else 0

    def get_active_plans(self):
        from app.models.maintenance_plan import MaintenancePlan
        return MaintenancePlan.query.filter_by(vehicle_id=self.id).all()
    
    def get_daily_avg_km(self):
        from app.models.odometer import OdometerLog
        from app.models.maintenance_record import MaintenanceRecord
        from app.models.maintenance_plan import MaintenancePlan
        from app.models.fuel_log import FuelLog

        pontos = []

        odos = OdometerLog.query.filter_by(vehicle_id=self.id).all()
        for o in odos:
            pontos.append((o.data, float(o.km)))

        manut = (MaintenanceRecord.query
                .join(MaintenancePlan)
                .filter(MaintenancePlan.vehicle_id == self.id)
                .all())
        for r in manut:
            pontos.append((r.data, float(r.km)))

        fuels = FuelLog.query.filter_by(vehicle_id=self.id).all()
        for f in fuels:
            pontos.append((f.data, float(f.km)))

        if not pontos:
            return None

        # Agrupa por data — usa o km máximo de cada dia
        por_dia = {}
        for data, km in pontos:
            if data not in por_dia or km > por_dia[data]:
                por_dia[data] = km

        # Ordena e usa os últimos 5 dias distintos
        dias_ordenados = sorted(por_dia.items(), key=lambda x: x[0])
        dias_ordenados = dias_ordenados[-5:]

        if len(dias_ordenados) < 2:
            return None

        km_total   = dias_ordenados[-1][1] - dias_ordenados[0][1]
        dias_total = (dias_ordenados[-1][0] - dias_ordenados[0][0]).days

        if dias_total <= 0 or km_total <= 0:
            return None

        return round(km_total / dias_total, 2)