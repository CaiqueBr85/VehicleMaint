# app/routes/stats.py

from flask import Blueprint, render_template, abort, make_response, redirect, url_for
from flask_jwt_extended import jwt_required, get_jwt_identity, verify_jwt_in_request, unset_jwt_cookies
from app.models.user import User
from app.models.vehicle import Vehicle
from app.models.fuel_log import FuelLog
from app.models.maintenance_record import MaintenanceRecord
from app.models.maintenance_plan import MaintenancePlan
from datetime import date
from collections import defaultdict
from xhtml2pdf import pisa
import io

stats_bp = Blueprint('stats', __name__)


def _redirect_to_login():
    """Redireciona para login e limpa os cookies JWT inválidos."""
    response = redirect(url_for("auth.login"))
    unset_jwt_cookies(response)
    return response


# ── Helper: utilizador autenticado ───────────────────────
def _get_user_or_redirect():
    """Devolve o utilizador autenticado ou redireciona para login se a sessão já não for válida."""
    verify_jwt_in_request()
    user_id = get_jwt_identity()
    if not user_id:
        return None

    user = User.query.get(int(user_id))
    if not user:
        return None
    return user


# ── Helper: verificar que o veículo pertence ao utilizador ──
def _get_vehicle(user, vehicle_id):
    vehicle = Vehicle.query.get_or_404(vehicle_id)
    if vehicle.user_id != user.id:
        abort(403)
    return vehicle


