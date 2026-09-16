from flask import Blueprint, current_app, render_template, request, redirect, url_for, jsonify
from flask_jwt_extended import jwt_required, get_jwt_identity, unset_jwt_cookies
from app import db
from app.models import vehicle
from app.models.user import User
from app.models.vehicle import Vehicle
from app.models.fuel_log import FuelLog
from app.models.maintenance_record import MaintenanceRecord
from app.models.maintenance_plan import MaintenancePlan
from app.models.odometer import OdometerLog
from app.utils.km_utils import get_vizinhos_km
from datetime import date
from decimal import Decimal, InvalidOperation
from app.reminders_scheduler import check_plans_and_notify
from app.models.transfer_request import TransferRequest, TransferStatus
import re
vehicles_bp = Blueprint("vehicles", __name__)


def _redirect_to_login():
    """Redireciona para login e limpa os cookies JWT inválidos."""
    response = redirect(url_for("auth.login"))
    unset_jwt_cookies(response)
    return response


def _get_user_or_redirect():
    """Devolve o utilizador autenticado ou redireciona para login se a conta já não existir."""
    user_id = get_jwt_identity()
    if not user_id:
        return None

    user = User.query.get(int(user_id))
    if not user:
        return None
    return user


# Construção do contexto da página de detalhe do veículo

def build_vehicle_detail_context(vehicle, extra=None):
    """Constrói o contexto completo utilizado na página de detalhe do veículo."""
    plans = [p for p in vehicle.get_active_plans() if p.nome != "Manual"]
    plans_historial = vehicle.get_active_plans()
    current_km = vehicle.get_odometer_current()
    daily_avg = vehicle.get_daily_avg_km() or 0

    def get_urgency_score(plan):
        next_date, next_km, date_is_estimate = plan.calculate_next_due()
        scores = []

        if next_km and current_km:
            km_restantes = next_km - current_km
            scores.append(km_restantes if km_restantes >= 0 else -999999)

        if next_date:
            dias_restantes = (next_date - date.today()).days
            media = daily_avg if daily_avg > 0 else 20
            km_equivalente = dias_restantes * media
            scores.append(km_equivalente if dias_restantes >= 0 else -999999)

        return min(scores) if scores else float('inf')

    plans = sorted(plans, key=get_urgency_score)

    fuel_logs = FuelLog.query\
        .filter_by(vehicle_id=vehicle.id)\
        .order_by(FuelLog.data.desc(), FuelLog.id.desc())\
        .all()

    odometer_logs = OdometerLog.query\
        .filter_by(vehicle_id=vehicle.id)\
        .order_by(OdometerLog.data.desc(), OdometerLog.km.desc())\
        .all()

    maintenance_records = MaintenanceRecord.query\
        .join(MaintenancePlan, MaintenanceRecord.plan_id == MaintenancePlan.id)\
        .filter(MaintenancePlan.vehicle_id == vehicle.id)\
        .order_by(MaintenanceRecord.data.desc(), MaintenanceRecord.id.desc())\
        .all()

    last_per_plan_ids = set()
    _seen_plans = set()
    for r in maintenance_records:
        key = f"manual_{r.id}" if (r.plan and r.plan.nome == "Manual") else (r.plan_id or f"noid_{r.id}")
        if key not in _seen_plans:
            _seen_plans.add(key)
            last_per_plan_ids.add(r.id)

    inicial_ids = set()
    for p in plans_historial:
        if p.nome != "Manual":
            primeiro = MaintenanceRecord.query.filter_by(plan_id=p.id)\
                .order_by(MaintenanceRecord.data.asc(), MaintenanceRecord.id.asc())\
                .first()
            if primeiro:
                inicial_ids.add(primeiro.id)

    ultimo_odo = OdometerLog.query\
        .filter_by(vehicle_id=vehicle.id)\
        .order_by(OdometerLog.data.desc(), OdometerLog.km.desc())\
        .first()

    data_minima_odo = ultimo_odo.data.isoformat() if ultimo_odo else None
    hoje = date.today().isoformat()

    # Reúne os diferentes tipos de registo numa linha temporal única.
    activities = []

    for log in odometer_logs:
        activities.append({
            "id": log.id,
            "tipo": "odometro",
            "titulo": "Odómetro atualizado",
            "descricao": f"{int(log.km)} km",
            "data": log.data,
            "km": float(log.km),
            "ordem": log.id,
            "icone": "📝",
            "classe": "odo",
            "origem": log.origem
        })

    for fuel in fuel_logs:
        descricao = f"{float(fuel.litros):.2f} L • {float(fuel.custo_total):.2f} € • {int(fuel.km)} km"
        if fuel.local:
            descricao += f" • {fuel.local}"
        activities.append({
            "tipo": "abastecimento",
            "titulo": "Abastecimento registado",
            "descricao": descricao,
            "data": fuel.data,
            "km": float(fuel.km),
            "ordem": fuel.id,
            "icone": "⛽",
            "classe": "fuel"
        })

    for record in maintenance_records:
        nome_plano = record.plan.nome if record.plan else "Manutenção"
        if record.plan and record.plan.nome == "Manual":
            nome_plano = (record.nome or "Manutenção Manual") + " (Manual)"
        descricao = f"{nome_plano} • {int(record.km)} km"
        if record.custo is not None:
            descricao += f" • {float(record.custo):.2f} €"
        if record.notas:
            descricao += f" • {record.notas[:60]}"
        activities.append({
            "tipo": "manutencao",
            "titulo": "Manutenção realizada",
            "descricao": descricao,
            "data": record.data,
            "km": float(record.km),
            "ordem": record.id,
            "icone": "🔧",
            "classe": "maint"
        })

    activities.sort(key=lambda x: (x["data"], x["km"]), reverse=True)
    total_activities = len(activities)
    activities = activities[:8]

    total_gasto = sum(float(f.custo_total) for f in fuel_logs)
    total_litros = sum(float(f.litros) for f in fuel_logs)
    media_consumo = None
    km_por_litro = None
    if len(fuel_logs) >= 2:
        logs_ord = sorted(fuel_logs, key=lambda f: (f.data, f.id))
        km_inicio = logs_ord[0].km
        km_fim = logs_ord[-1].km
        distancia = km_fim - km_inicio
        litros_considerados = sum(float(f.litros) for f in logs_ord[1:])
        if distancia > 0:
            media_consumo = (litros_considerados / distancia) * 100
    if media_consumo and media_consumo > 0:
        km_por_litro = 100 / media_consumo

    context = {
        "vehicle": vehicle,
        "plans": plans,
        "plans_historial": plans_historial,
        "fuel_logs": fuel_logs,
        "total_gasto": total_gasto,
        "total_litros": total_litros,
        "media_consumo": media_consumo,
        "km_por_litro": km_por_litro,
        "hoje": hoje,
        "hoje_dt": date.today(),
        "data_minima_odo": data_minima_odo,
        "activities": activities,
        "total_activities": total_activities,
        "all_records": maintenance_records,
        "all_fuels": fuel_logs,
        "all_odo": odometer_logs,
        "last_per_plan_ids": last_per_plan_ids,
        "inicial_ids": inicial_ids,
        "odo_error": None,
        "odo_km_value": "",
        "odo_data_value": hoje,
        "fuel_error": None,
        "fuel_km_value": "",
        "fuel_data_value": hoje,
        "fuel_litros_value": "",
        "fuel_custo_value": "",
        "fuel_local_value": "",
        "open_modal": None,
        "maint_error": None,
        "maint_plan_id": None,
        "edit_maint_id": None,
        "edit_fuel_id": None,
        "edit_odo_id": None,
        "maint_error_delete": None,
        "fuel_error_delete": None,
        "odo_error_delete": None
    }

    if extra:
        context.update(extra)

    return context


