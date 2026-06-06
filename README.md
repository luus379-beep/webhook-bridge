# Webhook Bridge — Leona → Fastdepix → UTMify

Sistema backend que funciona como ponte de dados entre o **Leona CRM**, o **Fastdepix** e o **UTMify**. Resolve o problema de cruzamento de UTMs: o Leona sabe de qual anúncio veio o lead, o Fastdepix confirma a venda — este serviço cruza os dois e dispara para o UTMify rastrear a conversão corretamente.

---

## Fluxo

```
Leona CRM  →  POST /webhook/leona     (salva lead + UTMs + Click ID)
Fastdepix  →  POST /webhook/fastdepix (venda aprovada)
                   └→ busca lead pelo telefone
                         └→ POST UTMify com dados completos
Painel     →  GET /                   (tabela de leads e conversões)
```

---

## Deploy no Railway

### 1. Criar conta e novo projeto

1. Acesse [railway.app](https://railway.app) e crie uma conta
2. Clique em **New Project → Deploy from GitHub repo**
3. Conecte sua conta GitHub e selecione o repositório com este código
4. O Railway detecta automaticamente o `Procfile` e inicia o deploy

### 2. Configurar o volume persistente (banco SQLite)

1. No painel do seu serviço, vá em **Settings → Volumes**
2. Adicione um volume montado em `/app` (ou o caminho onde o `leads.db` será criado)
3. Isso garante que o banco não seja apagado entre deploys

> **Alternativa:** use o próprio `/tmp` para testes, mas os dados serão perdidos a cada redeploy.

### 3. Adicionar variáveis de ambiente

No painel do Railway, vá em **Variables** e adicione:

| Variável | Valor |
|---|---|
| `UTMIFY_API_TOKEN` | Token obtido no UTMify (ver abaixo) |
| `SECRET_KEY` | String aleatória longa (ex: `openssl rand -hex 32`) |
| `DATABASE_URL` | `sqlite:////app/leads.db` (com volume) ou deixe em branco para usar o padrão |

### 4. Pegar a URL pública

Após o deploy, vá em **Settings → Networking → Public Domain**. A URL será algo como:
```
https://webhook-bridge-production-xxxx.railway.app
```

---

## Configurar o Leona CRM

No fluxo do Leona, adicione uma **Integração HTTP** (Action → HTTP Request):

- **URL:** `https://SUA-URL.railway.app/webhook/leona`
- **Método:** `POST`
- **Content-Type:** `application/json`

**Exemplo de payload:**
```json
{
  "nome": "João Silva",
  "telefone": "48999999999",
  "email": "joao@email.com",
  "utm_source": "facebook",
  "utm_medium": "cpc",
  "utm_campaign": "campanha-x",
  "utm_content": "anuncio-1",
  "fbclid": "AbCdEfG123xyz",
  "produto": "Nome do Produto"
}
```

> O sistema aceita os campos `name`, `phone`, `whatsapp` como aliases. Envie os campos que o Leona disponibilizar — todos são opcionais.

---

## Configurar o Fastdepix

No painel do Fastdepix, configure o webhook de vendas:

- **URL:** `https://SUA-URL.railway.app/webhook/fastdepix`
- **Evento:** Pagamento aprovado / `payment.approved`

O sistema aceita os campos `amount`, `value`, `price` ou `total` para o valor, e busca o telefone dentro do objeto `customer.phone`.

---

## Obter o token da UTMify

1. Acesse [utmify.com.br](https://utmify.com.br) e faça login
2. Vá em **Configurações → Credenciais de API**
3. Copie o token e cole na variável `UTMIFY_API_TOKEN` do Railway

---

## Acessar o painel

Abra no navegador: `https://SUA-URL.railway.app/`

O painel exibe:
- Cards com total de leads, conversões, taxa de conversão e receita
- Tabela com os últimos 50 leads e seus UTMs
- Tabela com as últimas 50 conversões e status do envio para UTMify

**Endpoint de debug:** `GET /api/stats` retorna um JSON com as estatísticas.

---

## Rodar localmente

```bash
# Instalar dependências
pip install -r requirements.txt

# Copiar e preencher variáveis
cp .env.example .env
# Edite .env com seu UTMIFY_API_TOKEN

# Iniciar servidor
python app.py
```

Acesse `http://localhost:5000`

---

## Endpoints

| Método | Rota | Descrição |
|---|---|---|
| `POST` | `/webhook/leona` | Recebe lead do Leona CRM |
| `POST` | `/webhook/fastdepix` | Recebe venda aprovada do Fastdepix |
| `GET` | `/` | Painel web |
| `GET` | `/api/stats` | Estatísticas em JSON |
| `GET` | `/health` | Health check (Railway usa isso) |