# ════════════════════════════════════════════════════════
#  ROTA PRINCIPAL — Página de Estatísticas
# ════════════════════════════════════════════════════════
@stats_bp.route('/vehicles/<int:vehicle_id>/stats')
@jwt_required()
def index(vehicle_id):
    user = _get_user_or_redirect()
    if not user:
        return _redirect_to_login()

    vehicle = _get_vehicle(user, vehicle_id)

    km_atual = float(vehicle.get_odometer_current() or 0)

    # ── Abastecimentos ───────────────────────────────────
    fuels = FuelLog.query.filter_by(vehicle_id=vehicle_id)\
                         .order_by(FuelLog.data.asc()).all()

    total_litros     = sum(float(f.litros)      for f in fuels if f.litros)
    total_gasto_fuel = sum(float(f.custo_total) for f in fuels if f.custo_total)
    num_abastecimentos = len(fuels)

    # Consumo médio L/100km
    consumos = []
    fuels_com_km = [f for f in fuels if f.km]
    for i in range(1, len(fuels_com_km)):
        km_diff     = float(fuels_com_km[i].km) - float(fuels_com_km[i-1].km)
        litros_diff = float(fuels_com_km[i].litros) if fuels_com_km[i].litros else 0.0
        if km_diff > 0 and litros_diff > 0:
            consumos.append(round(litros_diff / km_diff * 100, 2))

    media_consumo     = round(sum(consumos) / len(consumos), 2) if consumos else None
    melhor_consumo    = min(consumos) if consumos else None
    pior_consumo      = max(consumos) if consumos else None
    km_por_litro      = round(100 / media_consumo, 2) if media_consumo else None
    preco_medio_litro = round(total_gasto_fuel / total_litros, 3) \
                        if total_litros > 0 else None

    # ── Manutenções ──────────────────────────────────────
    planos    = MaintenancePlan.query.filter_by(vehicle_id=vehicle_id).all()
    plano_ids = [p.id for p in planos]

    manutencoes = MaintenanceRecord.query\
                    .filter(MaintenanceRecord.plan_id.in_(plano_ids))\
                    .order_by(MaintenanceRecord.data.asc())\
                    .all() if plano_ids else []

    total_gasto_maint = sum(float(m.custo) for m in manutencoes if m.custo)
    num_manutencoes   = len(manutencoes)

    maint_mais_cara = None
    if manutencoes:
        com_custo = [m for m in manutencoes if m.custo]
        if com_custo:
            maint_mais_cara = max(com_custo, key=lambda m: float(m.custo))

    # Intervalo médio entre manutenções (em km)
    manut_com_km  = [m for m in manutencoes if m.km]
    intervalos_km = []
    for i in range(1, len(manut_com_km)):
        diff = float(manut_com_km[i].km) - float(manut_com_km[i-1].km)
        if diff > 0:
            intervalos_km.append(diff)
    intervalo_medio_km = round(sum(intervalos_km) / len(intervalos_km)) \
                         if intervalos_km else None

    # ── Totais gerais ────────────────────────────────────
    total_gasto = total_gasto_fuel + total_gasto_maint

    primeiro_km = None
    if fuels_com_km:
        primeiro_km = float(fuels_com_km[0].km)
    elif manut_com_km:
        primeiro_km = float(manut_com_km[0].km)

    custo_por_km = None
    if primeiro_km and km_atual > primeiro_km and total_gasto > 0:
        km_percorridos = km_atual - primeiro_km
        custo_por_km   = round(total_gasto / km_percorridos, 4)

    # Custo médio por mês
    todas_datas = [f.data for f in fuels] + [m.data for m in manutencoes]
    custo_medio_mes = None
    if todas_datas and total_gasto > 0:
        data_min = min(todas_datas)
        data_max = date.today()
        meses = max(1, (data_max.year - data_min.year) * 12 +
                       (data_max.month - data_min.month))
        custo_medio_mes = round(total_gasto / meses, 2)

    # ── Dados para gráficos ──────────────────────────────

    # Gráfico 1: Consumo ao longo do tempo
    grafico_consumo = {'labels': [], 'valores': []}
    for i in range(1, len(fuels_com_km)):
        km_diff     = float(fuels_com_km[i].km) - float(fuels_com_km[i-1].km)
        litros_diff = float(fuels_com_km[i].litros) if fuels_com_km[i].litros else 0.0
        if km_diff > 0 and litros_diff > 0:
            consumo = round(litros_diff / km_diff * 100, 2)
            grafico_consumo['labels'].append(
                fuels_com_km[i].data.strftime('%d/%m/%Y')
            )
            grafico_consumo['valores'].append(consumo)

    # Gráfico 2: Custo por abastecimento
    grafico_custos_fuel = {
        'labels':  [f.data.strftime('%d/%m/%Y') for f in fuels if f.custo_total],
        'valores': [round(float(f.custo_total), 2) for f in fuels if f.custo_total]
    }

    # Gráfico 3: Pizza
    grafico_pizza = {
        'labels':  ['Abastecimentos', 'Manutenções'],
        'valores': [round(total_gasto_fuel, 2), round(total_gasto_maint, 2)]
    }

    # Gráfico 4: Custo mensal
    custos_por_mes = defaultdict(float)
    for f in fuels:
        if f.custo_total and f.data:
            custos_por_mes[f.data.strftime('%Y-%m')] += float(f.custo_total)
    for m in manutencoes:
        if m.custo and m.data:
            custos_por_mes[m.data.strftime('%Y-%m')] += float(m.custo)

    meses_ordenados = sorted(custos_por_mes.keys())
    grafico_mensal = {
        'labels':  [f"{m[5:]}/{m[:4]}" for m in meses_ordenados],
        'valores': [round(custos_por_mes[m], 2) for m in meses_ordenados]
    }

    return render_template(
        'stats/index.html',
        vehicle=vehicle,
        km_atual=km_atual,
        fuels=fuels,
        total_litros=total_litros,
        total_gasto_fuel=total_gasto_fuel,
        num_abastecimentos=num_abastecimentos,
        media_consumo=media_consumo,
        melhor_consumo=melhor_consumo,
        pior_consumo=pior_consumo,
        km_por_litro=km_por_litro,
        preco_medio_litro=preco_medio_litro,
        manutencoes=manutencoes,
        total_gasto_maint=total_gasto_maint,
        num_manutencoes=num_manutencoes,
        maint_mais_cara=maint_mais_cara,
        intervalo_medio_km=intervalo_medio_km,
        total_gasto=total_gasto,
        custo_por_km=custo_por_km,
        custo_medio_mes=custo_medio_mes,
        grafico_consumo=grafico_consumo,
        grafico_custos_fuel=grafico_custos_fuel,
        grafico_pizza=grafico_pizza,
        grafico_mensal=grafico_mensal,
    )

