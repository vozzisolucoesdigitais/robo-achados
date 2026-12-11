# Robô de achados (grátis)

O robô lê a planilha **Ofertas - Achados (robô)** no Google Drive, posta 1 oferta a cada 30 minutos no grupo do Telegram (das 7h às 23h) e atualiza a vitrine única com as ofertas das três lojas. Tudo roda de graça no GitHub.

## Como funciona

1. Você cola na planilha as ofertas da Amazon e do Mercado Livre (e da Shopee, enquanto a API não sai), com `status` = `fila`.
2. A cada 30 minutos o GitHub roda o `robo.py`:
   - pega a próxima oferta que não foi postada nos últimos 3 dias;
   - posta no Telegram com foto, preço, cupom e botão "Ver na loja";
   - gera a vitrine `docs/index.html` com todas as ofertas, com filtro por loja.
3. Quando a Shopee liberar a Open API, basta colocar o AppID e a senha: o robô passa a buscar sozinho as ofertas mais vendidas com nota 4,5 ou mais.

## Colunas da planilha

| coluna | o que colocar |
| --- | --- |
| loja | Shopee, Amazon ou Mercado Livre |
| titulo | nome curto do produto |
| preco | preço atual, ex.: 59,90 |
| preco_antigo | preço "de", se tiver |
| link_afiliado | o link curto gerado no painel de afiliado |
| imagem_url | link da foto do produto (botão direito na foto > copiar endereço da imagem) |
| categoria | ex.: Home office |
| cupom | código do cupom, se tiver |
| status | `fila` para postar, `pausado` para pular |

## Configurar (uma vez, uns 15 minutos)

1. **Bot do Telegram:** no Telegram, fale com o @BotFather, envie `/newbot` e copie o token. Adicione o bot como administrador do grupo.
2. **Planilha:** Arquivo > Compartilhar > Publicar na Web > aba "Ofertas" > formato CSV > Publicar. Copie o link.
3. **GitHub:** crie um repositório **público** com estes arquivos. Precisa ser público porque o GitHub Pages grátis só funciona assim. Os tokens ficam nos Secrets e não aparecem para ninguém.
4. Em Settings > Secrets and variables > Actions, crie os secrets `TELEGRAM_TOKEN`, `TELEGRAM_CHAT_ID` e `PLANILHA_CSV_URL`. Depois, quando a Shopee liberar, crie também `SHOPEE_APP_ID` e `SHOPEE_SECRET`.
5. Em Variables, crie se quiser: `LINK_GRUPO_TELEGRAM`, `LINK_CANAL_WHATSAPP`, `LINK_INSTAGRAM` e `SHOPEE_PALAVRAS` (ex.: `home office,setup gamer,organizador escritorio`).
6. Em Settings > Pages, escolha a branch `main` e a pasta `/docs`. A vitrine fica em `https://SEU_USUARIO.github.io/NOME_DO_REPO/`.
7. Em Actions, abra "Robô de achados" e clique em "Run workflow" para testar.

## Testar no computador

```
PLANILHA_CSV_URL=ofertas.csv DRY_RUN=1 python3 robo.py
```

Com `DRY_RUN=1` nada é postado: o robô só mostra a mensagem que mandaria.

## Observações

- A parte da Shopee segue a documentação da Open API, mas só pode ser testada depois que a Shopee liberar o acesso.
- O WhatsApp fica de fora de propósito: automatizar exige um número separado (chip) e uma ferramenta paga.
