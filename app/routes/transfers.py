from flask import Blueprint, render_template, redirect, url_for, flash, request, session, current_app
from flask_jwt_extended import jwt_required, get_jwt_identity, unset_jwt_cookies
from datetime import datetime
from zoneinfo import ZoneInfo
from app import db
from app.models import Vehicle, User, TransferRequest, TransferStatus
from app.services.email_service import (
    email_pedido_enviado,
    email_pedido_aceite,
    email_pedido_rejeitado,
    email_pedido_cancelado
)
from app.reminders_scheduler import get_base_url
import re

transfers_bp = Blueprint('transfers', __name__, url_prefix='/transfers')


def _redirect_to_login():
    """Redireciona para login e limpa os cookies JWT inválidos."""
    response = redirect(url_for('auth.login'))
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


# Gestão do fluxo de transferências de veículos entre utilizadores.

@transfers_bp.route('/new/<int:vehicle_id>', methods=['GET', 'POST'])
@jwt_required()
def new(vehicle_id):
    """Cria um novo pedido de transferência para um veículo."""
    current_user = _get_user_or_redirect()
    if not current_user:
        return redirect(url_for('auth.login'))

    vehicle = Vehicle.query.get_or_404(vehicle_id)
    current_user_id = current_user.id

    if vehicle.user_id != current_user_id:
        flash('Não tens permissão para transferir este veículo.', 'danger')
        return redirect(url_for('vehicles.list'))

    pendente = TransferRequest.query.filter_by(
        vehicle_id=vehicle_id,
        estado=TransferStatus.pendente
    ).first()
    if pendente:
        flash('Já existe um pedido pendente para este veículo.', 'warning')
        return redirect(url_for('vehicles.list', vehicle_id=vehicle_id))

    if request.method == 'POST':
        dest_email = request.form.get('dest_email', '').strip().lower()
        mensagem   = request.form.get('mensagem', '').strip()

        if not dest_email:
            flash('Indica o email do destinatário.', 'danger')
            session['form_dest_email'] = dest_email
            return redirect(url_for('transfers.new', vehicle_id=vehicle_id))

        if not re.match(r'^[^\s@]+@[^\s@]+\.[^\s@]{2,}$', dest_email):
            flash('Introduz um endereço de email válido.', 'danger')
            session['form_dest_email'] = dest_email
            return redirect(url_for('transfers.new', vehicle_id=vehicle_id))

        current_user = User.query.get(current_user_id)
        if dest_email == current_user.email.lower():
            flash('Não podes transferir um veículo para ti mesmo.', 'danger')
            session['form_dest_email'] = dest_email
            return redirect(url_for('transfers.new', vehicle_id=vehicle_id))

        destinatario = User.query.filter_by(email=dest_email, ativo=True).first()
        if not destinatario:
            flash('Nenhum utilizador ativo encontrado com esse email.', 'danger')
            session['form_dest_email'] = dest_email
            return redirect(url_for('transfers.new', vehicle_id=vehicle_id))

        tr = TransferRequest(
            vehicle_id=vehicle_id,
            remetente_id=current_user_id,
            destinatario_id=destinatario.id,
            mensagem=mensagem or None
        )
        db.session.add(tr)
        db.session.commit()

        base_url = get_base_url(current_app._get_current_object())
        email_pedido_enviado(current_user, destinatario, vehicle, base_url)

        session.pop('form_dest_email', None)
        flash(f'Pedido enviado para {destinatario.nome}.', 'success')
        return redirect(url_for('vehicles.list'))

    prefill_email = session.pop('form_dest_email', '')
    return render_template('transfers/new.html', vehicle=vehicle, prefill_email=prefill_email)


