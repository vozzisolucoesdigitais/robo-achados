"""Monta os vídeos com música de Stories e Reels (1080x1920) a partir das fotos do produto.

O cenário 3D (pasta arte/) já vem pronto; aqui o produto é recortado e colocado em cima do pódio.
Usa Pillow, numpy e scipy para a imagem e o ffmpeg para o vídeo.
"""
import glob, hashlib, io, os, re, subprocess, urllib.request

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont
from scipy import ndimage

AQUI = os.path.dirname(os.path.abspath(__file__))
L, A, FPS = 1080, 1920, 30
# trilhas instrumentais originais do projeto (sem direitos de terceiros); cada uma repete até o fim do vídeo
TRILHAS = sorted(glob.glob(os.path.join(AQUI, "audio", "trilhas", "*.flac")))
CENARIOS = sorted(glob.glob(os.path.join(AQUI, "arte", "cenario-*.jpg")))
PRETO, MARROM, VERMELHO = (27, 22, 19), (90, 78, 71), (200, 20, 27)
MARGEM = 72
CHAO, CENTRO = 1108, 540            # onde o produto encosta no pódio (medido em arte/cenario.py)
CAIXA_L, CAIXA_A = 800, 590         # tamanho máximo do produto

# A frase do topo mostra a dor, e o produto é a solução. Vale para qualquer produto da categoria e não promete nada.
FRASES = {
    "casa": ["Falta praticidade na sua casa?", "Sua casa está pedindo uma ajuda?"],
    "tecnologia": ["Hora de dar um upgrade?", "Sua tecnologia parou no tempo?"],
    "home office": ["Seu escritório ainda está no improviso?", "Trabalha em casa sem conforto?"],
    "beleza": ["Quando foi seu último mimo?", "Que tal um tempo só para você?"],
    "móveis": ["Aquele canto ainda está vazio?", "Falta lugar para tudo em casa?"],
    "setup gamer": ["Seu setup parou no tempo?", "Falta algo no seu setup?"],
    "setup": ["Seu setup parou no tempo?", "Falta algo no seu setup?"],
    "mercado": ["Bateu aquela vontade?", "Sua despensa está vazia?"],
    "decoração": ["Seu cantinho anda sem graça?", "Quer dar vida nova ao ambiente?"],
    "saúde": ["Deixando o autocuidado para depois?"],
    "música": ["Quer mais música no seu dia?"],
    "games": ["Já sabe o que jogar no fim de semana?"],
    "esporte": ["Adiando o treino de novo?"],
    "viagem": ["Vai viajar e ainda falta algo?"],
    "pet": ["Seu pet merece um mimo?"],
    "livros": ["Qual vai ser sua próxima leitura?"],
    "infantil": ["Quer facilitar a rotina com as crianças?"],
    "brinquedos": ["Procurando um presente?"],
}


def fonte(nome, tam):
    return ImageFont.truetype(os.path.join(AQUI, "arte", "fontes", nome + ".ttf"), tam)


