from app import db
from datetime import date, timedelta
from dateutil.relativedelta import relativedelta

class MaintenancePlan(db.Model):
    __tablename__ = "maintenance_plans"

    id = db.Column(db.Integer, primary_key=True)
    vehicle_id = db.Column(db.Integer, db.ForeignKey("vehicles.id"), nullable=False)
    nome = db.Column(db.String(100), nullable=False)
    intervalo_km = db.Column(db.Float)
    intervalo_meses = db.Column(db.Integer)
    margem_alerta_km = db.Column(db.Float, default=500)
    margem_alerta_dias = db.Column(db.Integer, default=14)
    ultimo_km = db.Column(db.Float)
    ultimo_data = db.Column(db.Date)

    records = db.relationship("MaintenanceRecord", backref="plan", lazy=True, cascade="all, delete-orphan")
    reminders = db.relationship("Reminder", backref="plan", lazy=True, cascade="all, delete-orphan")

    def calculate_next_due(self):
        from app.models.odometer import OdometerLog

        next_km           = None
        next_date         = None
        next_date_by_time = None
        date_is_estimate  = False

        # ── Próxima km absoluta ──────────────────────────────────────
        if self.ultimo_km and self.intervalo_km:
            next_km = self.ultimo_km + self.intervalo_km

        # ── Próxima data por TEMPO ───────────────────────────────────
        if self.ultimo_data and self.intervalo_meses:
            next_date_by_time = self.ultimo_data + relativedelta(months=self.intervalo_meses)

        # ── Próxima data PREVISTA por km/dia ─────────────────────────
        next_date_by_km = None
        if next_km:
            current_km = self.vehicle.get_odometer_current()
            km_restantes = next_km - (current_km or 0)

            if km_restantes > 0:
                daily_avg = self.vehicle.get_daily_avg_km()
                if daily_avg and daily_avg > 0:
                    dias = int(km_restantes / daily_avg)

                    # Data de referência: a mais recente entre último log e último_data do plano
                    ultimo_log = (OdometerLog.query
                                .filter_by(vehicle_id=self.vehicle_id)
                                .order_by(OdometerLog.data.desc(), OdometerLog.criado_em.desc())
                                .first())

                    candidatas_data = [d for d in [
                        ultimo_log.data if ultimo_log else None,
                        self.ultimo_data
                    ] if d]

                    data_ref = max(candidatas_data) if candidatas_data else date.today()
                    next_date_by_km = data_ref + timedelta(days=dias)

        # ── Whichever comes first ─────────────────────────────────────
        candidatas = [d for d in [next_date_by_time, next_date_by_km] if d]
        if candidatas:
            next_date = min(candidatas)
            date_is_estimate = (next_date == next_date_by_km and next_date != next_date_by_time)

        return next_date, next_km, date_is_estimate

    def get_status(self):
        today = date.today()
        current_km = self.vehicle.get_odometer_current()
        next_date, next_km, date_is_estimate = self.calculate_next_due()

        date_critical = next_date and next_date <= today
        km_critical = next_km and current_km >= next_km
        if date_critical or km_critical:
            return "Vencida"

        date_warning = next_date and (next_date - today).days <= self.margem_alerta_dias
        km_warning = next_km and (next_km - current_km) <= self.margem_alerta_km
        if date_warning or km_warning:
            return "QuaseVencida"

        return "OK"

    def update_after_service(self, km, data):
        self.ultimo_km = km
        self.ultimo_data = data