def _criar_odo_para_dependentes(vehicle_id, odo_alvo_id, km, excluir_maint_id=None, excluir_fuel_id=None):
    """Preserva a consistência do histórico de odómetros quando um registo é removido.

    Esta função cria entradas adicionais para registos que dependiam da quilometragem antiga,
    evitando inconsistências na linha temporal após uma eliminação ou atualização.
    """
    outros_maint = MaintenanceRecord.query.join(MaintenancePlan).filter(
        MaintenancePlan.vehicle_id == vehicle_id,
        MaintenanceRecord.km == km,
        MaintenanceRecord.id != excluir_maint_id
    ).all()

    outros_fuel = FuelLog.query.filter(
        FuelLog.vehicle_id == vehicle_id,
        FuelLog.km == km,
        FuelLog.id != excluir_fuel_id
    ).all()

    for r in outros_maint:
        tem_odo = OdometerLog.query.filter(
            OdometerLog.vehicle_id == vehicle_id,
            OdometerLog.km == r.km,
            OdometerLog.data == r.data,
            OdometerLog.origem == "maintenance",
            OdometerLog.id != odo_alvo_id
        ).first()
        if not tem_odo:
            db.session.add(OdometerLog(vehicle_id=vehicle_id, km=r.km, data=r.data, origem="maintenance"))

    for r in outros_fuel:
        tem_odo = OdometerLog.query.filter(
            OdometerLog.vehicle_id == vehicle_id,
            OdometerLog.km == r.km,
            OdometerLog.data == r.data,
            OdometerLog.origem == "fuel",
            OdometerLog.id != odo_alvo_id
        ).first()
        if not tem_odo:
            db.session.add(OdometerLog(vehicle_id=vehicle_id, km=r.km, data=r.data, origem="fuel"))
        
    novo_actual = (
        OdometerLog.query
        .filter(
            OdometerLog.vehicle_id == vehicle_id,
            OdometerLog.id != odo_alvo_id
        )
        .order_by(OdometerLog.data.desc(), OdometerLog.km.desc())
        .first()
    )
    novo_km_atual = float(novo_actual.km) if novo_actual else 0

    todos_fuels = FuelLog.query.filter_by(vehicle_id=vehicle_id).all()
    for f in todos_fuels:
        if excluir_fuel_id and f.id == excluir_fuel_id:
            continue
        if float(f.km) > novo_km_atual:
            existe = OdometerLog.query.filter(
                OdometerLog.vehicle_id == vehicle_id,
                OdometerLog.km == f.km,
                OdometerLog.data == f.data,
                OdometerLog.id != odo_alvo_id
            ).first()
            if not existe:
                db.session.add(OdometerLog(vehicle_id=vehicle_id, km=f.km, data=f.data, origem='fuel'))

    todas_manut = (
        MaintenanceRecord.query
        .join(MaintenancePlan)
        .filter(MaintenancePlan.vehicle_id == vehicle_id)
        .all()
    )
    for r in todas_manut:
        if excluir_maint_id and r.id == excluir_maint_id:
            continue
        if float(r.km) > novo_km_atual:
            existe = OdometerLog.query.filter(
                OdometerLog.vehicle_id == vehicle_id,
                OdometerLog.km == r.km,
                OdometerLog.data == r.data,
                OdometerLog.id != odo_alvo_id
            ).first()
            if not existe:
                db.session.add(OdometerLog(vehicle_id=vehicle_id, km=r.km, data=r.data, origem='maintenance'))


@vehicles_bp.route("/vehicles")
@jwt_required()
def list():
    user_id = get_jwt_identity()
    vehicles = Vehicle.query.filter_by(user_id=int(user_id), ativo=True).all()

    plans_sorted_map = {}
    last_maintenance_map = {}
    for v in vehicles:
        last_record = (
            MaintenanceRecord.query
            .join(MaintenancePlan, MaintenanceRecord.plan_id == MaintenancePlan.id)
            .filter(
                MaintenancePlan.vehicle_id == v.id,
                MaintenancePlan.nome != "Manual"
            )
            .order_by(MaintenanceRecord.data.desc(), MaintenanceRecord.id.desc())
            .first()
        )
        last_maintenance_map[v.id] = last_record

        current_km = v.get_odometer_current() or 0
        daily_avg = v.get_daily_avg_km() or 20
        vehicle_plans = []

        for p in v.get_active_plans():
            if p.nome == "Manual":
                continue

            next_date, next_km, _ = p.calculate_next_due()
            scores = []

            if next_km:
                km_restantes = next_km - current_km
                scores.append(km_restantes if km_restantes >= 0 else -999999)

            if next_date:
                dias_restantes = (next_date - date.today()).days
                km_equivalente = dias_restantes * daily_avg
                scores.append(km_equivalente if dias_restantes >= 0 else -999999)

            urgency = min(scores) if scores else float('inf')
            vehicle_plans.append((urgency, p))

        vehicle_plans.sort(key=lambda x: x[0])
        plans_sorted_map[v.id] = [p for _, p in vehicle_plans]

    pendentes_recebidas = TransferRequest.query.filter_by(
        destinatario_id=user_id,
        estado=TransferStatus.pendente
    ).order_by(TransferRequest.criado_em.desc()).all()
    pendentes_enviadas = TransferRequest.query.filter_by(
        remetente_id=user_id,
        estado=TransferStatus.pendente
    ).order_by(TransferRequest.criado_em.desc()).all()

    return render_template(
        "vehicles/list.html",
        vehicles=vehicles,
        last_maintenance_map=last_maintenance_map,
        plans_sorted_map=plans_sorted_map,
        pendentes_recebidas=pendentes_recebidas,
        pendentes_enviadas=pendentes_enviadas,
        hoje_dt=date.today()
    )

def validar_matricula(matricula):
    """Valida formato de matrícula — aceita PT e estrangeiras."""
    if not matricula:
        return None  # campo opcional
    matricula = matricula.strip().upper()
    if len(matricula) < 2:
        return 'A matrícula deve ter pelo menos 2 caracteres.'
    if len(matricula) > 15:
        return 'A matrícula não pode ter mais de 15 caracteres.'
    if not re.match(r'^[A-Z0-9\-]+$', matricula):
        return 'A matrícula só pode conter letras, números e hífens.'
    return None  # válida

