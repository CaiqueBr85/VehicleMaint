from flask import Blueprint, request, render_template, render_template_string, redirect, url_for, make_response, current_app, flash
from flask_jwt_extended import (
    create_access_token, jwt_required, get_jwt_identity,
    unset_jwt_cookies, verify_jwt_in_request
)
from app import db
from app.models.user import User
from itsdangerous import URLSafeTimedSerializer
from app.services.email_service import send_reset_password

auth_bp = Blueprint("auth", __name__)

# Gestão da autenticação e recuperação de acesso do utilizador.

# Página inicial: contorna o aviso do ngrok e redireciona o utilizador conforme a sessão.
@auth_bp.route("/")
def index():
    if request.args.get("bypass") != "true":
        html = """
        <!DOCTYPE html>
        <html>
        <head><title>A carregar...</title></head>
        <body>
            <script>
                // Faz a requisição em segundo plano com o cabeçalho que remove o aviso do ngrok
                fetch(window.location.origin, {
                    method: 'GET',
                    headers: { 'ngrok-skip-browser-warning': 'true' }
                }).then(() => {
                    // Redireciona para a mesma página (/), mas agora com o parâmetro bypass=true
                    window.location.href = "/?bypass=true"; 
                });
            </script>
        </body>
        </html>
        """
        return render_template_string(html)

    try:
        verify_jwt_in_request(optional=True)
        if get_jwt_identity():
            return redirect(url_for("dashboard.index"))
    except Exception:
        pass
    
    return redirect(url_for("auth.login"))


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    """Cria uma nova conta após validar os dados introduzidos pelo utilizador."""
    # Se já tem sessão, não precisa de registar
    try:
        verify_jwt_in_request(optional=True)
        if get_jwt_identity():
            return redirect(url_for("dashboard.index"))
    except Exception:
        pass

    if request.method == "POST":
        nome = request.form.get("nome")
        email = request.form.get("email")
        password = request.form.get("password")
        confirm_password = request.form.get("confirm_password")

        if not nome or not email or not password:
            return render_template("auth/register.html", error="Preenche todos os campos.")

        if len(nome) > 100:
            return render_template("auth/register.html", error="O nome não pode ter mais de 100 caracteres.")

        if len(email) > 100:
            return render_template("auth/register.html", error="O email não pode ter mais de 100 caracteres.")

        if len(password) < 6 or len(password) > 15:
            return render_template("auth/register.html", error="A palavra-passe deve ter mínimo 6 e máximo 15 caracteres.")

        if password != confirm_password:
            return render_template("auth/register.html", error="As palavras-passe não coincidem.")

        if User.query.filter_by(email=email).first():
            return render_template("auth/register.html", error="Email já registado.")

        user = User(
            nome=nome,
            email=email,
            password_hash=User.hash_password(password)
        )
        db.session.add(user)
        db.session.commit()
        flash("Conta criada com sucesso! Podes fazer login.", "success")
        return redirect(url_for("auth.login"))

    return render_template("auth/register.html")


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    """Autentica o utilizador e inicia uma sessão segura com token JWT."""
    # Se já tem sessão válida, vai para o dashboard
    try:
        verify_jwt_in_request(optional=True)
        if get_jwt_identity():
            return redirect(url_for("dashboard.index"))
    except Exception:
        pass

    if request.method == "POST":
        email = request.form.get("email")
        password = request.form.get("password")

        user = User.query.filter_by(email=email).first()

        if not user or not user.check_password(password):
            return render_template("auth/login.html", error="Email ou palavra-passe incorretos.")
        if not user.ativo:
            return render_template("auth/login.html", error="Conta desativada. Contacta o administrador.")
        
        token = create_access_token(identity=str(user.id))
        response = make_response(redirect(url_for("dashboard.index")))
        response.set_cookie(
            "access_token_cookie",
            token,
            httponly=True,
            samesite="Lax",
            secure=current_app.config.get("JWT_COOKIE_SECURE", True),  
            max_age=current_app.config.get("JWT_ACCESS_TOKEN_EXPIRES", 3600)
        )
        return response

    return render_template("auth/login.html")


@auth_bp.route("/logout")
def logout():
    """Termina a sessão atual do utilizador."""
    response = make_response(redirect(url_for("auth.login")))
    unset_jwt_cookies(response)
    return response


# ── Helpers token ────────────────────────────────────────

def _gerar_token(email):
    """Cria um token temporário para recuperação de palavra-passe."""
    s = URLSafeTimedSerializer(current_app.config['SECRET_KEY'])
    user = User.query.filter_by(email=email).first()
    salt = f'reset-password-{user.password_hash}' if user else 'reset-password'
    return s.dumps(email, salt=salt)


def _verificar_token(token, max_age=7200):
    """Valida a integridade do token e verifica se ainda é aceite."""
    s = URLSafeTimedSerializer(current_app.config['SECRET_KEY'])
    try:
        email = s.loads(token, salt='reset-password', max_age=max_age)
    except Exception:
        try:
            data = s.loads_unsafe(token)
            email = data[1] if data else None
        except Exception:
            return None

    if not email:
        return None

    user = User.query.filter_by(email=email).first()
    if not user:
        return None

    salt_correto = f'reset-password-{user.password_hash}'
    try:
        s.loads(token, salt=salt_correto, max_age=max_age)
        return email 
    except Exception:
        return None 


# ── Rotas de recuperação de palavra-passe ─────────────────────


@auth_bp.route('/forgot-password', methods=['GET', 'POST'])
def forgot_password():
    """Envia um link de recuperação para o email registado do utilizador."""
    try:
        verify_jwt_in_request(optional=True)
        if get_jwt_identity():
            return redirect(url_for("dashboard.index"))
    except Exception:
        pass

    if request.method == 'POST':
        email = request.form.get('email', '').strip().lower()
        user  = User.query.filter_by(email=email).first()

        if user:
            token = _gerar_token(user.email)
            link  = url_for('auth.reset_password', token=token, _external=True)
            try:
                send_reset_password(user.email, user.nome, link)
            except Exception as e:
                print(f'EMAIL ERROR reset: {e}')

        return render_template('auth/forgot_password.html', enviado=True)

    return render_template('auth/forgot_password.html', enviado=False)


@auth_bp.route('/reset-password/<token>', methods=['GET', 'POST'])
def reset_password(token):
    """Permite definir uma nova palavra-passe após validação do token."""
    try:
        verify_jwt_in_request(optional=True)
        if get_jwt_identity():
            return redirect(url_for("dashboard.index"))
    except Exception:
        pass

    email = _verificar_token(token)

    if not email:
        return render_template('auth/reset_password.html', token_invalido=True)

    error = None

    if request.method == 'POST':
        nova      = request.form.get('new_password', '')
        confirmar = request.form.get('confirm_password', '')

        if len(nova) < 6 or len(nova) > 15:
            error = 'A palavra-passe deve ter no mínimo 6 e no máximo 15 caracteres.'
        elif nova != confirmar:
            error = 'As palavras-passe não coincidem.'
        else:
            user = User.query.filter_by(email=email).first()
            if user:
                if user.check_password(nova):
                    error = 'A nova palavra-passe não pode ser igual à atual.'
                else:
                    user.password_hash = User.hash_password(nova)
                    db.session.commit()
                    flash('Palavra-passe alterada com sucesso! Podes fazer login.', 'success')
                    return redirect(url_for('auth.login'))

    return render_template('auth/reset_password.html',
                           token=token,
                           token_invalido=False,
                           error=error)