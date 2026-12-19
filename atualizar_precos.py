"""Feira Certa: baixa os encartes das lojas e gera precos.json para o app.

Roda sozinho todo dia (GitHub Actions) ou à mão:  python atualizar_precos.py
Precisa do pacote Python `pdfplumber` (pip install pdfplumber).
"""
import json, re, sys, urllib.parse, urllib.request
from datetime import datetime, timezone, timedelta
from pathlib import Path

BASE = "https://ofertas.novoatacarejo.com"
CIDADES = ["paulista", "recife"]  # todas as lojas dessas cidades
# ids antigos do app (preços que elas já anotaram continuam valendo)
ID_APP = {"paulista-centro": "paulista", "dois-irmaos": "doisirmaos"}
UA = {"User-Agent": "Mozilla/5.0 (Feira Certa, app pessoal de lista de compras)"}
BRT = timezone(timedelta(hours=-3))
SAIDA = Path(__file__).with_name("precos.json")

UNIDADE = {"cada", "kg", "unidade", "a granel", "un", "pacote", "pct"}


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
        return r.read()


def api(endpoint):
    d = json.loads(get(f"{BASE}/api-proxy.php?endpoint={urllib.parse.quote(endpoint, safe='')}"))
    return d.get("data") or []


def ler_pdf(dados):
    """Lê o encarte pela POSIÇÃO das palavras: cada preço grande fica com o
    nome escrito à esquerda dele, na mesma altura (mesmo quadrinho)."""
    import io, pdfplumber
    itens = []
    with pdfplumber.open(io.BytesIO(dados)) as pdf:
        for pg in pdf.pages:
            ws = [w for w in pg.extract_words(extra_attrs=["size"]) if w["top"] < pg.height * 0.95]
            usados, ancoras = set(), []
            for w in ws:
                m = re.fullmatch(r"(\d{1,4}),(\d{2})", w["text"])
                if w["size"] >= 16 and m:  # "7,58" numa palavra só
                    grupo, inteiro, cent = [w], m.group(1), m.group(2)
                elif w["size"] >= 16 and re.fullmatch(r"\d{1,4}", w["text"]):
                    # "7" grande + ",58" (ou "," e "58") menor logo à direita
                    viz = sorted([v for v in ws if v is not w and id(v) not in usados
                                  and w["x1"] - 3 <= v["x0"] <= w["x1"] + 45
                                  and w["top"] - 6 <= v["top"] <= w["bottom"]
                                  and re.fullmatch(r",\d{2}|,|\d{2}", v["text"])], key=lambda v: v["x0"])
                    t = "".join(v["text"] for v in viz[:2])
                    m2 = re.match(r",(\d{2})", t)
                    if not m2:
                        continue
                    grupo = [w] + viz[: 1 if viz[0]["text"].startswith(",") and len(viz[0]["text"]) == 3 else 2]
                    inteiro, cent = w["text"], m2.group(1)
                else:
                    continue
                if any(id(g) in usados for g in grupo):
                    continue
                for g in grupo:
                    usados.add(id(g))
                ancoras.append({"valor": float(f"{inteiro}.{cent}"), "grupo": grupo})
            if not ancoras:
                continue
            # o texto legal do rodapé começa em "Ofertas válidas..."
            legal = min([w["top"] for i, w in enumerate(ws[:-1]) if w["text"] == "Ofertas" and ws[i + 1]["text"].startswith("válid")] or [pg.height])
            linhas_pg = {}
            for w in ws:
                linhas_pg.setdefault(round(w["top"] / 3), []).append(w)
            # linhas compridas de letra miúda no pé da página também são texto legal
            legal = min([legal] + [l[0]["top"] for l in linhas_pg.values() if len(l) >= 12 and l[0]["top"] > pg.height * 0.6])
            for a in ancoras:
                g = a["grupo"]
                a["x0"], a["top"], a["bot"], a["xr"] = min(w["x0"] for w in g), min(w["top"] for w in g), max(w["bottom"] for w in g), max(w["x1"] for w in g)
                a["nome"] = []
            # cada palavra vai para o preço cujo quadrinho a contém (nome à esquerda
            # ou acima-à-esquerda do preço); havendo dois, o canto mais próximo
            for w in ws:
                if id(w) in usados or w["top"] >= legal or w["size"] >= 16:
                    continue
                cx, cy = (w["x0"] + w["x1"]) / 2, (w["top"] + w["bottom"]) / 2
                cand = [a for a in ancoras if a["x0"] - 130 <= w["x0"] and w["x1"] <= a["xr"] + 5
                        and a["top"] - 60 <= w["top"] <= a["bot"] + 28]
                if cand:
                    min(cand, key=lambda a: (a["x0"] - cx) ** 2 + (a["top"] - cy) ** 2)["nome"].append(w)
            for a in ancoras:
                ax0, atop, abot, axr = a["x0"], a["top"], a["bot"], a["xr"]
                nome_ws = a["nome"]
                unid = [w["text"].lower() for w in ws if ax0 - 5 <= w["x0"] <= axr + 25 and atop <= w["top"] <= abot + 18]
                un = "kg" if "kg" in unid else "un"
                ws_ = [w for w in nome_ws if w["text"] not in ("R$", "RS", "|", "De", "Por") and w["text"].lower() not in UNIDADE]
                if not ws_:
                    continue
                maior = max(round(w["size"]) for w in ws_)
                linhas = lambda xs: " ".join(w["text"] for w in sorted(xs, key=lambda w: (round(w["top"] / 4), w["x0"])))
                nome = linhas([w for w in ws_ if round(w["size"]) >= maior])
                tam = linhas([w for w in ws_ if round(w["size"]) < maior])
                if re.search(r"[A-Za-zÀ-ú]{3}", nome):
                    itens.append({"nome": nome.strip(), "tamanho": tam.strip(), "un": un, "valor": a["valor"]})
    return [i for i in itens if 0.2 <= i["valor"] <= 3000]