@vehicles_bp.route("/vehicles/add", methods=["GET", "POST"])
@jwt_required()
def add():
    user_id = get_jwt_identity()
    ano_atual = date.today().year
    hoje=date.today().isoformat()
    if request.method == "POST":
        marca = request.form.get("marca")
        modelo = request.form.get("modelo")
        ano = request.form.get("ano")
        tipo = request.form.get("tipo")
        matricula = request.form.get("matricula")
        cor = request.form.get("cor")
        combustivel = request.form.get("combustivel")
        odometro = request.form.get("odometro")
        
        if not marca or not modelo or not ano or not combustivel or not tipo:
            return render_template("vehicles/add.html", error="Preenche todos os campos obrigatórios.", km_value=float(odometro) if odometro else 0, ano_atual=ano_atual, hoje=hoje)
        if int(ano) > ano_atual or int(ano) < 1950:
            return render_template("vehicles/add.html", error=f"O ano deve estar entre 1950 e {ano_atual}.", km_value=float(odometro) if odometro else 0, ano_atual=ano_atual, hoje=hoje)
        erro_matricula = validar_matricula(matricula)
        if erro_matricula:
            return render_template('vehicles/add.html', error=erro_matricula, km_value=float(odometro) if odometro else 0, ano_atual=ano_atual, hoje=hoje)
        if odometro:
            try:
                odometro_float = float(odometro)
            except ValueError:
                return render_template("vehicles/add.html", error="Odómetro inválido.", km_value=0, ano_atual=ano_atual, hoje=hoje)
            
            if odometro_float < 0:
                return render_template("vehicles/add.html", error="O odómetro não pode ser negativo.", km_value=odometro_float, ano_atual=ano_atual, hoje=hoje)
            
            if odometro_float > 9999999:
                return render_template("vehicles/add.html", error="O odómetro não pode ser superior a 9 999 999 km.", km_value=odometro_float, ano_atual=ano_atual, hoje=hoje)
        if marca and len(marca) > 100:
            return render_template("vehicles/add.html", error="A marca não pode ter mais de 100 caracteres.",
                                km_value=float(odometro) if odometro else 0, ano_atual=ano_atual, hoje=hoje)
        if modelo and len(modelo) > 100:
            return render_template("vehicles/add.html", error="O modelo não pode ter mais de 100 caracteres.",
                                km_value=float(odometro) if odometro else 0, ano_atual=ano_atual, hoje=hoje)
        if combustivel and len(combustivel) > 30:
            return render_template("vehicles/add.html", error="O combustível não pode ter mais de 30 caracteres.",
                                km_value=float(odometro) if odometro else 0, ano_atual=ano_atual, hoje=hoje)
        if cor and len(cor) > 30:
            return render_template("vehicles/add.html", error="A cor não pode ter mais de 30 caracteres.",
                                km_value=float(odometro) if odometro else 0, ano_atual=ano_atual, hoje=hoje)
        if tipo and len(tipo) > 20:
            return render_template("vehicles/add.html", error="O tipo não pode ter mais de 20 caracteres.",
                                km_value=float(odometro) if odometro else 0, ano_atual=ano_atual, hoje=hoje)
        odometro_data = None
        if odometro and float(odometro) > 0:
            odometro_data_raw = request.form.get("odometro_data", "").strip()
            if not odometro_data_raw:
                return render_template("vehicles/add.html",
                                    error="A data do odómetro é obrigatória.",
                                    km_value=float(odometro), ano_atual=ano_atual, hoje=hoje)
            try:
                odometro_data = date.fromisoformat(odometro_data_raw)
            except ValueError:
                return render_template("vehicles/add.html",
                                    error="Data do odómetro inválida.",
                                    km_value=float(odometro), ano_atual=ano_atual, hoje=hoje)
            if odometro_data > date.today():
                return render_template("vehicles/add.html",
                                    error="A data do odómetro não pode ser no futuro.",
                                    km_value=float(odometro), ano_atual=ano_atual, hoje=hoje)
            
        vehicle = Vehicle(
            user_id=int(user_id),
            marca=marca,
            modelo=modelo,
            ano=int(ano),
            matricula=matricula,
            combustivel=combustivel,
            cor=cor,
            tipo=tipo,
            ativo=True
        )
        db.session.add(vehicle)
        db.session.flush()

        plano_manual = MaintenancePlan(
            vehicle_id=vehicle.id,
            nome="Manual",
            intervalo_km=None,
            intervalo_meses=None,
            margem_alerta_km=0,
            margem_alerta_dias=0,
            ultimo_km=None,
            ultimo_data=None
        )
        db.session.add(plano_manual)

        if odometro and float(odometro) > 0:
            log = OdometerLog(
                vehicle_id=vehicle.id,
                km=float(odometro),
                data=odometro_data,
                origem="manual"
            )
            db.session.add(log)

        db.session.commit()
        return redirect(url_for("vehicles.detail", vehicle_id=vehicle.id))

    return render_template("vehicles/add.html", km_value=0, ano_atual=ano_atual, hoje=hoje)


def _redirect_safe_back():
    """Volta à página anterior se for uma rota válida e do mesmo domínio."""
    from urllib.parse import urlparse

    referer = request.headers.get("Referer", "")
    if referer:
        referer_parsed = urlparse(referer)
        own_host = urlparse(request.host_url).netloc

        if referer_parsed.netloc == own_host:
            referer_path = referer_parsed.path
            if _is_valid_route(referer_path):
                return redirect(referer)

    return redirect(url_for("vehicles.list"))


def _is_valid_route(path: str) -> bool:
    """Verifica se o path corresponde a uma rota registada no Flask."""
    from werkzeug.routing import RequestRedirect
    from werkzeug.exceptions import MethodNotAllowed, NotFound

    adapter = current_app.url_map.bind("")
    try:
        adapter.match(path, method="GET")
        return True
    except (NotFound, RequestRedirect):
        return False
    except MethodNotAllowed:
        return True
    except Exception:
        return False


@vehicles_bp.route("/<int:vehicle_id>")
@jwt_required()
def detail(vehicle_id):
    user_id = get_jwt_identity()
    vehicle = Vehicle.query.filter_by(
        id=vehicle_id,
        user_id=int(user_id),
        ativo=True
    ).first()

    if not vehicle:
        return _redirect_safe_back()

    context = build_vehicle_detail_context(vehicle, {
        "maint_error": request.args.get("maint_error"),
        "fuel_error": request.args.get("fuel_error"),
        "odo_error": request.args.get("odo_error"),
        "maint_error_delete": request.args.get("maint_error_delete"),
        "fuel_error_delete": request.args.get("fuel_error_delete"),
        "odo_error_delete": request.args.get("odo_error_delete"),
        "edit_maint_id": request.args.get("edit_maint_id", type=int),
        "edit_fuel_id": request.args.get("edit_fuel_id", type=int),
        "edit_odo_id": request.args.get("edit_odo_id", type=int),
        "maint_plan_id": request.args.get("maint_plan_id", type=int),
        "open_modal": request.args.get("open_modal"),
    })

    return render_template("vehicles/detail.html", **context)


