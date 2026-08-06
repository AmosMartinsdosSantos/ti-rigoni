# -*- coding: utf-8 -*-
"""Adiciona patrimonios faltantes ao banco do sistema (executar na pasta do projeto).

Como usar no PythonAnywhere (Bash console, dentro da pasta do projeto):
    python adicionar_patrimonios_faltantes.py

O script:
- Faz backup do banco antes de qualquer alteracao (ti_management.db.backup_<data>)
- Renomeia todos os 'CPU' para 'Computador' (nome e categoria)
- Cria o setor 'Financeiro' se nao existir
- Adiciona somente os itens que ainda nao existem (por numero de patrimonio)
- Nao apaga nem altera nada que ja existe
"""
import os
import shutil
from datetime import datetime

from app import app
from models import db, Asset, Sector

ITEMS = [('61', 'Notebook', 'Assus Vivobook i3-n305 / 4 RAM / SSD 240 GB', 'Condomínio', 'Sara', 'em uso', None),
    ('62', 'Supoorte articulado 1 monitor', '', 'Condomínio', 'Sara', 'em uso', None),
    ('63', 'Monitor', "Samsung 16''", 'Condomínio', 'Sara', 'em uso', None),
    ('64', 'Calculadora', '', 'Condomínio', 'Sara', 'em uso', None),
    ('65', 'Mouse', 'Sate sem fio', 'Condomínio', 'Sara', 'Descartado', None),
    ('66', 'Mouse', 'Satelite coom fio', 'Condomínio', 'Sara', 'em uso', None),
    ('67', 'Impressora', 'HP', 'Condomínio', 'Mannu/Sara', 'em uso', None),
    ('68', 'Monitor', "Enterprise 20''", 'Condomínio', 'Mannu', 'em uso', None),
    ('69', 'Monitor', "Office 20''", 'Condomínio', 'Mannu', 'em uso', None),
    ('70', 'Telefone', 'Intelbras', 'Condomínio', 'Mannu/Sara', 'em uso', None),
    ('71', 'Computador', 'i5-3570 / 8 RAM / SSD 240 GB', 'Condomínio', 'Mannu', 'em uso', None),
    ('73', 'Teclado', 'Mtek com fio', 'Condomínio', 'Mannu', 'em uso', None),
    ('74', 'Mouse', 'Logiteck sem fio', 'Condomínio', 'Mannu', 'em uso', None),
    ('75', 'Celular', 'Redmi', 'Condomínio', 'Nicole', 'em uso', None),
    ('77', 'Monitor', "Philips 22''", 'Condomínio', 'Nicole', 'em uso', None),
    ('78', 'Caixa de som', 'Ecopower', 'Condomínio', 'Nicole', '', None),
    ('79', 'Calculadora', '', 'Condomínio', 'Nicole', 'em uso', None),
    ('80', 'Projetor', 'Epson (cabos, controle e bolsa)', 'Condomínio', 'Nicole', '', None),
    ('81', 'Tripé Pequeno', '', 'Condomínio', 'Nicole', '', None),
    ('82', 'Kit Microfone', 'Devox sem fio (2 mic, repetidor, cabos e carregador)', 'Condomínio', 'Nicole', '', None),
    ('83', 'Kit Microfone', 'Lyco sem fio (2 mic, repetidor, cabos e carregador)', 'Condomínio', 'Nicole', '', None),
    ('84', 'Mouse', 'Movitec sem fio', 'Condomínio', 'Nicole', 'em uso', None),
    ('85', 'Teclado', 'Microsoft sem fio', 'Condomínio', 'Nicole', 'em uso', None),
    ('86', 'Telefone', 'Intelbras', 'Condomínio', 'Nicole', 'em uso', None),
    ('87', 'Envelopadora', '', 'Condomínio', 'Nicole', 'em uso', None),
    ('89', 'Monitor', "LG 19''", 'Condomínio', 'Nicole', 'em uso', None),
    ('93', 'Suporte articuldao 1 monitor', '', 'Condomínio', 'Nicole', 'em uso', None),
    ('94', 'Teclado', 'Sate sem fio', 'Condomínio', 'Sara', 'em uso', None),
    ('151', 'Celular', 'Poco', 'Condomínio', 'Mannu/Sara', 'em uso', None),
    ('152', 'Mouse', 'Multilesar sem fio', 'Condomínio', 'Nicole', '', None),
    ('276', 'Base', 'Base Notebook sem cooler', 'TI', 'Amós', '', None),
    ('291', 'web can', 'logi', 'Patriki', '', '', None),
    (None, 'Mochila com cabos', '', 'Condomínio', 'Nicole', '', None),
    (None, 'Tripé grande', '', 'Condomínio', 'Nicole', '', None),
    (None, 'Microfone sem fioo', '', 'Condomínio', 'Nicole', '', None),
    (None, 'Teclado', 'Sate com fio', 'Tributário', 'Carlos', 'em uso', None),
    (None, 'Fone de ouvido', 'Logi', 'Tributário', 'Larissa', 'em uso', None),
    (None, 'Monitor', 'AOC 20"', 'Financeiro', 'Fabricia', 'em uso', None),
    (None, 'Notebook', 'Asus Vivobook AMD Ryzen 5 / 8 Ram / 512 ssd', 'Financeiro', 'Fabricia', 'em uso', None),
    (None, 'mouse', 'Sate sem fio', 'Financeiro', 'Fabricia', 'em uso', None),
    (None, 'teclado', '', 'Financeiro', 'Fabricia', 'em uso', None),
    (None, 'Ramal', 'Intelbras', 'Financeiro', 'Fabricia', 'em uso', None),
    (None, 'Impressora', 'HP', 'Financeiro', 'Fabricia', 'em uso', None),
    (None, 'Suporte monitor', '', 'Financeiro', 'Fabricia', 'em uso', None)]


