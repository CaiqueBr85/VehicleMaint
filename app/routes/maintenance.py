from flask import Blueprint, render_template, request, redirect, url_for, jsonify, current_app
from flask_jwt_extended import jwt_required, get_jwt_identity, unset_jwt_cookies
from datetime import date, timedelta
from app import db
from app.models.vehicle import Vehicle
from app.models.user import User
from app.models.maintenance_plan import MaintenancePlan
from app.models.maintenance_record import MaintenanceRecord
from app.models.odometer import OdometerLog
from app.models.reminder import Reminder
from app.reminders_scheduler import check_plans_and_notify
from app.utils.km_utils import get_vizinhos_km

maintenance_bp = Blueprint("maintenance", __name__)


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


def parse_float(value):
    """Converte valores do formulário para float, aceitando vírgula como separador decimal."""
    value = (value or "").strip().replace(",", ".")
    if not value:
        return None
    return float(value)

def parse_int(value):
    """Converte valores do formulário para inteiro, tratando campos vazios com segurança."""
    value = (value or "").strip()
    if not value:
        return None
    return int(value)

def get_vehicle_owned(vehicle_id, user_id):
    """Retorna o veículo apenas quando pertence ao utilizador autenticado."""
    return Vehicle.query.filter_by(id=vehicle_id, user_id=int(user_id)).first_or_404()


# ─── helpers de validação de plano ───────────────────────────────────────────

def validate_plan_form(nome, intervalo_km, intervalo_meses, margem_alerta_km,
                        margem_alerta_dias, ultimo_km, ultimo_data, odometro):
    """Valida as regras de negócio associadas à criação e edição de planos."""
    if ultimo_data and isinstance(ultimo_data, str):
        try:
            ultimo_data = date.fromisoformat(ultimo_data)
        except ValueError:
            return "Data da última manutenção inválida."

    if not nome:
        return "O nome da manutenção é obrigatório."
    if not intervalo_km and not intervalo_meses:
        return "Define pelo menos um intervalo: km ou meses."
    if intervalo_km is not None and intervalo_km < 1:
        return "O intervalo em km deve ser pelo menos 1."
    if intervalo_meses is not None and intervalo_meses < 1:
        return "O intervalo em meses deve ser pelo menos 1."
    if margem_alerta_km is not None and margem_alerta_km < 0:
        return "A margem de alerta em km deve ser pelo menos 0."
    if margem_alerta_dias is not None and margem_alerta_dias < 0:
        return "A margem de alerta em dias deve ser pelo menos 0."
    if ultimo_km is not None and ultimo_km < 1:
        return "O km da última manutenção deve ser pelo menos 1 km."
    if ultimo_data and ultimo_data > date.today():
        return "A data da última manutenção não pode ser no futuro."
    return None


# ─── add_plan ─────────────────────────────────────────────────────────────────