@vehicles_bp.route("/vehicles/<int:vehicle_id>/edit", methods=["GET", "POST"])
@jwt_required()
def edit(vehicle_id):
    user_id = get_jwt_identity()
    vehicle = Vehicle.query.filter_by(id=vehicle_id, user_id=int(user_id), ativo=True).first()
    if not vehicle:
        return _redirect_safe_back()
    
    ano_atual = date.today().year
    km_value = vehicle.get_odometer_current()

    if request.method == "POST":
        marca      = request.form.get("marca", "").strip()
        modelo     = request.form.get("modelo", "").strip()
        ano        = request.form.get("ano", "").strip()
        matricula  = request.form.get("matricula", "").strip()
        combustivel = request.form.get("combustivel", "").strip()
        cor        = request.form.get("cor", "").strip()
        tipo       = request.form.get("tipo", "").strip()

        # Validações
        if not marca or not modelo or not ano or not combustivel or not tipo:
            return render_template("vehicles/add.html", vehicle=vehicle,
                                error="Preenche todos os campos obrigatórios.",
                                km_value=km_value or 0, ano_atual=ano_atual)

        try:
            ano_int = int(ano)
        except ValueError:
            return render_template("vehicles/add.html", vehicle=vehicle,
                                error="Ano inválido.", km_value=km_value or 0, ano_atual=ano_atual)

        if ano_int > ano_atual or ano_int < 1950:
            return render_template("vehicles/add.html", vehicle=vehicle,
                                error=f"O ano deve estar entre 1950 e {ano_atual}.",
                                km_value=km_value or 0, ano_atual=ano_atual)

        erro_matricula = validar_matricula(matricula)
        if erro_matricula:
            return render_template("vehicles/add.html", vehicle=vehicle,
                                error=erro_matricula, km_value=km_value or 0, ano_atual=ano_atual)

        if marca and len(marca) > 100:
            return render_template("vehicles/add.html", vehicle=vehicle, error="A marca não pode ter mais de 100 caracteres.",
                                km_value=km_value, ano_atual=ano_atual)
        if modelo and len(modelo) > 100:
            return render_template("vehicles/add.html", vehicle=vehicle, error="O modelo não pode ter mais de 100 caracteres.",
                                km_value=km_value, ano_atual=ano_atual)
        if combustivel and len(combustivel) > 30:
            return render_template("vehicles/add.html", vehicle=vehicle, error="O combustível não pode ter mais de 30 caracteres.",
                                km_value=km_value, ano_atual=ano_atual)
        if cor and len(cor) > 30:
            return render_template("vehicles/add.html", vehicle=vehicle, error="A cor não pode ter mais de 30 caracteres.",
                                km_value=km_value, ano_atual=ano_atual)
        if tipo and len(tipo) > 20:
            return render_template("vehicles/add.html", vehicle=vehicle, error="O tipo não pode ter mais de 20 caracteres.",
                                km_value=km_value, ano_atual=ano_atual)

        # Só atribui depois de todas as validações passarem
        vehicle.marca       = marca
        vehicle.modelo      = modelo
        vehicle.ano         = ano_int
        vehicle.matricula   = matricula
        vehicle.combustivel = combustivel
        vehicle.cor         = cor
        vehicle.tipo        = tipo

        db.session.commit()
        return redirect(url_for("vehicles.detail", vehicle_id=vehicle.id))

    return render_template("vehicles/add.html", vehicle=vehicle, km_value=km_value, ano_atual=ano_atual)


@vehicles_bp.route("/vehicles/<int:vehicle_id>/delete", methods=["POST"])
@jwt_required()
def delete(vehicle_id):
    user_id = get_jwt_identity()
    vehicle = Vehicle.query.filter_by(id=vehicle_id, user_id=int(user_id), ativo=True).first()
    if not vehicle:
        return _redirect_safe_back()
    vehicle.ativo = False
    db.session.commit()
    return redirect(url_for("vehicles.list"))


@vehicles_bp.route("/<int:vehicle_id>/odometer/add", methods=["POST"])
@jwt_required()
def add_odometer(vehicle_id):
    user_id = get_jwt_identity()
    vehicle = Vehicle.query.filter_by(id=vehicle_id, user_id=int(user_id), ativo=True).first_or_404()

    km_str = request.form.get("km", "").strip()
    data_str = request.form.get("data", "").strip()

    error = None

    ultimo_odo = OdometerLog.query\
        .filter_by(vehicle_id=vehicle.id)\
        .order_by(OdometerLog.data.desc(), OdometerLog.km.desc())\
        .first()

    ultimo_fuel = FuelLog.query\
        .filter_by(vehicle_id=vehicle.id)\
        .order_by(FuelLog.data.desc(), FuelLog.km.desc())\
        .first()

    ultima_maint = (
        MaintenanceRecord.query
        .join(MaintenancePlan)
        .filter(MaintenancePlan.vehicle_id == vehicle.id)
        .order_by(MaintenanceRecord.data.desc(), MaintenanceRecord.km.desc())
        .first()
    )

    candidatas = [r for r in [ultimo_odo, ultimo_fuel, ultima_maint] if r]
    if candidatas:
        mais_recente = max(candidatas, key=lambda r: (r.data, r.km))
        data_minima = mais_recente.data
    else:
        data_minima = None

    if not km_str or not data_str:
        error = "Quilometragem e data são obrigatórios."
    else:
        try:
            km = float(km_str)
        except ValueError:
            error = "Quilometragem inválida."

    if not error:
        try:
            data = date.fromisoformat(data_str)
        except ValueError:
            error = "Data inválida."

    if not error and data_minima and data < data_minima:
        error = f"A data não pode ser anterior a {data_minima.strftime('%d/%m/%Y')}."

    if not error and data > date.today():
        error = "A data não pode ser no futuro."

    # ── Validar km contra vizinhos (inclui registos implícitos de fuel e maintenance) ──
    if not error:
        odo_antes_km, odo_antes_data, odo_depois_km, odo_depois_data = get_vizinhos_km(
            vehicle.id, data
        )

        if odo_antes_km is not None and km <= odo_antes_km:
            error = (
                f"O km ({int(km)} km) não pode ser inferior ou igual "
                f"ao registo de {odo_antes_data.strftime('%d/%m/%Y')} ({int(odo_antes_km)} km)."
            )

        if not error and odo_depois_km is not None and km >= odo_depois_km:
            error = (
                f"O km ({int(km)} km) não pode ser superior ou igual "
                f"ao registo de {odo_depois_data.strftime('%d/%m/%Y')} ({int(odo_depois_km)} km)."
            )

    if error:
        context = build_vehicle_detail_context(vehicle, {
            "odo_error": error,
            "odo_km_value": km_str,
            "odo_data_value": data_str or date.today().isoformat(),
            "open_modal": "odometro",
        })
        return render_template("vehicles/detail.html", **context)

    log = OdometerLog(
        vehicle_id=vehicle.id,
        km=km,
        data=data,
        origem="manual"
    )
    db.session.add(log)
    db.session.commit()
    check_plans_and_notify(vehicle, current_app._get_current_object())

    return redirect(url_for("vehicles.detail", vehicle_id=vehicle.id))


