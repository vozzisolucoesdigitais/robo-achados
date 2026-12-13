#!/usr/bin/env python3
"""Robô de achados: lê a planilha de ofertas, posta 1 oferta por vez no Telegram
e gera a vitrine (docs/index.html). Sem dependências externas (só Python 3.10+).

Variáveis de ambiente (no GitHub: Settings > Secrets and variables > Actions):
  PLANILHA_CSV_URL   link CSV da planilha publicada (Arquivo > Compartilhar > Publicar na Web > CSV)
  TELEGRAM_TOKEN     token do bot criado no @BotFather
  TELEGRAM_CHAT_ID   id do grupo (ex.: -1001234567890) ou @nome_do_canal
  SHOPEE_APP_ID      (opcional) AppID da Open API de Afiliados Shopee
  SHOPEE_SECRET      (opcional) senha da Open API
  SHOPEE_PALAVRAS    (opcional) termos de busca separados por vírgula
  LINK_GRUPO_TELEGRAM / LINK_CANAL_WHATSAPP / LINK_INSTAGRAM  (opcional) aparecem na vitrine
  META_PAGE_TOKEN    (opcional) token da página do Facebook (serve também para o Instagram ligado)
  META_PAGE_ID       (opcional) id da página do Facebook
  META_IG_USER_ID    (opcional) id da conta profissional do Instagram
  DRY_RUN=1          não posta nada, só mostra o que faria
"""
import csv, hashlib, html, io, json, os, sys, time, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone

BRT = timezone(timedelta(hours=-3))
AQUI = os.path.dirname(os.path.abspath(__file__))
ESTADO = os.path.join(AQUI, "estado.json")
VITRINE = os.path.join(AQUI, "docs", "index.html")
MODELO = os.path.join(AQUI, "vitrine_modelo.html")
HORA_INICIO, HORA_FIM = 7, 23          # posta só entre 7h e 23h (horário de Brasília)
NAO_REPETIR_DIAS = 3                   # não repete o mesmo link por N dias
SHOPEE_URL = "https://open-api.affiliate.shopee.com.br/graphql"


def env(nome, padrao=""):
    return (os.environ.get(nome) or "").strip() or padrao


