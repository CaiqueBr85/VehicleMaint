from flask import Blueprint, render_template, redirect, url_for, request, flash
from flask_jwt_extended import jwt_required, get_jwt_identity, unset_jwt_cookies
from app import db
from app.models.user import User
from app.models.vehicle import Vehicle
from app.models.activity_log import ActivityLog
from datetime import datetime

admin_bp = Blueprint("admin", __name__)


def _redirect_to_login():
    """Redireciona para login e limpa os cookies JWT inválidos."""
    response = redirect(url_for("auth.login"))
    unset_jwt_cookies(response)
    return response


def _get_user_or_redirect():
    """Devolve o utilizador autenticado ou redireciona para login se a sessão já não for válida."""
    user_id = get_jwt_identity()
    if not user_id:
        return None

    user = User.query.get(int(user_id))
    if not user:
        return None
    return user


def require_admin():
    """Garante que apenas utilizadores com privilégios administrativos acedem ao painel."""
    user = _get_user_or_redirect()
    if not user or user.role != "admin":
        return None
    return user

@admin_bp.route("/admin")
@jwt_required()
def index():
    """Apresenta os dados gerais do sistema e o histórico de atividade administrativa."""
    admin = require_admin()
    if not admin:
        return _redirect_to_login()

    users = User.query.order_by(User.criado_em.desc()).all()
    total_users     = len(users)
    total_vehicles  = Vehicle.query.count()
    total_active    = sum(1 for u in users if u.ativo)
    total_inactive  = sum(1 for u in users if not u.ativo)
    logs = ActivityLog.query.order_by(ActivityLog.criado_em.desc()).limit(50).all()

    return render_template("admin/index.html",
        current_user=admin,
        users=users,
        logs=logs,
        total_users=total_users,
        total_vehicles=total_vehicles,
        total_active=total_active,
        total_inactive=total_inactive
    )


@admin_bp.route("/admin/toggle/<int:user_id>", methods=["POST"])
@jwt_required()
def toggle_user(user_id):
    """Altera o estado ativo/inativo de uma conta de utilizador."""
    admin = require_admin()
    if not admin:
        return _redirect_to_login()

    user = User.query.get_or_404(user_id)
    if user.id == admin.id:
        flash("Não podes desativar a tua própria conta.", "error")
        return redirect(url_for("admin.index"))

    user.ativo = not user.ativo
    acao = "ativou" if user.ativo else "desativou"
    db.session.add(ActivityLog(
        admin_id=admin.id,
        acao=f"{acao} conta de {user.email}"
    ))
    db.session.commit()
    return redirect(url_for("admin.index"))

@admin_bp.route("/admin/promote/<int:user_id>", methods=["POST"])
@jwt_required()
def promote_user(user_id):
    """Altera os privilégios de um utilizador entre utilizador comum e administrador."""
    admin = require_admin()
    if not admin:
        return _redirect_to_login()

    user = User.query.get_or_404(user_id)
    user.role = "admin" if user.role == "user" else "user"
    acao = "promoveu a admin" if user.role == "admin" else "removeu admin de"
    db.session.add(ActivityLog(
        admin_id=admin.id,
        acao=f"{acao} {user.email}"
    ))
    db.session.commit()
    return redirect(url_for("admin.index"))