@vehicles_bp.route("/<int:vehicle_id>/fuel/add", methods=["POST"])
@jwt_required()
def add_fuel_log(vehicle_id):
    user_id = get_jwt_identity()

    vehicle = Vehicle.query.filter_by(
        id=vehicle_id,
        user_id=int(user_id),
        ativo=True
    ).first_or_404()

    data_str = request.form.get("data", "").strip()
    km_str = request.form.get("km", "").strip()
    litros_str = request.form.get("litros", "").strip().replace(",", ".")
    custo_str = request.form.get("custo_total", "").strip().replace(",", ".")
    local = request.form.get("local", "").strip()

    error = None

    if not data_str or not km_str or not litros_str or not custo_str:
        error = "Preenche data, km, litros e custo total."
    else:
        try:
            data = date.fromisoformat(data_str)
            km = float(km_str.replace(",", "."))
            litros = Decimal(litros_str)
            custo_total = Decimal(custo_str)
        except (ValueError, InvalidOperation):
            error = "Dados inválidos no abastecimento."

    if not error and (km <= 0 or litros <= 0 or custo_total <= 0):
        error = "Os valores do abastecimento têm de ser positivos."

    if not error and data > date.today():
        error = "A data não pode ser no futuro."

    if not error:
        odo_antes_km, odo_antes_data, odo_depois_km, odo_depois_data = get_vizinhos_km(vehicle_id, data)
        if odo_antes_km is not None and km < odo_antes_km:
            error = f"O km ({int(km)} km) não pode ser inferior ao odómetro de {odo_antes_data.strftime('%d/%m/%Y')} ({int(odo_antes_km)} km)."
        if not error and odo_depois_km is not None and km > odo_depois_km:
            error = f"O km ({int(km)} km) não pode ser superior ao odómetro de {odo_depois_data.strftime('%d/%m/%Y')} ({int(odo_depois_km)} km)."

    if error:
        context = build_vehicle_detail_context(vehicle, {
            "fuel_error": error,
            "fuel_km_value": km_str,
            "fuel_data_value": data_str or date.today().isoformat(),
            "fuel_litros_value": litros_str,
            "fuel_custo_value": custo_str,
            "fuel_local_value": local,
            "open_modal": "fuel",
        })
        return render_template("vehicles/detail.html", **context)

    fuel_log = FuelLog(
        vehicle_id=vehicle.id,
        data=data,
        km=km,
        litros=litros,
        custo_total=custo_total,
        local=local or None
    )
    db.session.add(fuel_log)

    # Só cria odo se km > km atual e não existir já um com mesma data+km
    km_atual = vehicle.get_odometer_current() or 0
    if km > km_atual:
        existe_odo = OdometerLog.query.filter_by(
            vehicle_id=vehicle.id,
            data=data,
            km=km
        ).first()
        if not existe_odo:
            db.session.add(OdometerLog(
                vehicle_id=vehicle.id,
                km=km,
                data=data,
                origem="fuel"
            ))

    db.session.commit()
    check_plans_and_notify(vehicle, current_app._get_current_object())

    return redirect(url_for("vehicles.detail", vehicle_id=vehicle.id))


# ── EDITAR / ELIMINAR MANUTENÇÃO ─────────────────────────────────────

@vehicles_bp.route('/vehicles/<int:vehicle_id>/maintenance/<int:record_id>/edit', methods=['POST'])
@jwt_required()
def edit_maintenance(vehicle_id, record_id):
    user_id = get_jwt_identity()
    vehicle = Vehicle.query.filter_by(id=vehicle_id, user_id=int(user_id), ativo=True).first()
    if not vehicle:
        return _redirect_safe_back()

    record = MaintenanceRecord.query.join(MaintenancePlan).filter(
        MaintenanceRecord.id == record_id,
        MaintenancePlan.vehicle_id == vehicle_id
    ).first()
    if not record:
        return _redirect_safe_back()
    
    if record.plan and record.plan.nome != "Manual":
        ultimo = MaintenanceRecord.query.filter_by(plan_id=record.plan_id)\
            .order_by(MaintenanceRecord.data.desc(), MaintenanceRecord.id.desc())\
            .first()
        
        e_ultimo = ultimo and ultimo.id == record.id
        
        if not e_ultimo:
            return redirect(url_for('vehicles.detail',
                vehicle_id=vehicle_id,
                open_modal='history',
                maint_error='Só podes editar o registo mais recente de um plano de manutenção.'))

    nome_str = request.form.get('nome', '').strip()
    data_str = request.form.get('data', '').strip()
    km_str = request.form.get('km', '').strip()
    custo_str = request.form.get('custo', '').strip()
    notas_str = request.form.get('notas', '').strip()

    error = None
    try:
        data = date.fromisoformat(data_str)
        km = float(km_str)
        custo = float(custo_str) if custo_str else None
    except (ValueError, TypeError):
        error = "Dados inválidos."

    if not error and data > date.today():
        error = "A data não pode ser no futuro."
    if not error and custo is not None and custo < 0:
        error = "O custo não pode ser negativo."

    plan = record.plan

    # Data não pode ser anterior ou igual ao penúltimo registo do mesmo plano
    if not error and plan and plan.nome != 'Manual':
        penultimo = MaintenanceRecord.query \
            .filter(
                MaintenanceRecord.plan_id == record.plan_id,
                MaintenanceRecord.id != record.id
            ) \
            .order_by(MaintenanceRecord.data.desc(), MaintenanceRecord.id.desc()) \
            .first()

        if penultimo and data <= penultimo.data:
            error = f'A data não pode ser anterior ou igual ao registo anterior ({penultimo.data.strftime("%d/%m/%Y")}).'

    
    # Validação de km contra odómetros vizinhos (excluindo o próprio odo de maintenance)
    if not error:
        odo_proprio_id = None
        odo_maint_check = OdometerLog.query.filter_by(
            vehicle_id=vehicle_id,
            km=record.km,
            data=record.data,
            origem="maintenance"
        ).first()
        if odo_maint_check:
            odo_proprio_id = odo_maint_check.id

        km_ref_edit = int(record.km) if record.data == data else None
        odo_antes_km, odo_antes_data, odo_depois_km, odo_depois_data = get_vizinhos_km(
            vehicle_id, data,
            km_referencia=km_ref_edit,
            excluir_record_id=record_id,
            excluir_odo_id=odo_proprio_id
        )
        if plan and plan.nome == "Manual":
            km_min = int(odo_antes_km) if odo_antes_km is not None else 1
        else:
            ultimo_registo = MaintenanceRecord.query.filter(
                MaintenanceRecord.plan_id == record.plan_id,
                MaintenanceRecord.id != record_id,
                MaintenanceRecord.data <= data
            ).order_by(MaintenanceRecord.data.desc(), MaintenanceRecord.id.desc()).first()
            km_ultima = int(ultimo_registo.km) if ultimo_registo else 0
            km_odo_antes = int(odo_antes_km) if odo_antes_km is not None else 0
            km_min = max(km_ultima, km_odo_antes) or 1

        if km < km_min:
            if odo_antes_km is not None and km_min == int(odo_antes_km):
                error = f"A quilometragem ({int(km)} km) não pode ser inferior ao odómetro de {odo_antes_data.strftime('%d/%m/%Y')} ({int(odo_antes_km)} km)."
            else:
                error = f"A quilometragem ({int(km)} km) não pode ser inferior a {km_min} km."

        if not error and odo_depois_km is not None and km > odo_depois_km:
            error = f"A quilometragem ({int(km)} km) não pode ser superior ao odómetro de {odo_depois_data.strftime('%d/%m/%Y')} ({int(odo_depois_km)} km)."

    if error:
        return redirect(url_for('vehicles.detail',
            vehicle_id=vehicle_id,
            open_modal='history',
            edit_maint_id=record_id,
            maint_error=error
        )) 

    if not plan or plan.nome == "Manual":
        record.nome = nome_str or record.nome

    km_antigo = record.km
    data_antiga = record.data
    record.data = data
    record.km = km
    record.custo = custo
    record.notas = notas_str or None

    odo_maint = OdometerLog.query.filter_by(
        vehicle_id=vehicle_id,
        km=km_antigo,
        data=data_antiga,
        origem="maintenance"
    ).first()

    odo_depois_save = OdometerLog.query.filter(
        OdometerLog.vehicle_id == vehicle_id,
        OdometerLog.data > data
    ).order_by(OdometerLog.km.asc()).first()

    # Verificar se já existe odo com a nova data+km (qualquer origem, excluindo o próprio)
    existe_igual = OdometerLog.query.filter(
        OdometerLog.vehicle_id == vehicle_id,
        OdometerLog.data == data,
        OdometerLog.km == km,
        OdometerLog.id != (odo_maint.id if odo_maint else -1)
    ).first()
    if odo_maint:
        _criar_odo_para_dependentes(vehicle_id, odo_maint.id, km_antigo, excluir_maint_id=record.id)
        db.session.flush()
    if existe_igual:
        if odo_maint:
            db.session.delete(odo_maint)
    elif odo_maint:
        odo_maint.km = km
        odo_maint.data = data
    elif not odo_depois_save:
        km_atual = vehicle.get_odometer_current() or 0
        if km > km_atual:
            db.session.add(OdometerLog(
                vehicle_id=vehicle_id,
                km=km,
                data=data,
                origem="maintenance"
            ))

    if plan and plan.nome != "Manual":
        db.session.flush()
        mais_recente = MaintenanceRecord.query.filter_by(plan_id=plan.id)\
            .order_by(MaintenanceRecord.data.desc(), MaintenanceRecord.id.desc())\
            .first()
        if mais_recente:
            plan.ultimo_km = mais_recente.km
            plan.ultimo_data = mais_recente.data
        else:
            plan.ultimo_km = None
            plan.ultimo_data = None

    db.session.commit()
    return redirect(url_for('vehicles.detail', vehicle_id=vehicle_id))


