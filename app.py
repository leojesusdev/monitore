import csv, io, os, sqlite3
from datetime import datetime, timezone
from flask import Flask, Response, abort, g, redirect, render_template, request, url_for

app = Flask(__name__)
DATABASE_URL = os.environ.get("DATABASE_URL", "")
COLETA_TOKEN = os.environ.get("COLETA_TOKEN", "")

SEMANAS_BRUNO = [
    ("2026-11-15", 33, 6, 11), ("2026-11-22", 18, 10, 22),
    ("2026-11-29", 33, 10, 7), ("2026-12-06", 32, 8, 10),
    ("2026-12-13", 34, 12, 4),
]
PALAVRAS_BRUNO = ["Bruno Reis", "prefeito de Salvador", "Prefeitura de Salvador",
                  "vice-prefeita", "saúde", "UPA", "posto de saúde",
                  "saúde da família", "limpeza urbana", "transporte público", "educação"]


def conectar():
    if DATABASE_URL:
        import psycopg
        from psycopg.rows import dict_row
        return psycopg.connect(DATABASE_URL, row_factory=dict_row)
    caminho = os.path.join(os.path.dirname(__file__), "monitor.db")
    con = sqlite3.connect(caminho)
    con.row_factory = sqlite3.Row
    return con


def db():
    if "db" not in g:
        g.db = conectar()
    return g.db


@app.teardown_appcontext
def fechar(_exc):
    con = g.pop("db", None)
    if con:
        con.close()


def q(sql):
    return sql.replace("?", "%s") if DATABASE_URL else sql


def executar(sql, params=()):
    cur = db().execute(q(sql), params)
    return cur


def buscar(sql, params=()):
    return [dict(r) for r in executar(sql, params).fetchall()]


def buscar_um(sql, params=()):
    r = executar(sql, params).fetchone()
    return dict(r) if r else None


def init_db():
    con = conectar()
    tipo_id = "SERIAL PRIMARY KEY" if DATABASE_URL else "INTEGER PRIMARY KEY AUTOINCREMENT"
    tabelas = [
        f"""CREATE TABLE IF NOT EXISTS monitores(
            id {tipo_id}, nome TEXT NOT NULL, periodo TEXT NOT NULL DEFAULT 'dia', favorito INTEGER DEFAULT 0,
            criado_em TEXT NOT NULL)""",
        f"""CREATE TABLE IF NOT EXISTS palavras_chave(
            id {tipo_id}, monitor_id INTEGER NOT NULL, termo TEXT NOT NULL)""",
        f"""CREATE TABLE IF NOT EXISTS publicacoes(
            id {tipo_id}, monitor_id INTEGER NOT NULL, link TEXT NOT NULL UNIQUE,
            autor TEXT, publicado_em TEXT, classificacao TEXT NOT NULL,
            tema TEXT, motivo TEXT, termo_busca TEXT,
            curtidas INTEGER DEFAULT 0, comentarios INTEGER DEFAULT 0,
            coletado_em TEXT NOT NULL)""",
        f"""CREATE TABLE IF NOT EXISTS agregados(
            id {tipo_id}, monitor_id INTEGER NOT NULL, inicio TEXT NOT NULL,
            negativos INTEGER NOT NULL, neutros INTEGER NOT NULL,
            positivos INTEGER NOT NULL, coletado_em TEXT NOT NULL,
            UNIQUE(monitor_id, inicio))""",
        f"""CREATE TABLE IF NOT EXISTS coletas(
            id {tipo_id}, monitor_id INTEGER NOT NULL, dia TEXT NOT NULL,
            quantidade INTEGER NOT NULL, coletado_em TEXT NOT NULL)""",
    ]
    for t in tabelas:
        con.execute(t)
    if DATABASE_URL:
        con.execute("ALTER TABLE monitores ADD COLUMN IF NOT EXISTS favorito INTEGER DEFAULT 0")
    else:
        try:
            con.execute("ALTER TABLE monitores ADD COLUMN favorito INTEGER DEFAULT 0")
        except Exception:
            pass
    con.commit()
    con.close()


init_db()


