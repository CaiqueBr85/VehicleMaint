# app/services/email_service.py
from flask_mail import Mail, Message
import threading

mail = Mail()


# ── Template base ─────────────────────────────────────────────────────────────
def _base_email(header_emoji, header_title, header_sub, content_html):
    """Constrói a estrutura base do email em HTML para garantir consistência visual."""
    return f"""<!DOCTYPE html>
<html lang="pt">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
</head>
<body style="margin:0;padding:0;background:#f7f6f2;
             font-family:'Segoe UI',Arial,sans-serif;">
  <div style="max-width:560px;margin:32px auto;background:#ffffff;
              border-radius:12px;overflow:hidden;
              box-shadow:0 4px 16px rgba(0,0,0,0.08);">

    <!-- Header -->
    <div style="background:#01696f;padding:28px 32px;">
      <p style="margin:0;color:#ffffff;font-size:22px;font-weight:700;
                letter-spacing:-0.3px;">{header_emoji} VehicleMaint</p>
      <p style="margin:6px 0 0;color:#a7d4d6;font-size:13px;">{header_title}</p>
    </div>

    <!-- Body -->
    <div style="padding:32px;">
      {content_html}
    </div>

    <!-- Footer -->
    <div style="background:#f3f0ec;padding:16px 32px;text-align:center;
                border-top:1px solid #e5e3df;">
      <p style="margin:0;color:#9ca3af;font-size:12px;">
        © 2026 VehicleMaint · {header_sub}
      </p>
    </div>
  </div>
</body>
</html>"""


def _veiculo_box(veiculo, cor, label):
    """Cria um bloco visual com os dados do veículo para incluir nos emails."""
    return f"""
    <div style="background:#f8fafc;border-left:4px solid {cor};
                border-radius:6px;padding:16px 20px;margin:20px 0;">
      <p style="margin:0 0 6px;font-weight:700;color:{cor};font-size:14px;">{label}</p>
      <p style="margin:0;color:#374151;font-size:15px;font-weight:600;">
        {veiculo.marca} {veiculo.modelo}
      </p>
      <p style="margin:4px 0 0;color:#6b7280;font-size:13px;
                font-family:monospace;">{veiculo.matricula}</p>
    </div>"""


def _btn(url, texto, cor="#01696f"):
    """Gera um botão HTML reutilizável para os emails transacionais."""
    return f"""
    <a href="{url}"
       style="display:inline-block;background:{cor};color:#ffffff;
              text-decoration:none;padding:13px 28px;border-radius:8px;
              font-size:15px;font-weight:600;letter-spacing:0.1px;">
      {texto}
    </a>"""


# ── Envio genérico (async) ────────────────────────────────────────────────────
def _send(subject, recipient_email, body_html):
    """Envia um email em segundo plano sem bloquear o fluxo principal da aplicação."""
    from flask import current_app
    app = current_app._get_current_object()

    def _worker():
        with app.app_context():
            msg = Message(subject=subject, recipients=[recipient_email], html=body_html)
            try:
                mail.send(msg)
            except Exception as e:
                print(f"[EMAIL ERROR] {e}")

    thread = threading.Thread(target=_worker)
    thread.daemon = True
    thread.start()