@vehicles_bp.route('/vehicles/<int:vehicle_id>/maintenance/<int:record_id>/delete', methods=['POST'])
@jwt_required()
def delete_maintenance(vehicle_id, record_id):
    user_id = get_jwt_identity()
    vehicle = Vehicle.query.filter_by(id=vehicle_id, user_id=int(user_id), ativo=True).first()
    if not vehicle:
        return _redirect_safe_back()

    record = MaintenanceRecord.query.join(MaintenancePlan).filter(
        MaintenanceRecord.id == record_id,
        MaintenancePlan.vehicle_id == vehicle_id
    ).first()
    if not record:
        return redirect(url_for('vehicles.detail',
        vehicle_id=vehicle_id,
        open_modal='history',
        maint_error_delete='Só podes apagar o registo mais recente de um plano de manutenção e que não seja o inicial.'))
    
    if record.plan and record.plan.nome != "Manual":
        primeiro = MaintenanceRecord.query.filter_by(plan_id=record.plan_id)\
            .order_by(MaintenanceRecord.data.asc(), MaintenanceRecord.id.asc())\
            .first()
        if primeiro and primeiro.id == record.id:
            return redirect(url_for('vehicles.detail',
                            vehicle_id=vehicle_id,
                            open_modal='history',
                            maint_error_delete='Não podes apagar o registo inicial de um plano de manutenção.'))
        ultimo = MaintenanceRecord.query.filter_by(plan_id=record.plan_id) \
            .order_by(MaintenanceRecord.data.desc(), MaintenanceRecord.id.desc()).first()
        if not ultimo or ultimo.id != record_id:
            return redirect(url_for('vehicles.detail',
                            vehicle_id=vehicle_id,
                            open_modal='history',
                            maint_error_delete='Só podes apagar o registo mais recente de um plano de manutenção.'))

    plan = record.plan
    km_record = record.km
    data_record = record.data

    db.session.delete(record)
    db.session.flush()

    odo_maint = OdometerLog.query.filter_by(
        vehicle_id=vehicle_id,
        km=km_record,
        data=data_record,
        origem="maintenance"
    ).first()
    if odo_maint:
        _criar_odo_para_dependentes(vehicle_id, odo_maint.id, km_record, excluir_maint_id=record_id)
        db.session.delete(odo_maint)

    if plan and plan.nome != "Manual":
        anterior = MaintenanceRecord.query.filter_by(plan_id=plan.id)\
            .order_by(MaintenanceRecord.data.desc(), MaintenanceRecord.id.desc())\
            .first()
        plan.ultimo_km = anterior.km if anterior else None
        plan.ultimo_data = anterior.data if anterior else None

    db.session.commit()
    return redirect(url_for('vehicles.detail', vehicle_id=vehicle_id))


# ── EDITAR / ELIMINAR ABASTECIMENTO ──────────────────────────────────

