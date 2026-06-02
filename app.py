import os
from flask import Flask, render_template
from flask_login import current_user
from sqlalchemy import inspect, text
from whitenoise import WhiteNoise

from config import Config
from extensions import db, login_manager, migrate, csrf, limiter
from models import User

from routes.public import public_bp
from routes.auth import auth_bp
from routes.dashboard import dashboard_bp
from routes.customer import customer_bp
from routes.service import service_bp
from routes.admin import admin_bp
from routes.handoff import handoff_bp
from routes.payment import payment_bp


def create_app():
    app = Flask(__name__, static_folder="static", template_folder="templates")
    app.config.from_object(Config)

    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)

    db.init_app(app)
    login_manager.init_app(app)
    migrate.init_app(app, db)
    csrf.init_app(app)
    limiter.init_app(app)

    @login_manager.user_loader
    def load_user(uid):
        return User.query.get(int(uid))

    app.register_blueprint(public_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(customer_bp)
    app.register_blueprint(service_bp)
    app.register_blueprint(payment_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(handoff_bp)

    @app.errorhandler(404)
    def nf(e): return render_template("base.html", content=None), 404

    @app.errorhandler(403)
    def fb(e): return ("Forbidden", 403)

    with app.app_context():
        db.create_all()
        sync_schema()
        seed_admin(app)

    # Serve static files in production via WhiteNoise
    app.wsgi_app = WhiteNoise(app.wsgi_app, root=os.path.join(os.path.dirname(__file__), "static"), prefix="static/")
    return app


def _sa_type_to_sql(col, dialect_name):
    try:
        return col.type.compile(dialect=db.engine.dialect)
    except Exception:
        return str(col.type)


def sync_schema():
    """Add any columns defined in models but missing in the live DB.

    This handles cases where an existing database was created with an
    older version of the schema (e.g. before `users.full_name` existed).
    Only additive changes are performed; no data is dropped.
    """
    try:
        inspector = inspect(db.engine)
        existing_tables = set(inspector.get_table_names())
        for table in db.metadata.sorted_tables:
            if table.name not in existing_tables:
                continue
            existing_cols = {c["name"] for c in inspector.get_columns(table.name)}
            for col in table.columns:
                if col.name in existing_cols:
                    continue
                col_type = _sa_type_to_sql(col, db.engine.dialect.name)
                nullable = "" if col.nullable else " NOT NULL"
                default_clause = ""
                if col.server_default is not None:
                    default_clause = f" DEFAULT {col.server_default.arg}"
                elif col.default is not None and getattr(col.default, "is_scalar", False):
                    val = col.default.arg
                    if isinstance(val, bool):
                        default_clause = f" DEFAULT {'TRUE' if val else 'FALSE'}"
                    elif isinstance(val, (int, float)):
                        default_clause = f" DEFAULT {val}"
                    elif isinstance(val, str):
                        default_clause = f" DEFAULT '{val}'"
                # If NOT NULL with no default, relax to NULL to avoid failures on existing rows
                if not col.nullable and not default_clause:
                    nullable = ""
                ddl = f'ALTER TABLE "{table.name}" ADD COLUMN IF NOT EXISTS "{col.name}" {col_type}{default_clause}{nullable}'
                with db.engine.begin() as conn:
                    try:
                        conn.execute(text(ddl))
                    except Exception as e:
                        # Fallback without IF NOT EXISTS for non-PG dialects
                        try:
                            conn.execute(text(
                                f'ALTER TABLE "{table.name}" ADD COLUMN "{col.name}" {col_type}{default_clause}{nullable}'
                            ))
                        except Exception as e2:
                            print(f"[sync_schema] Skipped {table.name}.{col.name}: {e2}")
    except Exception as e:
        print(f"[sync_schema] Failed: {e}")


def seed_admin(app):
    email = app.config["ADMIN_EMAIL"].lower()
    if not User.query.filter_by(email=email).first():
        admin = User(
            full_name="Super Admin",
            shop_name="HQ",
            mobile_number="0000000000",
            email=email,
            is_admin=True,
            is_active=True,
        )
        admin.set_password(app.config["ADMIN_PASSWORD"])
        db.session.add(admin)
        db.session.commit()


app = create_app()


if __name__ == "__main__":
    app.run(debug=True, host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