@maintenance_bp.route("/vehicles/<int:vehicle_id>/plans/add", methods=["GET", "POST"])
@jwt_required()
def add_plan(vehicle_id):
    user = _get_user_or_redirect()
    if not user:
        return _redirect_to_login()

    vehicle = get_vehicle_owned(vehicle_id, user.id)
    odometro = vehicle.get_odometer_current()
    hoje = date.today().isoformat()

    if request.method == "POST":
        nome = request.form.get("nome", "").strip()
        error = None

        try:
            intervalo_km       = parse_float(request.form.get("intervalo_km", ""))
            intervalo_meses    = parse_int(request.form.get("intervalo_meses", ""))
            margem_alerta_km   = parse_float(request.form.get("margem_alerta_km", ""))
            margem_alerta_dias = parse_int(request.form.get("margem_alerta_dias", ""))
            ultimo_km          = parse_float(request.form.get("ultimo_km", ""))
            ultimo_data_raw    = request.form.get("ultimo_data", "").strip()
            ultimo_data        = date.fromisoformat(ultimo_data_raw) if ultimo_data_raw else None
        except ValueError:
            error = "Existem valores inválidos no formulário."

        if not error:
            error = validate_plan_form(
                nome, intervalo_km, intervalo_meses,
                margem_alerta_km, margem_alerta_dias,
                ultimo_km, ultimo_data, odometro
            )

        # Valida a quilometragem inicial com base no histórico de odómetros da data selecionada.
        if not error and ultimo_km and ultimo_data:
            odo_antes_km, odo_antes_data, odo_depois_km, odo_depois_data = get_vizinhos_km(
                vehicle.id, ultimo_data
            )

            if odo_antes_km is not None and ultimo_km < odo_antes_km:
                error = (
                    f"O km inicial ({int(ultimo_km)} km) não pode ser inferior "
                    f"ao odómetro de {odo_antes_data.strftime('%d/%m/%Y')} ({int(odo_antes_km)} km)."
                )
            if not error and odo_depois_km is not None and ultimo_km > odo_depois_km:
                error = (
                    f"O km inicial ({int(ultimo_km)} km) não pode ser superior "
                    f"ao odómetro de {odo_depois_data.strftime('%d/%m/%Y')} ({int(odo_depois_km)} km)."
                )

        if error:
            return render_template("maintenance/form.html", vehicle=vehicle, plan=None,
                                   error=error, hoje=hoje, odometro=odometro)

        plan = MaintenancePlan(
            vehicle_id=vehicle.id,
            nome=nome,
            intervalo_km=intervalo_km,
            intervalo_meses=intervalo_meses,
            margem_alerta_km=margem_alerta_km if margem_alerta_km is not None else 500,
            margem_alerta_dias=margem_alerta_dias if margem_alerta_dias is not None else 14,
            ultimo_km=ultimo_km if ultimo_km else None,
            ultimo_data=ultimo_data if ultimo_data else None
        )
        db.session.add(plan)
        db.session.flush()

        if ultimo_km and ultimo_data:
            # Cria um registo inicial para preservar o estado do plano no momento da criação.
            registo_inicial = MaintenanceRecord(
                plan_id=plan.id,
                km=float(ultimo_km),
                data=ultimo_data,
                custo=None,
                notas="Registo inicial",
                nome=None
            )
            db.session.add(registo_inicial)

        km_atual = vehicle.get_odometer_current() or 0
        if ultimo_km and ultimo_km > km_atual:
            # Se a manutenção indicar uma quilometragem maior do que a atual, sincroniza o odómetro.
            existe_odo = OdometerLog.query.filter_by(
                vehicle_id=vehicle.id, data=ultimo_data, km=ultimo_km
            ).first()
            if not existe_odo:
                odometer_log = OdometerLog(
                    vehicle_id=vehicle.id,
                    km=ultimo_km,
                    data=ultimo_data,
                    origem="maintenance"
                )
                db.session.add(odometer_log)

        db.session.commit()
        check_plans_and_notify(vehicle, current_app._get_current_object())
        return redirect(url_for("vehicles.detail", vehicle_id=vehicle.id))

    return render_template("maintenance/form.html", vehicle=vehicle, plan=None,
                           error=None, hoje=hoje, odometro=odometro)


# ─── edit_plan ────────────────────────────────────────────────────────────────

@maintenance_bp.route("/vehicles/<int:vehicle_id>/plans/<int:plan_id>/edit", methods=["GET", "POST"])
@jwt_required()
def edit_plan(vehicle_id, plan_id):
    user = _get_user_or_redirect()
    if not user:
        return _redirect_to_login()

    vehicle = get_vehicle_owned(vehicle_id, user.id)
    plan = MaintenancePlan.query.filter_by(id=plan_id, vehicle_id=vehicle.id).first_or_404()
    odometro = vehicle.get_odometer_current()
    hoje = date.today().isoformat()

    if request.method == "POST":
        nome = request.form.get("nome", "").strip()
        error = None

        try:
            intervalo_km       = parse_float(request.form.get("intervalo_km", ""))
            intervalo_meses    = parse_int(request.form.get("intervalo_meses", ""))
            margem_alerta_km   = parse_float(request.form.get("margem_alerta_km", ""))
            margem_alerta_dias = parse_int(request.form.get("margem_alerta_dias", ""))
        except ValueError:
            error = "Existem valores inválidos no formulário."

        # estado inicial não é editável — preservar sempre
        ultimo_km   = plan.ultimo_km
        ultimo_data = plan.ultimo_data

        if not error:
            error = validate_plan_form(
                nome, intervalo_km, intervalo_meses,
                margem_alerta_km, margem_alerta_dias,
                ultimo_km, ultimo_data, odometro
            )

        if error:
            return render_template("maintenance/form.html", vehicle=vehicle, plan=plan,
                                   error=error, hoje=hoje, odometro=odometro)

        plan.nome               = nome
        plan.intervalo_km       = intervalo_km
        plan.intervalo_meses    = intervalo_meses
        plan.margem_alerta_km   = margem_alerta_km if margem_alerta_km is not None else 500
        plan.margem_alerta_dias = margem_alerta_dias if margem_alerta_dias is not None else 14

        db.session.commit()
        check_plans_and_notify(vehicle, current_app._get_current_object())
        return redirect(url_for("vehicles.detail", vehicle_id=vehicle.id))

    return render_template("maintenance/form.html", vehicle=vehicle, plan=plan,
                           error=None, hoje=hoje, odometro=odometro)