def baixar_foto(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 robo-achados"})
    with urllib.request.urlopen(req, timeout=30) as r:
        im = Image.open(io.BytesIO(r.read()))
        im.load()
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        fundo = Image.new("RGB", im.size, "white")
        fundo.paste(im, mask=im.split()[3])
        return fundo
    return im.convert("RGB")


def foto_alta(url):
    """Troca a foto pequena do Mercado Livre (448 px) pela de 1200 px."""
    m = re.search(r"mlstatic\.com/D_[A-Z_0-9]*?_(\d+-ML[AB]\d+_\d{6})-[A-Z]+\.jpg", url)
    return f"https://http2.mlstatic.com/D_NQ_NP_2X_{m.group(1)}-F.jpg" if m else url


def silhueta(claro):
    """Máscara do produto: tudo que não é fundo claro ligado à borda da foto, sem ciscos."""
    rotulos, _ = ndimage.label(claro)
    fora = np.unique(np.concatenate([rotulos[0], rotulos[-1], rotulos[:, 0], rotulos[:, -1]]))
    produto = ndimage.binary_opening(~np.isin(rotulos, fora[fora > 0]), iterations=2)
    rot, n = ndimage.label(produto)
    if not n:
        return produto
    areas = ndimage.sum(produto, rot, range(1, n + 1))
    return np.isin(rot, 1 + np.flatnonzero(areas > areas.max() * .02))


def recortar(foto):
    """Tira o fundo branco. Devolve None quando não dá para recortar bem (foto com cenário, vazada ou produto branco)."""
    a = np.asarray(foto).astype(np.int16)
    borda = np.concatenate([a[:4].reshape(-1, 3), a[-4:].reshape(-1, 3), a[:, :4].reshape(-1, 3), a[:, -4:].reshape(-1, 3)])
    if (borda.min(1) >= 246).mean() < .97:
        return None
    branco = a.min(2) >= 247
    produto = silhueta(branco)
    if produto.sum() < .06 * produto.size:
        return None
    # sombra clara da própria foto: some se estiver embaixo do produto; em outro lugar, é o produto que é claro
    sem_sombra = silhueta((a.min(2) >= 205) & (a.max(2) - a.min(2) <= 14))
    perdido = produto & ~sem_sombra
    if perdido.sum() > .012 * produto.sum():
        ys = np.flatnonzero(produto.any(1))
        limite = ys[0] + .72 * (ys[-1] - ys[0])
        if perdido[:int(limite)].sum() > .04 * produto.sum():
            return None
        produto = sem_sombra
    # encostado na beirada, o produto está cortado; peças bem menores são selos e ícones da propaganda
    if max(produto[0].mean(), produto[-1].mean(), produto[:, 0].mean(), produto[:, -1].mean()) > .08:
        return None
    rot, n = ndimage.label(produto)
    areas = ndimage.sum(produto, rot, range(1, n + 1))
    if areas.min() < .12 * areas.max():
        return None
    area = produto.sum()
    r = max(6, min(foto.size) // 50)
    fechado = ndimage.binary_fill_holes(ndimage.binary_closing(np.pad(produto, r), iterations=r))
    buracos = (branco & produto).sum() / area       # branco preso dentro do produto: fundo que sobraria
    entradas = 1 - area / fechado.sum()             # contorno comido: o branco do produto vazou para o fundo
    if buracos > .10 or entradas > .12:
        return None
    ys, xs = np.flatnonzero(produto.any(1)), np.flatnonzero(produto.any(0))
    if area > .993 * (ys[-1] - ys[0]) * (xs[-1] - xs[0]):  # é uma foto retangular com margem branca
        return None
    alfa = Image.fromarray((ndimage.binary_erosion(produto) * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(1))
    im = foto.copy()
    im.putalpha(alfa)
    return im.crop(alfa.point(lambda v: 255 * (v > 20)).getbbox())


def cartao(foto):
    """Foto que não dá para recortar vira um quadro de cantos arredondados, em pé no pódio."""
    cheio = foto.convert("L").point(lambda v: 255 * (v < 244)).getbbox()
    if cheio:                                       # tira a sobra de branco em volta do produto
        f = round(.05 * max(cheio[2] - cheio[0], cheio[3] - cheio[1]))
        foto = foto.crop((max(0, cheio[0] - f), max(0, cheio[1] - f), min(foto.width, cheio[2] + f), min(foto.height, cheio[3] + f)))
    esc = min(CAIXA_L * .86 / foto.width, CAIXA_A / foto.height)
    w, h = round(foto.width * esc), round(foto.height * esc)
    m = Image.new("L", (w * 2, h * 2), 0)
    ImageDraw.Draw(m).rounded_rectangle([0, 0, w * 2 - 1, h * 2 - 1], 72, fill=255)
    im = foto.resize((w, h), Image.LANCZOS)
    im.putalpha(m.resize((w, h), Image.LANCZOS))
    return im


def peca(foto):
    """Produto pronto para o pódio, com sombra, numa camada transparente do tamanho da tela."""
    im = recortar(foto)
    if im:
        esc = min(CAIXA_L / im.width, CAIXA_A / im.height)
        im = im.resize((max(1, round(im.width * esc)), max(1, round(im.height * esc))), Image.LANCZOS)
    else:
        im = cartao(foto)
    x, y = CENTRO - im.width // 2, CHAO - im.height
    sombra = Image.new("L", (L, A), 0)
    d = ImageDraw.Draw(sombra)
    pe = im.getchannel("A").crop((0, round(im.height * .94), im.width, im.height)).getbbox() or (0, 0, im.width, 0)
    d.ellipse([x + pe[0] - 8, CHAO - 13, x + pe[2] + 8, CHAO + 15], fill=120)  # só onde o produto encosta
    sombra = sombra.filter(ImageFilter.GaussianBlur(9))
    longe = Image.new("L", (L, A), 0)
    longe.paste(im.getchannel("A").point(lambda v: v * 46 // 255), (x + 22, y + 10))
    sombra = ImageChops.lighter(sombra, longe.resize((L // 4, A // 4)).filter(ImageFilter.GaussianBlur(6)).resize((L, A)))
    camada = Image.new("RGBA", (L, A), (74, 44, 26, 0))
    camada.putalpha(sombra)
    camada.alpha_composite(im, (x, y))
    return camada


def equilibrar(d, texto, f, largura, linhas):
    """Quebra sem deixar uma palavra sozinha na última linha."""
    certo = quebrar(d, texto, f, largura, linhas)
    while len(certo) == 2 and not certo[-1].endswith("..."):
        largura -= 20
        novo = quebrar(d, texto, f, largura, 3)
        if len(novo) != 2 or d.textlength(novo[0], font=f) < d.textlength(novo[1], font=f):
            break
        certo = novo
    return certo


def quebrar(d, texto, f, largura, linhas):
    """Quebra em até N linhas; se não couber, corta na palavra e põe reticências."""
    saida, atual = [], ""
    for p in texto.split():
        if atual and d.textlength(f"{atual} {p}", font=f) > largura:
            saida.append(atual)
            atual = p
        else:
            atual = f"{atual} {p}".strip()
    saida.append(atual)
    if len(saida) > linhas:
        ult = saida[linhas - 1].rstrip(" ,;-")
        while " " in ult and d.textlength(ult + "...", font=f) > largura:
            ult = ult.rsplit(" ", 1)[0].rstrip(" ,;-")
        saida = saida[:linhas - 1] + [ult + "..."]
    return saida


def tela(o, chamada, vez):
    """Cenário com todos os textos, ainda sem o produto."""
    im = Image.open(CENARIOS[vez % len(CENARIOS)]).convert("RGB")
    d = ImageDraw.Draw(im)
    larg = L - 2 * MARGEM
    # textos entre y=250 e y=1600: o Instagram cobre o topo (perfil) e o rodapé (legenda)
    frases = FRASES.get(o.get("categoria", "").strip().lower(), ["Procurando um bom achado?"])
    frase = frases[int(hashlib.md5(o.get("titulo", "").encode()).hexdigest(), 16) % len(frases)]
    f = fonte("Sora-ExtraBold", 62)
    y = 262
    for t in equilibrar(d, frase, f, larg - 60, 2):
        d.text((MARGEM, y), t, font=f, fill=PRETO)
        y += 70
    loja = o.get("loja", "")
    d.text((MARGEM, y + 12), f"Achado {'no' if loja == 'Mercado Livre' else 'na'} {loja}", font=fonte("DMSans-Medium", 36), fill=MARROM)

    f = fonte("DMSans-Bold", 42)
    linhas = equilibrar(d, o.get("titulo", ""), f, larg, 2)
    y = 1284 if len(linhas) > 1 else 1310
    for t in linhas:
        d.text((MARGEM, y), t, font=f, fill=PRETO)
        y += 50
    fc = fonte("DMSans-Bold", 34)
    wc = d.textlength(chamada, font=fc) + 60
    preco = "" if loja.lower() == "amazon" else o.get("preco")  # preço da Amazon não sai em post
    if preco:
        if o.get("preco_antigo"):
            fa = fonte("DMSans-Medium", 32)
            t = f"R$ {o['preco_antigo']}"
            d.text((MARGEM, y + 12), "De ", font=fa, fill=MARROM)
            x = MARGEM + d.textlength("De ", font=fa)
            d.text((x, y + 12), t, font=fa, fill=MARROM)
            d.line([x, y + 34, x + d.textlength(t, font=fa), y + 34], fill=MARROM, width=3)
        y += 48
        grande, tam = f"R$ {preco}", 108
    else:
        y += 24
        grande, tam = "Ver preço na Amazon" if loja == "Amazon" else "Ver preço na loja", 64
    fp = fonte("Sora-ExtraBold", tam)
    while d.textlength(grande, font=fp) > larg - wc - 24 and tam > 40:
        tam -= 2
        fp = fonte("Sora-ExtraBold", tam)
    base = y + 112
    d.text((MARGEM, base), grande, font=fp, fill=VERMELHO, anchor="ls")
    caixa = [L - MARGEM - wc, base - 62, L - MARGEM, base + 8]
    pilula = Image.new("L", (L * 2, 140), 0)
    ImageDraw.Draw(pilula).rounded_rectangle([caixa[0] * 2, 0, caixa[2] * 2, 139], 70, fill=255)
    im.paste(VERMELHO, (0, round(caixa[1])), pilula.resize((L, 70), Image.LANCZOS))
    d.text(((caixa[0] + caixa[2]) / 2, base - 27), chamada, font=fc, fill="white", anchor="mm")
    aviso = "#publi, link de afiliado." if not preco else "Preço pode mudar. #publi, link de afiliado."
    d.text((MARGEM, base + 34), aviso, font=fonte("DMSans-Medium", 26), fill=MARROM)
    logo = Image.open(os.path.join(AQUI, "arte", "logo.png")).convert("RGBA").getchannel("A").resize((39, 44), Image.LANCZOS)
    im.paste(PRETO, (L - MARGEM - 39, round(base) + 30), logo)
    return im


def suave(t):
    return 1 - (1 - min(1, max(0, t))) ** 3


def quadros(fundo, pecas, segundos):
    """Gera os quadros: o produto cresce de leve na entrada e, nos Reels, uma foto dá lugar à outra."""
    n, entra = round(segundos * FPS), 24
    for k, p in enumerate(pecas):
        parado = fundo.copy()
        parado.paste(p, mask=p)
        fixo = parado.tobytes()
        for i in range(n):
            if i >= entra:
                yield fixo
                continue
            t, q = suave((i + 1) / entra), fundo.copy()
            if k and i < 10:                             # a foto anterior sai
                ant = pecas[k - 1]
                q.paste(ant, mask=ant.getchannel("A").point(lambda v, c=1 - i / 10: round(v * c)))
            esc = .94 + .06 * t                          # a nova cresce a partir do ponto em que encosta no pódio
            w, h = round(L * esc), round(A * esc)
            m = p.resize((w, h), Image.BILINEAR)
            alfa = m.getchannel("A") if not k else m.getchannel("A").point(lambda v, c=t: round(v * c))
            q.paste(m, (round(CENTRO * (1 - esc)), round(CHAO * (1 - esc))), alfa)
            yield q.tobytes()


def montar_video(fundo, pecas, segundos, destino, trilha):
    """Junta os quadros num vídeo com a trilha tocando do começo ao fim."""
    total = segundos * len(pecas)
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{L}x{A}", "-r", str(FPS), "-i", "-",
           "-stream_loop", "-1", "-i", trilha, "-map", "0:v", "-map", "1:a",
           "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p", "-colorspace", "bt709", "-color_primaries", "bt709",
           "-color_trc", "bt709", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
           "-af", f"afade=t=out:st={total - 1.2}:d=1.2", "-c:a", "aac", "-b:a", "128k", "-ar", "44100",
           "-t", str(total), "-movflags", "+faststart", destino]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    try:
        for q in quadros(fundo, pecas, segundos):
            p.stdin.write(q)
    finally:
        p.stdin.close()
        codigo = p.wait()
    if codigo:
        raise RuntimeError(f"ffmpeg falhou ({codigo})")


def video_story(o, destino, vez):
    """Story em vídeo: foto não toca música no Instagram quando é postada pela API. 'vez' escolhe música e cenário."""
    foto = baixar_foto(foto_alta(o["imagem_url"]))
    montar_video(tela(o, "Link na bio", vez), [peca(foto)], 15.0, destino, TRILHAS[vez % len(TRILHAS)])


def video_reel(o, fotos, destino, vez, segundos=3.0):
    """Vídeo de ~3 s por foto (até 4 fotos), com o mesmo cenário e preço, para Reels."""
    imgs = []
    for u in fotos[:4]:
        try:
            imgs.append(baixar_foto(foto_alta(u)))
        except Exception as e:  # noqa: BLE001
            print("foto do reel falhou:", u, e)
    if not imgs:
        raise RuntimeError("sem fotos para o reel")
    if len(imgs) == 1:
        segundos = 10.0
    montar_video(tela(o, "Comente EU QUERO", vez), [peca(i) for i in imgs], segundos, destino, TRILHAS[vez % len(TRILHAS)])