def criar_exemplo_bruno():
    agora = datetime.now(timezone.utc).isoformat()
    if DATABASE_URL:
        mid = executar("INSERT INTO monitores(nome,periodo,favorito,criado_em) VALUES(?,?,1,?) RETURNING id",
                       ("Bruno Reis", "mes", agora)).fetchone()["id"]
    else:
        mid = executar("INSERT INTO monitores(nome,periodo,favorito,criado_em) VALUES(?,?,1,?)",
                       ("Bruno Reis", "mes", agora)).lastrowid
    for termo in PALAVRAS_BRUNO:
        executar("INSERT INTO palavras_chave(monitor_id,termo) VALUES(?,?)", (mid, termo))
    for inicio, neg, neu, pos in SEMANAS_BRUNO:
        executar("INSERT INTO agregados(monitor_id,inicio,negativos,neutros,positivos,coletado_em)"
                 " VALUES(?,?,?,?,?,?)", (mid, inicio, neg, neu, pos, agora))
    db().commit()
    return mid


def dados_monitor(monitor_id, periodo="mes"):
    monitor = buscar_um("SELECT * FROM monitores WHERE id=?", (monitor_id,))
    if not monitor:
        abort(404)
    palavras = [r["termo"] for r in buscar(
        "SELECT termo FROM palavras_chave WHERE monitor_id=? ORDER BY id", (monitor_id,))]
    agregados = buscar(
        "SELECT * FROM agregados WHERE monitor_id=? ORDER BY inicio", (monitor_id,))
    posts = buscar(
        "SELECT * FROM publicacoes WHERE monitor_id=? ORDER BY publicado_em DESC", (monitor_id,))
    if posts and periodo in ("dia", "semana"):
        # Recorte temporal a partir da publicação mais recente da amostra.
        from datetime import date, timedelta
        datas = []
        for post in posts:
            try:
                datas.append(date.fromisoformat(str(post["publicado_em"])[:10]))
            except ValueError:
                pass
        if datas:
            referencia = max(datas)
            limite = referencia if periodo == "dia" else referencia - timedelta(days=6)
            posts = [post for post in posts
                     if str(post["publicado_em"])[:10] >= limite.isoformat()]
            agregados = []
    if posts:
        neg = sum(1 for p in posts if p["classificacao"] == "negativo")
        neu = sum(1 for p in posts if p["classificacao"] == "neutro")
        pos = sum(1 for p in posts if p["classificacao"] == "positivo")
    else:
        neg = sum(a["negativos"] for a in agregados)
        neu = sum(a["neutros"] for a in agregados)
        pos = sum(a["positivos"] for a in agregados)
    total = neg + neu + pos
    pct = lambda v: round(v * 100 / total) if total else 0
    if posts and not agregados:
        # Agrupa as publicações detalhadas por semana para os gráficos.
        from collections import OrderedDict
        from datetime import date, timedelta
        grupos = OrderedDict()
        for post in sorted(posts, key=lambda x: x["publicado_em"] or ""):
            try:
                d = date.fromisoformat(str(post["publicado_em"])[:10])
            except ValueError:
                continue
            inicio = d - timedelta(days=d.weekday())
            g = grupos.setdefault(inicio, {"negativos": 0, "neutros": 0, "positivos": 0})
            g[{"negativo": "negativos", "neutro": "neutros",
               "positivo": "positivos"}[post["classificacao"]]] += 1
        agregados = [{"inicio": i.isoformat(), **g} for i, g in grupos.items()]
    semanas = []
    for a in agregados:
        t = a["negativos"] + a["neutros"] + a["positivos"]
        semanas.append({
            "rotulo": a["inicio"][8:10] + "/" + a["inicio"][5:7],
            "neg": round(a["negativos"] * 100 / t) if t else 0,
            "neu": round(a["neutros"] * 100 / t) if t else 0,
            "pos": round(a["positivos"] * 100 / t) if t else 0,
            "n_neg": a["negativos"], "n_neu": a["neutros"],
            "n_pos": a["positivos"], "total": t,
        })
    # Gráfico acumulado: cada ponto soma até aquela semana e o último
    # ponto é exatamente o percentual do cartão.
    acumulado = {"neg": 0, "neu": 0, "pos": 0, "total": 0}
    for sem in semanas:
        for chave in ("neg", "neu", "pos"):
            acumulado[chave] += sem["n_" + chave]
        acumulado["total"] += sem["total"]
        for chave in ("neg", "neu", "pos"):
            sem[chave] = round(100 * acumulado[chave] / acumulado["total"]) if acumulado["total"] else 0
    n = len(semanas)
    for i, sem in enumerate(semanas):
        sem["x"] = 60 + (520 * i / (n - 1) if n > 1 else 260)
        for chave in ("neg", "neu", "pos"):
            sem["y_" + chave] = 175 - sem[chave] * 1.3
    medias = {}
    for chave, total_chave in (("neg", "neg"), ("neu", "neu"), ("pos", "pos")):
        media_pct = round(100 * sum(sem["n_" + chave] for sem in semanas) / max(1, sum(sem["total"] for sem in semanas)))
        medias[chave] = {"pct": media_pct, "y": 175 - media_pct * 1.3}
    return monitor, palavras, posts, semanas, {
        "neg": neg, "neu": neu, "pos": pos, "total": total,
        "pct_neg": pct(neg), "pct_neu": pct(neu), "pct_pos": pct(pos), "medias": medias}


