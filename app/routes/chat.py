from flask import Blueprint, render_template, request, jsonify, session, redirect, url_for
from flask_jwt_extended import jwt_required, get_jwt_identity, unset_jwt_cookies
from groq import Groq
from tavily import TavilyClient
from app.models import Vehicle, MaintenancePlan, MaintenanceRecord, FuelLog
from app.models.user import User
import os, traceback


chat_bp = Blueprint("chat", __name__)


def _redirect_to_login():
    """Redireciona para login e limpa os cookies JWT inválidos."""
    response = redirect(url_for("auth.login"))
    unset_jwt_cookies(response)
    return response


def _get_user_or_redirect():
    """Devolve o utilizador autenticado ou redireciona para login se a conta já não existir."""
    user_id = get_jwt_identity()
    if not user_id:
        return None

    user = User.query.get(int(user_id))
    if not user:
        return None
    return user


def build_system_prompt(user_id):
    """Constrói o contexto do assistente com os dados principais do utilizador para responder de forma relevante."""
    vehicles = Vehicle.query.filter_by(user_id=user_id, ativo=True).all()

    contexto_veiculos = ""
    for v in vehicles:
        km_atual = v.get_odometer_current() or 0
        daily_avg = v.get_daily_avg_km()

        contexto_veiculos += (
            f"\n- {v.marca} {v.modelo} ({v.ano}), matrícula {v.matricula or 'sem matrícula'}, "
            f"{km_atual:.0f} km atuais, combustível: {v.combustivel or 'desconhecido'}"
        )
        if daily_avg:
            contexto_veiculos += f" | média diária: {daily_avg} km/dia"

        # Planos com próxima data/km calculados
        planos = MaintenancePlan.query.filter(
            MaintenancePlan.vehicle_id == v.id,
            MaintenancePlan.nome != "Manual"
        ).all()
        for p in planos:
            status = p.get_status()
            ultimo = (
                f"{p.ultimo_km:.0f} km em {p.ultimo_data.strftime('%d/%m/%Y')}"
                if p.ultimo_km or p.ultimo_data else "sem registos"
            )
            nd, nk, _ = p.calculate_next_due()
            proximo = ""
            if nk:
                km_faltam = nk - km_atual
                proximo += f" | próximo: {nk:.0f} km (faltam {km_faltam:.0f} km)"
            if nd:
                proximo += f" | data prevista: {nd.strftime('%d/%m/%Y')}"

            contexto_veiculos += (
                f"\n    • Plano '{p.nome}': intervalo {p.intervalo_km or '—'} km / "
                f"{p.intervalo_meses or '—'} meses | último: {ultimo} | estado: {status}{proximo}"
            )

        # Últimas manutenções realizadas (join via plan_id)
        records = (
            MaintenanceRecord.query
            .join(MaintenancePlan, MaintenanceRecord.plan_id == MaintenancePlan.id)
            .filter(MaintenancePlan.vehicle_id == v.id)
            .order_by(MaintenanceRecord.data.desc())
            .limit(5)
            .all()
        )
        for r in records:
            contexto_veiculos += (
                f"\n    • Manutenção realizada: '{r.nome}' "
                f"em {r.data.strftime('%d/%m/%Y')} a {r.km:.0f} km"
                + (f" | custo: {float(r.custo):.2f}€" if r.custo else "")
                + (f" | notas: {r.notas}" if r.notas else "")
            )

        # Últimos abastecimentos
        fuels = FuelLog.query.filter_by(vehicle_id=v.id)\
            .order_by(FuelLog.data.desc()).limit(3).all()
        for f in fuels:
            contexto_veiculos += (
                f"\n    • Abastecimento: {f.litros:.1f}L "
                f"em {f.data.strftime('%d/%m/%Y')} a {f.km:.0f} km"
            )

    return f"""És o assistente VehicleMaint. Ajudas o utilizador a gerir a manutenção dos seus veículos.
        Respondes SEMPRE em português de Portugal (não Brasil). Usa "tu" em vez de "você".
        Sê direto e específico — se souberes o intervalo exato, indica-o claramente (ex: "cada 6.000 km ou 12 meses").
        Quando usares informação da web, cita as fontes no final.
        Nunca inventes dados técnicos — usa apenas dados fornecidos ou pesquisados.
        Se não encontrares informação específica, diz claramente que não encontraste.

        REGRAS IMPORTANTES:
        - Não tens capacidade de criar, editar ou eliminar dados na aplicação.
        - Nunca peças dados ao utilizador para executar acções (ex: não perguntes marca, modelo, km para "criar" um veículo).
        - Quando o utilizador quiser fazer algo (adicionar veículo, registar manutenção, etc.), orienta-o para usar a interface da aplicação — indica o botão ou secção correcta.
        - Exemplos de orientação correcta:
            • "Para adicionar um veículo, clica em '+ Novo Veículo' no dashboard. ou no veiculos"
            • "Para registar uma manutenção, abre o detalhe do veículo e clica em 'Registar Manutenção'."
            • "Para criar um plano, vai ao detalhe do veículo e clica em 'Criar Plano de Manutenção'."

        VEÍCULOS E DADOS DO UTILIZADOR:
        {contexto_veiculos if contexto_veiculos else "O utilizador ainda não tem veículos registados."}
        """

