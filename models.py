from datetime import datetime
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy.orm import relationship
from werkzeug.security import check_password_hash, generate_password_hash


# Extensão do SQLAlchemy para o projeto
# O banco de dados SQLite será criado automaticamente no início da aplicação.
db = SQLAlchemy()


class Ticket(db.Model):
    """Representa um chamado de atendimento de TI."""

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(120), nullable=False)
    description = db.Column(db.Text, nullable=False)
    category = db.Column(db.String(50), nullable=False)
    priority = db.Column(db.String(20), nullable=False)
    status = db.Column(db.String(30), nullable=False)
    setor = db.Column(db.String(80), nullable=True)
    usuario_solicitante = db.Column(db.String(120), nullable=True)
    asset_id = db.Column(db.Integer, db.ForeignKey("asset.id"), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    closing_date = db.Column(db.DateTime, nullable=True)

    asset = relationship("Asset", back_populates="tickets")
    attachments = relationship("TicketAttachment", back_populates="ticket", cascade="all, delete-orphan")
    updates = relationship("TicketUpdate", back_populates="ticket", cascade="all, delete-orphan", order_by="TicketUpdate.created_at.desc()")

    def __repr__(self):
        return f"<Ticket {self.id}: {self.title}>"


class StockItem(db.Model):
    """Representa um item do estoque de equipamentos de TI."""

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    category = db.Column(db.String(50), nullable=False)
    quantity_total = db.Column(db.Integer, nullable=False, default=0)
    quantity_available = db.Column(db.Integer, nullable=False, default=0)
    observations = db.Column(db.Text, nullable=True)

    def __repr__(self):
        return f"<StockItem {self.id}: {self.name}>"


class PurchaseRequest(db.Model):
    """Representa uma necessidade de compra cadastrada."""

    id = db.Column(db.Integer, primary_key=True)
    item = db.Column(db.String(120), nullable=False)
    quantity_needed = db.Column(db.Integer, nullable=False, default=1)
    urgency = db.Column(db.String(20), nullable=False)
    status = db.Column(db.String(20), nullable=False)

    def __repr__(self):
        return f"<PurchaseRequest {self.id}: {self.item}>"


class Sector(db.Model):
    """Representa um setor da empresa."""

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), unique=True, nullable=False)

    assets = relationship("Asset", back_populates="sector")
    movements_from = relationship("AssetMovement", foreign_keys="AssetMovement.from_sector_id", back_populates="from_sector")
    movements_to = relationship("AssetMovement", foreign_keys="AssetMovement.to_sector_id", back_populates="to_sector")

    def __repr__(self):
        return f"<Sector {self.name}>"


class Asset(db.Model):
    """Representa um patrimônio cadastrado por setor."""

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(180), nullable=False)
    category = db.Column(db.String(80), nullable=False)
    brand = db.Column(db.String(100), nullable=True)
    model = db.Column(db.String(120), nullable=True)
    patrimony_number = db.Column(db.String(80), nullable=True)
    serial_number = db.Column(db.String(120), nullable=True)
    quantity = db.Column(db.Integer, nullable=False, default=1)
    condition_status = db.Column(db.String(60), nullable=True)
    location = db.Column(db.String(120), nullable=True)
    responsible = db.Column(db.String(120), nullable=True)
    acquisition_date = db.Column(db.Date, nullable=True)
    low_date = db.Column(db.Date, nullable=True)
    low_justification = db.Column(db.Text, nullable=True)
    observations = db.Column(db.Text, nullable=True)
    sector_id = db.Column(db.Integer, db.ForeignKey("sector.id"), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    sector = relationship("Sector", back_populates="assets")
    tickets = relationship("Ticket", back_populates="asset")
    movements = relationship("AssetMovement", back_populates="asset")
    maintenances = relationship("Maintenance", back_populates="asset")

    def __repr__(self):
        return f"<Asset {self.id}: {self.name}>"


class AssetMovement(db.Model):
    """Registra movimentações de patrimônios entre setores."""

    id = db.Column(db.Integer, primary_key=True)
    asset_id = db.Column(db.Integer, db.ForeignKey("asset.id"), nullable=False)
    from_sector_id = db.Column(db.Integer, db.ForeignKey("sector.id"), nullable=True)
    to_sector_id = db.Column(db.Integer, db.ForeignKey("sector.id"), nullable=True)
    movement_type = db.Column(db.String(40), nullable=False)
    notes = db.Column(db.Text, nullable=True)
    moved_at = db.Column(db.DateTime, default=datetime.utcnow)

    asset = relationship("Asset", back_populates="movements")
    from_sector = relationship("Sector", foreign_keys=[from_sector_id], back_populates="movements_from")
    to_sector = relationship("Sector", foreign_keys=[to_sector_id], back_populates="movements_to")


ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'webp'}
ALLOWED_EXTENSIONS_TICKETS = {'png', 'jpg', 'jpeg', 'gif', 'webp', 'pdf', 'doc', 'docx', 'xls', 'xlsx', 'zip', 'rar', 'txt', 'csv'}


