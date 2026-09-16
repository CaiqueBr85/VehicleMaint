from flask import Blueprint, render_template, redirect, url_for
from flask_jwt_extended import jwt_required, get_jwt_identity, unset_jwt_cookies
from app.models.user import User
from app.models.vehicle import Vehicle
from app.models.maintenance_record import MaintenanceRecord
from datetime import date


dashboard_bp = Blueprint("dashboard", __name__)


def _redirect_to_login():
    """Redireciona para login e limpa os cookies JWT inválidos."""
    response = redirect(url_for("auth.login"))
    unset_jwt_cookies(response)
    return response


def _get_user_or_redirect():
    """Devolve o utilizador atual ou redireciona para login se a sessão já não for válida."""
    user_id = get_jwt_identity()
    if not user_id:
        return None

    user = User.query.get(int(user_id))
    if not user:
        return None
    return user


@dashboard_bp.route("/dashboard")
@jwt_required()
def index():
    """Prepara o resumo principal do utilizador com os estados dos planos e atividade recente."""
    user = _get_user_or_redirect()
    if not user:
        return _redirect_to_login()

    vehicles = Vehicle.query.filter_by(user_id=user.id, ativo=True).all()

    total_ok       = 0
    total_warning  = 0
    total_critical = 0
    upcoming       = []
    vehicles_plans = {}

    for v in vehicles:
        current_km = v.get_odometer_current() or 0
        daily_avg = v.get_daily_avg_km() or 20
        # Exclui planos "Manual"
        plans = [p for p in v.get_active_plans() if p.nome != "Manual"]

        # Calcula a urgência de cada plano combinando km restantes e data prevista.
        def urgency(plan, ckm=current_km, davg=daily_avg):
            next_date, next_km, _ = plan.calculate_next_due()
            scores = []

            if next_km is not None:
                km_restantes = next_km - ckm
                scores.append(km_restantes if km_restantes >= 0 else -999999)

            if next_date is not None:
                dias_restantes = (next_date - date.today()).days
                media = davg if davg and davg > 0 else 20
                km_equivalente = dias_restantes * media
                scores.append(km_equivalente if dias_restantes >= 0 else -999999)

            return min(scores) if scores else float('inf')

        vehicles_plans[v.id] = sorted(plans, key=urgency)

        for plan in plans:
            status = plan.get_status()
            if status == "OK":
                total_ok += 1
            elif status == "QuaseVencida":
                total_warning += 1
            elif status == "Vencida":
                total_critical += 1

            next_date, next_km, _ = plan.calculate_next_due()
            km_restantes = (next_km - current_km) if next_km else float('inf')

            upcoming.append({
                "plan":         plan,
                "vehicle":      v,
                "status":       status,
                "next_date":    next_date,
                "next_km":      next_km,
                "km_restantes": km_restantes
            })

    # Ordenar upcoming: status primeiro, depois km restantes
    def sort_key(x):
        if x["status"] == "Vencida":
            status_order = 0
        elif x["status"] == "QuaseVencida":
            status_order = 1
        else:
            status_order = 2
        return (status_order, x["km_restantes"])
    # Ordena os planos mais urgentes para aparecerem primeiro no dashboard.
    upcoming.sort(key=sort_key)

    # Recolhe os registos recentes para mostrar a atividade mais recente.
    all_records = []
    for v in vehicles:
        for plan in v.get_active_plans():
            for record in plan.records:
                all_records.append({"record": record, "plan": plan, "vehicle": v})

    all_records.sort(key=lambda x: x["record"].data, reverse=True)
    recent_records = all_records[:5]

    today = date.today()
    days_of_week = ["Segunda-feira","Terça-feira","Quarta-feira","Quinta-feira","Sexta-feira","Sábado","Domingo"]
    months       = ["Jan","Fev","Mar","Abr","Mai","Jun","Jul","Ago","Set","Out","Nov","Dez"]
    today_str    = f"{days_of_week[today.weekday()]}, {today.day} {months[today.month-1]} {today.year}"

    return render_template("dashboard/index.html",
        user=user,
        vehicles=vehicles,
        vehicles_plans=vehicles_plans,
        total_ok=total_ok,
        hoje_dt=date.today(),
        total_warning=total_warning,
        total_critical=total_critical,
        upcoming=upcoming,
        recent_records=recent_records,
        today_str=today_str
    )