import json
import logging
import re
from datetime import datetime, timezone
from typing import Optional, Tuple
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()
logger = logging.getLogger(__name__)


class Lead(db.Model):
    __tablename__ = "leads"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    nome = db.Column(db.Text)
    email = db.Column(db.Text)
    telefone = db.Column(db.Text, index=True)
    utm_source = db.Column(db.Text)
    utm_medium = db.Column(db.Text)
    utm_campaign = db.Column(db.Text)
    utm_content = db.Column(db.Text)
    utm_term = db.Column(db.Text)
    click_id = db.Column(db.Text)
    click_id_type = db.Column(db.Text)
    produto = db.Column(db.Text)
    raw_payload = db.Column(db.Text)
    criado_em = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    convertido = db.Column(db.Boolean, default=False)
    convertido_em = db.Column(db.DateTime, nullable=True)

    conversoes = db.relationship("Conversao", backref="lead", lazy=True)

    def to_dict(self):
        return {
            "id": self.id,
            "nome": self.nome,
            "email": self.email,
            "telefone": self.telefone,
            "utm_source": self.utm_source,
            "utm_medium": self.utm_medium,
            "utm_campaign": self.utm_campaign,
            "utm_content": self.utm_content,
            "utm_term": self.utm_term,
            "click_id": self.click_id,
            "click_id_type": self.click_id_type,
            "produto": self.produto,
            "criado_em": self.criado_em.isoformat() if self.criado_em else None,
            "convertido": self.convertido,
            "convertido_em": self.convertido_em.isoformat() if self.convertido_em else None,
        }


class Conversao(db.Model):
    __tablename__ = "conversoes"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    lead_id = db.Column(db.Integer, db.ForeignKey("leads.id"), nullable=True)
    telefone = db.Column(db.Text)
    valor = db.Column(db.Float)
    moeda = db.Column(db.Text, default="BRL")
    transaction_id = db.Column(db.Text)
    status = db.Column(db.Text)
    raw_payload = db.Column(db.Text)
    utmify_enviado = db.Column(db.Boolean, default=False)
    utmify_resposta = db.Column(db.Text)
    utmify_erro = db.Column(db.Text, nullable=True)
    criado_em = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    def to_dict(self):
        return {
            "id": self.id,
            "lead_id": self.lead_id,
            "telefone": self.telefone,
            "valor": self.valor,
            "moeda": self.moeda,
            "transaction_id": self.transaction_id,
            "status": self.status,
            "utmify_enviado": self.utmify_enviado,
            "utmify_resposta": self.utmify_resposta,
            "utmify_erro": self.utmify_erro,
            "criado_em": self.criado_em.isoformat() if self.criado_em else None,
        }


def normalizar_telefone(telefone: str) -> str:
    """Remove formatação e prefixo +55/55, mantém só dígitos."""
    if not telefone:
        return ""
    tel = re.sub(r"[^\d]", "", str(telefone))
    # Remove prefixo de país 55 se resultar em 12+ dígitos
    if len(tel) >= 12 and tel.startswith("55"):
        tel = tel[2:]
    return tel


def detectar_click_id(dados: dict) -> Tuple[Optional[str], Optional[str]]:
    """Detecta o tipo de click_id e retorna (click_id, tipo)."""
    if dados.get("fbclid"):
        return dados["fbclid"], "fbclid"
    if dados.get("gclid"):
        return dados["gclid"], "gclid"
    if dados.get("ttclid"):
        return dados["ttclid"], "ttclid"
    if dados.get("src"):
        return dados["src"], "src"
    if dados.get("click_id"):
        return dados["click_id"], "unknown"
    return None, None