@transfers_bp.route('/<int:tr_id>/aceitar', methods=['POST'])
@jwt_required()
def aceitar(tr_id):
    """Aceita um pedido de transferência e transfere o veículo para o destinatário."""
    current_user = _get_user_or_redirect()
    if not current_user:
        return redirect(url_for('auth.login'))

    tr = TransferRequest.query.get_or_404(tr_id)

    current_user_id = current_user.id
    if tr.destinatario_id != current_user_id:
        flash('Não tens permissão.', 'danger')
        return redirect(url_for('dashboard.index'))

    if tr.estado != TransferStatus.pendente:
        flash('Este pedido já foi respondido.', 'warning')
        return redirect(url_for('transfers.inbox'))

    tr.vehicle.user_id = current_user_id
    tr.estado          = TransferStatus.aceite
    tr.respondido_em   = datetime.now(ZoneInfo("Europe/Lisbon")).replace(tzinfo=None)
    db.session.commit()

    base_url = get_base_url(current_app._get_current_object())
    email_pedido_aceite(tr.remetente, tr.destinatario, tr.vehicle, base_url)

    flash(f'Veículo {tr.vehicle.marca} {tr.vehicle.modelo} adicionado à tua conta!', 'success')
    return redirect(url_for('vehicles.list'))


@transfers_bp.route('/<int:tr_id>/rejeitar', methods=['POST'])
@jwt_required()
def rejeitar(tr_id):
    """Rejeita um pedido pendente de transferência."""
    current_user = _get_user_or_redirect()
    if not current_user:
        return redirect(url_for('auth.login'))

    tr = TransferRequest.query.get_or_404(tr_id)

    current_user_id = current_user.id
    if tr.destinatario_id != current_user_id:
        flash('Não tens permissão.', 'danger')
        return redirect(url_for('dashboard.index'))

    if tr.estado != TransferStatus.pendente:
        flash('Este pedido já foi respondido.', 'warning')
        return redirect(url_for('transfers.inbox'))

    tr.estado        = TransferStatus.rejeitado
    tr.respondido_em = datetime.now(ZoneInfo("Europe/Lisbon")).replace(tzinfo=None)
    db.session.commit()

    email_pedido_rejeitado(tr.remetente, tr.destinatario, tr.vehicle)

    flash('Pedido rejeitado.', 'info')
    return redirect(url_for('transfers.inbox'))


@transfers_bp.route('/<int:tr_id>/cancelar', methods=['POST'])
@jwt_required()
def cancelar(tr_id):
    """Cancela um pedido de transferência ainda não respondido."""
    current_user = _get_user_or_redirect()
    if not current_user:
        return redirect(url_for('auth.login'))

    tr = TransferRequest.query.get_or_404(tr_id)

    current_user_id = current_user.id
    if tr.remetente_id != current_user_id:
        flash('Não tens permissão.', 'danger')
        return redirect(url_for('dashboard.index'))

    if tr.estado != TransferStatus.pendente:
        flash('Não é possível cancelar — pedido já respondido.', 'warning')
        return redirect(url_for('transfers.outbox'))

    # Guardar referências antes de apagar
    remetente    = tr.remetente
    destinatario = tr.destinatario
    veiculo      = tr.vehicle

    db.session.delete(tr)
    db.session.commit()

    email_pedido_cancelado(remetente, destinatario, veiculo)

    flash('Pedido cancelado.', 'info')
    return redirect(url_for('transfers.outbox'))


@transfers_bp.route('/inbox')
@jwt_required()
def inbox():
    """Lista os pedidos de transferência recebidos pelo utilizador."""
    current_user = _get_user_or_redirect()
    if not current_user:
        return redirect(url_for('auth.login'))

    current_user_id = current_user.id
    pendentes = TransferRequest.query.filter_by(
        destinatario_id=current_user_id,
        estado=TransferStatus.pendente
    ).order_by(TransferRequest.criado_em.desc()).all()

    historico = TransferRequest.query.filter(
        TransferRequest.destinatario_id == current_user_id,
        TransferRequest.estado != TransferStatus.pendente
    ).order_by(TransferRequest.criado_em.desc()).limit(20).all()

    return render_template('transfers/inbox.html',
                           pendentes=pendentes, historico=historico)


@transfers_bp.route('/outbox')
@jwt_required()
def outbox():
    """Lista os pedidos de transferência enviados pelo utilizador."""
    current_user = _get_user_or_redirect()
    if not current_user:
        return redirect(url_for('auth.login'))

    current_user_id = current_user.id
    pedidos = TransferRequest.query.filter_by(
        remetente_id=current_user_id
    ).order_by(TransferRequest.criado_em.desc()).all()

    return render_template('transfers/outbox.html', pedidos=pedidos)