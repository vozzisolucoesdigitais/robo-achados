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
  LINK_INSTAGRAM / LINK_FACEBOOK / LINK_PINTEREST / LINK_TELEGRAM  (opcional) aparecem na vitrine
  META_PAGE_TOKEN    (opcional) token da página do Facebook (serve também para o Instagram ligado)
  META_PAGE_ID       (opcional) id da página do Facebook
  META_IG_USER_ID    (opcional) id da conta profissional do Instagram
  THREADS_TOKEN      (opcional) token de 60 dias da Threads API (posta junto com IG/FB)
  PINTEREST_VERIFY   (opcional) código da meta tag p:domain_verify do Pinterest
  VITRINE_URL        (opcional) endereço público da vitrine, ex.: https://exemplo.com.br/achados/
  DRY_RUN=1          não posta nada, só mostra o que faria
"""
import csv, hashlib, html, io, json, os, re, sys, time, unicodedata, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone

BRT = timezone(timedelta(hours=-3))
AQUI = os.path.dirname(os.path.abspath(__file__))
ESTADO = os.path.join(AQUI, "estado.json")
REDES_MANUAIS = os.path.join(AQUI, "redes_manuais.json")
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
    return esconder_preco_amazon(linhas)


VER_AMAZON = "Ver preço na Amazon"


HORAS_PRECO_AMAZON = 24


def ler_data(texto):
    """"26/12/2026 10:59" (horário de Brasília) -> datetime; None se não for uma data."""
    for formato in ("%d/%m/%Y %H:%M", "%d/%m/%Y %H:%M:%S", "%d/%m/%Y"):
        try:
            return datetime.strptime((texto or "").strip(), formato).replace(tzinfo=BRT)
        except ValueError:
            pass
    return None


def esconder_preco_amazon(ofertas):
    """Posts e páginas de produto nunca mostram preço da Amazon (ela só permite preço servido por ela).
    Na vitrine, o Rafael decidiu (26/12) mostrar o preço por 24 h depois da conferência (coluna conferido_em)."""
    for o in ofertas:
        if o.get("loja", "").lower() == "amazon":
            o.update(preco_conferido=o.get("preco", ""), preco="", preco_antigo="", cupom="")
    return ofertas


def preco_amazon_vale_ate(o, agora):
    """Até quando a vitrine pode mostrar o preço conferido; None se não houver preço ou o prazo passou."""
    conferido = ler_data(o.get("conferido_em"))
    if not conferido or not valor(o.get("preco_conferido")) or conferido > agora:
        return None
    ate = conferido + timedelta(hours=HORAS_PRECO_AMAZON)
    return ate if agora < ate else None


def ordenar_vitrine(ofertas, agora):
    """Mais novos no topo, sem a Amazon tomar o começo da página (pedido do Rafael, 26/12):
    com preço, ela se mistura por igual na página toda; sem preço, só na metade de baixo."""
    outras, com_preco, sem_preco = [], [], []
    for o in reversed(ofertas):
        amazon = o.get("loja", "").lower() == "amazon"
        (outras if not amazon else com_preco if preco_amazon_vale_ate(o, agora) else sem_preco).append(o)
    lugares = [((i + 0.5) / len(outras), o) for i, o in enumerate(outras)]
    lugares += [((i + 0.5) / len(com_preco), o) for i, o in enumerate(com_preco)]
    lugares += [(0.5 + (i + 0.5) / len(sem_preco) / 2, o) for i, o in enumerate(sem_preco)]
    return [o for _, o in sorted(lugares, key=lambda x: x[0])]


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
def normalizar(t):
    t = unicodedata.normalize("NFKD", (t or "").lower()).encode("ascii", "ignore").decode()
    return " ".join(re.findall(r"[a-z0-9]+", t))


def alternar(candidatos, ultima_loja):
    """Prefere uma loja diferente da última postada, para variar entre os marketplaces."""
    for o in candidatos:
        if o.get("loja") != ultima_loja:
            return o
    return candidatos[0] if candidatos else None


def escolher(ofertas, estado, agora):
    livres = [o for o in ofertas if o.get("status") != "vitrine" and not estado["postados"].get(o["link_afiliado"])]
    return alternar(livres, estado.get("ultima_loja"))


def legenda(o):
    linhas = [f"🔥 <b>{html.escape(o['titulo'])}</b>", ""]
    if o.get("preco_antigo"):
        linhas.append(f"De <s>R$ {html.escape(o['preco_antigo'])}</s>")
    if o.get("preco"):
        linhas.append(f"💰 <b>Por R$ {html.escape(o['preco'])}</b>")
    elif o["loja"] == "Amazon":
        linhas.append(f"💰 <b>{VER_AMAZON}</b>")
    if o.get("cupom"):
        linhas.append(f"🎟️ Cupom: <code>{html.escape(o['cupom'])}</code>")
    linhas += ["", f"🛒 {html.escape(o['loja'])}: {o['link_afiliado']}", "",
               "<i>Preço pode mudar a qualquer momento. Link de afiliado.</i>"]
    return "\n".join(linhas)


def imagem_redes(url):
    """Foto em alta (1080x1080, fundo branco) para as redes. A do ML na planilha tem só 448 px."""
    m = re.search(r"mlstatic\.com/D_[A-Z_0-9]*?_(\d+-ML[AB]\d+_\d{6})-[A-Z]+\.jpg", url)
    if m:
        url = f"https://http2.mlstatic.com/D_NQ_NP_2X_{m.group(1)}-F.jpg"
    return ("https://wsrv.nl/?url=" + urllib.parse.quote(url, safe="") +
            "&w=1080&h=1080&fit=contain&cbg=white&output=jpg&q=90")


def com_foto_boa(o, enviar):
    """Tenta postar com a foto em alta; se o serviço de imagem falhar, usa a foto original."""
    try:
        return enviar(imagem_redes(o["imagem_url"]))
    except Exception as e:  # noqa: BLE001
        print("foto em alta falhou, usando a original:", e)
        return enviar(o["imagem_url"])


def postar_telegram(o):
    token, chat = env("TELEGRAM_TOKEN"), env("TELEGRAM_CHAT_ID")
    botao = json.dumps({"inline_keyboard": [[{"text": f"Ver {'no' if o['loja'] == 'Mercado Livre' else 'na'} {o['loja']}", "url": o["link_afiliado"]}]]})
    if o.get("imagem_url", "").startswith("http"):
        metodo, dados = "sendPhoto", {"chat_id": chat, "photo": imagem_redes(o["imagem_url"]), "caption": legenda(o)}
    else:
        metodo, dados = "sendMessage", {"chat_id": chat, "text": legenda(o)}
    dados.update({"parse_mode": "HTML", "reply_markup": botao})
    resp = baixar(f"https://api.telegram.org/bot{token}/{metodo}", urllib.parse.urlencode(dados).encode(),
                  {"Content-Type": "application/x-www-form-urlencoded"})
    if not json.loads(resp).get("ok"):
        raise RuntimeError(resp)


# ---------- Instagram e página do Facebook (API oficial da Meta) ----------
META_HORARIOS = (9, 13, 19)            # posta no Facebook e no Threads às 9h, 13h e 19h (horário de Brasília)
INSTAGRAM_FEED = False                 # fotos automáticas de um produto só não vão para o feed do Instagram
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
    elif o["loja"] == "Amazon":
        linhas.append(f"💰 {VER_AMAZON}")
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


def fotos_redes(o):
    """Foto principal + até 3 extras da coluna imagens_extras (separadas por espaço, vírgula ou |)."""
    fotos = [o["imagem_url"]] if o.get("imagem_url", "").startswith("http") else []
    for u in re.split(r"[\s,|]+", o.get("imagens_extras", "")):
        if u.startswith("http") and u not in fotos:
            fotos.append(u)
    return fotos[:4]


def esperar_ig(cont_id):
    for _ in range(10):  # espera o Instagram processar a imagem
        st = json.loads(baixar(f"https://graph.facebook.com/{META_VERSAO}/{cont_id}?fields=status_code"
                               f"&access_token={urllib.parse.quote(token_pagina())}"))
        if st.get("status_code") == "FINISHED":
            return
        time.sleep(3)


def ig_carrossel(ig, fotos, legenda_ig):
    filhos = []
    for f in fotos:
        try:
            c = meta_post(f"{ig}/media", {"image_url": imagem_redes(f), "is_carousel_item": "true"})
        except Exception:  # noqa: BLE001
            c = meta_post(f"{ig}/media", {"image_url": f, "is_carousel_item": "true"})
        filhos.append(c["id"])
    for c in filhos:
        esperar_ig(c)
    cont = meta_post(f"{ig}/media", {"media_type": "CAROUSEL", "children": ",".join(filhos), "caption": legenda_ig})
    esperar_ig(cont["id"])
    meta_post(f"{ig}/media_publish", {"creation_id": cont["id"]})


def fb_varias_fotos(pagina, fotos, texto):
    ids = []
    for f in fotos:
        r = com_foto_boa({"imagem_url": f},
                         lambda img: meta_post(f"{pagina}/photos", {"url": img, "published": "false"}))
        ids.append(r["id"])
    dados = {"message": texto}
    for i, pid in enumerate(ids):
        dados[f"attached_media[{i}]"] = json.dumps({"media_fbid": pid})
    meta_post(f"{pagina}/feed", dados)


def postar_redes(o):
    feitos = []
    fotos = fotos_redes(o)
    if env("META_PAGE_ID"):
        pagina = env("META_PAGE_ID")
        if len(fotos) > 1:
            try:
                fb_varias_fotos(pagina, fotos, texto_redes(o, False))
            except Exception as e:  # noqa: BLE001
                print("Carrossel no Facebook falhou, postando 1 foto:", e)
                com_foto_boa(o, lambda img: meta_post(f"{pagina}/photos",
                                                      {"url": img, "caption": texto_redes(o, False)}))
        elif fotos:
            com_foto_boa(o, lambda img: meta_post(f"{pagina}/photos",
                                                  {"url": img, "caption": texto_redes(o, False)}))
        else:
            meta_post(f"{pagina}/feed", {"message": texto_redes(o, False), "link": o["link_afiliado"]})
        feitos.append("Facebook")
    if INSTAGRAM_FEED and env("META_IG_USER_ID") and fotos:
        ig = env("META_IG_USER_ID")
        feito = False
        if len(fotos) > 1:
            try:
                ig_carrossel(ig, fotos, texto_redes(o, True))
                feito = True
            except Exception as e:  # noqa: BLE001
                print("Carrossel no Instagram falhou, postando 1 foto:", e)
        if not feito:
            cont = com_foto_boa(o, lambda img: meta_post(f"{ig}/media",
                                                         {"image_url": img, "caption": texto_redes(o, True)}))
            esperar_ig(cont["id"])
            meta_post(f"{ig}/media_publish", {"creation_id": cont["id"]})
        feitos.append("Instagram")
    return feitos


def texto_threads(o):
    linhas = [f"🔥 {o['titulo']}"]
    if o.get("preco_antigo"):
        linhas.append(f"De R$ {o['preco_antigo']}")
    if o.get("preco"):
        artigo = "no" if o["loja"] == "Mercado Livre" else "na"
        linhas.append(f"💰 Por R$ {o['preco']} {artigo} {o['loja']}")
    elif o["loja"] == "Amazon":
        linhas.append(f"💰 {VER_AMAZON}")
    if o.get("cupom"):
        linhas.append(f"🎟️ Cupom: {o['cupom']}")
    linhas += ["", f"🛒 {o['link_afiliado']}", "", "Link de afiliado. Preço pode mudar. #achadinhos"]
    return "\n".join(linhas)[:500]


def postar_threads(o):
    tk = env("THREADS_TOKEN")
    base = "https://graph.threads.net/v1.0/me"
    dados = {"text": texto_threads(o), "access_token": tk}
    fotos = fotos_redes(o)
    if len(fotos) > 1:
        filhos = []
        for f in fotos:
            c = json.loads(baixar(f"{base}/threads", urllib.parse.urlencode(
                {"media_type": "IMAGE", "image_url": imagem_redes(f), "is_carousel_item": "true",
                 "access_token": tk}).encode()))
            filhos.append(c["id"])
        time.sleep(20)
        dados.update(media_type="CAROUSEL", children=",".join(filhos))
    elif fotos:
        dados.update(media_type="IMAGE", image_url=imagem_redes(fotos[0]))
    else:
        dados["media_type"] = "TEXT"
    cont = json.loads(baixar(f"{base}/threads", urllib.parse.urlencode(dados).encode()))
    time.sleep(20)  # a Meta pede ~30s para processar a mídia antes de publicar
    for _ in range(5):
        try:
            return json.loads(baixar(f"{base}/threads_publish",
                                     urllib.parse.urlencode({"creation_id": cont["id"], "access_token": tk}).encode()))
        except urllib.error.HTTPError:
            time.sleep(10)
    raise RuntimeError("Threads não publicou o post")


def livres_redes(ofertas, estado):
    """Ofertas ainda não postadas nas redes (nem o mesmo link, nem a mesma foto, nem o mesmo título)."""
    estado.setdefault("meta_postados", {})
    ja_img = set(estado.setdefault("meta_postados_img", []))
    ja_tit = set(estado.setdefault("meta_postados_tit", []))
    for x in ofertas:
        if x["link_afiliado"] in estado["meta_postados"]:
            if x.get("imagem_url"):
                ja_img.add(x["imagem_url"])
            ja_tit.add(normalizar(x.get("titulo")))
    ocupados = {p.get("link_afiliado") for p in estado.get("midia_pendente", [])}
    if os.path.exists(REDES_MANUAIS):  # produtos que já saíram em posts feitos fora do robô
        with open(REDES_MANUAIS, encoding="utf-8") as f:
            ocupados.update(link for links in json.load(f).values() for link in links)
    return [x for x in ofertas if x.get("status") != "vitrine"
            and x["link_afiliado"] not in estado["meta_postados"]
            and x["link_afiliado"] not in ocupados
            and not (x.get("imagem_url") and x["imagem_url"] in ja_img)
            and normalizar(x.get("titulo")) not in ja_tit]


def marcar_postado_redes(estado, o, agora):
    estado.setdefault("meta_postados", {})[o["link_afiliado"]] = agora.isoformat()
    img = set(estado.setdefault("meta_postados_img", []))
    tit = set(estado.setdefault("meta_postados_tit", []))
    if o.get("imagem_url"):
        img.add(o["imagem_url"])
    tit.add(normalizar(o.get("titulo")))
    estado["meta_postados_img"], estado["meta_postados_tit"] = sorted(img), sorted(tit)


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
PAGES = "https://vozzisolucoesdigitais.github.io/robo-achados/"   # de onde o Instagram baixa Reels e Stories
SITE = env("VITRINE_URL", PAGES).rstrip("/") + "/"                 # endereço público da vitrine (páginas e feed)


def oid(o):
    return hashlib.sha1(o["link_afiliado"].encode()).hexdigest()[:10]


def meta_pinterest():
    v = env("PINTEREST_VERIFY", "061599180005e5bb3466516de7b29d22")  # código público da conta do Rafael
    return f'<meta name="p:domain_verify" content="{html.escape(v)}"/>' if v else ""


def pixel():
    """Pixel da Meta (o mesmo do site): conta as visitas e os toques que levam às lojas. META_PIXEL_ID=0 desliga."""
    p = env("META_PIXEL_ID", "2177361983146196")  # código público, já aparece no site do Rafael
    if not p.isdigit() or p == "0":
        return ""
    return """<script>