def baixar(url, dados=None, cabecalhos=None):
    req = urllib.request.Request(url, data=dados, headers=cabecalhos or {"User-Agent": "robo-achados"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8")


def carregar_estado():
    if os.path.exists(ESTADO):
        with open(ESTADO, encoding="utf-8") as f:
            return json.load(f)
    return {"postados": {}, "shopee": []}


def salvar_estado(estado):
    with open(ESTADO, "w", encoding="utf-8") as f:
        json.dump(estado, f, ensure_ascii=False, indent=1)


def ler_planilha():
    url = env("PLANILHA_CSV_URL")
    if url.startswith("http"):
        texto = baixar(url)
    elif url:  # caminho local, para teste
        texto = open(url, encoding="utf-8").read()
    else:
        return []
    linhas = []
    for l in csv.DictReader(io.StringIO(texto)):
        l = {k.strip().lower(): (v or "").strip() for k, v in l.items() if k}
        if l.get("link_afiliado", "").startswith("http") and l.get("status", "fila") not in ("pausado", "exemplo"):
            linhas.append(l)
    return linhas


# ---------- Shopee Open API (só funciona depois que a Shopee liberar o acesso) ----------
def shopee_buscar(palavra, limite=10):
    app_id, segredo = env("SHOPEE_APP_ID"), env("SHOPEE_SECRET")
    consulta = ('{productOfferV2(keyword:%s, sortType:2, page:1, limit:%d)'
                '{nodes{itemId productName priceMin priceDiscountRate imageUrl offerLink sales ratingStar commissionRate}}}'
                % (json.dumps(palavra), limite))
    corpo = json.dumps({"query": consulta}, separators=(",", ":"))
    ts = str(int(time.time()))
    assinatura = hashlib.sha256((app_id + ts + corpo + segredo).encode()).hexdigest()
    cab = {"Content-Type": "application/json",
           "Authorization": f"SHA256 Credential={app_id}, Timestamp={ts}, Signature={assinatura}"}
    resp = json.loads(baixar(SHOPEE_URL, corpo.encode(), cab))
    if resp.get("errors"):
        raise RuntimeError(resp["errors"])
    saida = []
    for n in resp["data"]["productOfferV2"]["nodes"]:
        if float(n.get("ratingStar") or 0) < 4.5:
            continue
        saida.append({"loja": "Shopee", "titulo": n["productName"], "preco": fmt_preco(n.get("priceMin")),
                      "preco_antigo": "", "link_afiliado": n["offerLink"], "imagem_url": n.get("imageUrl", ""),
                      "categoria": palavra, "cupom": "",
                      "desconto": str(n.get("priceDiscountRate") or "")})
    return saida


def fmt_preco(v):
    try:
        return f"{float(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    except (TypeError, ValueError):
        return str(v or "")


def atualizar_shopee(estado):
    if not (env("SHOPEE_APP_ID") and env("SHOPEE_SECRET")):
        return
    palavras = [p.strip() for p in env("SHOPEE_PALAVRAS", "home office,setup gamer,organizador escritorio").split(",") if p.strip()]
    novos = []
    for p in palavras:
        try:
            novos += shopee_buscar(p)
        except Exception as e:
            print("Shopee falhou para", p, "->", e)
    if novos:
        estado["shopee"] = novos[:60]


# ---------- escolha e postagem ----------
def alternar(candidatos, ultima_loja):
    """Prefere uma loja diferente da última postada, para variar entre os marketplaces."""
    for o in candidatos:
        if o.get("loja") != ultima_loja:
            return o
    return candidatos[0] if candidatos else None


def escolher(ofertas, estado, agora):
    limite = agora - timedelta(days=NAO_REPETIR_DIAS)
    livres = [o for o in ofertas if o.get("status") != "vitrine" and (not estado["postados"].get(o["link_afiliado"])
              or datetime.fromisoformat(estado["postados"][o["link_afiliado"]]) < limite)]
    return alternar(livres, estado.get("ultima_loja"))


def legenda(o):
    linhas = [f"🔥 <b>{html.escape(o['titulo'])}</b>", ""]
    if o.get("preco_antigo"):
        linhas.append(f"De <s>R$ {html.escape(o['preco_antigo'])}</s>")
    if o.get("preco"):
        linhas.append(f"💰 <b>Por R$ {html.escape(o['preco'])}</b>")
    if o.get("cupom"):
        linhas.append(f"🎟️ Cupom: <code>{html.escape(o['cupom'])}</code>")
    linhas += ["", f"🛒 {html.escape(o['loja'])}: {o['link_afiliado']}", "",
               "<i>Preço pode mudar a qualquer momento. Link de afiliado.</i>"]
    return "\n".join(linhas)


def postar_telegram(o):
    token, chat = env("TELEGRAM_TOKEN"), env("TELEGRAM_CHAT_ID")
    botao = json.dumps({"inline_keyboard": [[{"text": f"Ver na {o['loja']}", "url": o["link_afiliado"]}]]})
    if o.get("imagem_url", "").startswith("http"):
        metodo, dados = "sendPhoto", {"chat_id": chat, "photo": o["imagem_url"], "caption": legenda(o)}
    else:
        metodo, dados = "sendMessage", {"chat_id": chat, "text": legenda(o)}
    dados.update({"parse_mode": "HTML", "reply_markup": botao})
    resp = baixar(f"https://api.telegram.org/bot{token}/{metodo}", urllib.parse.urlencode(dados).encode(),
                  {"Content-Type": "application/x-www-form-urlencoded"})
    if not json.loads(resp).get("ok"):
        raise RuntimeError(resp)


# ---------- Instagram e página do Facebook (API oficial da Meta) ----------
META_HORARIOS = (9, 13, 19)            # posta nas redes às 9h, 13h e 19h (horário de Brasília)
META_VERSAO = os.environ.get("META_API_VERSION", "v27.0")


_TOKEN_PAGINA = None


def token_pagina():
    """Aceita token de usuário do sistema ou de página: se der, troca pelo token da própria página."""
    global _TOKEN_PAGINA
    if _TOKEN_PAGINA is None:
        _TOKEN_PAGINA = env("META_PAGE_TOKEN")
        try:
            r = json.loads(baixar(f"https://graph.facebook.com/{META_VERSAO}/{env('META_PAGE_ID')}?fields=access_token"
                                  f"&access_token={urllib.parse.quote(_TOKEN_PAGINA)}"))
            _TOKEN_PAGINA = r.get("access_token") or _TOKEN_PAGINA
        except Exception:
            pass
    return _TOKEN_PAGINA


def meta_post(caminho, dados):
    url = f"https://graph.facebook.com/{META_VERSAO}/{caminho}"
    dados = dict(dados, access_token=token_pagina())
    try:
        resp = baixar(url, urllib.parse.urlencode(dados).encode(),
                      {"Content-Type": "application/x-www-form-urlencoded"})
    except urllib.error.HTTPError as e:
        raise RuntimeError(e.read().decode("utf-8", "replace"))
    return json.loads(resp)


def texto_redes(o, instagram):
    linhas = [f"🔥 {o['titulo']}", ""]
    if o.get("preco_antigo"):
        linhas.append(f"De R$ {o['preco_antigo']}")
    if o.get("preco"):
        artigo = "no" if o["loja"] == "Mercado Livre" else "na"
        linhas.append(f"💰 Por R$ {o['preco']} {artigo} {o['loja']}")
    if o.get("cupom"):
        linhas.append(f"🎟️ Cupom: {o['cupom']}")
    linhas.append("")
    if instagram:
        linhas += ["💬 Comente EU QUERO que eu te mando o link no direct!", "🔗 Ou pegue no link da bio.", ""]
    else:
        linhas += [f"🛒 Compre aqui: {o['link_afiliado']}", ""]
    linhas += ["Preço pode mudar a qualquer momento. #publi #achadinhos #linkdeafiliado "
               "#homeoffice #setup #ofertas #promocao"]
    return "\n".join(linhas)


def postar_redes(o):
    feitos = []
    if env("META_PAGE_ID"):
        if o.get("imagem_url", "").startswith("http"):
            meta_post(f"{env('META_PAGE_ID')}/photos", {"url": o["imagem_url"], "caption": texto_redes(o, False)})
        else:
            meta_post(f"{env('META_PAGE_ID')}/feed", {"message": texto_redes(o, False), "link": o["link_afiliado"]})
        feitos.append("Facebook")
    if env("META_IG_USER_ID") and o.get("imagem_url", "").startswith("http"):
        ig = env("META_IG_USER_ID")
        cont = meta_post(f"{ig}/media", {"image_url": o["imagem_url"], "caption": texto_redes(o, True)})
        for _ in range(10):  # espera o Instagram processar a imagem
            st = json.loads(baixar(f"https://graph.facebook.com/{META_VERSAO}/{cont['id']}?fields=status_code"
                                   f"&access_token={urllib.parse.quote(token_pagina())}"))
            if st.get("status_code") == "FINISHED":
                break
            time.sleep(3)
        meta_post(f"{ig}/media_publish", {"creation_id": cont["id"]})
        feitos.append("Instagram")
    return feitos


def vez_das_redes(estado, agora):
    if env("META_FORCAR"):
        return True
    if agora.hour not in META_HORARIOS:
        return False
    chave = agora.strftime("%Y-%m-%d-%H")
    if estado.get("meta_ultimo") == chave:
        return False
    estado["meta_ultimo"] = chave
    return True


# ---------- vitrine ----------
def gerar_vitrine(ofertas, agora):
    cards = []
    for o in ofertas[:2000]:
        img = (f'<img src="{html.escape(o["imagem_url"])}" alt="" loading="lazy">'
               if o.get("imagem_url", "").startswith("http") else '<div class="semfoto">🛍️</div>')
        antigo = f'<s>R$ {html.escape(o["preco_antigo"])}</s>' if o.get("preco_antigo") else ""
        preco = f'<b>R$ {html.escape(o["preco"])}</b>' if o.get("preco") else ""
        cupom = f'<span class="cupom">Cupom {html.escape(o["cupom"])}</span>' if o.get("cupom") else ""
        loja = html.escape(o["loja"])
        cards.append(
            f'<a class="card" data-loja="{loja}" href="{html.escape(o["link_afiliado"])}" target="_blank" rel="nofollow sponsored noopener">'
            f'{img}<span class="loja">{loja}</span><span class="titulo">{html.escape(o["titulo"])}</span>'
            f'<span class="preco">{antigo} {preco}</span>{cupom}</a>')
    modelo = open(MODELO, encoding="utf-8").read()
    redes = [("Grupo no Telegram", env("LINK_GRUPO_TELEGRAM")),
             ("Canal no WhatsApp", env("LINK_CANAL_WHATSAPP")),
             ("Instagram", env("LINK_INSTAGRAM", "https://www.instagram.com/shopee.mercadolivre.amazon/")),
             ("Facebook", env("LINK_FACEBOOK", "https://www.facebook.com/1004891909370407"))]
    botoes = "\n    ".join(f'<a href="{html.escape(u)}" target="_blank" rel="noopener">{n}</a>'
                          for n, u in redes if u.startswith("http"))
    links = {"{{BOTOES}}": botoes,
             "{{ATUALIZADO}}": agora.strftime("%d/%m/%Y às %H:%M"),
             "{{CARDS}}": "\n".join(cards) or '<p class="vazio">Novas ofertas em breve.</p>'}
    for k, v in links.items():
        modelo = modelo.replace(k, v)
    os.makedirs(os.path.dirname(VITRINE), exist_ok=True)
    with open(VITRINE, "w", encoding="utf-8") as f:
        f.write(modelo)


def main():
    agora = datetime.now(BRT)
    estado = carregar_estado()
    atualizar_shopee(estado)
    ofertas = ler_planilha() + estado.get("shopee", [])   # planilha tem prioridade
    if ofertas:  # sem planilha ligada, mantém a vitrine que já está no ar
        gerar_vitrine(ofertas, agora)
    dentro_do_horario = HORA_INICIO <= agora.hour < HORA_FIM
    o = escolher(ofertas, estado, agora) if dentro_do_horario else None
    if not dentro_do_horario:
        print("Fora do horário de postagem; só atualizei a vitrine.")
    elif not o:
        print("Nenhuma oferta nova na fila.")
    elif env("DRY_RUN") or not env("TELEGRAM_TOKEN"):
        print("[teste] postaria (nada foi postado nem marcado):\n" + legenda(o))
    else:
        postar_telegram(o)
        estado["postados"][o["link_afiliado"]] = agora.isoformat()
        estado["ultima_loja"] = o.get("loja")
        print("Postado:", o["titulo"])
    # Instagram e Facebook: 3 vezes por dia, a oferta mais antiga ainda não postada nas redes
    if env("META_PAGE_TOKEN") and vez_das_redes(estado, agora):
        estado.setdefault("meta_postados", {})
        limite = agora - timedelta(days=7)
        livres = [x for x in ofertas if x.get("status") != "vitrine" and (not estado["meta_postados"].get(x["link_afiliado"])
                  or datetime.fromisoformat(estado["meta_postados"][x["link_afiliado"]]) < limite)]
        rede = alternar(livres, estado.get("meta_ultima_loja"))
        if rede:
            try:
                print("Redes:", postar_redes(rede), "->", rede["titulo"])
                estado["meta_postados"][rede["link_afiliado"]] = agora.isoformat()
                estado["meta_ultima_loja"] = rede.get("loja")
            except Exception as e:
                print("Falha ao postar nas redes:", e)
    salvar_estado(estado)


if __name__ == "__main__":
    sys.exit(main())
