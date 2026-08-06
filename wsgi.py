# -*- coding: utf-8 -*-
"""
Arquivo WSGI para PythonAnywhere.
Ajuste o caminho abaixo para a pasta onde o projeto foi clonado no servidor.
Exemplo: /home/AmosTec/ti-rigoni
"""
import sys
import os

PROJECT_PATH = '/home/AmosTec/ti-rigoni'
if PROJECT_PATH not in sys.path:
    sys.path.insert(0, PROJECT_PATH)

os.chdir(PROJECT_PATH)

from app import app as application  # noqa: E402
