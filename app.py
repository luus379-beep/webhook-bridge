import json
import logging
import os
import traceback
from datetime import datetime, timezone

from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request

load_dotenv()

from database import (
    Lead,
    Conversao,
    atualizar_conversao_utmify,
    buscar_lead_por_telefone,
    db,
    normalizar_telefone,
    salvar_conversao,
    salvar_lead,
)
import utmify

# ---------------------------------------------------------------------------
# Configuração de logs
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Inicialização do Flask
# ---------------------------------------------------------------------------
app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-secret-key-troque-em-producao")
app.config["SQLALCHEMY_DATABASE_URI"] = os.environ.get("DATABASE_URL", "sqlite:///leads.db")
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db.init_app(app)

with app.app_context():
    db.create_all()
    logger.info("Banco de dados inicializado.")


# ---------------------------------------------------------------------------
# Health check
# ---------------------------------------------------------------------------
@app.route("/health")
def health():
    return jsonify({"status": "ok", "timestamp": datetime.now(timezone.utc).isoformat()})


# ---------------------------------------------------------------------------
# Webhook: Leona CRM
# ---------------------------------------------------------------------------
@app.route("/webhook/leona", methods=["POST"])
def webhook_leona():
    try:
        dados = request.get_json(force=True, silent=True) or {}
        if not dados:
            dados = request.form.to_dict()

        nome = dados.get("nome") or dados.get("name") or "(sem nome)"
        telefone_raw = dados.get("telefone") or dados.get("phone") or dados.get("whatsapp") or ""
        campanha = dados.get("utm_campaign") or ""

        logger.info(
            f"[Leona] Lead recebido | nome={nome} | telefone={telefone_raw} | campanha={campanha}"
        )

        lead = salvar_lead(dados)
        return jsonify({"status": "ok", "lead_id": lead.id}), 200

    except Exception:
        logger.error(f"[Leona] Erro ao processar webhook:\n{traceback.format_exc()}")
        # Retorna 200 para não interromper o fluxo do Leona
        return jsonify({"status": "erro", "mensagem": "Erro interno — dados registrados nos logs"}), 200


# ---------------------------------------------------------------------------
# Webhook: Fastdepix
# ---------------------------------------------------------------------------
@app.route("/webhook/fastdepix", methods=["POST"])
def webhook_fastdepix():
    try:
        dados = request.get_json(force=True, silent=True) or {}
        if not dados:
            dados = request.form.to_dict()

        event = dados.get("event") or ""
        status = dados.get("status") or ""

        # Aceita qualquer variante de "aprovado"
        termos_aprovado = {"approved", "paid", "payment.approved", "sale.approved", "completed"}
        is_aprovado = (
            status.lower() in termos_aprovado
            or any(t in event.lower() for t in termos_aprovado)
        )

        if not is_aprovado:
            logger.info(f"[Fastdepix] Evento ignorado (não aprovado): event={event} status={status}")
            return jsonify({"status": "ok", "mensagem": "Evento ignorado"}), 200

        customer = dados.get("customer") or {}
        telefone_raw = (
            customer.get("phone")
            or customer.get("telefone")
            or dados.get("phone")
            or dados.get("telefone")
            or ""
        )
        valor_raw = (
            dados.get("amount")
            or dados.get("value")
            or dados.get("price")
            or dados.get("total")
            or 0
        )

        logger.info(
            f"[Fastdepix] Venda aprovada | telefone={telefone_raw} | valor={valor_raw}"
        )

        lead = buscar_lead_por_telefone(telefone_raw)
        if lead:
            logger.info(f"[Fastdepix] Lead encontrado: id={lead.id} nome={lead.nome}")
        else:
            logger.warning(
                f"[Fastdepix] Lead NÃO encontrado para telefone: "
                f"{normalizar_telefone(telefone_raw)}"
            )

        conversao = salvar_conversao(dados, lead)

        if lead:
            try:
                resposta = utmify.enviar_conversao(lead.to_dict(), conversao.to_dict())
                atualizar_conversao_utmify(conversao, resposta, None)
                logger.info(f"[UTMify] Conversão enviada com sucesso | conversao_id={conversao.id}")
            except Exception as e:
                erro_msg = str(e)
                atualizar_conversao_utmify(conversao, None, erro_msg)
                logger.error(f"[UTMify] Falha ao enviar conversão | conversao_id={conversao.id}: {erro_msg}")
        else:
            erro_msg = "Lead não encontrado pelo telefone"
            atualizar_conversao_utmify(conversao, None, erro_msg)

        return jsonify({"status": "ok", "conversao_id": conversao.id}), 200

    except Exception:
        logger.error(f"[Fastdepix] Erro ao processar webhook:\n{traceback.format_exc()}")
        return jsonify({"status": "erro", "mensagem": "Erro interno — dados registrados nos logs"}), 200


# ---------------------------------------------------------------------------
# Painel Web
# ---------------------------------------------------------------------------
@app.route("/")
def painel():
    leads = Lead.query.order_by(Lead.criado_em.desc()).limit(50).all()
    conversoes = Conversao.query.order_by(Conversao.criado_em.desc()).limit(50).all()

    total_leads = Lead.query.count()
    total_conversoes = Conversao.query.count()
    taxa = round((total_conversoes / total_leads * 100), 1) if total_leads > 0 else 0

    receita_result = db.session.query(db.func.sum(Conversao.valor)).scalar()
    receita_total = receita_result or 0.0

    # Busca nome do lead para cada conversão (Session.get é a API correta no SQLAlchemy 2.x)
    conversoes_com_nome = []
    for c in conversoes:
        nome_lead = ""
        if c.lead_id:
            l = db.session.get(Lead, c.lead_id)
            nome_lead = l.nome if l else ""
        conversoes_com_nome.append((c, nome_lead))

    return render_template(
        "index.html",
        leads=leads,
        conversoes_com_nome=conversoes_com_nome,
        total_leads=total_leads,
        total_conversoes=total_conversoes,
        taxa=taxa,
        receita_total=receita_total,
        now=datetime.now(timezone.utc).strftime("%d/%m/%Y %H:%M"),
    )


# ---------------------------------------------------------------------------
# API de estatísticas (debug)
# ---------------------------------------------------------------------------
@app.route("/api/stats")
def api_stats():
    total_leads = Lead.query.count()
    total_conversoes = Conversao.query.count()
    taxa = round((total_conversoes / total_leads * 100), 1) if total_leads > 0 else 0
    receita_result = db.session.query(db.func.sum(Conversao.valor)).scalar()
    receita_total = receita_result or 0.0
    utmify_ok = Conversao.query.filter_by(utmify_enviado=True).count()
    utmify_erro = Conversao.query.filter(
        Conversao.utmify_erro.isnot(None), Conversao.utmify_enviado == False
    ).count()

    return jsonify(
        {
            "total_leads": total_leads,
            "total_conversoes": total_conversoes,
            "taxa_conversao_pct": taxa,
            "receita_total_brl": round(receita_total, 2),
            "utmify_enviados": utmify_ok,
            "utmify_com_erro": utmify_erro,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
    )


# ---------------------------------------------------------------------------
# Entrypoint local
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)