# ─── delete_plan ─────────────────────────────────────────────────────────────

@maintenance_bp.route("/<int:vehicle_id>/plans/<int:plan_id>/delete", methods=["POST"])
@jwt_required()
def delete_plan(vehicle_id, plan_id):
    user = _get_user_or_redirect()
    if not user:
        return _redirect_to_login()

    vehicle = Vehicle.query.filter_by(id=vehicle_id, user_id=user.id).first_or_404()
    plan = MaintenancePlan.query.filter_by(id=plan_id, vehicle_id=vehicle.id).first_or_404()

    db.session.delete(plan)
    db.session.commit()
    return redirect(url_for("vehicles.detail", vehicle_id=vehicle_id))


# ─── get_maintenance_limits (AJAX) ───────────────────────────────────────────

@maintenance_bp.route("/vehicles/<int:vehicle_id>/maintenance/limits", methods=["GET"])
@jwt_required()
def get_maintenance_limits(vehicle_id):
    """Retorna os limites de km e data para registar ou editar uma manutenção."""
    user = _get_user_or_redirect()
    if not user:
        return _redirect_to_login()

    vehicle = get_vehicle_owned(vehicle_id, user.id)
    km_atual_global = int(vehicle.get_odometer_current() or 0)
    plan_id   = request.args.get("plan_id",   type=int)
    data_str  = request.args.get("data", "").strip()
    record_id = request.args.get("record_id", type=int) 

    # Se ainda não existir uma data, devolve apenas os limites iniciais.
    if not data_str:
        km_max = km_atual_global or None
        if plan_id:
            plan = MaintenancePlan.query.filter_by(id=plan_id, vehicle_id=vehicle.id).first_or_404()
            data_min = (plan.ultimo_data + timedelta(days=1)).isoformat() if plan.ultimo_data else None
            km_min   = int(plan.ultimo_km) if plan.ultimo_km else 1
        else:
            data_min = None
            km_min   = 1
        return jsonify({"km_min": km_min, "km_max": km_max, "data_min": data_min, "erro": None})

    # Validação da data introduzida no formulário.
    try:
        data_registo = date.fromisoformat(data_str)
    except ValueError:
        return jsonify({"erro": "Data inválida."}), 400

    if data_registo > date.today():
        return jsonify({"erro": "A data não pode ser no futuro."}), 400

    # Determina os limites mínimos de quilometragem e data com base no plano selecionado.
    plan = None
    km_ultima_manutencao = 0
    data_min = None

    if plan_id:
        plan = MaintenancePlan.query.filter_by(id=plan_id, vehicle_id=vehicle.id).first_or_404()

        if plan.nome != "Manual":
            if record_id:
                penultimo = MaintenanceRecord.query \
                    .filter(
                        MaintenanceRecord.plan_id == plan_id,
                        MaintenanceRecord.id != record_id
                    ) \
                    .order_by(MaintenanceRecord.data.desc(), MaintenanceRecord.id.desc()) \
                    .first()

                if penultimo:
                    km_ultima_manutencao = int(penultimo.km)
                    data_min = (penultimo.data + timedelta(days=1)).isoformat()
                else:
                    km_ultima_manutencao = 0
                    data_min = None
            else:
                # ── CRIAR: usa sempre o último km/data do plano
                km_ultima_manutencao = int(plan.ultimo_km) if plan.ultimo_km else 0
                data_min             = (plan.ultimo_data + timedelta(days=1)).isoformat() if plan.ultimo_data else None

    if data_min:
        data_min_obj = date.fromisoformat(data_min)
        if data_registo < data_min_obj:
            return jsonify({
                'erro': f"A data não pode ser anterior a {data_min_obj.strftime('%d/%m/%Y')}.",
                'data_min': data_min
            }), 400

    rec = None
    if record_id:
        rec = MaintenanceRecord.query.filter_by(id=record_id).first()

    km_referencia = int(rec.km) if record_id and rec and rec.data == data_registo else None

    odo_proprio_id_maint = None
    if rec:
        odo_maint = OdometerLog.query.filter_by(
            vehicle_id=vehicle.id, km=rec.km, data=rec.data, origem='maintenance'
        ).first()
        if odo_maint:
            odo_proprio_id_maint = odo_maint.id
            
    odo_antes_km, odo_antes_data, odo_depois_km, odo_depois_data = get_vizinhos_km(
        vehicle.id,
        data_registo,
        km_referencia=km_referencia,
        excluir_record_id=record_id,
        excluir_odo_id=odo_proprio_id_maint
    )

    km_odo_antes = int(odo_antes_km) if odo_antes_km is not None else 0

    if plan and plan.nome != "Manual":
        # km_min = maior entre último registo do plano e odómetro antes da data
        km_min = max(km_ultima_manutencao, km_odo_antes) or 1
    else:
        # Manual ou sem plano → só odómetro antes
        km_min = km_odo_antes or 1

    km_max = int(odo_depois_km) if odo_depois_km is not None else None

    if km_max is not None and km_min > km_max:
        km_max = None  
    return jsonify({"km_min": km_min, "km_max": km_max, "data_min": data_min, "erro": None})

