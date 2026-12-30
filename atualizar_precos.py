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

UNIDADE_SO = {"cada", "unidade", "un", "un."}
MEDIDAS = {"kg", "g", "gr", "mg", "ml", "l", "lt", "litro", "litros", "un", "und", "pct", "pacote"}


def limpar_texto(s, cortar_fim=False):
    s = re.sub(r"\s+", " ", s or "").strip(" -–—/,.:;*•")
    # Junta unidades soltas coladas a números: "500 g" -> "500g", "1 Kg" -> "1kg", "500 mL" -> "500ml"
    s = re.sub(r"\b(\d+(?:[.,]\d+)?)\s*(kg|g|ml|mg)\b", lambda m: m.group(1) + m.group(2).lower(), s, flags=re.I)
    s = re.sub(r"\b(\d+(?:[.,]\d+)?)\s*l\b", lambda m: m.group(1) + "L", s, flags=re.I)
    if cortar_fim:
        s = re.sub(r"(?:\s+(?:ou|e|de|da|do|dos|das|com|sem|para|por|tipo))+$", "", s, flags=re.I).strip(" -–—/,.:;")
    return s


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
                nome_ws = sorted(a["nome"], key=lambda w: (round(w["top"] / 4), w["x0"]))
                unid = [w["text"].lower() for w in ws if ax0 - 5 <= w["x0"] <= axr + 25 and atop <= w["top"] <= abot + 18]
                un = "kg" if "kg" in unid else "un"
                # Preserva "kg"/"ml"/"g"/"l" quando vêm logo depois de um número (ex.: "1 kg", "500 ml")
                ws_ = []
                for idx, w in enumerate(nome_ws):
                    tx = w["text"]
                    tl = tx.lower()
                    if tx in ("R$", "RS", "|", "De", "Por", "DE", "POR"):
                        continue
                    if tl in UNIDADE_SO:
                        continue
                    if tl in ("kg", "pacote", "pct") and not (idx > 0 and re.fullmatch(r"\d+(?:[.,]\d+)?", nome_ws[idx - 1]["text"])):
                        continue
                    ws_.append(w)
                a["ws_"] = ws_
                a["un"] = un
                a["txt_full"] = " ".join(w["text"] for w in ws_)

            # Detecta pares varejo + atacado/clube no mesmo quadrinho (ex.: "a partir de 3 un" / "leve 3")
            atacado_usado = set()
            for idx_a, a in enumerate(ancoras):
                if idx_a in atacado_usado or not a["ws_"]:
                    continue
                maior = max(round(w["size"]) for w in a["ws_"])
                linhas = lambda xs: " ".join(w["text"] for w in sorted(xs, key=lambda w: (round(w["top"] / 4), w["x0"])))
                nome = limpar_texto(linhas([w for w in a["ws_"] if round(w["size"]) >= maior]), cortar_fim=True)
                tam = limpar_texto(linhas([w for w in a["ws_"] if round(w["size"]) < maior]), cortar_fim=False)
                if not re.search(r"[A-Za-zÀ-ú]{3}", nome):
                    continue
                # Procura âncora vizinha imediatamente abaixo/ao lado que seja preço de atacado do mesmo item
                atq = None
                for idx_b, b in enumerate(ancoras):
                    if idx_b == idx_a or idx_b in atacado_usado:
                        continue
                    if b["valor"] >= a["valor"] or b["valor"] < a["valor"] * 0.45:
                        continue
                    perto_x = abs(b["x0"] - a["x0"]) <= 115
                    perto_y = -20 <= (b["top"] - a["bot"]) <= 70 or abs(b["top"] - a["top"]) <= 35
                    if not (perto_x and perto_y):
                        continue
                    ctx_b = " ".join(w["text"] for w in ws if min(a["x0"], b["x0"]) - 90 <= w["x0"] <= max(a["xr"], b["xr"]) + 30
                                     and min(a["top"], b["top"]) - 15 <= w["top"] <= max(a["bot"], b["bot"]) + 24)
                    m_min = re.search(r"(?:a\s+partir\s+de|acima\s+de|leve|min(?:imo)?\.?|cx\.?\s*c/?)\s*(\d{1,2})\b", ctx_b, re.I)
                    if m_min and len(b["txt_full"]) < 26:
                        qtd_min = int(m_min.group(1))
                        if 2 <= qtd_min <= 48:
                            atq = {"min": qtd_min, "valor": b["valor"]}
                            atacado_usado.add(idx_b)
                            break
                item = {"nome": nome, "tamanho": tam, "un": a["un"], "valor": a["valor"]}
                if atq:
                    item["atacado"] = atq
                itens.append(item)
    return [i for i in itens if 0.2 <= i["valor"] <= 3000]