def salvar_lead(dados: dict) -> Lead:
    """Cria ou atualiza lead com base no telefone normalizado."""
    telefone_raw = (
        dados.get("telefone")
        or dados.get("phone")
        or dados.get("whatsapp")
        or ""
    )
    telefone = normalizar_telefone(telefone_raw)

    nome = dados.get("nome") or dados.get("name") or ""
    email = dados.get("email") or ""
    produto = dados.get("produto") or dados.get("product") or ""

    click_id, click_id_type = detectar_click_id(dados)

    lead = Lead.query.filter_by(telefone=telefone).first() if telefone else None

    if lead:
        logger.info(f"Lead existente atualizado: {telefone} ({nome})")
    else:
        lead = Lead(telefone=telefone)
        db.session.add(lead)
        logger.info(f"Novo lead criado: {telefone} ({nome})")

    lead.nome = nome or lead.nome
    lead.email = email or lead.email
    lead.produto = produto or lead.produto
    lead.utm_source = dados.get("utm_source") or lead.utm_source
    lead.utm_medium = dados.get("utm_medium") or lead.utm_medium
    lead.utm_campaign = dados.get("utm_campaign") or lead.utm_campaign
    lead.utm_content = dados.get("utm_content") or lead.utm_content
    lead.utm_term = dados.get("utm_term") or lead.utm_term
    lead.click_id = click_id or lead.click_id
    lead.click_id_type = click_id_type or lead.click_id_type
    lead.raw_payload = json.dumps(dados, ensure_ascii=False)

    db.session.commit()
    return lead


def buscar_lead_por_telefone(telefone_raw: str) -> Optional[Lead]:
    """Busca lead pelo telefone exato; fallback por últimos 9 dígitos."""
    telefone = normalizar_telefone(telefone_raw)
    if not telefone:
        return None

    lead = Lead.query.filter_by(telefone=telefone).first()
    if lead:
        return lead

    # Fallback: busca pelo sufixo de 9 dígitos diretamente no banco
    sufixo = telefone[-9:]
    lead = Lead.query.filter(Lead.telefone.like(f"%{sufixo}")).first()
    if lead:
        logger.info(f"Lead encontrado por fallback de sufixo: {lead.telefone}")
        return lead

    return None


def salvar_conversao(dados_fastdepix: dict, lead: Optional[Lead]) -> Conversao:
    """Persiste a conversão recebida do Fastdepix."""
    customer = dados_fastdepix.get("customer") or {}

    telefone_raw = (
        customer.get("phone")
        or customer.get("telefone")
        or dados_fastdepix.get("phone")
        or dados_fastdepix.get("telefone")
        or ""
    )
    telefone = normalizar_telefone(telefone_raw)

    # Normaliza o valor (pode vir em centavos)
    valor_raw = (
        dados_fastdepix.get("amount")
        or dados_fastdepix.get("value")
        or dados_fastdepix.get("price")
        or dados_fastdepix.get("total")
        or 0
    )
    try:
        valor = float(valor_raw)
    except (TypeError, ValueError):
        valor = 0.0
    if valor > 10000:
        valor = valor / 100

    conversao = Conversao(
        lead_id=lead.id if lead else None,
        telefone=telefone,
        valor=valor,
        moeda=dados_fastdepix.get("currency", "BRL"),
        transaction_id=dados_fastdepix.get("transaction_id") or dados_fastdepix.get("id") or "",
        status=dados_fastdepix.get("status") or dados_fastdepix.get("event") or "approved",
        raw_payload=json.dumps(dados_fastdepix, ensure_ascii=False),
    )
    db.session.add(conversao)

    if lead:
        lead.convertido = True
        lead.convertido_em = datetime.now(timezone.utc)

    db.session.commit()
    return conversao


def atualizar_conversao_utmify(conversao: Conversao, resposta: Optional[dict], erro: Optional[str]):
    """Atualiza o resultado do envio para UTMify na conversão."""
    if erro:
        conversao.utmify_erro = erro
        conversao.utmify_enviado = False
    else:
        conversao.utmify_enviado = True
        conversao.utmify_resposta = json.dumps(resposta, ensure_ascii=False)
        conversao.utmify_erro = None
    db.session.commit()
