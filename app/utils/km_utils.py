from app.models.odometer import OdometerLog
from app.models.maintenance_record import MaintenanceRecord
from app.models.maintenance_plan import MaintenancePlan
from app.models.fuel_log import FuelLog


def get_vizinhos_km(vehicle_id, data, km_referencia=None, excluir_record_id=None, excluir_odo_id=None, excluir_fuel_id=None):
    """Determina os odómetros vizinhos a uma data, incluindo registos implícitos de manutenção e abastecimento.

    A função é usada para validar quilometragens e garantir consistência entre o histórico de
    odómetros e os registos de manutenção/abastecimento.
    """
    todos_odos = OdometerLog.query\
        .filter_by(vehicle_id=vehicle_id)\
        .order_by(OdometerLog.data.asc(), OdometerLog.km.asc())\
        .all()

    odo_fuel_excluir_id = None
    if excluir_fuel_id:
        fuel = FuelLog.query.filter_by(id=excluir_fuel_id, vehicle_id=vehicle_id).first()
        if fuel:
            odo_fuel = OdometerLog.query.filter_by(
                vehicle_id=vehicle_id,
                km=fuel.km,
                data=fuel.data,
                origem='fuel'
            ).first()
            if odo_fuel:
                odo_fuel_excluir_id = odo_fuel.id

    odos_set = set(
        (o.data, int(o.km)) for o in todos_odos
        if o.id != excluir_odo_id and o.id != odo_fuel_excluir_id
    )

    refs_implicitas = []

    manutencoes = (
        MaintenanceRecord.query
        .join(MaintenancePlan)
        .filter(MaintenancePlan.vehicle_id == vehicle_id)
        .all()
    )
    for r in manutencoes:
        if excluir_record_id and r.id == excluir_record_id:
            continue
        if (r.data, int(r.km)) not in odos_set:
            refs_implicitas.append((r.data, float(r.km)))

    fuels = FuelLog.query.filter_by(vehicle_id=vehicle_id).all()
    for f in fuels:
        if excluir_fuel_id and f.id == excluir_fuel_id:
            continue
        if (f.data, int(f.km)) not in odos_set:
            refs_implicitas.append((f.data, float(f.km)))

    todos_refs = sorted(
        [(o.data, float(o.km)) for o in todos_odos if o.id != excluir_odo_id and o.id != odo_fuel_excluir_id] + refs_implicitas,
        key=lambda x: (x[0], x[1])
    )

    odo_antes_km   = None
    odo_antes_data = None
    odo_depois_km  = None
    odo_depois_data = None

    for ref_data, ref_km in todos_refs:
        if ref_data < data:
            odo_antes_km   = ref_km
            odo_antes_data = ref_data
        elif ref_data == data:
            if km_referencia is None or ref_km < km_referencia:
                odo_antes_km   = ref_km
                odo_antes_data = ref_data

    for ref_data, ref_km in todos_refs:
        if ref_data > data:
            odo_depois_km   = ref_km
            odo_depois_data = ref_data
            break
        elif ref_data == data:
            if km_referencia is not None and ref_km > km_referencia:
                odo_depois_km   = ref_km
                odo_depois_data = ref_data
                break

    return odo_antes_km, odo_antes_data, odo_depois_km, odo_depois_data