# Feira Certa

Lista da feira com o preço antes de sair de casa. É um PWA: abre no navegador
e pode ser instalado como app no Android, no iPhone ou no computador.

## Arquivos

- `index.html`: o app inteiro (lista, preços, modo mercado, leitura de foto)
- `manifest.webmanifest`, `sw.js`, `icons/`: o que faz ele ser instalável e abrir sem internet
- `atualizar_precos.py`: robô que baixa os encartes do site de ofertas e gera `precos.json`
- `.github/workflows/atualizar-precos.yml`: roda o robô 4 vezes por dia no GitHub

## Lojas

As lojas ficam no começo de `atualizar_precos.py` (lista `LOJAS`). Hoje:
Paulista Centro (`paulista/paulista-centro`) e Dois Irmãos (`recife/dois-irmaos`).

## Rodar o robô à mão

Precisa de Python 3 e do pdfplumber:

    pip install pdfplumber
    python atualizar_precos.py

## Hospedar grátis no GitHub Pages

1. Crie um repositório e envie esta pasta.
2. Em Settings > Pages, escolha "Deploy from a branch", branch `main`, pasta `/ (root)`.
3. Em Settings > Actions > General, deixe "Read and write permissions" para o workflow.
4. Abra o endereço `https://SEU-USUARIO.github.io/NOME-DO-REPO/` no celular e toque em "Instalar".

## Limites

- Os preços dos encartes são lidos pela posição no PDF: cada preço fica com o nome
  do mesmo quadrinho. Os nomes podem vir com uma palavra a mais ou a menos.
  Na loja vale a etiqueta.
- Encartes de Paulista Centro e Dois Irmãos costumam ser os mesmos (região metropolitana);
  a diferença entre lojas vem dos preços que vocês anotam na gôndola.
- A lista fica salva em cada aparelho. Para compartilhar ao vivo entre celulares,
  o próximo passo é ligar um banco de dados (ex.: Supabase).

## Leitor automático da nota fiscal (pasta `leitor-nota`)

O navegador não pode abrir a página da Sefaz sozinho, então um servidorzinho grátis na Cloudflare faz isso:
o app manda o endereço do QR code, o servidor busca a nota na Sefaz e devolve os itens.
Ele só aceita endereços de sites de Sefaz e não guarda nada.

Para ligar:
1. Crie uma conta grátis em https://dash.cloudflare.com/sign-up
2. No terminal, dentro da pasta `leitor-nota`: `npx wrangler login` e depois `npx wrangler deploy`
3. Copie o endereço que aparecer (algo como `https://feira-certa-nota.SEU-NOME.workers.dev`)
   e coloque em `const NOTA_API=''` no `index.html`.

Sem isso o app continua funcionando: ele abre a nota e ela copia e cola o texto.
