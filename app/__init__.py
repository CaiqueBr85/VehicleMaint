from flask import Flask, redirect, url_for
from flask_sqlalchemy import SQLAlchemy
from flask_jwt_extended import JWTManager
from flask_migrate import Migrate
from apscheduler.schedulers.background import BackgroundScheduler  # ← direto, sem flask_apscheduler

db = SQLAlchemy()
jwt = JWTManager()
migrate = Migrate()
scheduler = BackgroundScheduler()  # ← BackgroundScheduler puro


def create_app():
    app = Flask(__name__)
    app.config.from_object("config.Config")

    db.init_app(app)
    migrate.init_app(app, db)
    jwt.init_app(app)

    from app.services.email_service import mail
    mail.init_app(app)

    from app.models import User, Vehicle, OdometerLog, MaintenancePlan, MaintenanceRecord, FuelLog, Reminder

    from app.routes.auth import auth_bp
    from app.routes.dashboard import dashboard_bp
    from app.routes.vehicles import vehicles_bp
    from app.routes.chat import chat_bp
    from app.routes.profile import profile_bp
    from app.routes.maintenance import maintenance_bp
    from app.routes.admin import admin_bp
    from app.routes.transfers import transfers_bp
    from app.routes.stats import stats_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(vehicles_bp)
    app.register_blueprint(chat_bp)
    app.register_blueprint(maintenance_bp)
    app.register_blueprint(profile_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(transfers_bp)
    app.register_blueprint(stats_bp)

    @jwt.unauthorized_loader
    def unauthorized_callback(reason):
        return redirect(url_for("auth.login"))

    @jwt.expired_token_loader
    def expired_token_callback(jwt_header, jwt_payload):
        return redirect(url_for("auth.login"))

    @jwt.invalid_token_loader
    def invalid_token_callback(reason):
        return redirect(url_for("auth.login"))

    @jwt.revoked_token_loader
    def revoked_token_callback(jwt_header, jwt_payload):
        return redirect(url_for("auth.login"))

    @app.context_processor
    def inject_user():
        from flask_jwt_extended import get_jwt_identity, verify_jwt_in_request
        try:
            verify_jwt_in_request(optional=True)
            user_id = get_jwt_identity()
            if user_id:
                return {"current_user": User.query.get(int(user_id))}
        except:
            pass
        return {"current_user": None}

    from app.reminders_scheduler import send_maintenance_reminders

    if not scheduler.get_job("reminders"):
        scheduler.add_job(
            id      = "reminders",
            func    = send_maintenance_reminders,
            trigger = "cron",   
            hour    = 8,
            minute  = 0,
            args    = [app]
        )

    if not scheduler.running:
        scheduler.start()

    return app