if(!location.hostname.endsWith("github.io")){
!function(f,b,e,v,n,t,s){if(f.fbq)return;n=f.fbq=function(){n.callMethod?n.callMethod.apply(n,arguments):n.queue.push(arguments)};if(!f._fbq)f._fbq=n;n.push=n;n.loaded=!0;n.version="2.0";n.queue=[];t=b.createElement(e);t.async=!0;t.src=v;s=b.getElementsByTagName(e)[0];s.parentNode.insertBefore(t,s)}(window,document,"script","https://connect.facebook.net/en_US/fbevents.js");
fbq("init","%s");fbq("track","PageView");
document.addEventListener("click",function(e){
  var a=e.target.closest('a[rel~="sponsored"]');if(!a)return;
  var c=a.closest(".card"),h=document.querySelector("h1");
  fbq("trackCustom","CliqueLoja",{loja:c?c.dataset.loja:a.textContent.replace(/^Ver (no|na) /,""),produto:c?a.textContent:h?h.textContent:""});
});
}
</script>""" % p


def redirecionar(caminho=""):
    """Quem abrir o endereço antigo (GitHub Pages) vai para o novo. Sem VITRINE_URL, não faz nada."""
    if SITE == PAGES:
        return ""
    destino = json.dumps(SITE + caminho).replace("<", "\\u003c")
    return f'<script>if(location.hostname.endsWith("github.io"))location.replace({destino})</script>'


def gerar_paginas_e_feed(ofertas, agora, estado=None):
    """Uma página por produto (docs/p/<id>.html) + docs/feed.xml (RSS para o Pinterest publicar sozinho).
    Cada item leva pubDate = 1ª vez que entrou no feed (estado["feed_visto"]): sem data, o Pinterest parou de criar pins novos."""
    visto = (estado if estado is not None else {}).setdefault("feed_visto", {})
    import shutil
    pasta = os.path.join(AQUI, "docs", "p")
    shutil.rmtree(pasta, ignore_errors=True)
    os.makedirs(pasta, exist_ok=True)
    itens = []
    for o in ofertas[:2000]:
        if not o.get("imagem_url", "").startswith("http"):
            continue
        i, t = oid(o), html.escape(o["titulo"])
        antigo = f"<s>R$ {html.escape(o['preco_antigo'])}</s> " if o.get("preco_antigo") else ""
        preco = f"<b>R$ {html.escape(o['preco'])}</b>" if o.get("preco") else VER_AMAZON if o["loja"] == "Amazon" else ""
        cupom = f"<p>🎟️ Cupom: <b>{html.escape(o['cupom'])}</b></p>" if o.get("cupom") else ""
        pagina = f"""<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">{meta_pinterest()}{redirecionar(f'p/{i}.html')}{pixel()}