# ── Lembretes de manutenção ───────────────────────────────────────────────────
def send_reminder_email(user_email, user_name, plan_name, vehicle_str,
                        status, next_date, next_km, current_km, base_url, lembrete_id=None):
    """Compõe e envia um email de lembrete quando uma manutenção está próxima ou vencida."""
    from datetime import date
    from flask import current_app
    hoje = date.today()
    linhas_estado = []

    if next_km:
        km_diff = next_km - current_km
        if km_diff > 0:
            linhas_estado.append(f"• Faltam <strong>{km_diff:,} km</strong> (limite: {next_km:,} km).")
        else:
            linhas_estado.append(f"• Vencido há <strong>{abs(km_diff):,} km</strong> (limite: {next_km:,} km).")

    if next_date:
        dias_diff = (next_date - hoje).days
        if dias_diff > 0:
            linhas_estado.append(f"• Faltam <strong>{dias_diff} dias</strong> (data: {next_date.strftime('%d/%m/%Y')}).")
        else:
            linhas_estado.append(f"• Vencido há <strong>{abs(dias_diff)} dias</strong> (data: {next_date.strftime('%d/%m/%Y')}).")

    if status == "QuaseVencida":
        estado_label, estado_cor, estado_bg = "⚠️ Quase a Vencer", "#f59e0b", "#fffbeb"
    else:
        estado_label, estado_cor, estado_bg = "🔴 Vencida", "#ef4444", "#fff5f5"

    linhas_html = "".join(
        f'<p style="margin:6px 0;color:#374151;font-size:14px;">{l}</p>'
        for l in linhas_estado
    )

    content = f"""
      <p style="margin:0 0 16px;color:#28251d;font-size:16px;">
        Olá <strong>{user_name}</strong>,
      </p>
      <p style="margin:0 0 24px;color:#4b5563;font-size:15px;line-height:1.6;">
        A manutenção <strong>"{plan_name}"</strong> do veículo
        <strong>{vehicle_str}</strong> requer a sua atenção:
      </p>
      <div style="background:{estado_bg};border-left:4px solid {estado_cor};
                  border-radius:6px;padding:16px 20px;margin-bottom:28px;">
        <p style="margin:0 0 10px;font-weight:700;color:{estado_cor};font-size:15px;">
          {estado_label}
        </p>
        {linhas_html}
      </div>
      {_btn(base_url, "Registar Manutenção →")}
      <p style="margin:28px 0 0;color:#9ca3af;font-size:13px;line-height:1.6;">
        Se já realizaste esta manutenção, regista-a na plataforma para cancelar futuros lembretes.
      </p>"""

    app = current_app._get_current_object()
    body_html = _base_email("🔧", "Lembrete Automático de Manutenção",
                             "Lembrete automático diário", content)

    def _worker():
        with app.app_context():
            msg = Message(
                subject=f"[VehicleMaint] Manutenção a vencer: {plan_name} — {vehicle_str}",
                recipients=[user_email],
                html=body_html
            )
            try:
                mail.send(msg)
                if lembrete_id:
                    from app import db
                    from app.models.reminder import Reminder
                    r = Reminder.query.get(lembrete_id)
                    if r:
                        r.mark_as_sent()
                        db.session.commit()
            except Exception as e:
                if lembrete_id:
                    from app import db
                    from app.models.reminder import Reminder
                    r = Reminder.query.get(lembrete_id)
                    if r:
                        r.mark_as_failed()
                        db.session.commit()
                print(f"[EMAIL ERROR] {e}")

    thread = threading.Thread(target=_worker)
    thread.daemon = True
    thread.start()


# ── Transferências ────────────────────────────────────────────────────────────
def email_pedido_enviado(remetente, destinatario, veiculo, base_url=""):
    """Envia notificações relacionadas ao pedido de transferência criado pelo utilizador."""
    # Para o destinatário
    content_dest = f"""
      <p style="margin:0 0 16px;color:#28251d;font-size:16px;">
        Olá <strong>{destinatario.nome}</strong>,
      </p>
      <p style="margin:0 0 8px;color:#4b5563;font-size:15px;line-height:1.6;">
        <strong>{remetente.nome}</strong> quer transferir o seguinte veículo para a tua conta:
      </p>
      {_veiculo_box(veiculo, "#6366f1", "🔁 Pedido de Transferência")}
      <p style="margin:0 0 24px;color:#4b5563;font-size:14px;line-height:1.6;">
        O veículo só passa para a tua conta depois de <strong>aceitares</strong> o pedido.
      </p>
      {_btn(f"{base_url}/transfers/inbox", "Ver Pedido →", "#6366f1")}
      <p style="margin:24px 0 0;color:#9ca3af;font-size:13px;">
        Se não conheces {remetente.nome}, podes rejeitar o pedido.
      </p>"""

    _send(
        subject=f"📥 Pedido de transferência — {veiculo.marca} {veiculo.modelo}",
        recipient_email=destinatario.email,
        body_html=_base_email("🔁", "Pedido de Transferência Recebido",
                               "Notificação de transferência", content_dest)
    )

    # Para o remetente
    content_rem = f"""
      <p style="margin:0 0 16px;color:#28251d;font-size:16px;">
        Olá <strong>{remetente.nome}</strong>,
      </p>
      <p style="margin:0 0 8px;color:#4b5563;font-size:15px;line-height:1.6;">
        O teu pedido de transferência foi enviado com sucesso para
        <strong>{destinatario.nome}</strong>:
      </p>
      {_veiculo_box(veiculo, "#6366f1", "📤 Pedido Enviado")}
      <p style="margin:0 0 24px;color:#4b5563;font-size:14px;line-height:1.6;">
        Aguarda a resposta de <strong>{destinatario.nome}</strong>.
        Podes cancelar o pedido enquanto estiver pendente.
      </p>
      {_btn(f"{base_url}/transfers/outbox", "Ver Pedidos Enviados →", "#6366f1")}"""

    _send(
        subject=f"📤 Pedido enviado — {veiculo.marca} {veiculo.modelo}",
        recipient_email=remetente.email,
        body_html=_base_email("🔁", "Pedido de Transferência Enviado",
                               "Notificação de transferência", content_rem)
    )


