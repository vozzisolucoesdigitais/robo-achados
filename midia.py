"""Monta os vídeos com música de Stories e Reels (1080x1920) a partir das fotos do produto.

Usa Pillow para desenhar e o ffmpeg (já vem no Ubuntu do GitHub Actions) para o vídeo.
"""
import io, os, subprocess, tempfile, textwrap, urllib.request

from PIL import Image, ImageDraw, ImageFont

L, A = 1080, 1920
# trilha instrumental original do projeto (sem direitos de terceiros); repete até o fim do vídeo
TRILHA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "audio", "trilha.flac")
LARANJA = (238, 77, 45)
CINZA = (90, 90, 90)
FONTES = ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
          "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"]


def fonte(tam):
    for f in FONTES:
        if os.path.exists(f):
            return ImageFont.truetype(f, tam)
    return ImageFont.load_default(tam)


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
    import re
    m = re.search(r"mlstatic\.com/D_[A-Z_0-9]*?_(\d+-ML[AB]\d+_\d{6})-[A-Z]+\.jpg", url)
    return f"https://http2.mlstatic.com/D_NQ_NP_2X_{m.group(1)}-F.jpg" if m else url


def centralizar(d, y, texto, f, cor):
    w = d.textlength(texto, font=f)
    d.text(((L - w) / 2, y), texto, font=f, fill=cor)


def quadro(o, foto, rodape):
    """Uma tela vertical: foto do produto em cima, título e preço embaixo."""
    tela = Image.new("RGB", (L, A), "white")
    d = ImageDraw.Draw(tela)
    # tudo entre y=220 e y=1700: o Instagram cobre o topo (perfil) e o rodapé (legenda) dos Stories e Reels
    d.rectangle([0, 220, L, 340], fill=LARANJA)
    centralizar(d, 252, f"ACHADO {o.get('loja', '').upper()}", fonte(56), "white")
    esc = min(880 / foto.width, 880 / foto.height)  # amplia também fotos pequenas
    f = foto.resize((max(1, round(foto.width * esc)), max(1, round(foto.height * esc))), Image.LANCZOS)
    tela.paste(f, ((L - f.width) // 2, 370 + (880 - f.height) // 2))
    y = 1275
    for linha in textwrap.wrap(o.get("titulo", ""), 30)[:2]:
        centralizar(d, y, linha, fonte(48), (30, 30, 30))
        y += 62
    y += 20
    if o.get("preco_antigo"):
        t = f"De R$ {o['preco_antigo']}"
        ft = fonte(46)
        w = d.textlength(t, font=ft)
        x = (L - w) / 2
        d.text((x, y), t, font=ft, fill=CINZA)
        d.line([x, y + 28, x + w, y + 28], fill=CINZA, width=4)
        y += 64
    if o.get("preco"):
        centralizar(d, y, f"Por R$ {o['preco']}", fonte(88), LARANJA)
    elif o.get("loja") == "Amazon":
        centralizar(d, y, "Ver preço na Amazon", fonte(72), LARANJA)
    d.rectangle([90, 1600, L - 90, 1700], fill=(30, 30, 30))
    centralizar(d, 1622, rodape, fonte(48), "white")
    return tela


def montar_video(telas, segundos, destino):
    """Junta as telas num vídeo com a trilha tocando do começo ao fim."""
    total = segundos * len(telas)
    with tempfile.TemporaryDirectory() as tmp:
        lista = os.path.join(tmp, "lista.txt")
        with open(lista, "w") as f:
            for i, tela in enumerate(telas):
                p = os.path.join(tmp, f"q{i}.jpg")
                tela.save(p, "JPEG", quality=92)
                f.write(f"file '{p}'\nduration {segundos}\n")
            f.write(f"file '{p}'\n")  # o concat do ffmpeg precisa repetir o último quadro
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lista,
               "-stream_loop", "-1", "-i", TRILHA, "-map", "0:v", "-map", "1:a",
               "-vf", "fps=30,format=yuv420p", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
               "-af", f"afade=t=out:st={total - 1.2}:d=1.2", "-c:a", "aac", "-b:a", "128k", "-ar", "44100",
               "-t", str(total), "-movflags", "+faststart", destino]
        subprocess.run(cmd, check=True)


def video_story(o, destino):
    """Story em vídeo: foto não toca música no Instagram quando é postada pela API."""
    foto = baixar_foto(foto_alta(o["imagem_url"]))
    montar_video([quadro(o, foto, "Link na bio do perfil")], 15.0, destino)


def video_reel(o, fotos, destino, segundos=3.0):
    """Vídeo de ~3 s por foto (até 4 fotos), com arte de preço, para Reels."""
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
    telas = [quadro(o, im, "Comente EU QUERO" if i % 2 == 0 else "Link na bio") for i, im in enumerate(imgs)]
    montar_video(telas, segundos, destino)