# ═══════════════════════════════════════════════════════
#  ROTA SECUNDÁRIA — Exportar estatísticas para PDF
# ═══════════════════════════════════════════════════════
@stats_bp.route('/vehicles/<int:vehicle_id>/stats/export/pdf')
@jwt_required()
def export_pdf(vehicle_id):
    user = _get_user_or_redirect()
    if not user:
        return _redirect_to_login()

    vehicle = _get_vehicle(user, vehicle_id)

    km_atual = float(vehicle.get_odometer_current() or 0)

    # ── Abastecimentos ───────────────────────────────────
    fuels = FuelLog.query.filter_by(vehicle_id=vehicle_id)\
                         .order_by(FuelLog.data.asc()).all()

    total_litros     = sum(float(f.litros)      for f in fuels if f.litros)
    total_gasto_fuel = sum(float(f.custo_total) for f in fuels if f.custo_total)
    num_abastecimentos = len(fuels)

    consumos = []
    fuels_com_km = [f for f in fuels if f.km]
    for i in range(1, len(fuels_com_km)):
        km_diff     = float(fuels_com_km[i].km) - float(fuels_com_km[i-1].km)
        litros_diff = float(fuels_com_km[i].litros) if fuels_com_km[i].litros else 0.0
        if km_diff > 0 and litros_diff > 0:
            consumos.append(round(litros_diff / km_diff * 100, 2))

    media_consumo     = round(sum(consumos) / len(consumos), 2) if consumos else None
    melhor_consumo    = min(consumos) if consumos else None
    pior_consumo      = max(consumos) if consumos else None
    km_por_litro      = round(100 / media_consumo, 2) if media_consumo else None
    preco_medio_litro = round(total_gasto_fuel / total_litros, 3) \
                        if total_litros > 0 else None

    # ── Manutenções ──────────────────────────────────────
    planos    = MaintenancePlan.query.filter_by(vehicle_id=vehicle_id).all()
    plano_ids = [p.id for p in planos]
    manutencoes = MaintenanceRecord.query\
                    .filter(MaintenanceRecord.plan_id.in_(plano_ids))\
                    .order_by(MaintenanceRecord.data.asc())\
                    .all() if plano_ids else []

    total_gasto_maint = sum(float(m.custo) for m in manutencoes if m.custo)
    num_manutencoes   = len(manutencoes)

    maint_mais_cara = None
    if manutencoes:
        com_custo = [m for m in manutencoes if m.custo]
        if com_custo:
            maint_mais_cara = max(com_custo, key=lambda m: float(m.custo))

    manut_com_km  = [m for m in manutencoes if m.km]
    intervalos_km = []
    for i in range(1, len(manut_com_km)):
        diff = float(manut_com_km[i].km) - float(manut_com_km[i-1].km)
        if diff > 0:
            intervalos_km.append(diff)
    intervalo_medio_km = round(sum(intervalos_km) / len(intervalos_km)) \
                         if intervalos_km else None

    # ── Totais ───────────────────────────────────────────
    total_gasto = total_gasto_fuel + total_gasto_maint

    primeiro_km = None
    if fuels_com_km:
        primeiro_km = float(fuels_com_km[0].km)
    elif manut_com_km:
        primeiro_km = float(manut_com_km[0].km)

    custo_por_km = None
    if primeiro_km and km_atual > primeiro_km and total_gasto > 0:
        custo_por_km = round(total_gasto / (km_atual - primeiro_km), 4)

    todas_datas = [f.data for f in fuels] + [m.data for m in manutencoes]
    custo_medio_mes = None
    if todas_datas and total_gasto > 0:
        data_min = min(todas_datas)
        data_max = date.today()
        meses = max(1, (data_max.year - data_min.year) * 12 +
                       (data_max.month - data_min.month))
        custo_medio_mes = round(total_gasto / meses, 2)

    # ── Renderiza template PDF ───────────────────────────
    html_str = render_template(
        'stats/pdf.html',
        vehicle=vehicle,
        km_atual=km_atual,
        total_litros=total_litros,
        total_gasto_fuel=total_gasto_fuel,
        num_abastecimentos=num_abastecimentos,
        media_consumo=media_consumo,
        melhor_consumo=melhor_consumo,
        pior_consumo=pior_consumo,
        km_por_litro=km_por_litro,
        preco_medio_litro=preco_medio_litro,
        manutencoes=manutencoes,
        total_gasto_maint=total_gasto_maint,
        num_manutencoes=num_manutencoes,
        maint_mais_cara=maint_mais_cara,
        intervalo_medio_km=intervalo_medio_km,
        total_gasto=total_gasto,
        custo_por_km=custo_por_km,
        custo_medio_mes=custo_medio_mes,
        fuels=fuels,
        hoje=date.today().strftime('%d/%m/%Y'),
    )

    # ── Gera PDF com xhtml2pdf ───────────────────────────
    pdf_buffer = io.BytesIO()
    pisa_status = pisa.CreatePDF(html_str, dest=pdf_buffer)

    if pisa_status.err:
        return "Erro ao gerar PDF", 500

    pdf_buffer.seek(0)
    nome = f"Estatisticas_{vehicle.marca}_{vehicle.modelo}_"\
           f"{date.today().strftime('%Y%m%d')}.pdf"

    response = make_response(pdf_buffer.read())
    response.headers['Content-Type']        = 'application/pdf'
    response.headers['Content-Disposition'] = f'attachment; filename="{nome}"'
    return response