# ─── register_maintenance ─────────────────────────────────────────────────────

@maintenance_bp.route("/vehicles/<int:vehicle_id>/maintenance/register", methods=["POST"])
@jwt_required()
def register_maintenance(vehicle_id):
    user = _get_user_or_redirect()
    if not user:
        return _redirect_to_login()

    vehicle = get_vehicle_owned(vehicle_id, user.id)
    km_atual = vehicle.get_odometer_current() or 0
    plan_id_raw = request.form.get("plan_id", "").strip()
    nome_raw    = request.form.get("nome", "").strip()
    km_raw      = request.form.get("km", "").strip()
    data_raw    = request.form.get("data", "").strip()
    custo_raw   = request.form.get("custo", "").strip()
    notas_raw   = request.form.get("notas", "").strip()

    error    = None
    plan_id  = None
    plan     = None
    km       = None
    data_reg = None
    custo    = None

    #Se não tem plan_id → usar plano "Manual"
    if not plan_id_raw:
        if not nome_raw:
            error = "Preenche o nome da manutenção."
        
        if not error:
            plano_manual = MaintenancePlan.query.filter_by(
                vehicle_id=vehicle.id,
                nome="Manual"
            ).first()
            
            if not plano_manual:
                plano_manual = MaintenancePlan(
                    vehicle_id=vehicle.id,
                    nome="Manual",
                    intervalo_km=None,
                    intervalo_meses=None,
                    margem_alerta_km=0,
                    margem_alerta_dias=0
                )
                db.session.add(plano_manual)
                db.session.flush()
            
            plan_id = plano_manual.id
            plan = plano_manual
    else:
        try:
            plan_id = int(plan_id_raw)
            plan = MaintenancePlan.query.filter_by(id=plan_id, vehicle_id=vehicle.id).first()
            if not plan:
                error = "Plano não encontrado."
        except ValueError:
            error = "Plano inválido."

    # Converte os valores recebidos do formulário para os tipos adequados.
    if not error:
        try:
            km       = float(km_raw) if km_raw else None
            data_reg = date.fromisoformat(data_raw) if data_raw else None
            custo    = float(custo_raw) if custo_raw else None
        except ValueError:
            error = "Valores inválidos no formulário."

    if not error and km is None:
        error = "A quilometragem é obrigatória."
    if not error and km < 0:
        error = "A quilometragem não pode ser negativa."
    if not error and data_reg is None:
        error = "A data é obrigatória."
    if not error and data_reg > date.today():
        error = "A data não pode ser no futuro."
    if not error and custo is not None and custo < 0:
        error = "O custo não pode ser negativo."
 
    # Garante que a data da manutenção não é anterior ao último registo do plano.
    if not error and plan and plan.nome != "Manual" and plan.ultimo_data:
        if data_reg <= plan.ultimo_data:
            error = (
                f"A data não pode ser anterior ou igual ao último registo "
                f"do plano ({plan.ultimo_data.strftime('%d/%m/%Y')})."
            )

    # Valida a quilometragem com base no histórico de odómetros.
    odo_depois_km = None 

    if not error and plan:
        odo_antes_km, odo_antes_data, odo_depois_km, odo_depois_data = get_vizinhos_km(
            vehicle.id, data_reg
        )

        # KM MÍNIMO
        if plan.nome == "Manual":
            km_min = int(odo_antes_km) if odo_antes_km is not None else 1
        else:
            km_ultima    = int(plan.ultimo_km) if plan.ultimo_km else 0
            km_odo_antes = int(odo_antes_km) if odo_antes_km is not None else 0
            km_min       = max(km_ultima, km_odo_antes) or 1

        if km < km_min:
            if odo_antes_km is not None and km_min == int(odo_antes_km):
                error = f"A quilometragem ({int(km)} km) não pode ser inferior ao odómetro de {odo_antes_data.strftime('%d/%m/%Y')} ({int(odo_antes_km)} km)."
            elif plan.nome != "Manual" and km_ultima > 0:
                error = f"A quilometragem ({int(km)} km) não pode ser inferior ao último registo do plano ({km_ultima} km)."
            else:
                error = f"A quilometragem ({int(km)} km) não pode ser inferior a {km_min} km."

        # KM MÁXIMO
        if not error and odo_depois_km is not None:
            if km > odo_depois_km:
                error = (
                    f"A quilometragem ({int(km)} km) não pode ser superior "
                    f"ao odómetro de {odo_depois_data.strftime('%d/%m/%Y')} "
                    f"({int(odo_depois_km)} km)."
                )
                
    if error:
        return redirect(url_for(
            "vehicles.detail",
            vehicle_id=vehicle.id,
            open_modal="maint",
            maint_plan_id=plan_id if plan and plan.nome != "Manual" else None,
            maint_error=error
        ))

    # Regista a manutenção na base de dados.
    record = MaintenanceRecord(
        plan_id=plan_id,
        nome=nome_raw if plan.nome == "Manual" else None,
        data=data_reg,
        km=km,
        custo=custo,
        notas=notas_raw if notas_raw else None
    )
    db.session.add(record)

    # Atualiza o odómetro apenas quando a manutenção introduz um valor superior ao atual.
    if odo_depois_km is None:
        
        if km > km_atual:
            existe_odo = OdometerLog.query.filter_by(
                vehicle_id=vehicle.id, data=data_reg, km=km
            ).first()
            if not existe_odo:
                # Km da manutenção é maior que o atual → atualiza odómetro
                odometer_log = OdometerLog(
                    vehicle_id=vehicle.id,
                    km=km,
                    data=data_reg,
                    origem="maintenance"
                )
                db.session.add(odometer_log)

    # Atualiza os dados do plano, exceto para o plano manual.
    if plan and plan.nome != "Manual":
        plan.update_after_service(km, data_reg)

    # Cancela lembretes pendentes associados ao plano.
    if plan and plan.nome != "Manual":
        lembretes_pendentes = Reminder.query.filter_by(
            plan_id=plan_id,
            estado="pendente"
        ).all()
        for lembrete in lembretes_pendentes:
            lembrete.mark_as_cancelled()

    db.session.commit()
    check_plans_and_notify(vehicle, current_app._get_current_object())

    return redirect(url_for("vehicles.detail", vehicle_id=vehicle.id))