@app.route("/")
def index():
    monitores = buscar("SELECT * FROM monitores ORDER BY favorito DESC, id")
    if not monitores:
        return render_template("onboarding.html")
    padrao = next((m["id"] for m in monitores if m.get("favorito")), monitores[0]["id"])
    monitor_id = request.args.get("monitor", padrao, type=int)
    periodo = request.args.get("periodo")
    if periodo not in ("dia", "semana", "mes"):
        escolhido = next((m for m in monitores if m["id"] == monitor_id), None)
        periodo = escolhido["periodo"] if escolhido and escolhido["periodo"] in ("dia", "semana", "mes") else "mes"
    monitor, palavras, posts, semanas, resumo = dados_monitor(monitor_id, periodo)
    filtro = request.args.get("sentimento", "")
    posts_filtrados = [p for p in posts if not filtro or p["classificacao"] == filtro]
    return render_template("index.html", monitores=monitores, monitor=monitor,
                           palavras=palavras, posts=posts_filtrados, semanas=semanas,
                           resumo=resumo, filtro=filtro, periodo=periodo,
                           cancelado=request.args.get("cancelado") == "1")


@app.route("/monitores", methods=["POST"])
def criar_monitor():
    nome = request.form.get("nome", "").strip()
    periodo = request.form.get("periodo", "dia")
    termos = [t.strip() for t in request.form.get("palavras", "").replace("\n", ",").split(",") if t.strip()]
    if not nome:
        return redirect(url_for("index"))
    # Mesmo nome e mesmos filtros: abre o monitoramento que já existe.
    for existente in buscar("SELECT * FROM monitores WHERE lower(nome)=lower(?)", (nome,)):
        filtros = sorted(r["termo"].lower() for r in buscar(
            "SELECT termo FROM palavras_chave WHERE monitor_id=?", (existente["id"],)))
        if filtros == sorted(t.lower() for t in termos):
            return redirect(url_for("index", monitor=existente["id"], periodo=periodo))
    agora = datetime.now(timezone.utc).isoformat()
    primeiro = buscar_um("SELECT COUNT(*) AS n FROM monitores")["n"] == 0
    favorito = 1 if primeiro or request.form.get("favorito") else 0
    if DATABASE_URL:
        mid = executar("INSERT INTO monitores(nome,periodo,favorito,criado_em) VALUES(?,?,?,?) RETURNING id",
                       (nome, periodo, favorito, agora)).fetchone()["id"]
    else:
        mid = executar("INSERT INTO monitores(nome,periodo,favorito,criado_em) VALUES(?,?,?,?)",
                       (nome, periodo, favorito, agora)).lastrowid
    for termo in termos:
        executar("INSERT INTO palavras_chave(monitor_id,termo) VALUES(?,?)", (mid, termo))
    db().commit()
    return redirect(url_for("index", monitor=mid))


@app.route("/exemplo", methods=["POST"])
def exemplo():
    mid = criar_exemplo_bruno()
    return redirect(url_for("index", monitor=mid))


@app.route("/excluir/<int:monitor_id>", methods=["POST"])
def excluir(monitor_id):
    executar("DELETE FROM publicacoes WHERE monitor_id=?", (monitor_id,))
    executar("DELETE FROM palavras_chave WHERE monitor_id=?", (monitor_id,))
    executar("DELETE FROM agregados WHERE monitor_id=?", (monitor_id,))
    executar("DELETE FROM coletas WHERE monitor_id=?", (monitor_id,))
    executar("DELETE FROM monitores WHERE id=?", (monitor_id,))
    return redirect(url_for("index"))


@app.route("/favoritar/<int:monitor_id>", methods=["POST"])
def favoritar(monitor_id):
    atual = buscar_um("SELECT favorito FROM monitores WHERE id=?", (monitor_id,))
    novo = 0 if atual and atual.get("favorito") else 1
    executar("UPDATE monitores SET favorito=? WHERE id=?", (novo, monitor_id))
    db().commit()
    return redirect(url_for("index", monitor=monitor_id))