def main():
    agora = datetime.now(BRT)
    pdfs = {}
    saida = {"versao": 2, "atualizado": agora.isoformat(timespec="minutes"), "encartes": {}, "lojas": {}}
    for cidade in CIDADES:
        for lj in api(f"/cidades/{cidade}/lojas"):
            if lj.get("marca") not in (None, "MA"):
                continue
            idsite = lj["idloja"]
            idapp = ID_APP.get(idsite.lower(), idsite.lower())
            nome = re.sub(r"^Novo Atacarejo\s*", "", lj.get("nome_exibicao") or idsite).strip() or idsite
            usados = []
            for e in api(f"/encartes/pe/{cidade}/{idsite}?marca=MA"):
                fim = datetime.strptime(e["validade"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=BRT)
                ini = datetime.strptime(e["inicio"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=BRT)
                arq = e["arquivo"]
                if fim < agora or not arq.lower().endswith(".pdf"):
                    continue
                if arq not in pdfs:
                    try:
                        pdfs[arq] = ler_pdf(get(f"{BASE}/api-proxy.php?file={urllib.parse.quote(arq, safe='')}"))
                    except Exception as err:  # um encarte com problema não derruba os outros
                        print("Falhou", e["descricao"], err, file=sys.stderr)
                        pdfs[arq] = []
                    saida["encartes"][arq] = {"descricao": e["descricao"], "inicio": ini.isoformat(), "validade": fim.isoformat(),
                                              "produtos": sorted(pdfs[arq], key=lambda p: p["nome"])}
                usados.append(arq)
            saida["lojas"][idapp] = {"nome": nome, "cidade": cidade, "endereco": lj.get("endereco", ""), "encartes": usados}
            print(f"{nome}: {len(usados)} encartes")
    print(f"{len(saida['encartes'])} encartes diferentes, {sum(len(e['produtos']) for e in saida['encartes'].values())} produtos")
    SAIDA.write_text(json.dumps(saida, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


if __name__ == "__main__":
    main()