def email_pedido_aceite(remetente, destinatario, veiculo, base_url=""):
    """Notifica os participantes quando um pedido de transferência é aceite."""
    # Para o remetente
    content_rem = f"""
      <p style="margin:0 0 16px;color:#28251d;font-size:16px;">
        Olá <strong>{remetente.nome}</strong>,
      </p>
      <p style="margin:0 0 8px;color:#4b5563;font-size:15px;line-height:1.6;">
        <strong>{destinatario.nome}</strong> aceitou a tua transferência:
      </p>
      {_veiculo_box(veiculo, "#22c55e", "✅ Transferência Aceite")}
      <p style="margin:0 0 0;color:#6b7280;font-size:13px;">
        O veículo foi removido da tua conta e adicionado à conta de {destinatario.nome}.
      </p>"""

    _send(
        subject=f"✅ Transferência aceite — {veiculo.marca} {veiculo.modelo}",
        recipient_email=remetente.email,
        body_html=_base_email("✅", "Transferência Aceite",
                               "Notificação de transferência", content_rem)
    )

    # Para o destinatário
    content_dest = f"""
      <p style="margin:0 0 16px;color:#28251d;font-size:16px;">
        Olá <strong>{destinatario.nome}</strong>,
      </p>
      <p style="margin:0 0 8px;color:#4b5563;font-size:15px;line-height:1.6;">
        Aceitaste a transferência. O veículo já está na tua conta:
      </p>
      {_veiculo_box(veiculo, "#22c55e", "✅ Veículo Adicionado")}
      {_btn(f"{base_url}/vehicles", "Ver os Meus Veículos →")}"""

    _send(
        subject=f"✅ Veículo adicionado — {veiculo.marca} {veiculo.modelo}",
        recipient_email=destinatario.email,
        body_html=_base_email("✅", "Veículo Adicionado à Tua Conta",
                               "Notificação de transferência", content_dest)
    )


def email_pedido_rejeitado(remetente, destinatario, veiculo):
    """Notifica o remetente quando um pedido de transferência é rejeitado."""
    content = f"""
      <p style="margin:0 0 16px;color:#28251d;font-size:16px;">
        Olá <strong>{remetente.nome}</strong>,
      </p>
      <p style="margin:0 0 8px;color:#4b5563;font-size:15px;line-height:1.6;">
        <strong>{destinatario.nome}</strong> rejeitou o teu pedido de transferência:
      </p>
      {_veiculo_box(veiculo, "#ef4444", "❌ Transferência Rejeitada")}
      <p style="margin:0;color:#6b7280;font-size:13px;">
        O veículo permanece na tua conta.
      </p>"""

    _send(
        subject=f"❌ Transferência rejeitada — {veiculo.marca} {veiculo.modelo}",
        recipient_email=remetente.email,
        body_html=_base_email("❌", "Transferência Rejeitada",
                               "Notificação de transferência", content)
    )


def email_pedido_cancelado(remetente, destinatario, veiculo):
    """Notifica o destinatário quando um pedido de transferência é cancelado."""
    content = f"""
      <p style="margin:0 0 16px;color:#28251d;font-size:16px;">
        Olá <strong>{destinatario.nome}</strong>,
      </p>
      <p style="margin:0 0 8px;color:#4b5563;font-size:15px;line-height:1.6;">
        <strong>{remetente.nome}</strong> cancelou o pedido de transferência:
      </p>
      {_veiculo_box(veiculo, "#f59e0b", "🚫 Pedido Cancelado")}
      <p style="margin:0;color:#6b7280;font-size:13px;">
        Não precisas de fazer nada.
      </p>"""

    _send(
        subject=f"🚫 Pedido cancelado — {veiculo.marca} {veiculo.modelo}",
        recipient_email=destinatario.email,
        body_html=_base_email("🚫", "Pedido de Transferência Cancelado",
                               "Notificação de transferência", content)
    )

# ── Recuperação de palavra-passe ─────────────────────────────────────────────
def send_reset_password(user_email, username, link):
    """Envia o email de recuperação de palavra-passe com um link temporário."""
    """Email de recuperação de palavra-passe."""
    content = f"""
        <p style="margin:0 0 16px;color:#28251d;font-size:16px;">
            Olá <strong>{username}</strong>,
        </p>
        <p style="margin:0 0 24px;color:#4b5563;font-size:15px;line-height:1.6;">
            Recebemos um pedido para recuperar a palavra-passe da tua conta
            <strong>VehicleMaint</strong>. Clica no botão abaixo para definires
            uma nova palavra-passe.
        </p>
        {_btn(link, 'Recuperar Palavra-passe')}
        <p style="margin:24px 0 0;color:#6b7280;font-size:13px;line-height:1.6;">
            Se não conseguires clicar no botão, copia e cola este link no browser:<br>
            <span style="color:#0ea5e9;word-break:break-all;">{link}</span>
        </p>
        <p style="margin:20px 0 0;color:#9ca3af;font-size:13px;">
            ⏱️ Este link expira em <strong>2 horas</strong>.<br>
            Se não pediste a recuperação, ignora este email — a tua conta está segura.
        </p>
    """
    body_html = _base_email(
        '🔑', 
        'Recuperação de Palavra-passe',
        'Pedido de recuperação de acesso',
        content
    )
    _send(
        subject='VehicleMaint — Recuperação de Palavra-passe',
        recipient_email=user_email,
        body_html=body_html
    )