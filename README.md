# Monitore

Aplicação web de análise de sentimentos de personagens a partir de publicações
do Instagram. Dashboard com percentuais clicáveis, três gráficos de barras
(negativo, neutro e positivo), tema claro/escuro, monitores configuráveis
(nome + palavras-chave + período dia/semana/mês) e exportação CSV.

## Como subir na Vercel (persistência com Neon)

1. Crie um projeto no Neon (neon.tech) e copie a connection string.
2. Suba estes arquivos **descompactados** para um repositório no GitHub
   (`app.py`, `templates/`, `static/`, `api/index.py`, `vercel.json`,
   `requirements.txt`, `README.md` na raiz).
3. Na Vercel, importe o repositório.
4. Em Settings > Environment Variables, crie:
   - `DATABASE_URL` = connection string do Neon (nunca vai para o GitHub)
   - `COLETA_TOKEN` = um código secreto inventado por você
5. Faça o deploy. Na primeira abertura, o sistema cria as tabelas e o
   monitor inicial do Bruno Reis com os agregados de 15/11 a 15/12/2026
   (amostra de 250 publicações: 60% negativo, 18% neutro, 22% positivo).

Sem `DATABASE_URL`, roda com SQLite local (só para teste no computador).

## Coleta diária

A análise é feita fora da Vercel (pelo Camarada Muse, todo dia de madrugada,
sobre o dia anterior fechado) e enviada para a porta do aplicativo:

POST /api/coletas
Cabeçalho: X-Coleta-Token: <COLETA_TOKEN>
Corpo JSON: {"monitor": "Bruno Reis", "dia": "2026-12-15",
  "publicacoes": [{"link": "...", "autor": "...", "publicado_em": "...",
    "classificacao": "negativo|neutro|positivo", "tema": "...",
    "motivo": "...", "termo_busca": "...", "curtidas": 0, "comentarios": 0}]}

Publicações duplicadas pelo link são ignoradas. No futuro, o módulo de
classificação pode ser trocado pela API da OpenRouter sem mudar o dashboard.

## Rodar local

pip install -r requirements.txt
python app.py
Abra http://127.0.0.1:5000