def buscar_atacadao(agora):
    """Busca preços públicos de itens essenciais da feira no catálogo online do Atacadão."""
    termos = [
        "arroz", "feijao", "cafe", "acucar", "oleo soja", "azeite", "leite integral",
        "leite condensado", "creme de leite", "manteiga", "margarina", "queijo", "requeijao", "iogurte",
        "flocao", "macarrao", "farinha mandioca", "farinha trigo", "aveia", "biscoito", "pao forma",
        "frango", "carne", "linguica", "salsicha", "charque", "sardinha", "atum",
        "molho tomate", "milho verde", "maionese", "vinagre", "sal refinado", "tempero",
        "achocolatado", "refrigerante", "suco", "agua mineral",
        "sabao po", "lava roupas", "detergente", "amaciante", "agua sanitaria", "desinfetante", "esponja",
        "papel higienico", "sabonete", "shampoo", "creme dental", "desodorante", "fralda"
    ]
    vistos = {}
    for termo in termos:
        try:
            q = urllib.parse.quote(termo)
            url = f"https://www.atacadao.com.br/api/catalog_system/pub/products/search?ft={q}&O=OrderByTopSaleDESC&_from=0&_to=8"
            req = urllib.request.Request(url, headers={**UA, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=15) as r:
                prods = json.loads(r.read().decode("utf-8", "ignore"))
        except Exception as err:
            print(f"Atacadão ({termo}) falhou:", err, file=sys.stderr)
            continue
        for p in (prods if isinstance(prods, list) else []):
            nome_raw = limpar_texto(p.get("productName") or "", cortar_fim=True)
            if not nome_raw or len(nome_raw) < 3:
                continue
            itens_sku = p.get("items") or []
            if not itens_sku:
                continue
            sellers = itens_sku[0].get("sellers") or []
            if not sellers:
                continue
            co = sellers[0].get("commertialOffer") or {}
            preco = co.get("Price")
            if not isinstance(preco, (int, float)) or not (0.2 <= preco <= 3000):
                continue
            un_raw = (itens_sku[0].get("measurementUnit") or "").lower()
            un = "kg" if un_raw == "kg" else "un"
            chave = nome_raw.lower()
            if chave not in vistos or preco < vistos[chave]["valor"]:
                vistos[chave] = {"nome": nome_raw, "tamanho": "", "un": un, "valor": round(float(preco), 2)}
    return sorted(vistos.values(), key=lambda x: x["nome"])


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
            saida["lojas"][idapp] = {"nome": nome, "rede": "Novo Atacarejo", "cidade": cidade, "endereco": lj.get("endereco", ""), "encartes": usados}
            print(f"{nome}: {len(usados)} encartes")

    # Atacadão (catálogo online de itens essenciais — referência PE)
    at_prods = buscar_atacadao(agora)
    if at_prods:
        fim_at = agora + timedelta(days=3)
        enc_at = "atacadao/catalogo-online"
        saida["encartes"][enc_at] = {
            "descricao": "Catálogo Online Atacadão",
            "inicio": agora.isoformat(timespec="minutes"),
            "validade": fim_at.isoformat(timespec="minutes"),
            "produtos": at_prods,
        }
        saida["lojas"]["atacadao-paulista"] = {"nome": "Atacadão Paulista", "rede": "Atacadão", "cidade": "paulista", "endereco": "Rod. PE-15, Paulista", "encartes": [enc_at]}
        saida["lojas"]["atacadao-recife"] = {"nome": "Atacadão Recife", "rede": "Atacadão", "cidade": "recife", "endereco": "Iputinga / Av. Recife", "encartes": [enc_at]}
        print(f"Atacadão: {len(at_prods)} produtos")

    print(f"{len(saida['encartes'])} encartes diferentes, {sum(len(e['produtos']) for e in saida['encartes'].values())} produtos")
    SAIDA.write_text(json.dumps(saida, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


if __name__ == "__main__":
    main()
