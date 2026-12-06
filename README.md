# hok-video-render

Pipeline de video **9:16 (1080x1920)** para Shopee Video, rodando de graca no
**GitHub Actions**: Edge TTS (voz pt-BR) + FFmpeg, com entrega opcional no
**Google Drive**.

> Nao e uma VPS: o runner liga, gera o MP4, entrega e morre. Custo R$ 0 dentro
> dos minutos gratuitos.

## Como disparar

Aba **Actions -> Render Shopee Video -> Run workflow**:

| Campo | Obrigatorio | Descricao |
|---|---|---|
| product_name | sim | Nome do produto (vai no nome do arquivo) |
| product_url | nao | Link Shopee/ML - tenta baixar a foto principal |
| script | nao | Roteiro, **uma cena por linha**. Vazio usa o padrao de 5 cenas |
| voice | nao | Voz Edge TTS (padrao pt-BR-FranciscaNeural) |

## O que sai

- **Artifact** video-<produto> por 2 dias (download imediato).
- Se GOOGLE_TOKEN_JSON e GOOGLE_DRIVE_FOLDER_ID estiverem nos Secrets,
  o MP4 tambem vai para o Drive e o link aparece no resumo do run.

## Secrets (opcionais, so para o Drive)

- GOOGLE_TOKEN_JSON - JSON do OAuth (refresh_token + client_id + client_secret).
- GOOGLE_DRIVE_FOLDER_ID - id da pasta de destino no Drive.

Configure em **Settings -> Secrets and variables -> Actions**.
Nunca coloque esses valores no codigo.

## Roteiro padrao

PARE de postar / video sem IA
Foto do produto, / IA monta o video
Publique e marque como IA
Vincule o produto. / Salve este video
LINK NA DESCRICAO / Segue para mais

## Limitacoes conhecidas

- **Edge TTS** e o servico online do Microsoft Edge (nao-oficial). Funciona no
  runner; para uso comercial repetido, considere Azure AI Speech.
- O video nao inclui CTA de afiliado real - divulgacao e link sao voce quem
  coloca ao postar.
- Marque sempre "conteudo gerado por IA" no app da Shopee (regra da plataforma).
- Sem foto (product_url vazio ou falha de scraping), o video usa fundo liso.
