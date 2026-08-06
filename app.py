import os
import re
import unicodedata
import zipfile
from datetime import datetime, timedelta

from bs4 import BeautifulSoup
from functools import wraps

import csv
import io

from flask import Flask, flash, jsonify, redirect, render_template, request, session, url_for, Response
from sqlalchemy import func, inspect, or_, text

from models import Asset, AssetMovement, Maintenance, PurchaseRequest, Sector, StockItem, Ticket, TicketAttachment, TicketUpdate, User, db, allowed_file, ALLOWED_EXTENSIONS, ALLOWED_EXTENSIONS_TICKETS


ITEMS_PER_PAGE = 15


def paginate(query, page, per_page=ITEMS_PER_PAGE):
    """Helper de paginação: retorna (itens, total, pagina, total_paginas)."""
    total = query.count()
    total_pages = max(1, (total + per_page - 1) // per_page)
    page = max(1, min(page or 1, total_pages))
    items = query.offset((page - 1) * per_page).limit(per_page).all()
    return items, total, page, total_pages


def log_ticket_update(ticket_id, action, user_id=None, field_name=None, old_value=None, new_value=None, comment=None):
    """Registra uma atividade no histórico do chamado."""
    update = TicketUpdate(
        ticket_id=ticket_id,
        user_id=user_id,
        action=action,
        field_name=field_name,
        old_value=str(old_value) if old_value is not None else None,
        new_value=str(new_value) if new_value is not None else None,
        comment=comment,
    )
    db.session.add(update)
    db.session.flush()
    return update


def normalize_status(status):
    mapping = {
        "Em Atendimento": "Em andamento",
        "Em andamento": "Em andamento",
        "Concluído": "Finalizado",
        "Concluido": "Finalizado",
        "Finalizado": "Finalizado",
        "Cancelado": "Cancelado",
    }
    return mapping.get(status or "", status or "Aberto")


def create_app():
    app = Flask(__name__)
    app.config["SECRET_KEY"] = "ti-management-secret-key"
    app.config["SQLALCHEMY_DATABASE_URI"] = os.getenv(
        "DATABASE_URL",
        f"sqlite:///{os.path.join(os.path.dirname(__file__), 'ti_management.db')}",
    )
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

    db.init_app(app)

    with app.app_context():
        db.create_all()
        inspector = inspect(db.engine)
        if Ticket.__tablename__ in inspector.get_table_names():
            columns = {column["name"] for column in inspector.get_columns(Ticket.__tablename__)}
            if "setor" not in columns:
                db.session.execute(text(f"ALTER TABLE {Ticket.__tablename__} ADD COLUMN setor VARCHAR(80)"))
            if "usuario_solicitante" not in columns:
                db.session.execute(text(f"ALTER TABLE {Ticket.__tablename__} ADD COLUMN usuario_solicitante VARCHAR(120)"))
            if "asset_id" not in columns:
                db.session.execute(text(f"ALTER TABLE {Ticket.__tablename__} ADD COLUMN asset_id INTEGER"))
            db.session.commit()

        if "asset" in inspector.get_table_names():
            asset_columns = {column["name"] for column in inspector.get_columns("asset")}
            if "low_date" not in asset_columns:
                db.session.execute(text("ALTER TABLE asset ADD COLUMN low_date DATE"))
            if "low_justification" not in asset_columns:
                db.session.execute(text("ALTER TABLE asset ADD COLUMN low_justification TEXT"))
            db.session.commit()

        default_sectors = [
            "Recepção",
            "RH",
            "Administrativo",
            "Contábil",
            "Fiscal",
            "Tributário",
            "Simples Nacional",
            "Condomínio",
            "Societário",
            "TI",
            "Sala de Reunião",
        ]
        for sector_name in default_sectors:
            existing = Sector.query.filter_by(name=sector_name).first()
            if not existing:
                db.session.add(Sector(name=sector_name))
        db.session.commit()

        # Migração: adicionar coluna avatar na tabela user (se não existir)
        if "user" in inspector.get_table_names():
            user_columns = {column["name"] for column in inspector.get_columns("user")}
            if "avatar" not in user_columns:
                db.session.execute(text("ALTER TABLE user ADD COLUMN avatar VARCHAR(256)"))
                db.session.commit()

        # Migração: adicionar coluna last_notification_read (se não existir)
        if "user" in inspector.get_table_names():
            user_columns = {column["name"] for column in inspector.get_columns("user")}
            if "last_notification_read" not in user_columns:
                db.session.execute(text("ALTER TABLE user ADD COLUMN last_notification_read DATETIME"))
                db.session.commit()

        # Migração: substituir is_admin por role
        if "user" in inspector.get_table_names():
            user_columns = {column["name"] for column in inspector.get_columns("user")}
            if "is_admin" in user_columns and "role" not in user_columns:
                # Adicionar coluna role
                db.session.execute(text("ALTER TABLE user ADD COLUMN role VARCHAR(20) DEFAULT 'visualizador'"))
                # Migrar dados: admin antigos viram admin, demais viram visualizador
                db.session.execute(text("UPDATE user SET role = 'admin' WHERE is_admin = 1"))
                db.session.execute(text("UPDATE user SET role = 'visualizador' WHERE is_admin = 0 OR is_admin IS NULL"))
                db.session.commit()

        # Criar usuário admin padrão se não existir
        admin_user = User.query.filter_by(username="admin").first()
        if not admin_user:
            admin_user = User(
                username="admin",
                full_name="Administrador",
                role='admin',
            )
            admin_user.set_password("admin123")
            db.session.add(admin_user)
            db.session.commit()
        else:
            # Garantir que o admin existente tenha role='admin'
            if not admin_user.role or admin_user.role not in ('admin', 'tecnico', 'visualizador'):
                admin_user.role = 'admin'
                db.session.commit()

    # ===== DECORATORS DE AUTENTICAÇÃO E PERMISSÃO =====
    def login_required(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            if "user_id" not in session:
                flash("Faça login para acessar o sistema.", "warning")
                return redirect(url_for("login"))
            return f(*args, **kwargs)
        return decorated_function

    def role_required(*allowed_roles):
        """Decorator: permite acesso apenas para usuários com os roles especificados."""
        def decorator(f):
            @wraps(f)
            @login_required
            def decorated_function(*args, **kwargs):
                user = User.query.get(session["user_id"])
                if not user or user.role not in allowed_roles:
                    flash("Você não tem permissão para acessar esta página.", "danger")
                    return redirect(url_for("index"))
                return f(*args, **kwargs)
            return decorated_function
        return decorator



    # ===== CONTEXT PROCESSOR: disponibiliza current_user para todos os templates =====
    @app.context_processor
    def inject_user():
        user = None
        if "user_id" in session:
            user = User.query.get(session["user_id"])
        return dict(current_user=user)

    # ===== ROTA DE LOGIN =====
    @app.route("/login", methods=["GET", "POST"])
    def login():
        if "user_id" in session:
            return redirect(url_for("index"))

        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")
            remember = request.form.get("remember")

            user = User.query.filter_by(username=username).first()

            if user and user.check_password(password):
                session["user_id"] = user.id
                if remember:
                    session.permanent = True
                flash(f"Bem-vindo, {user.full_name or user.username}!", "success")
                return redirect(url_for("index"))
            else:
                flash("Usuário ou senha inválidos.", "danger")

        return render_template("login.html")

    # ===== ROTA DE LOGOUT =====
    @app.route("/logout")
    def logout():
        session.pop("user_id", None)
        flash("Você saiu do sistema.", "info")
        return redirect(url_for("login"))

    # ===== CRUD DE USUÁRIOS (somente admin) =====
    @app.route("/users")
    @role_required('admin')
    def users():
        users_list = User.query.order_by(User.username.asc()).all()
        return render_template("users.html", users=users_list)

    @app.route("/users/create", methods=["POST"])
    @role_required('admin')
    def create_user():
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        full_name = request.form.get("full_name", "").strip()
        role = request.form.get("role", "visualizador").strip()

        if role not in ('admin', 'tecnico', 'visualizador'):
            role = 'visualizador'

        if not username or not password:
            flash("Usuário e senha são obrigatórios.", "danger")
            return redirect(url_for("users"))

        existing = User.query.filter_by(username=username).first()
        if existing:
            flash(f"Usuário '{username}' já existe.", "danger")
            return redirect(url_for("users"))

        user = User(username=username, full_name=full_name or None, role=role)
        user.set_password(password)

        # Upload de avatar
        avatar_file = request.files.get("avatar")
        if avatar_file and avatar_file.filename:
            if allowed_file(avatar_file.filename):
                ext = avatar_file.filename.rsplit(".", 1)[1].lower()
                filename = f"user_{username}_{datetime.utcnow().strftime('%Y%m%d%H%M%S')}.{ext}"
                save_path = os.path.join(app.root_path, "static", "uploads", "avatars", filename)
                avatar_file.save(save_path)
                user.avatar = filename

        db.session.add(user)
        db.session.commit()
        flash(f"Usuário '{username}' cadastrado com sucesso.", "success")
        return redirect(url_for("users"))

    @app.route("/users/<int:user_id>/update", methods=["POST"])
    @role_required('admin')
    def update_user(user_id):
        user = User.query.get_or_404(user_id)
        user.username = request.form.get("username", "").strip()
        user.full_name = request.form.get("full_name", "").strip() or None

        role = request.form.get("role", "").strip()
        if role in ('admin', 'tecnico', 'visualizador'):
            user.role = role

        password = request.form.get("password", "")
        if password:
            user.set_password(password)

        # Upload de avatar
        avatar_file = request.files.get("avatar")
        if avatar_file and avatar_file.filename:
            if allowed_file(avatar_file.filename):
                # Remove avatar antigo
                if user.avatar:
                    old_path = os.path.join(app.root_path, "static", "uploads", "avatars", user.avatar)
                    if os.path.exists(old_path):
                        os.remove(old_path)
                # Salva novo avatar
                ext = avatar_file.filename.rsplit(".", 1)[1].lower()
                filename = f"user_{user.username}_{datetime.utcnow().strftime('%Y%m%d%H%M%S')}.{ext}"
                save_path = os.path.join(app.root_path, "static", "uploads", "avatars", filename)
                avatar_file.save(save_path)
                user.avatar = filename

        db.session.commit()
        flash("Usuário atualizado com sucesso.", "success")
        return redirect(url_for("users"))

    @app.route("/users/<int:user_id>/delete", methods=["POST"])
    @role_required('admin')
    def delete_user(user_id):
        if user_id == session.get("user_id"):
            flash("Você não pode excluir seu próprio usuário.", "danger")
            return redirect(url_for("users"))

        user = User.query.get_or_404(user_id)
        db.session.delete(user)
        db.session.commit()
        flash(f"Usuário '{user.username}' excluído.", "success")
        return redirect(url_for("users"))

    # ===== ROTAS DE EXPORTAÇÃO =====
    def _write_csv_response(headers, rows, filename):
        """Gera um CSV em memória e retorna como Response."""
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(headers)
        writer.writerows(rows)
        return Response(
            output.getvalue().encode("utf-8-sig"),
            mimetype="text/csv; charset=utf-8",
            headers={"Content-Disposition": f"attachment; filename={filename}"},
        )

    @app.route("/tickets/export")
    @role_required('admin', 'tecnico')
    def export_tickets():
        tickets_list = Ticket.query.order_by(Ticket.created_at.desc()).all()
        headers = ["ID", "Título", "Descrição", "Categoria", "Prioridade", "Status", "Setor", "Solicitante", "Abertura", "Fechamento"]
        rows = []
        for t in tickets_list:
            rows.append([
                t.id, t.title, t.description, t.category, t.priority, t.status,
                t.setor or "", t.usuario_solicitante or "",
                t.created_at.strftime("%d/%m/%Y %H:%M") if t.created_at else "",
                t.closing_date.strftime("%d/%m/%Y") if t.closing_date else "",
            ])
        return _write_csv_response(headers, rows, "chamados.csv")

    @app.route("/stock/export")
    @role_required('admin', 'tecnico')
    def export_stock():
        items = StockItem.query.order_by(StockItem.name.asc()).all()
        headers = ["ID", "Nome", "Categoria", "Total", "Disponível", "Observações"]
        rows = [[i.id, i.name, i.category, i.quantity_total, i.quantity_available, i.observations or ""] for i in items]
        return _write_csv_response(headers, rows, "estoque.csv")

    @app.route("/purchases/export")
    @role_required('admin', 'tecnico')
    def export_purchases():
        requests = PurchaseRequest.query.order_by(PurchaseRequest.id.desc()).all()
        headers = ["ID", "Item", "Quantidade", "Urgência", "Status"]
        rows = [[r.id, r.item, r.quantity_needed, r.urgency, r.status] for r in requests]
        return _write_csv_response(headers, rows, "compras.csv")

    @app.route("/patrimonio/export")
    @role_required('admin', 'tecnico')
    def export_patrimonio():
        assets = Asset.query.order_by(Asset.name.asc()).all()
        headers = ["ID", "Nome", "Categoria", "Marca", "Modelo", "Nº Patrimônio", "Nº Série", "Qtd", "Estado", "Setor", "Responsável", "Local", "Aquisição"]
        rows = []
        for a in assets:
            rows.append([
                a.id, a.name, a.category, a.brand or "", a.model or "",
                a.patrimony_number or "", a.serial_number or "", a.quantity,
                a.condition_status or "", a.sector.name if a.sector else "",
                a.responsible or "", a.location or "",
                a.acquisition_date.strftime("%d/%m/%Y") if a.acquisition_date else "",
            ])
        return _write_csv_response(headers, rows, "patrimonios.csv")

    @app.route("/")
    @login_required
    def index():
        tickets_count = Ticket.query.count()
        open_tickets = Ticket.query.filter_by(status="Aberto").count()
        stock_items_count = StockItem.query.count()
        pending_purchases = PurchaseRequest.query.filter_by(status="Pendente").count()
        return render_template(
            "index.html",
            tickets_count=tickets_count,
            open_tickets=open_tickets,
            stock_items_count=stock_items_count,
            pending_purchases=pending_purchases,
        )

    @app.route("/dashboard")
    @login_required
    def dashboard():
        tickets = Ticket.query.order_by(Ticket.created_at.desc()).all()
        status_counts = {"Aberto": 0, "Em andamento": 0, "Finalizado": 0, "Cancelado": 0, "Concluido": 0}
        for ticket in tickets:
            status_counts[normalize_status(ticket.status)] += 1

        category_counts = {"Redes": 0, "Hardware": 0, "Software": 0, "Dominio": 0, "Impressoras": 0, "Sistemas": 0, "Outros": 0}
        for ticket in tickets:
            category = ticket.category or "Outros"
            if category in category_counts:
                category_counts[category] += 1
            else:
                category_counts["Outros"] += 1

        priority_counts = {"Baixa": 0, "Média": 0, "Alta": 0, "Urgente": 0}
        for ticket in tickets:
            priority_counts[ticket.priority] = priority_counts.get(ticket.priority, 0) + 1

        sector_counts = {}
        for ticket in tickets:
            sector_name = ticket.setor or "Sem setor"
            sector_counts[sector_name] = sector_counts.get(sector_name, 0) + 1

        monthly_data = (
            db.session.query(
                func.strftime("%Y-%m", Ticket.created_at).label("month"),
                func.count(Ticket.id).label("count"),
            )
            .group_by("month")
            .order_by("month")
            .all()
        )

        closing_days = []
        for ticket in tickets:
            if ticket.created_at and ticket.closing_date:
                delta = ticket.closing_date - ticket.created_at
                closing_days.append(max(delta.days, 0))

        average_closing_days = round(sum(closing_days) / len(closing_days), 1) if closing_days else 0
        high_priority_count = sum(1 for ticket in tickets if ticket.priority in {"Alta", "Urgente"})

        # ===== NOVOS KPIs =====

        # --- KPIs de Estoque ---
        stock_items = StockItem.query.all()
        total_stock_items = len(stock_items)
        low_stock_items = [i for i in stock_items if i.quantity_available is not None and i.quantity_available <= 5 and i.quantity_available > 0]
        out_of_stock_items = [i for i in stock_items if i.quantity_available == 0]
        stock_category_counts = {}
        for item in stock_items:
            cat = item.category or "Outros"
            stock_category_counts[cat] = stock_category_counts.get(cat, 0) + 1

        # --- Chamados por Solicitante (proxy para técnico) ---
        solicitante_data = {}
        for ticket in tickets:
            sol = ticket.usuario_solicitante or "Não informado"
            if sol not in solicitante_data:
                solicitante_data[sol] = {"total": 0, "abertos": 0, "finalizados": 0}
            solicitante_data[sol]["total"] += 1
            normalized = normalize_status(ticket.status)
            if normalized == "Finalizado":
                solicitante_data[sol]["finalizados"] += 1
            elif normalized in ("Aberto", "Em andamento"):
                solicitante_data[sol]["abertos"] += 1

        # Ordenar por total de chamados (decrescente)
        solicitantes_ordenados = sorted(solicitante_data.items(), key=lambda x: x[1]["total"], reverse=True)
        solicitante_labels = [s[0] for s in solicitantes_ordenados]
        solicitante_abertos = [s[1]["abertos"] for s in solicitantes_ordenados]
        solicitante_finalizados = [s[1]["finalizados"] for s in solicitantes_ordenados]

        # --- Métricas SLA ---
        # Metas: Urgente=1d, Alta=2d, Media=5d, Baixa=7d
        sla_targets = {"Urgente": 1, "Alta": 2, "Média": 5, "Baixa": 7}
        now = datetime.utcnow()

        # Chamados em atraso (abertos/em andamento além do prazo)
        overdue_tickets = []
        for t in tickets:
            if normalize_status(t.status) in ("Aberto", "Em andamento"):
                target = sla_targets.get(t.priority, 5)
                if t.created_at:
                    deadline = t.created_at + timedelta(days=target)
                    if now > deadline:
                        overdue_tickets.append(t)

        # Tempo médio de fechamento por prioridade
        days_by_priority = {p: [] for p in ["Urgente", "Alta", "Média", "Baixa"]}
        for t in tickets:
            if t.created_at and t.closing_date:
                delta = t.closing_date - t.created_at
                days = max(delta.days, 0)
                prio = t.priority if t.priority in days_by_priority else "Média"
                days_by_priority[prio].append(days)

        avg_days_by_priority = {}
        for p, days_list in days_by_priority.items():
            avg_days_by_priority[p] = round(sum(days_list) / len(days_list), 1) if days_list else 0

        # Taxa de violação de SLA (% de chamados fechados que excederam o prazo)
        sla_breach_count = 0
        sla_total_closed = 0
        for t in tickets:
            if t.created_at and t.closing_date and normalize_status(t.status) == "Finalizado":
                sla_total_closed += 1
                delta = t.closing_date - t.created_at
                days = max(delta.days, 0)
                target = sla_targets.get(t.priority, 5)
                if days > target:
                    sla_breach_count += 1

        sla_breach_rate = round((sla_breach_count / sla_total_closed) * 100, 1) if sla_total_closed > 0 else 0

        # SLA por prioridade (cumprimento)
        sla_by_priority = {}
        for p in ["Urgente", "Alta", "Média", "Baixa"]:
            closed = [t for t in tickets if
                      t.created_at and t.closing_date and
                      normalize_status(t.status) == "Finalizado" and
                      t.priority == p]
            if closed:
                met = sum(1 for t in closed if max((t.closing_date - t.created_at).days, 0) <= sla_targets.get(p, 5))
                sla_by_priority[p] = round((met / len(closed)) * 100, 1)
            else:
                sla_by_priority[p] = None

        return render_template(
            "dashboard.html",
            tickets=tickets,
            total_tickets=len(tickets),
            open_tickets=status_counts["Aberto"],
            in_progress_tickets=status_counts["Em andamento"],
            finished_tickets=status_counts["Finalizado"],
            high_priority_count=high_priority_count,
            average_closing_days=average_closing_days,
            status_counts=status_counts,
            category_counts=category_counts,
            priority_counts=priority_counts,
            sector_counts=sector_counts,
            monthly_labels=[row.month for row in monthly_data],
            monthly_counts=[row.count for row in monthly_data],
            # Estoque
            total_stock_items=total_stock_items,
            low_stock_count=len(low_stock_items),
            low_stock_items=low_stock_items[:10],
            out_of_stock_count=len(out_of_stock_items),
            stock_category_counts=stock_category_counts,
            # Chamados por solicitante
            solicitante_labels=solicitante_labels,
            solicitante_abertos=solicitante_abertos,
            solicitante_finalizados=solicitante_finalizados,
            # SLA
            now=now,
            overdue_count=len(overdue_tickets),
            overdue_tickets=overdue_tickets[:10],
            avg_days_by_priority=avg_days_by_priority,
            sla_breach_rate=sla_breach_rate,
            sla_breach_count=sla_breach_count,
            sla_total_closed=sla_total_closed,
            sla_by_priority=sla_by_priority,
            sla_targets=sla_targets,
        )


    def normalize_sector_name(name):
        if not name:
            return "Sem setor"
        normalized = name.strip().replace("\xa0", " ")
        aliases = {
            "Adminitrativo": "Administrativo",
            "Condominio": "Condomínio",
            "Condominío": "Condomínio",
            "Sala Reunião": "Sala de Reunião",
            "Sala Reunião ": "Sala de Reunião",
            "Simples": "Simples Nacional",
            "Simples Nacional": "Simples Nacional",
        }
        return aliases.get(normalized, normalized)

    def normalize_header_name(value):
        if not value:
            return ""
        value = unicodedata.normalize("NFKD", value)
        value = value.encode("ascii", "ignore").decode("ascii")
        value = value.lower().strip()
        value = re.sub(r"[^a-z0-9]+", " ", value)
        return re.sub(r"\s+", " ", value).strip()

    def import_html_assets_from_zip(source_path):
        imported = 0
        html_sources = []

        if zipfile.is_zipfile(source_path):
            with zipfile.ZipFile(source_path) as zf:
                html_sources = [
                    (name, zf.read(name).decode("utf-8", errors="ignore"))
                    for name in zf.namelist()
                    if name.lower().endswith(".html") and not name.lower().startswith("resources/")
                ]
        else:
            if os.path.isdir(source_path):
                html_sources = []
                for name in os.listdir(source_path):
                    if name.lower().endswith(".html"):
                        file_path = os.path.join(source_path, name)
                        with open(file_path, "r", encoding="utf-8", errors="ignore") as handle:
                            html_sources.append((file_path, handle.read()))

        for filename, content in html_sources:
            sector_name = normalize_sector_name(os.path.splitext(os.path.basename(filename))[0])
            sector = Sector.query.filter_by(name=sector_name).first()
            if not sector:
                sector = Sector(name=sector_name)
                db.session.add(sector)
                db.session.flush()

            soup = BeautifulSoup(content, "html.parser")
            table = soup.find("table")
            if not table:
                continue

            rows = table.find_all("tr")
            if not rows:
                continue

            headers = None
            start_row = 0
            for idx, candidate in enumerate(rows):
                candidate_cells = [cell.get_text(" ", strip=True) for cell in candidate.find_all(["th", "td"])]
                if len(candidate_cells) < 3:
                    continue
                normalized_candidates = [normalize_header_name(cell) for cell in candidate_cells]
                if any(token in " ".join(normalized_candidates) for token in ["patrimonio", "produto", "marca", "modelo", "responsavel", "situacao", "aquisicao", "observacao"]):
                    headers = normalized_candidates
                    start_row = idx + 1
                    break

            if not headers:
                continue

            for row in rows[start_row:]:
                cells = [cell.get_text(" ", strip=True) for cell in row.find_all(["th", "td"])]
                if not cells or not any(cell.strip() for cell in cells):
                    continue

                row_data = dict(zip(headers, cells))

                patrimony_number = (row_data.get("no patrimonio") or row_data.get("numero patrimonio") or row_data.get("patrimonio") or row_data.get("numero do patrimonio") or "").strip()
                product = (row_data.get("produto") or row_data.get("item") or row_data.get("nome") or "").strip()
                brand_model = (row_data.get("marca modelo") or row_data.get("marca") or row_data.get("modelo") or "").strip()
                responsible = (row_data.get("responsavel") or row_data.get("responsavel") or "").strip()
                situation = (row_data.get("situacao") or row_data.get("estado") or "").strip()
                acquisition = (row_data.get("data aquisicao") or row_data.get("data de aquisicao") or "").strip()
                low_date = (row_data.get("data baixa") or row_data.get("data de baixa") or "").strip()
                justification = (row_data.get("justificativa da baixa") or row_data.get("justificativa") or "").strip()
                observations = (row_data.get("observacoes") or row_data.get("observacoes") or "").strip()
                location = (row_data.get("sala departamento") or row_data.get("departamento") or row_data.get("setor") or row_data.get("localizacao") or "").strip()

                brand = ""
                model = ""
                if brand_model:
                    parts = [part.strip() for part in brand_model.split("/") if part.strip()]
                    if len(parts) >= 2:
                        brand, model = parts[0], parts[1]
                    else:
                        brand = brand_model

                if not patrimony_number or not product:
                    continue

                existing = Asset.query.filter_by(patrimony_number=patrimony_number).first()
                if existing:
                    continue

                acquisition_date = None
                if acquisition:
                    try:
                        acquisition_date = datetime.strptime(acquisition, "%d/%m/%Y").date()
                    except ValueError:
                        try:
                            acquisition_date = datetime.strptime(acquisition, "%Y-%m-%d").date()
                        except ValueError:
                            acquisition_date = None

                low_date_value = None
                if low_date:
                    try:
                        low_date_value = datetime.strptime(low_date, "%d/%m/%Y").date()
                    except ValueError:
                        try:
                            low_date_value = datetime.strptime(low_date, "%Y-%m-%d").date()
                        except ValueError:
                            low_date_value = None

                asset = Asset(
                    patrimony_number=patrimony_number,
                    name=product,
                    brand=brand,
                    model=model,
                    category=product,
                    sector_id=sector.id,
                    responsible=responsible,
                    condition_status=situation,
                    acquisition_date=acquisition_date,
                    low_date=low_date_value,
                    low_justification=justification,
                    observations=observations,
                    created_at=datetime.utcnow(),
                )
                db.session.add(asset)
                imported += 1

        db.session.commit()
        return imported

    @app.route("/patrimonio/reset-import", methods=["POST"])
    @role_required('admin')
    def reset_and_import_patrimonios():
        try:
            Asset.query.delete()
            db.session.commit()
        except Exception as e:
            db.session.rollback()

        imports_dir = os.path.join(os.path.dirname(__file__), "imports")
        candidates = [
            os.path.join(imports_dir, "Controle de Patrimônios.zip"),
            os.path.join(imports_dir, "Controle de Patrimonios.zip"),
        ]
        source_path = next((path for path in candidates if os.path.exists(path)), None)

        if not source_path:
            flash("Arquivo ZIP não encontrado na pasta imports.", "error")
            return redirect(url_for("patrimonio"))

        imported_count = import_html_assets_from_zip(source_path)
        flash(f"Importação concluída: {imported_count} patrimônios cadastrados.", "success")
        return redirect(url_for("patrimonio"))

    @app.route("/patrimonio")
    @login_required
    def patrimonio():
        selected_sector_id = request.args.get("sector_id", "", type=int)
        search_query = request.args.get("q", "").strip()
        page = request.args.get("page", 1, type=int)
        sectors = Sector.query.order_by(Sector.name.asc()).all()
        query = Asset.query

        if selected_sector_id:
            query = query.filter_by(sector_id=selected_sector_id)
        if search_query:
            term = f"%{search_query}%"
            query = query.filter(
                or_(
                    Asset.name.like(term),
                    Asset.patrimony_number.like(term),
                    Asset.serial_number.like(term),
                    Asset.brand.like(term),
                    Asset.model.like(term),
                    Asset.responsible.like(term),
                )
            )

        query = query.order_by(Asset.name.asc())
        assets, total, current_page, total_pages = paginate(query, page)
        return render_template(
            "patrimonio.html",
            assets=assets,
            total=total,
            page=current_page,
            total_pages=total_pages,
            sectors=sectors,
            selected_sector_id=selected_sector_id,
            search_query=search_query,
            editing_asset=None,
        )


    @app.route("/patrimonio", methods=["POST"])
    @role_required('admin', 'tecnico')
    def create_asset():
        sector = Sector.query.get(request.form.get("sector_id", type=int))
        if not sector:
            flash("Setor inválido.", "error")
            return redirect(url_for("patrimonio"))

        asset = Asset(
            name=request.form.get("name", "").strip(),
            category=request.form.get("category", "").strip(),
            brand=request.form.get("brand", "").strip(),
            model=request.form.get("model", "").strip(),
            patrimony_number=request.form.get("patrimony_number", "").strip(),
            serial_number=request.form.get("serial_number", "").strip(),
            quantity=int(request.form.get("quantity", 1) or 1),
            condition_status=request.form.get("condition_status", "").strip(),
            location=request.form.get("location", "").strip(),
            responsible=request.form.get("responsible", "").strip(),
            acquisition_date=datetime.strptime(request.form.get("acquisition_date", ""), "%Y-%m-%d").date() if request.form.get("acquisition_date") else None,
            observations=request.form.get("observations", "").strip(),
            sector_id=sector.id,
        )

        if not asset.name or not asset.category:
            flash("Nome e categoria do patrimônio são obrigatórios.", "error")
            return redirect(url_for("patrimonio"))

        db.session.add(asset)
        db.session.commit()
        flash("Patrimônio cadastrado com sucesso.", "success")
        return redirect(url_for("patrimonio", sector_id=sector.id))

    @app.route("/patrimonio/<int:asset_id>/edit")
    @role_required('admin', 'tecnico')
    def edit_asset(asset_id):
        asset = Asset.query.get_or_404(asset_id)
        sectors = Sector.query.order_by(Sector.name.asc()).all()
        assets = Asset.query.order_by(Asset.name.asc()).all()
        return render_template(
            "patrimonio.html",
            assets=assets,
            sectors=sectors,
            selected_sector_id=asset.sector_id,
            search_query="",
            editing_asset=asset,
            total=len(assets),
            page=1,
            total_pages=1,
        )

    @app.route("/patrimonio/<int:asset_id>/update", methods=["POST"])
    @role_required('admin', 'tecnico')
    def update_asset(asset_id):
        asset = Asset.query.get_or_404(asset_id)
        asset.name = request.form.get("name", "").strip()
        asset.category = request.form.get("category", "").strip()
        asset.brand = request.form.get("brand", "").strip()
        asset.model = request.form.get("model", "").strip()
        asset.patrimony_number = request.form.get("patrimony_number", "").strip()
        asset.serial_number = request.form.get("serial_number", "").strip()
        asset.quantity = int(request.form.get("quantity", 1) or 1)
        asset.condition_status = request.form.get("condition_status", "").strip()
        asset.location = request.form.get("location", "").strip()
        asset.responsible = request.form.get("responsible", "").strip()
        asset.acquisition_date = datetime.strptime(request.form.get("acquisition_date", ""), "%Y-%m-%d").date() if request.form.get("acquisition_date") else None
        asset.observations = request.form.get("observations", "").strip()

        new_sector = Sector.query.get(request.form.get("sector_id", type=int))
        if new_sector:
            if asset.sector_id != new_sector.id:
                movement = AssetMovement(
                    asset_id=asset.id,
                    from_sector_id=asset.sector_id,
                    to_sector_id=new_sector.id,
                    movement_type="Transferência",
                    notes="Transferido via edição",
                )
                db.session.add(movement)
            asset.sector_id = new_sector.id

        db.session.commit()
        flash("Patrimônio atualizado com sucesso.", "success")
        return redirect(url_for("patrimonio", sector_id=asset.sector_id))

    @app.route("/patrimonio/<int:asset_id>/delete", methods=["POST"])
    @role_required('admin')
    def delete_asset(asset_id):
        asset = Asset.query.get_or_404(asset_id)
        db.session.delete(asset)
        db.session.commit()
        flash("Patrimônio excluído com sucesso.", "success")
        return redirect(url_for("patrimonio"))

    @app.route("/patrimonio/<int:asset_id>/movements")
    @login_required
    def asset_movements(asset_id):
        asset = Asset.query.get_or_404(asset_id)
        movements = AssetMovement.query.filter_by(asset_id=asset.id).order_by(AssetMovement.moved_at.desc()).all()
        return render_template("asset_movements.html", asset=asset, movements=movements)

    @app.route("/patrimonio/dashboard")
    @login_required
    def patrimonio_dashboard():
        assets = Asset.query.all()
        sector_counts = {}
        for asset in assets:
            sector_name = asset.sector.name if asset.sector else "Sem setor"
            sector_counts[sector_name] = sector_counts.get(sector_name, 0) + 1

        category_counts = {}
        for asset in assets:
            category_counts[asset.category] = category_counts.get(asset.category, 0) + 1

        brand_counts = {}
        for asset in assets:
            brand_counts[asset.brand or "Sem marca"] = brand_counts.get(asset.brand or "Sem marca", 0) + 1

        condition_counts = {}
        for asset in assets:
            condition_counts[asset.condition_status or "Não informado"] = condition_counts.get(asset.condition_status or "Não informado", 0) + 1

        count_by_type = {
            "Computadores": sum(1 for a in assets if "computador" in (a.name + a.category + a.model).lower()),
            "Monitores": sum(1 for a in assets if "monitor" in (a.name + a.category + a.model).lower()),
            "Impressoras": sum(1 for a in assets if "impressora" in (a.name + a.category + a.model).lower()),
            "Notebooks": sum(1 for a in assets if "notebook" in (a.name + a.category + a.model).lower()),
        }

        return render_template(
            "patrimonio_dashboard.html",
            total_assets=len(assets),
            sector_counts=sector_counts,
            category_counts=category_counts,
            brand_counts=brand_counts,
            condition_counts=condition_counts,
            count_by_type=count_by_type,
        )

    @app.route("/tickets", methods=["GET"])
    @login_required
    def tickets():
        search_query = request.args.get("q", "").strip()
        status_filter = request.args.get("status", "")
        priority_filter = request.args.get("priority", "")
        setor_filter = request.args.get("setor", "")
        page = request.args.get("page", 1, type=int)

        query = Ticket.query

        if search_query:
            term = f"%{search_query}%"
            query = query.filter(
                or_(
                    Ticket.title.like(term),
                    Ticket.description.like(term),
                    Ticket.setor.like(term),
                    Ticket.usuario_solicitante.like(term),
                )
            )
        if status_filter:
            query = query.filter(Ticket.status == status_filter)
        if priority_filter:
            query = query.filter(Ticket.priority == priority_filter)
        if setor_filter:
            query = query.filter(Ticket.setor == setor_filter)

        query = query.order_by(Ticket.created_at.desc())
        tickets_list, total, current_page, total_pages = paginate(query, page)
        available_sectors = sorted(
            {ticket.setor for ticket in Ticket.query.filter(Ticket.setor.isnot(None)).all() if ticket.setor}
        )
        assets = Asset.query.order_by(Asset.name.asc()).all()
        return render_template(
            "tickets.html",
            tickets=tickets_list,
            total=total,
            page=current_page,
            total_pages=total_pages,
            editing_ticket=None,
            selected_status=status_filter,
            selected_priority=priority_filter,
            selected_setor=setor_filter,
            search_query=search_query,
            available_sectors=available_sectors,
            assets=assets,
        )

    @app.route("/tickets", methods=["POST"])
    @role_required('admin', 'tecnico')
    def create_ticket():
        ticket = Ticket(
            title=request.form.get("title", "").strip(),
            description=request.form.get("description", "").strip(),
            category=request.form.get("category", "").strip(),
            priority=request.form.get("priority", "").strip(),
            status=request.form.get("status", "Aberto").strip(),
            setor=request.form.get("setor", "").strip(),
            usuario_solicitante=request.form.get("usuario_solicitante", "").strip(),
            asset_id=request.form.get("asset_id", type=int),
        )
        if not ticket.title or not ticket.description or not ticket.setor or not ticket.usuario_solicitante:
            flash("Título, descrição, setor e usuário solicitante são obrigatórios.", "error")
            return redirect(url_for("tickets"))

        db.session.add(ticket)
        db.session.flush()

        # Auto-log: criação do chamado
        log_ticket_update(
            ticket_id=ticket.id,
            action="created",
            user_id=session.get("user_id"),
            new_value=ticket.title,
        )

        db.session.commit()
        flash("Chamado cadastrado com sucesso.", "success")
        return redirect(url_for("tickets"))

    @app.route("/tickets/<int:ticket_id>")
    @login_required
    def ticket_detail(ticket_id):
        ticket = Ticket.query.get_or_404(ticket_id)
        return render_template("ticket_detail.html", ticket=ticket)

    # ===== ROTAS DE ANEXOS DE CHAMADOS =====
    @app.route("/tickets/<int:ticket_id>/upload", methods=["POST"])
    @role_required('admin', 'tecnico')
    def upload_ticket_attachment(ticket_id):
        ticket = Ticket.query.get_or_404(ticket_id)
        file = request.files.get("file")

        if not file or not file.filename:
            flash("Nenhum arquivo selecionado.", "danger")
            return redirect(url_for("ticket_detail", ticket_id=ticket.id))

        if not allowed_file(file.filename, ALLOWED_EXTENSIONS_TICKETS):
            flash("Tipo de arquivo não permitido. Use: PNG, JPG, PDF, DOC, XLS, ZIP, TXT, CSV.", "danger")
            return redirect(url_for("ticket_detail", ticket_id=ticket.id))

        ext = file.filename.rsplit(".", 1)[1].lower()
        filename = f"ticket_{ticket_id}_{datetime.utcnow().strftime('%Y%m%d%H%M%S')}_{os.urandom(4).hex()}.{ext}"
        save_path = os.path.join(app.root_path, "static", "uploads", "tickets", filename)
        file.save(save_path)

        attachment = TicketAttachment(
            ticket_id=ticket.id,
            filename=filename,
            original_name=file.filename,
            file_size=os.path.getsize(save_path),
            mime_type=file.content_type,
        )
        db.session.add(attachment)
        db.session.flush()

        # Auto-log: anexo adicionado
        log_ticket_update(
            ticket_id=ticket.id,
            action="attachment",
            user_id=session.get("user_id"),
            new_value=file.filename,
        )

        db.session.commit()

        flash(f"Arquivo '{file.filename}' anexado com sucesso.", "success")
        return redirect(url_for("ticket_detail", ticket_id=ticket.id))

    @app.route("/tickets/<int:ticket_id>/attachments/<int:att_id>/delete", methods=["POST"])
    @role_required('admin')
    def delete_ticket_attachment(ticket_id, att_id):
        attachment = TicketAttachment.query.get_or_404(att_id)
        if attachment.ticket_id != ticket_id:
            flash("Anexo não pertence a este chamado.", "danger")
            return redirect(url_for("ticket_detail", ticket_id=ticket_id))

        file_path = os.path.join(app.root_path, "static", "uploads", "tickets", attachment.filename)
        if os.path.exists(file_path):
            os.remove(file_path)

        db.session.delete(attachment)
        db.session.commit()
        flash(f"Arquivo '{attachment.original_name}' removido.", "success")
        return redirect(url_for("ticket_detail", ticket_id=ticket_id))

    @app.route("/tickets/<int:ticket_id>/edit")
    @role_required('admin', 'tecnico')
    def edit_ticket(ticket_id):
        ticket = Ticket.query.get_or_404(ticket_id)
        tickets_list = Ticket.query.order_by(Ticket.created_at.desc()).all()
        available_sectors = sorted(
            {item.setor for item in Ticket.query.filter(Ticket.setor.isnot(None)).all() if item.setor}
        )
        assets = Asset.query.order_by(Asset.name.asc()).all()
        return render_template(
            "tickets.html",
            tickets=tickets_list,
            editing_ticket=ticket,
            total=len(tickets_list),
            page=1,
            total_pages=1,
            selected_status="",
            selected_priority="",
            selected_setor="",
            search_query="",
            available_sectors=available_sectors,
            assets=assets,
        )

    @app.route("/tickets/<int:ticket_id>/update", methods=["POST"])
    @role_required('admin', 'tecnico')
    def update_ticket(ticket_id):
        ticket = Ticket.query.get_or_404(ticket_id)
        user_id = session.get("user_id")

        # Mapeamento de campos para logging
        field_labels = {
            "title": "Título",
            "description": "Descrição",
            "category": "Categoria",
            "priority": "Prioridade",
            "status": "Status",
            "setor": "Setor",
            "usuario_solicitante": "Solicitante",
            "asset_id": "Patrimônio",
            "closing_date": "Data de fechamento",
        }

        # Coletar alterações antes de aplicar
        changes = []
        field_mapping = {
            "title": ("title", str),
            "description": ("description", str),
            "category": ("category", str),
            "priority": ("priority", str),
            "status": ("status", str),
            "setor": ("setor", str),
            "usuario_solicitante": ("usuario_solicitante", str),
        }

        for form_field, (model_attr, cast_fn) in field_mapping.items():
            old_val = getattr(ticket, model_attr)
            new_val = cast_fn(request.form.get(form_field, "").strip())
            if str(old_val or "") != str(new_val or ""):
                changes.append((field_labels.get(form_field, form_field), old_val, new_val))
            setattr(ticket, model_attr, new_val)

        # Asset ID
        old_asset_id = ticket.asset_id
        new_asset_id = request.form.get("asset_id", type=int)
        if old_asset_id != new_asset_id:
            old_asset_name = Asset.query.get(old_asset_id).name if old_asset_id else "Nenhum"
            new_asset_name = Asset.query.get(new_asset_id).name if new_asset_id else "Nenhum"
            changes.append(("Patrimônio", old_asset_name, new_asset_name))
        ticket.asset_id = new_asset_id

        # Closing date
        closing_date_value = request.form.get("closing_date", "").strip()
        old_closing = ticket.closing_date.strftime("%Y-%m-%d") if ticket.closing_date else ""
        if closing_date_value:
            ticket.closing_date = datetime.strptime(closing_date_value, "%Y-%m-%d")
        else:
            ticket.closing_date = None
        new_closing = ticket.closing_date.strftime("%Y-%m-%d") if ticket.closing_date else ""
        if old_closing != new_closing:
            changes.append(("Data de fechamento", old_closing or "—", new_closing or "—"))

        # Log each change
        for field_name, old_val, new_val in changes:
            log_ticket_update(
                ticket_id=ticket.id,
                action="status_change" if field_name == "Status" else "field_change",
                user_id=user_id,
                field_name=field_name,
                old_value=old_val,
                new_value=new_val,
            )

        db.session.commit()
        flash("Chamado atualizado com sucesso.", "success")
        return redirect(url_for("tickets"))

    @app.route("/tickets/<int:ticket_id>/delete", methods=["POST"])
    @role_required('admin')
    def delete_ticket(ticket_id):
        ticket = Ticket.query.get_or_404(ticket_id)
        # Remove arquivos de anexo do disco
        for att in ticket.attachments:
            file_path = os.path.join(app.root_path, "static", "uploads", "tickets", att.filename)
            if os.path.exists(file_path):
                os.remove(file_path)
        db.session.delete(ticket)
        db.session.commit()
        flash("Chamado excluído com sucesso.", "success")
        return redirect(url_for("tickets"))

    # ===== HISTÓRICO / COMENTÁRIOS =====
    @app.route("/tickets/<int:ticket_id>/comment", methods=["POST"])
    @role_required('admin', 'tecnico')
    def add_ticket_comment(ticket_id):
        """Adiciona um comentário ao chamado."""
        ticket = Ticket.query.get_or_404(ticket_id)
        comment_text = request.form.get("comment", "").strip()

        if not comment_text:
            flash("O comentário não pode estar vazio.", "danger")
            return redirect(url_for("ticket_detail", ticket_id=ticket.id))

        log_ticket_update(
            ticket_id=ticket.id,
            action="comment",
            user_id=session.get("user_id"),
            comment=comment_text,
        )
        db.session.commit()
        flash("Comentário adicionado com sucesso.", "success")
        return redirect(url_for("ticket_detail", ticket_id=ticket.id))


    # ===== KANBAN =====
    @app.route("/tickets/kanban")
    @login_required
    def kanban():
        """Exibe o quadro Kanban de chamados."""
        return render_template("kanban.html")

    @app.route("/api/tickets/kanban")
    @login_required
    def api_tickets_kanban():
        """Retorna os chamados em JSON para o Kanban."""
        tickets = Ticket.query.order_by(Ticket.created_at.desc()).all()
        data = []
        for t in tickets:
            data.append({
                "id": t.id,
                "title": t.title,
                "description": t.description[:100] + "..." if len(t.description) > 100 else t.description,
                "priority": t.priority,
                "category": t.category,
                "status": t.status,
                "setor": t.setor or "",
                "usuario_solicitante": t.usuario_solicitante or "",
                "created_at": t.created_at.strftime("%d/%m/%Y") if t.created_at else "",
                "url": url_for("ticket_detail", ticket_id=t.id),
            })
        return jsonify(data)

    @app.route("/api/tickets/<int:ticket_id>/status", methods=["POST"])
    @role_required('admin', 'tecnico')
    def api_update_ticket_status(ticket_id):
        """Atualiza o status do chamado via Kanban (drag-and-drop)."""
        ticket = Ticket.query.get_or_404(ticket_id)
        new_status = request.form.get("status", "").strip()
        valid_statuses = ["Aberto", "Em Atendimento", "Concluido", "Cancelado"]

        if new_status not in valid_statuses:
            return jsonify({"error": "Status inválido"}), 400

        old_status = ticket.status
        if old_status != new_status:
            ticket.status = new_status

            # Se for concluído, definir data de fechamento
            if new_status == "Concluido" and not ticket.closing_date:
                ticket.closing_date = datetime.utcnow()
            elif new_status != "Concluido":
                ticket.closing_date = None

            log_ticket_update(
                ticket_id=ticket.id,
                action="status_change",
                user_id=session.get("user_id"),
                old_value=old_status,
                new_value=new_status,
            )
            db.session.commit()

        return jsonify({"success": True, "new_status": new_status})


    @app.route("/stock", methods=["GET"])
    @login_required
    def stock():
        items = StockItem.query.order_by(StockItem.name.asc()).all()
        return render_template("stock.html", items=items)

    @app.route("/stock", methods=["POST"])
    @role_required('admin', 'tecnico')
    def create_stock_item():
        item = StockItem(
            name=request.form.get("name", "").strip(),
            category=request.form.get("category", "").strip(),
            quantity_total=int(request.form.get("quantity_total", 0) or 0),
            quantity_available=int(request.form.get("quantity_total", 0) or 0),
            observations=request.form.get("observations", "").strip(),
        )

        if not item.name or not item.category:
            flash("Nome e categoria são obrigatórios.", "error")
            return redirect(url_for("stock"))

        db.session.add(item)
        db.session.commit()
        flash("Item de estoque cadastrado com sucesso.", "success")
        return redirect(url_for("stock"))

    @app.route("/stock/adjust", methods=["POST"])
    @role_required('admin', 'tecnico')
    def adjust_stock_by_form():
        item_id = request.form.get("item_id")
        if not item_id:
            flash("Selecione um item para registrar a movimentação.", "error")
            return redirect(url_for("stock"))

        item = StockItem.query.get_or_404(int(item_id))
        action = request.form.get("action")
        quantity = int(request.form.get("quantity", 1) or 1)

        if action == "entrada":
            item.quantity_total += quantity
            item.quantity_available += quantity
        elif action == "saida":
            if quantity > item.quantity_available:
                flash("Quantidade indisponível para saída.", "error")
                return redirect(url_for("stock"))
            item.quantity_total -= quantity
            item.quantity_available -= quantity

        db.session.commit()
        flash("Movimentação registrada com sucesso.", "success")
        return redirect(url_for("stock"))

    @app.route("/stock/<int:item_id>/adjust", methods=["POST"])
    @role_required('admin', 'tecnico')
    def adjust_stock(item_id):
        item = StockItem.query.get_or_404(item_id)
        action = request.form.get("action")
        quantity = int(request.form.get("quantity", 1) or 1)

        if action == "entrada":
            item.quantity_total += quantity
            item.quantity_available += quantity
        elif action == "saida":
            if quantity > item.quantity_available:
                flash("Quantidade indisponível para saída.", "error")
                return redirect(url_for("stock"))
            item.quantity_total -= quantity
            item.quantity_available -= quantity

        db.session.commit()
        flash("Movimentação registrada com sucesso.", "success")
        return redirect(url_for("stock"))

    @app.route("/stock/<int:item_id>/delete", methods=["POST"])
    @role_required('admin')
    def delete_stock_item(item_id):
        item = StockItem.query.get_or_404(item_id)
        db.session.delete(item)
        db.session.commit()
        flash(f"'{item.name}' removido do estoque.", "success")
        return redirect(url_for("stock"))

    @app.route("/purchases", methods=["GET"])
    @login_required
    def purchases():
        requests = PurchaseRequest.query.order_by(PurchaseRequest.id.desc()).all()
        return render_template("purchases.html", requests=requests)

    @app.route("/purchases", methods=["POST"])
    @role_required('admin', 'tecnico')
    def create_purchase_request():
        request_item = PurchaseRequest(
            item=request.form.get("item", "").strip(),
            quantity_needed=int(request.form.get("quantity_needed", 1) or 1),
            urgency=request.form.get("urgency", "Média").strip(),
            status=request.form.get("status", "Pendente").strip(),
        )
        if not request_item.item:
            flash("Item é obrigatório.", "error")
            return redirect(url_for("purchases"))

        db.session.add(request_item)
        db.session.commit()
        flash("Solicitação de compra cadastrada com sucesso.", "success")
        return redirect(url_for("purchases"))

    @app.route("/purchases/<int:request_id>/update", methods=["POST"])
    @role_required('admin', 'tecnico')
    def update_purchase_request(request_id):
        purchase_request = PurchaseRequest.query.get_or_404(request_id)
        purchase_request.status = request.form.get("status", "Pendente").strip()
        db.session.commit()
        flash("Status atualizado com sucesso.", "success")
        return redirect(url_for("purchases"))

    # ===== MANUTENÇÃO =====
    @app.route("/maintenance")
    @login_required
    def maintenance():
        search_query = request.args.get("q", "").strip()
        type_filter = request.args.get("type", "")
        status_filter = request.args.get("status", "")
        asset_filter = request.args.get("asset_id", "", type=int)

        query = Maintenance.query

        if search_query:
            term = f"%{search_query}%"
            query = query.join(Maintenance.asset).filter(
                or_(
                    Maintenance.description.like(term),
                    Maintenance.technician.like(term),
                    Maintenance.parts_used.like(term),
                    Asset.name.like(term),
                    Asset.patrimony_number.like(term),
                )
            )
        if type_filter:
            query = query.filter(Maintenance.maintenance_type == type_filter)
        if status_filter:
            query = query.filter(Maintenance.status == status_filter)
        if asset_filter:
            query = query.filter(Maintenance.asset_id == asset_filter)

        query = query.order_by(Maintenance.maintenance_date.desc().nullslast(), Maintenance.created_at.desc())
        records = query.all()
        assets = Asset.query.order_by(Asset.name.asc()).all()
        return render_template(
            "maintenance.html",
            records=records,
            search_query=search_query,
            selected_type=type_filter,
            selected_status=status_filter,
            selected_asset_id=asset_filter or "",
            assets=assets,
            editing_record=None,
        )

    @app.route("/maintenance", methods=["POST"])
    @role_required('admin', 'tecnico')
    def create_maintenance():
        maint = Maintenance(
            asset_id=request.form.get("asset_id", type=int),
            maintenance_type=request.form.get("maintenance_type", "").strip(),
            description=request.form.get("description", "").strip(),
            parts_used=request.form.get("parts_used", "").strip(),
            cost=request.form.get("cost", type=float) or None,
            technician=request.form.get("technician", "").strip(),
            status=request.form.get("status", "Agendada").strip(),
            maintenance_date=datetime.strptime(request.form.get("maintenance_date", ""), "%Y-%m-%d") if request.form.get("maintenance_date") else None,
            next_maintenance_date=datetime.strptime(request.form.get("next_maintenance_date", ""), "%Y-%m-%d") if request.form.get("next_maintenance_date") else None,
            notes=request.form.get("notes", "").strip(),
        )

        if not maint.asset_id or not maint.description:
            flash("Patrimônio e descrição são obrigatórios.", "error")
            return redirect(url_for("maintenance"))

        db.session.add(maint)
        db.session.commit()
        flash("Manutenção registrada com sucesso.", "success")
        return redirect(url_for("maintenance"))

    @app.route("/maintenance/<int:maint_id>/edit")
    @role_required('admin', 'tecnico')
    def edit_maintenance(maint_id):
        record = Maintenance.query.get_or_404(maint_id)
        records = Maintenance.query.order_by(Maintenance.maintenance_date.desc().nullslast(), Maintenance.created_at.desc()).all()
        assets = Asset.query.order_by(Asset.name.asc()).all()
        return render_template(
            "maintenance.html",
            records=records,
            editing_record=record,
            search_query="",
            selected_type="",
            selected_status="",
            selected_asset_id="",
            assets=assets,
        )

    @app.route("/maintenance/<int:maint_id>/update", methods=["POST"])
    @role_required('admin', 'tecnico')
    def update_maintenance(maint_id):
        maint = Maintenance.query.get_or_404(maint_id)
        maint.asset_id = request.form.get("asset_id", type=int)
        maint.maintenance_type = request.form.get("maintenance_type", "").strip()
        maint.description = request.form.get("description", "").strip()
        maint.parts_used = request.form.get("parts_used", "").strip()
        maint.cost = request.form.get("cost", type=float) or None
        maint.technician = request.form.get("technician", "").strip()
        maint.status = request.form.get("status", "Agendada").strip()
        maint.maintenance_date = datetime.strptime(request.form.get("maintenance_date", ""), "%Y-%m-%d") if request.form.get("maintenance_date") else None
        maint.next_maintenance_date = datetime.strptime(request.form.get("next_maintenance_date", ""), "%Y-%m-%d") if request.form.get("next_maintenance_date") else None
        maint.notes = request.form.get("notes", "").strip()
        db.session.commit()
        flash("Manutenção atualizada com sucesso.", "success")
        return redirect(url_for("maintenance"))

    @app.route("/maintenance/<int:maint_id>/delete", methods=["POST"])
    @role_required('admin')
    def delete_maintenance(maint_id):
        maint = Maintenance.query.get_or_404(maint_id)
        db.session.delete(maint)
        db.session.commit()
        flash("Manutenção excluída com sucesso.", "success")
        return redirect(url_for("maintenance"))


    # ===== PERFIL DO USUÁRIO =====
    @app.route("/profile", methods=["GET", "POST"])
    @login_required
    def profile():
        """Página de perfil do usuário logado."""
        user = User.query.get(session["user_id"])

        if request.method == "POST":
            action = request.form.get("action", "")

            if action == "update_profile":
                # Atualizar dados básicos
                user.full_name = request.form.get("full_name", "").strip() or None

                # Upload de avatar
                avatar_file = request.files.get("avatar")
                if avatar_file and avatar_file.filename:
                    if allowed_file(avatar_file.filename):
                        if user.avatar:
                            old_path = os.path.join(app.root_path, "static", "uploads", "avatars", user.avatar)
                            if os.path.exists(old_path):
                                os.remove(old_path)
                        ext = avatar_file.filename.rsplit(".", 1)[1].lower()
                        filename = f"user_{user.username}_{datetime.utcnow().strftime('%Y%m%d%H%M%S')}.{ext}"
                        save_path = os.path.join(app.root_path, "static", "uploads", "avatars", filename)
                        avatar_file.save(save_path)
                        user.avatar = filename
                    else:
                        flash("Formato de arquivo não permitido. Use PNG, JPG, GIF ou WebP.", "danger")
                        return redirect(url_for("profile"))

                db.session.commit()
                flash("Perfil atualizado com sucesso!", "success")
                return redirect(url_for("profile"))

            elif action == "change_password":
                current_password = request.form.get("current_password", "")
                new_password = request.form.get("new_password", "")
                confirm_password = request.form.get("confirm_password", "")

                if not user.check_password(current_password):
                    flash("Senha atual incorreta.", "danger")
                    return redirect(url_for("profile"))

                if len(new_password) < 6:
                    flash("A nova senha deve ter no mínimo 6 caracteres.", "danger")
                    return redirect(url_for("profile"))

                if new_password != confirm_password:
                    flash("As senhas não conferem.", "danger")
                    return redirect(url_for("profile"))

                user.set_password(new_password)
                db.session.commit()
                flash("Senha alterada com sucesso!", "success")
                return redirect(url_for("profile"))

        return render_template("profile.html", user=user)


    # ===== NOTIFICAÇÕES =====
    @app.route("/api/notifications")
    @login_required
    def api_notifications():
        """Retorna notificações (atividades recentes de chamados)."""
        user = User.query.get(session["user_id"])
        last_read = user.last_notification_read or datetime.utcnow() - timedelta(days=30)

        # Últimas 20 atividades em chamados
        updates = (
            TicketUpdate.query
            .order_by(TicketUpdate.created_at.desc())
            .limit(20)
            .all()
        )

        notifications = []
        unread_count = 0
        for up in updates:
            # Pular atividades do próprio usuário
            if up.user_id == user.id:
                continue

            is_unread = up.created_at > last_read
            if is_unread:
                unread_count += 1

            notifications.append({
                "id": up.id,
                "ticket_id": up.ticket_id,
                "ticket_title": getattr(up.ticket, 'title', 'Chamado removido') if up.ticket else "Chamado",
                "description": up.description,
                "user_name": up.user.full_name or up.user.username if up.user else "Sistema",
                "action": up.action,
                "created_at": up.created_at.strftime("%d/%m/%Y %H:%M") if up.created_at else "",
                "is_unread": is_unread,
                "url": url_for("ticket_detail", ticket_id=up.ticket_id),
            })

        return jsonify({
            "notifications": notifications[:15],
            "unread_count": unread_count,
        })

    @app.route("/api/notifications/read", methods=["POST"])
    @login_required
    def api_notifications_read():
        """Marca notificações como lidas."""
        user = User.query.get(session["user_id"])
        user.last_notification_read = datetime.utcnow()
        db.session.commit()
        return jsonify({"success": True})


    return app


app = create_app()


if __name__ == "__main__":
    app.run(debug=True, host="0.0.0.0", port=5000)