@vehicles_bp.route('/vehicles/<int:vehicle_id>/fuel/<int:fuel_id>/edit', methods=['POST'])
@jwt_required()
def edit_fuel(vehicle_id, fuel_id):
    user_id = get_jwt_identity()
    vehicle = Vehicle.query.filter_by(id=vehicle_id, user_id=int(user_id), ativo=True).first()
    if not vehicle:
        return _redirect_safe_back()

    fuel = FuelLog.query.filter_by(id=fuel_id, vehicle_id=vehicle_id).first()
    if not fuel:
        return _redirect_safe_back()
    
    ultimo = FuelLog.query \
        .filter_by(vehicle_id=vehicle_id) \
        .order_by(FuelLog.data.desc(), FuelLog.id.desc()) \
        .first()
    if not ultimo or ultimo.id != fuel_id:
        return redirect(url_for('vehicles.detail',
                                vehicle_id=vehicle_id,
                                open_modal='history',
                                fuel_error='Só podes editar o abastecimento mais recente.'))
    
    data_str = request.form.get('data', '').strip()
    km_str = request.form.get('km', '').strip()
    litros_str = request.form.get('litros', '').strip().replace(',', '.')
    custo_str = request.form.get('custo_total', '').strip().replace(',', '.')
    local_str = request.form.get('local', '').strip()

    error = None
    try:
        data = date.fromisoformat(data_str)
        km = float(km_str)
        litros = Decimal(litros_str)
        custo_total = Decimal(custo_str)
    except (ValueError, TypeError, Exception):
        error = "Dados inválidos."

    if not error and data > date.today():
        error = "A data não pode ser no futuro."

    if not error and (km <= 0 or litros <= 0 or custo_total <= 0):
        error = "Km, litros e custo têm de ser positivos."

    # Validação de km contra odómetros vizinhos (excluindo o próprio odo do fuel)
    if not error:
        odo_proprio = OdometerLog.query.filter_by(
            vehicle_id=vehicle_id, km=fuel.km, data=fuel.data, origem='fuel'
        ).first()
        odo_proprio_id = odo_proprio.id if odo_proprio else None

        km_ref_edit = int(fuel.km) if fuel.data == data else None
        odo_antes_km, odo_antes_data, odo_depois_km, odo_depois_data = get_vizinhos_km(
            vehicle_id, data, km_referencia=km_ref_edit, excluir_record_id=None,
            excluir_fuel_id=fuel_id
        )

        if odo_antes_km is not None and km < odo_antes_km:
            error = f"O km ({int(km)} km) não pode ser inferior ao odómetro de {odo_antes_data.strftime('%d/%m/%Y')} ({int(odo_antes_km)} km)."
        if not error and odo_depois_km is not None and km > odo_depois_km:
            error = f"O km ({int(km)} km) não pode ser superior ao odómetro de {odo_depois_data.strftime('%d/%m/%Y')} ({int(odo_depois_km)} km)."

    if error:
        return redirect(url_for('vehicles.detail',
            vehicle_id=vehicle_id,
            open_modal='history',
            edit_fuel_id=fuel_id,
            fuel_error=error
        ))

    km_antigo = fuel.km
    data_antiga = fuel.data
    fuel.data = data
    fuel.km = km
    fuel.litros = litros
    fuel.custo_total = custo_total
    fuel.local = local_str or None

    odo = OdometerLog.query.filter_by(
        vehicle_id=vehicle_id, km=km_antigo, data=data_antiga, origem='fuel'
    ).first()

    if odo:
        _criar_odo_para_dependentes(vehicle_id, odo.id, km_antigo, excluir_fuel_id=fuel_id)
        db.session.flush()
        existe_igual = OdometerLog.query.filter(
            OdometerLog.vehicle_id == vehicle_id,
            OdometerLog.data == data,
            OdometerLog.km == km,
            OdometerLog.id != odo.id
        ).first()
        if not existe_igual:
            odo.km = km
            odo.data = data
    else:
        km_atual = vehicle.get_odometer_current() or 0
        if km > km_atual:
            existe_igual = OdometerLog.query.filter_by(
                vehicle_id=vehicle_id,
                data=data,
                km=km
            ).first()
            if not existe_igual:
                db.session.add(OdometerLog(
                    vehicle_id=vehicle_id,
                    km=km,
                    data=data,
                    origem="fuel"
                ))

    db.session.commit()
    check_plans_and_notify(vehicle, current_app._get_current_object())
    return redirect(url_for('vehicles.detail', vehicle_id=vehicle_id))


@vehicles_bp.route('/vehicles/<int:vehicle_id>/fuel/<int:fuel_id>/delete', methods=['POST'])
@jwt_required()
def delete_fuel(vehicle_id, fuel_id):
    user_id = get_jwt_identity()
    vehicle = Vehicle.query.filter_by(id=vehicle_id, user_id=int(user_id), ativo=True).first()
    if not vehicle:
        return _redirect_safe_back()

    fuel = FuelLog.query.filter_by(id=fuel_id, vehicle_id=vehicle_id).first()
    if not fuel:
        return _redirect_safe_back()

    ultimo = FuelLog.query \
        .filter_by(vehicle_id=vehicle_id) \
        .order_by(FuelLog.data.desc(), FuelLog.id.desc()) \
        .first()
    if not ultimo or ultimo.id != fuel_id:
        return redirect(url_for('vehicles.detail',
                                vehicle_id=vehicle_id,
                                open_modal='history',
                                fuel_error_delete='Só podes apagar o abastecimento mais recente.'))
    
    odo = OdometerLog.query.filter_by(
        vehicle_id=vehicle_id, km=fuel.km, data=fuel.data, origem='fuel'
    ).first()
    if odo:
        _criar_odo_para_dependentes(vehicle_id, odo.id, fuel.km, excluir_fuel_id=fuel_id)
        db.session.delete(odo)

    db.session.delete(fuel)
    db.session.commit()
    
    return redirect(url_for('vehicles.detail', vehicle_id=vehicle_id))


# ── EDITAR / ELIMINAR ODÓMETRO ────────────────────────────────────────

@vehicles_bp.route('/vehicles/<int:vehicle_id>/odometer/<int:odo_id>/edit', methods=['POST'])
@jwt_required()
def edit_odometer(vehicle_id, odo_id):
    user_id = get_jwt_identity()
    vehicle = Vehicle.query.filter_by(id=vehicle_id, user_id=int(user_id), ativo=True).first()
    if not vehicle:
        return _redirect_safe_back()

    odo = OdometerLog.query.filter_by(id=odo_id, vehicle_id=vehicle_id).first()
    if not odo:
        return _redirect_safe_back()

    if odo.origem != 'manual':
        return redirect(url_for('vehicles.detail', vehicle_id=vehicle_id,
            open_modal='history',
            odo_error='Só é possível editar registos de odómetro manuais.'))
    
    ultimo_global = OdometerLog.query \
        .filter_by(vehicle_id=vehicle_id) \
        .order_by(OdometerLog.data.desc(), OdometerLog.km.desc()).first()

    if not ultimo_global or ultimo_global.id != odo_id:
        return redirect(url_for('vehicles.detail', vehicle_id=vehicle_id,
            open_modal='history',
            odo_error='Só podes editar o registo de odómetro manual mais recente. Existem registos posteriores (de abastecimento ou manutenção) que impedem a edição.'))

    data_str = request.form.get('data', '').strip()
    km_str = request.form.get('km', '').strip()

    error = None
    try:
        data = date.fromisoformat(data_str)
        km = float(km_str)
    except (ValueError, TypeError):
        error = "Dados inválidos."

    if not error and data > date.today():
        error = "A data não pode ser no futuro."

    # ── Validar data contra o penúltimo registo (independente da nova data) ──
    if not error:
        penultimo_odo = OdometerLog.query \
            .filter(
                OdometerLog.vehicle_id == vehicle_id,
                OdometerLog.id != odo_id
            ) \
            .order_by(OdometerLog.data.desc(), OdometerLog.km.desc()) \
            .first()

        ultimo_fuel = FuelLog.query \
            .filter_by(vehicle_id=vehicle_id) \
            .order_by(FuelLog.data.desc(), FuelLog.km.desc()) \
            .first()

        ultima_maint = (
            MaintenanceRecord.query
            .join(MaintenancePlan)
            .filter(MaintenancePlan.vehicle_id == vehicle_id)
            .order_by(MaintenanceRecord.data.desc(), MaintenanceRecord.km.desc())
            .first()
        )

        candidatas = [r for r in [penultimo_odo, ultimo_fuel, ultima_maint] if r]
        if candidatas:
            mais_recente_anterior = max(candidatas, key=lambda r: (r.data, r.km))
            if data < mais_recente_anterior.data:
                error = (
                    f"A data não pode ser anterior ao registo de "
                    f"{mais_recente_anterior.data.strftime('%d/%m/%Y')} "
                    f"({int(mais_recente_anterior.km)} km)."
                )

    # ── Criar odómetros de salvaguarda para dependentes (ANTES de validar vizinhos) ──
    odo_antes_km = None
    odo_antes_data = None
    odo_depois_km = None
    odo_depois_data = None

    if not error:
        try:
            _criar_odo_para_dependentes(vehicle_id, odo_id, odo.km)
            db.session.flush()
        except Exception as e:
            db.session.rollback()
            return redirect(url_for(
                'vehicles.detail',
                vehicle_id=vehicle_id,
                open_modal='history',
                odo_error="Erro interno ao editar o odómetro. Tente novamente."
            ))

    # ── Validar km contra vizinhos da nova data ──
    if not error:
        odo_antes_km, odo_antes_data, odo_depois_km, odo_depois_data = get_vizinhos_km(
            vehicle_id, data, km_referencia=None,
            excluir_odo_id=odo_id
        )
        if odo_antes_km is not None and km <= odo_antes_km:
            error = (
                f"O km ({int(km)} km) não pode ser inferior ou igual "
                f"ao registo de {odo_antes_data.strftime('%d/%m/%Y')} ({int(odo_antes_km)} km)."
            )
        if not error and odo_depois_km is not None and km >= odo_depois_km:
            error = (
                f"O km ({int(km)} km) não pode ser superior ou igual "
                f"ao registo de {odo_depois_data.strftime('%d/%m/%Y')} ({int(odo_depois_km)} km)."
            )

    if error:
        db.session.rollback()
        return redirect(url_for('vehicles.detail',
            vehicle_id=vehicle_id,
            open_modal='history',
            edit_odo_id=odo_id,
            odo_error=error
        ))

    odo.data = data
    odo.km = km
    db.session.commit()
    check_plans_and_notify(vehicle, current_app._get_current_object())
    return redirect(url_for('vehicles.detail', vehicle_id=vehicle_id))


