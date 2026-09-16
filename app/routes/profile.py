from flask import Blueprint, render_template, request, redirect, url_for
from flask_jwt_extended import jwt_required, get_jwt_identity, unset_jwt_cookies
from app import db
from app.models.user import User
from app.models import TransferRequest, TransferStatus
from datetime import datetime

profile_bp = Blueprint("profile", __name__)

# Gestão do perfil do utilizador e das ações associadas à conta.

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


@profile_bp.route("/profile", methods=["GET", "POST"])
@jwt_required()
def index():
    """Permite atualizar os dados do perfil ou eliminar a conta do utilizador autenticado."""
    user = _get_user_or_redirect()
    if not user:
        return _redirect_to_login()

    pendentes_enviadas  = TransferRequest.query.filter_by(
        remetente_id=user.id,
        estado=TransferStatus.pendente
    ).count()

    pendentes_recebidas = TransferRequest.query.filter_by(
        destinatario_id=user.id,
        estado=TransferStatus.pendente
    ).count()

    if request.method == "POST":
        action = request.form.get("action")

        if action == "update":
            nome = request.form.get("nome")
            current_password = request.form.get("current_password")
            new_password = request.form.get("new_password")
            confirm_password = request.form.get("confirm_password")

            if not nome:
                return render_template("profile/index.html", user=user, error="O nome não pode estar vazio.", pendentes_enviadas=pendentes_enviadas, pendentes_recebidas=pendentes_recebidas)

            user.nome = nome

            if new_password:
                if not current_password or not user.check_password(current_password):
                    return render_template("profile/index.html", user=user, error="Palavra-passe atual incorreta.", pendentes_enviadas=pendentes_enviadas, pendentes_recebidas=pendentes_recebidas)
                if len(new_password) < 6 or len(new_password) > 15:
                    return render_template("profile/index.html", user=user, error="A nova palavra-passe deve ter mínimo 6 e máximo 15 caracteres.", pendentes_enviadas=pendentes_enviadas, pendentes_recebidas=pendentes_recebidas)
                if new_password != confirm_password:
                    return render_template("profile/index.html", user=user, error="As palavras-passe não coincidem.", pendentes_enviadas=pendentes_enviadas, pendentes_recebidas=pendentes_recebidas)
                if user.check_password(new_password):
                    return render_template("profile/index.html", user=user, error="A nova palavra-passe não pode ser igual à atual.", pendentes_enviadas=pendentes_enviadas, pendentes_recebidas=pendentes_recebidas)
                user.password_hash = User.hash_password(new_password)

            db.session.commit()
            return render_template("profile/index.html", user=user, success="Perfil atualizado com sucesso.", pendentes_enviadas=pendentes_enviadas, pendentes_recebidas=pendentes_recebidas)

        elif action == "delete":
            # Apagar TODOS os pedidos de transferência do utilizador
            # (pendentes, rejeitados, aceites, cancelados)
            TransferRequest.query.filter(
                db.or_(
                    TransferRequest.remetente_id == user.id,
                    TransferRequest.destinatario_id == user.id
                )
            ).delete(synchronize_session=False)

            db.session.flush()

            # Apagar o utilizador
            db.session.delete(user)
            db.session.commit()

            # Redirecionar para a página de login e limpar o cookie do token JWT
            return _redirect_to_login()

    return render_template("profile/index.html", user=user, pendentes_enviadas=pendentes_enviadas, pendentes_recebidas=pendentes_recebidas)