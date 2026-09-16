from datetime import date, datetime, timedelta
import logging
from app import db
from app.models.user import User
from app.models.vehicle import Vehicle
from app.models.reminder import Reminder
from app.services.email_service import send_reminder_email
import requests as req


logger = logging.getLogger(__name__)


def get_base_url(app) -> str:
    """Devolve a URL base usada nos links dos emails.

    Em ambiente local tenta descobrir um túnel HTTPS (por exemplo ngrok).
    Se não existir, usa a configuração do app ou o valor padrão.
    """
    try:
        tunnels = req.get("http://localhost:4040/api/tunnels", timeout=2).json()
        for tunnel in tunnels["tunnels"]:
            if tunnel["proto"] == "https":
                return tunnel["public_url"]
    except Exception:
        pass
    return app.config.get("BASE_URL", "http://localhost:5000")


def _tentar_enviar(lembrete, plan, vehicle, user, base_url):
    """Envia um lembrete por email quando o plano está próximo ou já vencido."""
    status = plan.get_status()
    if status not in ('QuaseVencida', 'Vencida'):
        lembrete.mark_as_cancelled()
        return

    next_date, next_km, _ = plan.calculate_next_due()
    vehicle_url = f"{base_url}/vehicles/{vehicle.id}"

    try:
        send_reminder_email(
            user_email  = user.email,
            user_name   = getattr(user, "nome", None) or user.email,
            plan_name   = plan.nome,
            vehicle_str = f"{vehicle.marca} {vehicle.modelo}",
            status      = status,
            next_date   = next_date,
            next_km     = next_km,
            current_km  = vehicle.get_odometer_current() or 0,
            base_url    = vehicle_url,
            lembrete_id = lembrete.id
        )
        logger.info(f"Lembrete {lembrete.id} enviado (plan_id={plan.id})")
    except Exception as e:
        logger.error(f"Erro ao enviar lembrete {lembrete.id}: {e}")


def _processar_plano(plan, vehicle, user, base_url):
    """Controla a lógica de envio de lembretes para um plano de manutenção.

    A função evita duplicações, tenta reenviar lembretes antigos e cria novos
    apenas quando ainda não existe um envio recente para esse plano.
    """
    hoje = date.today()
    ontem = hoje - timedelta(days=1)

    # Se já existir um envio recente, não é necessário criar outro.
    ja_enviado = Reminder.query.filter(
        Reminder.plan_id    == plan.id,
        Reminder.estado     == 'enviado',
        Reminder.agendado_para >= ontem
    ).first()
    
    if ja_enviado:
        return

    # Se existir um lembrete pendente antigo, tenta reenviá-lo.
    pendente_antigo = Reminder.query.filter(
        Reminder.plan_id    == plan.id,
        Reminder.estado     == 'pendente',
        Reminder.agendado_para >= ontem,
        db.or_(
            Reminder.criado_em == None,
            Reminder.criado_em <= datetime.now() - timedelta(minutes=1)
        )
    ).first()

    if pendente_antigo:
        _tentar_enviar(pendente_antigo, plan, vehicle, user, base_url)
        return

    # Se não existir nenhum lembrete válido, cria um novo e tenta enviá-lo.
    status = plan.get_status()
    if status not in ('QuaseVencida', 'Vencida'):
        return

    lembrete = Reminder(
        plan_id       = plan.id,
        agendado_para = hoje,
        estado        = 'pendente'
    )
    db.session.add(lembrete)
    db.session.flush()
    _tentar_enviar(lembrete, plan, vehicle, user, base_url)


def send_maintenance_reminders(app=None):
    """Executa o scheduler de lembretes para todos os veículos ativos."""
    if not app:
        return

    with app.app_context():
        try:
            vehicles = Vehicle.query.filter_by(ativo=True).all()
            base_url = get_base_url(app)

            for vehicle in vehicles:
                user = User.query.get(vehicle.user_id)
                if not user or not user.email:
                    continue

                plans = [p for p in vehicle.get_active_plans() if p.nome != "Manual"]

                for plan in plans:
                    _processar_plano(plan, vehicle, user, base_url)

            db.session.commit()

        except Exception as e:
            logger.error(f"Erro no scheduler: {e}")
            db.session.rollback()


def check_plans_and_notify(vehicle, app):
    """Reavalia os planos após uma alteração relevante e dispara notificações."""
    with app.app_context():
        from app import db
        from app.models.user import User
        from app.models.reminder import Reminder

        user = User.query.get(vehicle.user_id)
        if not user or not user.email:
            return

        base_url = get_base_url(app)

        for plan in vehicle.get_active_plans():
            if plan.nome == 'Manual':
                continue

            _processar_plano(plan, vehicle, user, base_url)

        db.session.commit()