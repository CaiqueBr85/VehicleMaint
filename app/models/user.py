from app import db
from datetime import datetime
from zoneinfo import ZoneInfo
import bcrypt

class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    nome = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(150), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), default="user")
    criado_em = db.Column(db.DateTime, default=lambda: datetime.now(ZoneInfo("Europe/Lisbon")).replace(tzinfo=None))
    ativo = db.Column(db.Boolean, default=True, nullable=False)
    
    vehicles = db.relationship("Vehicle", backref="owner", lazy=True, cascade="all, delete-orphan")

    def check_password(self, pwd):
        return bcrypt.checkpw(pwd.encode("utf-8"), self.password_hash.encode("utf-8"))

    def generate_token(self):
        from flask_jwt_extended import create_access_token
        return create_access_token(identity=str(self.id))

    @staticmethod
    def hash_password(pwd):
        return bcrypt.hashpw(pwd.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")