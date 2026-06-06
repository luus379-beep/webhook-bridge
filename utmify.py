import logging
import os
import requests
from datetime import datetime, timezone
from typing import Optional

logger = logging.getLogger(__name__)

UTMIFY_API_URL = "https://api.utmify.com.br/api-credentials/orders"


def _formatar_data(dt: Optional[datetime]) -> str:
    if not dt:
        dt = datetime.now(timezone.utc)
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def enviar_conversao(lead: dict, conversao: dict) -> dict:
    """
    Envia dados de conversão para a API da UTMify.

    Parâmetros:
        lead: dict com os campos do lead (saída de Lead.to_dict())
        conversao: dict com os campos da conversão (saída de Conversao.to_dict())

    Retorna o dict com a resposta da API ou lança exceção em caso de erro.
    """
    token = os.environ.get("UTMIFY_API_TOKEN", "")
    if not token:
        raise ValueError("UTMIFY_API_TOKEN não configurado nas variáveis de ambiente")

    valor_centavos = int(round((conversao.get("valor") or 0) * 100))
    produto_nome = lead.get("produto") or "Produto"
    produto_id = produto_nome.lower().replace(" ", "-")[:50]

    criado_em_str = conversao.get("criado_em") or _formatar_data(None)
    if "T" in str(criado_em_str):
        # Converte ISO para o formato esperado pela UTMify
        try:
            dt = datetime.fromisoformat(criado_em_str.replace("Z", ""))
            criado_em_str = _formatar_data(dt)
        except Exception:
            criado_em_str = _formatar_data(None)

    # Mapeia click_id para o campo src do UTMify independente do tipo
    src_value = None
    if lead.get("click_id"):
        src_value = lead["click_id"]

    tracking = {
        "src": src_value,
        "sck": None,
        "utm_source": lead.get("utm_source"),
        "utm_medium": lead.get("utm_medium"),
        "utm_campaign": lead.get("utm_campaign"),
        "utm_content": lead.get("utm_content"),
        "utm_term": lead.get("utm_term"),
    }

    payload = {
        "orderId": conversao.get("transaction_id") or str(conversao.get("id")),
        "platform": "fastdepix",
        "paymentMethod": "pix",
        "status": "paid",
        "createdAt": criado_em_str,
        "approvedDate": criado_em_str,
        "refundedAt": None,
        "customer": {
            "name": lead.get("nome") or "",
            "email": lead.get("email") or "",
            "phone": lead.get("telefone") or conversao.get("telefone") or "",
            "document": None,
            "country": "BR",
            "ip": None,
        },
        "products": [
            {
                "id": produto_id,
                "name": produto_nome,
                "planId": None,
                "planName": None,
                "quantity": 1,
                "priceInCents": valor_centavos,
            }
        ],
        "trackingParameters": tracking,
        "commission": {
            "totalPriceInCents": valor_centavos,
            "gatewayFeeInCents": 0,
            "userCommissionInCents": valor_centavos,
        },
    }

    headers = {
        "Content-Type": "application/json",
        "x-api-token": token,
    }

    logger.info(
        f"Enviando conversão para UTMify | order={payload['orderId']} "
        f"utm_campaign={tracking['utm_campaign']} src={src_value}"
    )

    try:
        response = requests.post(UTMIFY_API_URL, json=payload, headers=headers, timeout=15)
        response.raise_for_status()
        resultado = response.json()
        logger.info(f"UTMify resposta OK: {resultado}")
        return resultado
    except requests.HTTPError as e:
        corpo = ""
        try:
            corpo = e.response.text
        except Exception:
            pass
        msg = f"UTMify HTTP {e.response.status_code}: {corpo}"
        logger.error(msg)
        raise RuntimeError(msg) from e
    except requests.RequestException as e:
        msg = f"Erro de conexão com UTMify: {e}"
        logger.error(msg)
        raise RuntimeError(msg) from e