@vehicles_bp.route('/vehicles/<int:vehicle_id>/odometer/<int:odo_id>/delete', methods=['POST'])
@jwt_required()
def delete_odometer(vehicle_id, odo_id):
    user_id = get_jwt_identity()
    vehicle = Vehicle.query.filter_by(id=vehicle_id, user_id=int(user_id), ativo=True).first()
    if not vehicle:
        return _redirect_safe_back()
    odo = OdometerLog.query.filter_by(id=odo_id, vehicle_id=vehicle_id).first()
    if not odo:
        return _redirect_safe_back()
    
    if odo.origem != 'manual':
        return redirect(url_for('vehicles.detail', vehicle_id=vehicle_id,
            open_modal='history',
            odo_error='Só é possível apagar registos de odómetro manuais.'))
    
    penultimo_odo = OdometerLog.query \
        .filter(
            OdometerLog.vehicle_id == vehicle_id,
            OdometerLog.id != odo_id
        ) \
        .order_by(OdometerLog.data.desc(), OdometerLog.km.desc()) \
        .first()

    ultimo_fuel = FuelLog.query \
        .filter_by(vehicle_id=vehicle_id) \
        .order_by(FuelLog.data.desc(), FuelLog.km.desc()) \
        .first()

    ultima_maint = (
        MaintenanceRecord.query
        .join(MaintenancePlan)
        .filter(MaintenancePlan.vehicle_id == vehicle_id)
        .order_by(MaintenanceRecord.data.desc(), MaintenanceRecord.km.desc())
        .first()
    )

    candidatas = [r for r in [penultimo_odo, ultimo_fuel, ultima_maint] if r]
    if candidatas:
        mais_recente_anterior = max(candidatas, key=lambda r: (r.data, r.km))
        if odo.data < mais_recente_anterior.data:
            return redirect(url_for('vehicles.detail', vehicle_id=vehicle_id,
            open_modal='history',
            odo_error_delete='Só podes apagar o registo de odómetro manual mais recente. Existem registos posteriores (de abastecimento ou manutenção) que impedem a eliminação.'))

    try:
        _criar_odo_para_dependentes(vehicle_id, odo_id, odo.km)
        db.session.delete(odo)
        db.session.commit()
    except Exception:
        db.session.rollback()
        return redirect(url_for(
            'vehicles.detail',
            vehicle_id=vehicle_id,
            open_modal='history',
            odo_error_delete="Erro interno ao apagar o odómetro. Tente novamente."
        ))

    return redirect(url_for('vehicles.detail', vehicle_id=vehicle_id))

# ── LIMITES DE KM PARA FUEL ──────────────────────────────────────────

@vehicles_bp.route('/vehicles/<int:vehicle_id>/fuel/limits', methods=['GET'])
@jwt_required()
def get_fuel_limits(vehicle_id):
    user_id = get_jwt_identity()
    vehicle = Vehicle.query.filter_by(id=vehicle_id, user_id=int(user_id), ativo=True).first_or_404()

    data_str = request.args.get('data', '').strip()
    record_id = request.args.get('record_id', type=int)

    if not data_str:
        return jsonify({'km_min': 1, 'km_max': None, 'fuel_error': None})

    try:
        data = date.fromisoformat(data_str)
    except ValueError:
        return jsonify({'fuel_error': 'Data inválida.'}), 400

    if data > date.today():
        return jsonify({'fuel_error': 'A data não pode ser no futuro.'}), 400

    fuel = None
    km_ref = None
    if record_id:
        fuel = FuelLog.query.filter_by(id=record_id, vehicle_id=vehicle_id).first()
        if fuel and fuel.data == data:
            km_ref = int(fuel.km)

    odo_antes_km, odo_antes_data, odo_depois_km, odo_depois_data = get_vizinhos_km(
        vehicle_id, data, km_referencia=km_ref,
        excluir_fuel_id=record_id
    )
    return jsonify(
        km_min=int(odo_antes_km) if odo_antes_km is not None else 1,
        km_max=int(odo_depois_km) if odo_depois_km is not None else None,
        fuel_error=None
    )


# ── LIMITES DE KM PARA ODÓMETRO ──────────────────────────────────────

@vehicles_bp.route('/vehicles/<int:vehicle_id>/odometer/limits', methods=['GET'])
@jwt_required()
def get_odo_limits(vehicle_id):
    user_id = get_jwt_identity()
    Vehicle.query.filter_by(id=vehicle_id, user_id=int(user_id), ativo=True).first_or_404()

    data_str = request.args.get('data', '').strip()
    record_id = request.args.get('record_id', type=int)

    if not data_str:
        return jsonify({'km_min': 1, 'km_max': None, 'data_min': None, 'odo_error': None})

    try:
        data = date.fromisoformat(data_str)
    except ValueError:
        return jsonify({'odo_error': 'Data inválida.'}), 400
    
    if data > date.today():
        return jsonify({
            'odo_error': 'A data não pode ser no futuro.',
            'data_min': None
        }), 400
    
    odo_antes_km, odo_antes_data, odo_depois_km, odo_depois_data = get_vizinhos_km(
        vehicle_id, date.today(), km_referencia=None,
        excluir_odo_id=record_id
    )

    data_min = odo_antes_data if odo_antes_data else None
    data_min_iso = data_min.isoformat() if data_min else None

    if data_min and data < data_min:
        return jsonify({
            'odo_error': f'A data não pode ser anterior ao registo de {data_min.strftime("%d/%m/%Y")}.',
            'data_min': data_min_iso
        }), 400

    return jsonify(
        km_min=int(odo_antes_km) + 1 if odo_antes_km is not None else 1,
        km_max=int(odo_depois_km) - 1 if odo_depois_km is not None else None,
        data_min=data_min_iso if data_min_iso else None,
        odo_error=None
    )