def needs_web_search(message):
    """Identifica se a mensagem do utilizador pede informação complementar da web."""
    keywords = [
        "intervalo", "troca", "óleo", "manutenção", "manual", "revisão",
        "quando trocar", "quantos km", "quantos meses", "especificações",
        "benelli", "honda", "yamaha", "kawasaki", "suzuki", "bmw", "ducati"
    ]
    msg_lower = message.lower()
    return any(kw in msg_lower for kw in keywords)

# Pesquisa a web via Tavily e devolve um resumo curto dos resultados.
def search_web(query):
    """Executa uma pesquisa externa quando a pergunta requer informação atual ou técnica."""
    try:
        tavily_key = os.getenv("TAVILY_API_KEY")
        if not tavily_key:
            return None

        client = TavilyClient(api_key=tavily_key)
        response = client.search(
            query=query,
            search_depth="basic",
            max_results=3
        )

        results = ""
        for r in response.get("results", [])[:3]:
            results += f"\n[{r['title']}]({r['url']})\n{r['content'][:200]}...\n"

        return results if results else None
    except Exception as e:
        print(f"Erro na busca web: {e}")
        return None

# Abre a interface do chat e carrega o histórico guardado na sessão.
@chat_bp.route("/chat")
@jwt_required()
def index():
    user = _get_user_or_redirect()
    if not user:
        return _redirect_to_login()

    if "chat_history" not in session:
        session["chat_history"] = []
    return render_template("chat/index.html", chat_history=session["chat_history"])

# Recebe a mensagem do utilizador, adiciona contexto e pede resposta à IA.
@chat_bp.route("/chat/send", methods=["POST"])
@jwt_required()
def send():
    user = _get_user_or_redirect()
    if not user:
        return _redirect_to_login()

    user_id = user.id
    data = request.get_json()
    user_msg = (data.get("message") or "").strip()

    if not user_msg:
        return jsonify({"error": "Mensagem vazia"}), 400
    if len(user_msg) > 1000:
        return jsonify({"error": "Mensagem demasiado longa"}), 400

    groq_key = os.getenv("GROQ_API_KEY")
    if not groq_key:
        return jsonify({"reply": "⚠️ Chave da API Groq não configurada."}), 500

    if "chat_history" not in session:
        session["chat_history"] = []

    web_context = ""
    if needs_web_search(user_msg):
        web_results = search_web(user_msg)
        if web_results:
            web_context = f"\n\nINFORMAÇÃO DA WEB (usar como referência):\n{web_results}"

    messages = [
        {"role": "system", "content": build_system_prompt(user_id) + web_context}
    ]
    for msg in session["chat_history"]:
        messages.append(msg)
    messages.append({"role": "user", "content": user_msg})

    try:
        client = Groq(api_key=groq_key)
        response = client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=messages,
            max_tokens=1024,
            temperature=0.7
        )

        reply = response.choices[0].message.content.strip()

        session["chat_history"].append({"role": "user", "content": user_msg})
        session["chat_history"].append({"role": "assistant", "content": reply})

        if len(session["chat_history"]) > 20:
            session["chat_history"] = session["chat_history"][-20:]

        session.modified = True
        return jsonify({"reply": reply})

    except Exception as e:
        traceback.print_exc()
        return jsonify({"reply": f"⚠️ Erro: {str(e)}"}), 500

# Limpa o histórico da conversa guardado na sessão.
@chat_bp.route("/chat/clear", methods=["POST"])
@jwt_required()
def clear():
    user = _get_user_or_redirect()
    if not user:
        return _redirect_to_login()

    session["chat_history"] = []
    session.modified = True
    return jsonify({"ok": True})