def split_brand_model(bm):
    bm = (bm or "").strip()
    if not bm:
        return "", ""
    parts = [p.strip() for p in bm.split("/") if p.strip()]
    if len(parts) >= 2:
        return parts[0], parts[1]
    return bm, ""


def get_sector(name):
    sector = Sector.query.filter_by(name=name).first()
    if not sector:
        sector = Sector(name=name)
        db.session.add(sector)
        db.session.flush()
    return sector


def main():
    with app.app_context():
        # Backup do banco
        uri = app.config["SQLALCHEMY_DATABASE_URI"] or ""
        if uri.startswith("sqlite:///"):
            db_path = uri[len("sqlite:///"):]
            if os.path.exists(db_path):
                backup = f"{db_path}.backup_{datetime.now():%Y%m%d_%H%M%S}"
                shutil.copy2(db_path, backup)
                print("Backup do banco criado:", backup)

        # ---- Passo 1: renomear CPU -> Computador (dados ja existentes) ----
        renamed_names = Asset.query.filter_by(name="CPU").update({"name": "Computador"})
        renamed_cats = Asset.query.filter_by(category="CPU").update({"category": "Computador"})
        print("Nomes 'CPU' renomeados para 'Computador':", renamed_names)
        print("Categorias 'CPU' renomeadas para 'Computador':", renamed_cats)
        db.session.flush()

        # ---- Passo 2: adicionar patrimonios faltantes ----
        added = skipped = 0
        for num, nome, marca_modelo, setor_nome, resp, situ, acq in ITEMS:
            sector = get_sector(setor_nome)
            brand, model = split_brand_model(marca_modelo)
            if num:
                existing = Asset.query.filter_by(patrimony_number=num).first()
            else:
                # para itens sem numero: compara nome + marca + modelo no setor
                q = Asset.query.filter_by(name=nome, sector_id=sector.id)
                if brand:
                    q = q.filter_by(brand=brand)
                if model:
                    q = q.filter_by(model=model)
                existing = q.first()
            if existing:
                skipped += 1
                continue

            asset = Asset(
                patrimony_number=num or None,
                name=nome,
                category=nome,
                brand=brand or None,
                model=model or None,
                quantity=1,
                condition_status=situ or None,
                responsible=resp or None,
                acquisition_date=acq or None,
                sector_id=sector.id,
                created_at=datetime.utcnow(),
            )
            db.session.add(asset)
            added += 1

        db.session.commit()
        print("\n=== RESUMO ===")
        print("Adicionados:", added)
        print("Pulados (ja existiam):", skipped)


if __name__ == "__main__":
    main()
