"""Feira Certa: baixa os encartes das lojas e gera precos.json para o app.

Roda sozinho todo dia (GitHub Actions) ou à mão:  python atualizar_precos.py
Precisa do programa `pdftotext` (pacote poppler-utils).
"""
import json, re, subprocess, sys, tempfile, urllib.parse, urllib.request
from datetime import datetime, timezone, timedelta
from pathlib import Path

BASE = "https://ofertas.novoatacarejo.com"
LOJAS = [  # id usado no app  ->  cidade/loja no site de ofertas
    {"id": "paulista", "nome": "Paulista Centro", "estado": "pe", "cidade": "paulista", "loja": "paulista-centro"},
    {"id": "doisirmaos", "nome": "Dois Irmãos", "estado": "pe", "cidade": "recife", "loja": "dois-irmaos"},
]
UA = {"User-Agent": "Mozilla/5.0 (Feira Certa, app pessoal de lista de compras)"}
BRT = timezone(timedelta(hours=-3))
SAIDA = Path(__file__).with_name("precos.json")

PRECO = re.compile(r"(\d{1,4})\s*,\s*(\d{2})(?!\d)(?!\s?(?:kg|g|ml|l|lt)\b)", re.I)  # "1,02Kg" é tamanho, não preço
UNIDADE = {"cada", "kg", "unidade", "a granel", "un", "pacote", "pct"}
TAMANHO = re.compile(r"\d\s*(g|kg|ml|l|un|rolos?|folhas?|x\d+)\b|\|", re.I)


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
        return r.read()


def api(endpoint):
    d = json.loads(get(f"{BASE}/api-proxy.php?endpoint={urllib.parse.quote(endpoint, safe='')}"))
    return d.get("data") or []


def texto_pdf(dados):
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
        f.write(dados)
    out = subprocess.run(["pdftotext", "-raw", "-enc", "UTF-8", f.name, "-"], capture_output=True, text=True, encoding="utf-8")
    Path(f.name).unlink(missing_ok=True)
    return out.stdout


def montar(linhas, valor):
    """Transforma as linhas de um bloco do encarte em {nome, tamanho, un}."""
    nome, tam, un = [], [], "un"
    for l in linhas:
        b = l.strip().lower()
        if b in UNIDADE:
            if b in ("kg", "a granel"):
                un = "kg"
            continue
        (tam if TAMANHO.search(l) else nome).append(l.replace("|", " ").strip())
    n = re.sub(r"\s+", " ", " ".join(nome))
    n = re.sub(r"(^|\s)(R\$|RS|Cada)(?=\s|$)", " ", n)
    n = re.sub(r"\s+", " ", n).strip(" -|")
    if len(n) < 3 or not re.search(r"[A-Za-zÀ-ú]{3}", n):
        return None
    return {"nome": n, "tamanho": re.sub(r"\s+", " ", " ".join(tam)).strip(), "un": un, "valor": valor}


def ler_encarte(txt):
    """Lê o texto do PDF. Cada produto é um bloco separado por 'R$'.
    Em alguns encartes o preço vem no fim do bloco (seguido de 'Cada'/'kg');
    em outros vem logo antes do 'R$' do produto seguinte."""
    linhas = [l.strip() for l in txt.splitlines()]
    linhas = [l for l in linhas if l and len(l) <= 60]  # tira o texto legal do rodapé
    itens, cur, pendente = [], [], None
    for k, l in enumerate(linhas):
        if l == "R$":
            cur = []
            continue
        m = PRECO.search(l)
        if not m:
            cur.append(l)
            continue
        valor = float(f"{m.group(1)}.{m.group(2)}")
        resto = (l[: m.start()] + " " + l[m.end():]).strip()
        prox = linhas[k + 1] if k + 1 < len(linhas) else ""
        if prox == "R$":  # preço antes do produto
            if pendente is not None and cur:
                it = montar(cur + ([resto] if resto else []), pendente)
                it and itens.append(it)
            cur, pendente = [], valor
        else:  # preço depois do produto
            it = montar(cur + ([resto] if resto else []), valor)
            it and itens.append(it)
            cur = []
    if pendente is not None and cur:
        it = montar(cur, pendente)
        it and itens.append(it)
    return [i for i in itens if 0.2 <= i["valor"] <= 3000]


def main():
    agora = datetime.now(BRT)
    pdfs, saida = {}, {"atualizado": agora.isoformat(timespec="minutes"), "lojas": {}}
    for loja in LOJAS:
        encs = api(f"/encartes/{loja['estado']}/{loja['cidade']}/{loja['loja']}?marca=MA")
        produtos, lista = {}, []
        for e in encs:
            fim = datetime.strptime(e["validade"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=BRT)
            ini = datetime.strptime(e["inicio"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=BRT)
            if fim < agora or not e["arquivo"].lower().endswith(".pdf"):
                continue
            arq = e["arquivo"]
            if arq not in pdfs:
                try:
                    pdfs[arq] = ler_encarte(texto_pdf(get(f"{BASE}/api-proxy.php?file={urllib.parse.quote(arq, safe='')}")))
                except Exception as err:  # um encarte com problema não derruba os outros
                    print("Falhou", e["descricao"], err, file=sys.stderr)
                    pdfs[arq] = []
            lista.append({"descricao": e["descricao"], "inicio": ini.isoformat(), "validade": fim.isoformat(), "itens": len(pdfs[arq])})
            for p in pdfs[arq]:
                chave = (p["nome"].lower(), p["tamanho"].lower())
                # se o mesmo produto aparece em dois encartes, fica o mais barato
                if chave not in produtos or p["valor"] < produtos[chave]["valor"]:
                    produtos[chave] = {**p, "encarte": e["descricao"], "inicio": ini.isoformat(), "validade": fim.isoformat()}
        saida["lojas"][loja["id"]] = {"nome": loja["nome"], "encartes": lista, "produtos": sorted(produtos.values(), key=lambda p: p["nome"])}
        print(f"{loja['nome']}: {len(lista)} encartes, {len(produtos)} produtos")
    SAIDA.write_text(json.dumps(saida, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
