"""Registro dos blueprints (grupos de rotas) da aplicação."""

from .account import account_bp
from .health import health_bp
from .mercadopago_demo import mercadopago_demo_bp
from .painel import painel_bp
from .public import public_bp
from .shop import shop_bp


def register_blueprints(app):
    app.register_blueprint(health_bp)
    app.register_blueprint(mercadopago_demo_bp)
    app.register_blueprint(public_bp)
    app.register_blueprint(shop_bp)
    app.register_blueprint(account_bp)
    app.register_blueprint(painel_bp)