@app.route("/exportar.csv")
def exportar_csv():
    monitor_id = request.args.get("monitor", 1, type=int)
    monitor, _palavras, posts, semanas, resumo = dados_monitor(monitor_id)
    saida = io.StringIO()
    w = csv.writer(saida, delimiter=";")
    w.writerow(["monitor", monitor["nome"]])
    w.writerow(["negativos", resumo["neg"], "neutros", resumo["neu"],
                "positivos", resumo["pos"], "total", resumo["total"]])
    w.writerow([])
    w.writerow(["link", "autor", "publicado_em", "classificacao", "tema",
                "motivo", "termo_busca", "curtidas", "comentarios"])
    for p in posts:
        w.writerow([p["link"], p["autor"], p["publicado_em"], p["classificacao"],
                    p["tema"], p["motivo"], p["termo_busca"], p["curtidas"], p["comentarios"]])
    return Response(saida.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=monitore.csv"})


@app.route("/api/status")
def status_monitor():
    monitor_id = request.args.get("monitor", type=int)
    total = buscar_um("SELECT COUNT(*) AS n FROM publicacoes WHERE monitor_id=?",
                      (monitor_id,))["n"] if monitor_id else 0
    return {"monitor": monitor_id, "publicacoes": total}


@app.route("/api/monitores")
def listar_monitores():
    """Lista monitores para a coleta externa saber o que pesquisar."""
    if not COLETA_TOKEN or request.headers.get("X-Coleta-Token") != COLETA_TOKEN:
        return {"erro": "token inválido"}, 401
    monitores = buscar("SELECT * FROM monitores ORDER BY id")
    for m in monitores:
        m["filtros"] = [r["termo"] for r in buscar(
            "SELECT termo FROM palavras_chave WHERE monitor_id=?", (m["id"],))]
        m["publicacoes"] = buscar_um(
            "SELECT COUNT(*) AS n FROM publicacoes WHERE monitor_id=?", (m["id"],))["n"]
    return {"monitores": monitores}


@app.route("/api/coletas", methods=["POST"])
def receber_coleta():
    """Porta de entrada da coleta diária (Muse ou, no futuro, OpenRouter).

    Exige o cabeçalho X-Coleta-Token igual à variável COLETA_TOKEN da Vercel.
    Corpo JSON: {"monitor": "Bruno Reis", "dia": "2026-12-15",
                 "publicacoes": [{"link": "...", "autor": "...",
                   "publicado_em": "...", "classificacao": "negativo|neutro|positivo",
                   "tema": "...", "motivo": "...", "termo_busca": "...",
                   "curtidas": 0, "comentarios": 0}]}
    """
    if not COLETA_TOKEN or request.headers.get("X-Coleta-Token") != COLETA_TOKEN:
        return {"erro": "token inválido"}, 401
    dados = request.get_json(force=True, silent=True) or {}
    monitor = buscar_um("SELECT * FROM monitores WHERE nome=?", (dados.get("monitor", ""),))
    if not monitor:
        return {"erro": "monitor não encontrado"}, 404
    agora = datetime.now(timezone.utc).isoformat()
    inseridas = 0
    for p in dados.get("publicacoes", []):
        if p.get("classificacao") not in ("negativo", "neutro", "positivo") or not p.get("link"):
            continue
        conflito = "ON CONFLICT (link) DO NOTHING" if DATABASE_URL else ""
        sql = ("INSERT OR IGNORE INTO publicacoes" if not DATABASE_URL else "INSERT INTO publicacoes")
        cur = executar(
            f"""{sql}(monitor_id,link,autor,publicado_em,classificacao,tema,motivo,
                termo_busca,curtidas,comentarios,coletado_em)
                VALUES(?,?,?,?,?,?,?,?,?,?,?) {conflito}""",
            (monitor["id"], p["link"], p.get("autor"), p.get("publicado_em"),
             p["classificacao"], p.get("tema"), p.get("motivo"), p.get("termo_busca"),
             p.get("curtidas", 0), p.get("comentarios", 0), agora))
        inseridas += cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0
    executar("INSERT INTO coletas(monitor_id,dia,quantidade,coletado_em) VALUES(?,?,?,?)",
             (monitor["id"], dados.get("dia", ""), inseridas, agora))
    db().commit()
    return {"inseridas": inseridas}


if __name__ == "__main__":
    app.run(debug=True, port=5000)