<title>{t} | Achados</title><meta property="og:title" content="{t}"><meta property="og:image" content="{html.escape(o['imagem_url'])}">
<link href="https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;700&family=Sora:wght@800&display=swap" rel="stylesheet">
<style>body{{font-family:"DM Sans",system-ui,sans-serif;max-width:480px;margin:auto;padding:16px;text-align:center;background:#f6ebdf;color:#1b1613}}
img{{width:100%;border-radius:24px;background:#fff;box-shadow:0 18px 30px -16px rgba(120,80,50,.45)}}s{{color:#5a4e47}}
b{{font:800 1.9em Sora,sans-serif;letter-spacing:-.04em;color:#c8141b}}
a{{color:#5a4e47}}a.btn{{display:block;margin:16px 0;padding:16px;border-radius:99px;background:#c8141b;color:#fff;font-weight:700;text-decoration:none}}
small{{color:#5a4e47}}</style></head><body>
<img src="{html.escape(o['imagem_url'])}" alt="{t}"><h1 style="font-size:1.2em">{t}</h1>
<p>{antigo}{preco}</p>{cupom}
<a class="btn" href="{html.escape(o['link_afiliado'])}" rel="nofollow sponsored noopener">Ver {'no' if o['loja'] == 'Mercado Livre' else 'na'} {html.escape(o['loja'])}</a>
<a href="../">Ver todas as ofertas</a><p><small>Link de afiliado. Preço pode mudar a qualquer momento.</small></p>
</body></html>"""
        with open(os.path.join(pasta, f"{i}.html"), "w", encoding="utf-8") as f:
            f.write(pagina)
        por = f" por R$ {o['preco']}" if o.get("preco") else ""
        desc = f"{o['titulo']}{por} {'no' if o['loja'] == 'Mercado Livre' else 'na'} {o['loja']}. Link de afiliado."
        quando = datetime.fromisoformat(visto.setdefault(i, agora.isoformat(timespec="seconds")))
        data = quando.strftime("%a, %d %b %Y %H:%M:%S %z")
        itens.append(f"<item><title>{t}</title><link>{SITE}p/{i}.html</link><guid isPermaLink=\"false\">{i}</guid><pubDate>{data}</pubDate>"
                     f"<description>{html.escape(desc)}</description>"
                     f"<enclosure url=\"{html.escape(o['imagem_url'])}\" type=\"image/jpeg\" length=\"0\"/></item>")
    rss = ('<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>'
           f"<title>Achados Shopee, Mercado Livre e Amazon</title><link>{SITE}</link>"
           "<description>Ofertas garimpadas todo dia</description>"
           f"<lastBuildDate>{agora.strftime('%a, %d %b %Y %H:%M:%S %z')}</lastBuildDate>"
           + "".join(itens[-200:]) + "</channel></rss>")
    with open(os.path.join(AQUI, "docs", "feed.xml"), "w", encoding="utf-8") as f:
        f.write(rss)


CATEGORIAS_JUNTAR = {"Escritório": "Home office", "Setup": "Setup gamer"}


def categoria(o):
    c = (o.get("categoria") or "").strip()
    return CATEGORIAS_JUNTAR.get(c, c)


def valor(preco):
    """"1.315,07" -> 1315.07; None se não for um preço."""
    m = re.fullmatch(r"(?:R\$)?\s*(\d{1,3}(?:\.\d{3})+|\d+)(?:[.,](\d{1,2}))?", (preco or "").strip())
    return float(f"{m[1].replace('.', '')}.{m[2] or 0}") if m else None


def gerar_vitrine(ofertas, agora, estado=None):
    gerar_paginas_e_feed([o for o in ofertas if o.get("status") != "vitrine"], agora, estado)
    cards = []
    for o in ordenar_vitrine(ofertas, agora)[:2000]:
        ate = preco_amazon_vale_ate(o, agora)
        img = (f'<img src="{html.escape(o["imagem_url"])}" alt="" loading="lazy" decoding="async">'
               if o.get("imagem_url", "").startswith("http") else '<div class="semfoto">🛍️</div>')
        antigo = f'<s>R$ {html.escape(o["preco_antigo"])}</s>' if o.get("preco_antigo") else ""
        preco = f'<b>R$ {html.escape(o["preco"])}</b>' if o.get("preco") else f'<b class="ver">{VER_AMAZON}</b>' if o["loja"] == "Amazon" else ""
        v, va = valor(o.get("preco")), valor(o.get("preco_antigo"))
        prazo = ""
        if ate:  # a página troca sozinha por VER_AMAZON quando o prazo acaba, mesmo se o robô atrasar
            v = valor(o["preco_conferido"])
            preco = (f'<b>R$ {html.escape(o["preco_conferido"])}</b>'
                     f'<small>Conferido em {ler_data(o["conferido_em"]).strftime("%d/%m às %H:%M")}. Pode mudar na loja.</small>')
            prazo = f' data-ate="{int(ate.timestamp())}"'
        queda = int((1 - v / va) * 100) if v and va else 0
        menos = f'<i>{queda}% a menos</i>' if queda >= 1 else ""
        cupom = f'<span class="cupom">Cupom {html.escape(o["cupom"])}</span>' if o.get("cupom") else ""
        loja = html.escape(o["loja"])
        cat = html.escape(categoria(o))
        cards.append(
            f'<article class="card" id="o{oid(o)}" data-loja="{loja}" data-cat="{cat}" data-preco="{v or ''}"{prazo}>'
            f'<span class="foto">{img}</span><span class="loja">{loja}</span>'
            f'<a class="titulo" href="{html.escape(o["link_afiliado"])}" target="_blank" rel="nofollow sponsored noopener">{html.escape(o["titulo"])}</a>'
            f'<span class="preco"><span class="antes">{antigo} {menos}</span> {preco}</span>{cupom}</article>')
    contagem = {}
    for o in ofertas:
        c = categoria(o)
        if c:
            contagem[c] = contagem.get(c, 0) + 1
    cats = "".join(f'<button data-c="{html.escape(c)}">{html.escape(c)}</button>'
                   for c in sorted(contagem, key=lambda c: -contagem[c]))
    modelo = open(MODELO, encoding="utf-8").read()
    redes = [("Instagram", env("LINK_INSTAGRAM", "https://www.instagram.com/achadosvozzi/")),
             ("Facebook", env("LINK_FACEBOOK", "https://www.facebook.com/1004891909370407")),
             ("Pinterest", env("LINK_PINTEREST", "https://br.pinterest.com/shopeemercadolivreamazon/")),
             ("Telegram", env("LINK_TELEGRAM", "https://t.me/+tm9Yv3GCIpQ5MjUx"))]  # grupo de ofertas
    botoes = "\n    ".join(f'<a href="{html.escape(u)}" target="_blank" rel="noopener">{n}</a>'
                          for n, u in redes if u.startswith("http"))
    links = {"{{BOTOES}}": botoes, "{{CATEGORIAS}}": cats, "{{HEAD_EXTRA}}": meta_pinterest() + redirecionar() + pixel(),
             "{{SITE}}": html.escape(SITE), "{{ATUALIZADO}}": agora.strftime("%d/%m/%Y às %H:%M"),
             "{{CARDS}}": "\n".join(cards) or '<p class="vazio">Novas ofertas em breve.</p>'}
    for k, v in links.items():
        modelo = modelo.replace(k, v)
    os.makedirs(os.path.dirname(VITRINE), exist_ok=True)
    with open(VITRINE, "w", encoding="utf-8") as f:
        f.write(modelo)


# ---------- Reels e Stories (o robô monta a arte/vídeo, publica no Pages e posta no passo seguinte) ----------
REELS_HORARIOS = (11, 17)               # 2 Reels por dia
STORIES_HORARIOS = (10, 15, 21)         # 3 Stories por dia
MIDIA_DIR = os.path.join(AQUI, "docs", "midia")


def vez_de(estado, agora, tipo, horarios):
    if env("MIDIA_FORCAR") == tipo:
        return True
    if agora.hour not in horarios:
        return False
    chave = agora.strftime("%Y-%m-%d-%H")
    if estado.get(f"{tipo}_ultimo") == chave:
        return False
    estado[f"{tipo}_ultimo"] = chave
    return True


def preparar_midia(ofertas, estado, agora):
    """Monta o Reels/Story da vez em docs/midia; o passo 'midia' do workflow posta depois do push."""
    import midia
    os.makedirs(MIDIA_DIR, exist_ok=True)
    pend = estado.setdefault("midia_pendente", [])
    usados = {p["arquivo"] for p in pend}
    for arq in os.listdir(MIDIA_DIR):  # apaga mídia com mais de 3 dias (já postada)
        cam = os.path.join(MIDIA_DIR, arq)
        if arq not in usados and time.time() - os.path.getmtime(cam) > 3 * 86400:
            os.remove(cam)
    for tipo, horarios in (("reel", REELS_HORARIOS), ("story", STORIES_HORARIOS)):
        if not vez_de(estado, agora, tipo, horarios):
            continue
        livres = [x for x in livres_redes(ofertas, estado) if x.get("imagem_url", "").startswith("http")]
        if tipo == "reel":  # Reels fica melhor com várias fotos
            livres.sort(key=lambda x: -len(fotos_redes(x)))
        o = alternar(livres, estado.get(f"{tipo}_ultima_loja"))
        if not o:
            print(f"AVISO: sem oferta nova para {tipo}.")
            continue
        nome = f"{tipo}-{agora.strftime('%Y%m%d-%H%M')}-{hashlib.md5(o['link_afiliado'].encode()).hexdigest()[:6]}"
        try:
            arq = nome + ".mp4"
            # rodízio: posts seguidos nunca saem com a mesma música nem com o mesmo cenário
            vez = estado.get("trilha_vez", 0)
            if tipo == "reel":
                midia.video_reel(o, fotos_redes(o), os.path.join(MIDIA_DIR, arq), vez)
            else:
                midia.video_story(o, os.path.join(MIDIA_DIR, arq), vez)
            estado["trilha_vez"] = vez + 1
            pend.append({"tipo": tipo, "arquivo": arq, "link_afiliado": o["link_afiliado"],
                         "titulo": o.get("titulo", ""), "imagem_url": o.get("imagem_url", ""),
                         "legenda": texto_redes(o, True), "loja": o.get("loja", ""), "tentativas": 0})
            print(f"{tipo} preparado:", arq, "->", o.get("titulo"))
        except Exception as e:  # noqa: BLE001
            print(f"Falha ao montar {tipo}:", e)
            estado.pop(f"{tipo}_ultimo", None)  # não perde o horário: a próxima execução dessa hora tenta de novo


def publicar_midia():
    """Roda depois do push: espera o arquivo aparecer no Pages e posta no Instagram."""
    estado = carregar_estado()
    pend = estado.get("midia_pendente", [])
    if not pend or not env("META_IG_USER_ID") or not env("META_PAGE_TOKEN"):
        return
    ig, agora, resto = env("META_IG_USER_ID"), datetime.now(BRT), []
    for p in pend:
        url = PAGES + "midia/" + p["arquivo"]
        try:
            for _ in range(30):  # até ~10 min para o Pages publicar
                try:
                    urllib.request.urlopen(urllib.request.Request(url, method="HEAD"), timeout=20)
                    break
                except Exception:  # noqa: BLE001
                    time.sleep(20)
            if p["tipo"] == "reel":
                cont = meta_post(f"{ig}/media", {"media_type": "REELS", "video_url": url,
                                                 "caption": p["legenda"], "share_to_feed": "true"})
            else:
                cont = meta_post(f"{ig}/media", {"media_type": "STORIES", "video_url": url})
            for _ in range(40):  # vídeo demora mais para processar
                st = json.loads(baixar(f"https://graph.facebook.com/{META_VERSAO}/{cont['id']}?fields=status_code"
                                       f"&access_token={urllib.parse.quote(token_pagina())}"))
                if st.get("status_code") == "FINISHED":
                    break
                if st.get("status_code") == "ERROR":
                    raise RuntimeError(f"Instagram recusou o vídeo: {st}")
                time.sleep(10)
            meta_post(f"{ig}/media_publish", {"creation_id": cont["id"]})
            marcar_postado_redes(estado, p, agora)
            estado[f"{p['tipo']}_ultima_loja"] = p.get("loja")
            print(f"{p['tipo']} postado:", p["titulo"])
        except Exception as e:  # noqa: BLE001
            p["tentativas"] = p.get("tentativas", 0) + 1
            print(f"Falha ao postar {p['tipo']} ({p['tentativas']}ª):", e)
            if p["tentativas"] < 3:
                resto.append(p)
    estado["midia_pendente"] = resto
    salvar_estado(estado)


def main():
    agora = datetime.now(BRT)
    estado = carregar_estado()
    atualizar_shopee(estado)
    ofertas = ler_planilha() + estado.get("shopee", [])   # planilha tem prioridade
    if ofertas:  # sem planilha ligada, mantém a vitrine que já está no ar
        gerar_vitrine(ofertas, agora, estado)
    dentro_do_horario = HORA_INICIO <= agora.hour < HORA_FIM
    o = escolher(ofertas, estado, agora) if dentro_do_horario else None
    if not dentro_do_horario:
        print("Fora do horário de postagem; só atualizei a vitrine.")
    elif not o:
        print("Nenhuma oferta nova na fila.")
    elif env("DRY_RUN") or not env("TELEGRAM_TOKEN"):
        print("[teste] postaria (nada foi postado nem marcado):\n" + legenda(o))
    else:
        try:
            postar_telegram(o)
            estado["postados"][o["link_afiliado"]] = agora.isoformat()
            estado["ultima_loja"] = o.get("loja")
            print("Postado:", o["titulo"])
        except Exception as e:  # noqa: BLE001  um erro do Telegram não pode travar a vitrine
            corpo = e.read().decode("utf-8", "replace") if hasattr(e, "read") else ""
            print("Telegram falhou:", o["titulo"], e, corpo)
            estado["telegram_erro"] = {"quando": agora.isoformat(), "titulo": o["titulo"], "erro": f"{e} {corpo}"[:500]}
    # Facebook e Threads: 3 vezes por dia, a oferta mais antiga ainda não postada nas redes
    if (env("META_PAGE_TOKEN") or env("THREADS_TOKEN")) and vez_das_redes(estado, agora):
        livres = livres_redes(ofertas, estado)
        if not livres:
            print("AVISO: não há oferta nova para as redes; nada foi postado para não repetir.")
        urgentes = [x for x in livres if x.get("status") == "agora"]  # pedidos do Rafael: postar primeiro
        rede = urgentes[0] if urgentes else alternar(livres, estado.get("meta_ultima_loja"))
        if rede:
            try:
                feitos = postar_redes(rede) if env("META_PAGE_TOKEN") else []
                if env("THREADS_TOKEN"):
                    try:
                        postar_threads(rede); feitos.append("Threads")
                        estado["threads_ultimo"] = {"quando": agora.isoformat(), "ok": True}
                    except Exception as e:
                        print("Falha no Threads:", e)
                        estado["threads_ultimo"] = {"quando": agora.isoformat(), "ok": False, "erro": str(e)[:300]}
                else:
                    estado["threads_ultimo"] = {"quando": agora.isoformat(), "ok": False, "erro": "THREADS_TOKEN vazio"}
                print("Redes:", feitos, "->", rede["titulo"])
                marcar_postado_redes(estado, rede, agora)
                estado["meta_ultima_loja"] = rede.get("loja")
            except Exception as e:
                print("Falha ao postar nas redes:", e)
    if env("META_PAGE_TOKEN") and env("META_IG_USER_ID") and dentro_do_horario:
        try:
            preparar_midia(ofertas, estado, agora)
        except Exception as e:  # noqa: BLE001
            print("Falha ao preparar Reels/Stories:", e)
    salvar_estado(estado)


if __name__ == "__main__":
    if sys.argv[1:] == ["midia"]:
        sys.exit(publicar_midia())
    sys.exit(main())
