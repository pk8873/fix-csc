from functools import wraps
from flask import Blueprint, render_template, redirect, url_for, flash, request, abort, current_app
from flask_login import login_user, logout_user, login_required, current_user
from extensions import db, limiter
from models import User, Customer, Service
from utils.forms import LoginForm

admin_bp = Blueprint("admin", __name__)


def admin_required(f):
    @wraps(f)
    def w(*a, **kw):
        if not current_user.is_authenticated or not current_user.is_admin:
            abort(404)
        return f(*a, **kw)
    return w


@admin_bp.route("/secure-admin-panel-login", methods=["GET", "POST"])
@limiter.limit("10 per minute")
def login():
    """Admin login is strictly gated by ADMIN_EMAIL / ADMIN_PASSWORD env vars.

    The submitted credentials MUST equal the configured environment values.
    No fallback to the regular user login is ever performed from here.
    """
    form = LoginForm()
    if form.validate_on_submit():
        env_email = (current_app.config.get("ADMIN_EMAIL") or "").strip().lower()
        env_password = current_app.config.get("ADMIN_PASSWORD") or ""
        submitted_email = (form.email.data or "").strip().lower()
        submitted_password = form.password.data or ""

        if (
            env_email
            and env_password
            and submitted_email == env_email
            and submitted_password == env_password
        ):
            # Ensure the admin user row exists and is in sync with env.
            user = User.query.filter_by(email=env_email).first()
            if not user:
                user = User(
                    full_name="Super Admin",
                    shop_name="HQ",
                    mobile_number="0000000000",
                    email=env_email,
                    is_admin=True,
                    is_active=True,
                )
                user.set_password(env_password)
                db.session.add(user)
                db.session.commit()
            else:
                # Keep the stored hash aligned with env; force admin & active.
                changed = False
                if not user.is_admin:
                    user.is_admin = True; changed = True
                if not user.is_active:
                    user.is_active = True; changed = True
                if not user.check_password(env_password):
                    user.set_password(env_password); changed = True
                if changed:
                    db.session.commit()

            login_user(user, remember=form.remember.data)
            return redirect(url_for("admin.dashboard"))

        flash("Invalid admin credentials.", "danger")
        # Never redirect to the public login — stay on the admin login page.
        return render_template("admin/login.html", form=form), 401

    return render_template("admin/login.html", form=form)


@admin_bp.route("/secure-admin-dashboard")
@admin_required
def dashboard():
    users = User.query.order_by(User.created_at.desc()).all()
    stats = {
        "users": User.query.count(),
        "customers": Customer.query.count(),
        "services": Service.query.count(),
    }
    return render_template("admin/dashboard.html", users=users, stats=stats)


@admin_bp.route("/secure-admin-dashboard/users/<int:uid>/toggle", methods=["POST"])
@admin_required
def toggle_user(uid):
    u = User.query.get_or_404(uid)
    if u.id == current_user.id:
        flash("Cannot disable yourself.", "warning")
    else:
        u.is_active = not u.is_active
        db.session.commit()
        flash("User updated.", "success")
    return redirect(url_for("admin.dashboard"))


@admin_bp.route("/secure-admin-logout")
@login_required
def logout():
    logout_user()
    return redirect(url_for("admin.login"))