def allowed_file(filename, extensions=None):
    if extensions is None:
        extensions = ALLOWED_EXTENSIONS
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in extensions


class Maintenance(db.Model):
    """Registra manutenções realizadas em equipamentos (patrimônios)."""

    id = db.Column(db.Integer, primary_key=True)
    asset_id = db.Column(db.Integer, db.ForeignKey("asset.id"), nullable=False)
    maintenance_type = db.Column(db.String(30), nullable=False)  # Preventiva / Corretiva
    description = db.Column(db.Text, nullable=False)
    parts_used = db.Column(db.Text, nullable=True)
    cost = db.Column(db.Float, nullable=True)
    technician = db.Column(db.String(120), nullable=True)
    status = db.Column(db.String(20), nullable=False, default='Agendada')
    maintenance_date = db.Column(db.DateTime, nullable=True)
    next_maintenance_date = db.Column(db.DateTime, nullable=True)
    notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    asset = relationship("Asset", back_populates="maintenances")

    def __repr__(self):
        return f"<Maintenance {self.id}: {self.asset.name if self.asset else 'N/A'}>"


class TicketAttachment(db.Model):
    """Representa um arquivo anexado a um chamado."""

    id = db.Column(db.Integer, primary_key=True)
    ticket_id = db.Column(db.Integer, db.ForeignKey("ticket.id"), nullable=False)
    filename = db.Column(db.String(256), nullable=False)
    original_name = db.Column(db.String(256), nullable=False)
    file_size = db.Column(db.Integer, nullable=True)
    mime_type = db.Column(db.String(100), nullable=True)
    uploaded_at = db.Column(db.DateTime, default=datetime.utcnow)

    ticket = relationship("Ticket", back_populates="attachments")

    def __repr__(self):
        return f"<TicketAttachment {self.id}: {self.original_name}>"


class TicketUpdate(db.Model):
    """Registra uma atividade/atualização em um chamado (histórico)."""

    id = db.Column(db.Integer, primary_key=True)
    ticket_id = db.Column(db.Integer, db.ForeignKey("ticket.id"), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    action = db.Column(db.String(50), nullable=False)  # created, status_change, comment, attachment, field_change
    field_name = db.Column(db.String(50), nullable=True)
    old_value = db.Column(db.String(200), nullable=True)
    new_value = db.Column(db.String(200), nullable=True)
    comment = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    ticket = relationship("Ticket", back_populates="updates")
    user = relationship("User")

    def __repr__(self):
        return f"<TicketUpdate {self.id}: {self.action} on ticket {self.ticket_id}>"

    @property
    def description(self):
        """Retorna uma descrição legível da atividade."""
        if self.action == "created":
            return "Chamado criado"
        elif self.action == "comment":
            return "Comentário adicionado"
        elif self.action == "status_change":
            return f"Status alterado: {self.old_value} → {self.new_value}"
        elif self.action == "priority_change":
            return f"Prioridade alterada: {self.old_value} → {self.new_value}"
        elif self.action == "field_change":
            campo = self.field_name or "campo"
            return f"{campo} alterado: {self.old_value} → {self.new_value}"
        elif self.action == "attachment":
            return f"Arquivo anexado: {self.new_value}"
        return self.action


class User(db.Model):
    """Representa um usuário do sistema."""

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(256), nullable=False)
    full_name = db.Column(db.String(120), nullable=True)
    avatar = db.Column(db.String(256), nullable=True)
    role = db.Column(db.String(20), nullable=False, default='visualizador')
    last_notification_read = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    @property
    def is_admin(self):
        return self.role == 'admin'

    @property
    def is_tecnico(self):
        return self.role == 'tecnico'

    @property
    def is_visualizador(self):
        return self.role == 'visualizador'

    @property
    def can_edit(self):
        return self.role in ('admin', 'tecnico')

    @property
    def can_delete(self):
        return self.role == 'admin'

    @property
    def can_manage_users(self):
        return self.role == 'admin'

    @property
    def role_display(self):
        display = {
            'admin': 'Administrador',
            'tecnico': 'Técnico',
            'visualizador': 'Visualizador',
        }
        return display.get(self.role, self.role.capitalize())

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    def __repr__(self):
        return f"<User {self.username}> ({self.role})"
