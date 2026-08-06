# Sistema Local de Gestão de TI

Aplicação Flask com SQLite para gerenciar:
- chamados de TI
- estoque de equipamentos
- lista de compras

## Estrutura do projeto

```text
ti_management_system/
├── app.py
├── models.py
├── requirements.txt
├── ti_management.db
└── templates/
    ├── base.html
    ├── index.html
    ├── tickets.html
    ├── stock.html
    └── purchases.html
```

## Como abrir no VS Code

1. Abra o VS Code.
2. Selecione a pasta `ti_management_system` como pasta do workspace.
3. Abra o terminal integrado.

## Instalar dependências

```powershell
cd C:\Users\User\ti_management_system
python -m pip install -r requirements.txt
```

## Rodar a aplicação

```powershell
cd C:\Users\User\ti_management_system
python app.py
```

Depois acesse:
- http://127.0.0.1:5000/

## Funcionalidades

- Cadastro e edição de chamados de TI
- Filtros por status e prioridade
- Cadastro e movimentação de estoque
- Cadastro e acompanhamento de compras
