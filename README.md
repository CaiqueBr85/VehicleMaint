# VehicleMaint

VehicleMaint é uma aplicação web para gerir veículos, registar manutenção, controlar abastecimentos e acompanhar o estado geral da frota.


## Demonstração Online

A aplicação está disponível para experimentar através do seguinte link:

🌐 **[VehicleMaint – Aceder à aplicação](https://vehiclemaint.pythonanywhere.com/)**

[![Website](https://img.shields.io/website?url=https%3A%2F%2Fvehiclemaint.pythonanywhere.com%2F&label=Website)](https://vehiclemaint.pythonanywhere.com/)

## Funcionalidades
- Registo e gestão de utilizadores.
- Adição e edição de veículos.
- Planos de manutenção com alertas por km e por data.
- Registo de manutenções, abastecimentos e odómetros.
- Dashboard com estado dos veículos e prioridades.
- Chat de apoio com IA para dúvidas de manutenção.
- Área de administração.

## Requisitos
- Python 3.11 ou superior.
- Flask.
- Base de dados configurada.

## Criar o venv
No terminal, dentro da pasta do projeto, executa:
```bash
python -m venv venv
```
Depois ativa o ambiente virtual:
- Windows:
```bash
venv\\Scripts\\activate
```
- Linux/macOS:
```bash
source venv/bin/activate
```

## Instalação
```bash
pip install -r requirements.txt
```

## Configurar as migrações
Se aparecer o erro:
```text
Error: Path doesn't exist: migrations. Please use the 'init' command to create a new scripts folder.
```
cria primeiro a pasta de migrações com:
```bash
flask db init
```
Depois gera e aplica as migrações:
```bash
flask db migrate -m "initial"
flask db upgrade
```

## Configuração
Define as variáveis necessárias no ambiente, como:
- `SECRET_KEY`
- `JWT_SECRET_KEY`
- credenciais de email, se o fluxo de recuperação de password estiver ativo
- chaves de APIs externas usadas no chat ou noutras integrações

## Executar a aplicação
```bash
python run.py
```

## Expor a aplicação com ngrok
Se estiveres a testar localmente e precisares de um URL público, abre outro terminal e executa:
```bash
ngrok.exe http 5000
```

## Expor a aplicação com ngrok
Se o ngrok der erro de autenticação, faz primeiro login e adiciona o authtoken:
```bash
ngrok config add-authtoken <TEU_AUTHTOKEN>
```
Depois volta a iniciar o túnel:
```bash
ngrok.exe http 5000
```
Se ainda não tiveres conta, cria uma em:
https://dashboard.ngrok.com/signup

## Estrutura geral
- `app/` — código principal da aplicação.
- `models/` — modelos da base de dados.
- `templates/` — páginas HTML.
- `static/` — ficheiros CSS, JS e imagens.

## Notas
A aplicação usa autenticação por JWT em cookie e inclui fluxos de recuperação de palavra-passe, gestão de veículos e manutenção, além de funcionalidades de apoio por IA.
