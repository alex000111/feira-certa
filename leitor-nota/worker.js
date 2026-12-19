// Leitor de nota fiscal (NFC-e) do Feira Certa.
// Recebe o endereço do QR code da nota, busca a página oficial na Sefaz
// e devolve os itens em JSON para o app. Só busca sites de Sefaz.

const SEFAZ = /(^|\.)(sefaz|fazenda|sef|sefa|sefin|set|svrs)\.[a-z]{2}\.gov\.br$|(^|\.)nfce\.[a-z.]+\.gov\.br$/i;

export default {
  async fetch(req) {
    const cors = {
      'Access-Control-Allow-Origin': '*',
      'Access-Control-Allow-Methods': 'GET, OPTIONS',
      'Content-Type': 'application/json; charset=utf-8',
    };
    if (req.method === 'OPTIONS') return new Response(null, { headers: cors });
    const responder = (obj, status = 200) => new Response(JSON.stringify(obj), { status, headers: cors });

    const alvo = new URL(req.url).searchParams.get('url');
    if (!alvo) return responder({ erro: 'Mande o endereço do QR code em ?url=' }, 400);
    let u;
    try { u = new URL(alvo); } catch { return responder({ erro: 'Endereço inválido' }, 400); }
    if (!SEFAZ.test(u.hostname)) return responder({ erro: 'Esse endereço não é de uma Sefaz' }, 400);
    u.protocol = 'https:';
    u.port = '';

    let html;
    try {
      const r = await fetch(u.toString(), {
        headers: { 'User-Agent': 'Mozilla/5.0 (Linux; Android 14) FeiraCerta/1.0', 'Accept': 'text/html,application/xml' },
        redirect: 'follow',
      });
      html = await r.text();
    } catch (e) {
      return responder({ erro: 'O site da Sefaz não respondeu. Tente de novo em instantes.' }, 502);
    }
    const nota = lerNota(html);
    if (!nota.itens.length) {
      const aviso = (html.match(/class="avisoErro"[^>]*>([\s\S]*?)<\//) || [])[1];
      return responder({ erro: aviso ? limpar(aviso) : 'Não achei os itens nessa nota.' }, 404);
    }
    return responder(nota);
  },
};

const ENT = { amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: ' ' };
function limpar(s) {
  return String(s)
    .replace(/<[^>]+>/g, ' ')
    .replace(/&(#x?[0-9a-f]+|\w+);/gi, (m, e) =>
      e[0] === '#' ? String.fromCodePoint(e[1].toLowerCase() === 'x' ? parseInt(e.slice(2), 16) : +e.slice(1)) : ENT[e.toLowerCase()] ?? m)
    .replace(/\s+/g, ' ')
    .trim();
}
const num = (s) => {
  s = String(s || '').replace(/[^\d.,]/g, '');
  if (s.includes(',')) s = s.replace(/\./g, '').replace(',', '.');
  const n = parseFloat(s);
  return isFinite(n) ? n : null;
};
const tag = (xml, t) => { const m = xml.match(new RegExp(`<${t}>([\\s\\S]*?)</${t}>`)); return m ? limpar(m[1]) : ''; };

export function lerNota(html) {
  let itens = [];
  let fonte = '';

  // 1) Página padrão das Sefaz (classes txtTit, Rqtd, RUN, RvlUnit, valor)
  const linhas = html.split(/<tr[\s>]/i).slice(1);
  for (const tr of linhas) {
    const nome = (tr.match(/class="txtTit[^"]*"[^>]*>([\s\S]*?)<\/span>/) || [])[1];
    const qtd = (tr.match(/class="Rqtd"[^>]*>([\s\S]*?)<\/span>/) || [])[1];
    const unit = (tr.match(/class="RvlUnit"[^>]*>([\s\S]*?)<\/span>/) || [])[1];
    if (!nome || !unit) continue;
    const un = (tr.match(/class="RUN"[^>]*>([\s\S]*?)<\/span>/) || [])[1];
    const tot = (tr.match(/class="valor"[^>]*>([\s\S]*?)<\/span>/) || [])[1];
    const q = num(limpar(qtd).replace(/Qtde\.?:?/i, '')) || 1;
    const vu = num(limpar(unit).replace(/Vl\.?\s*Unit\.?:?/i, ''));
    itens.push({ nome: limpar(nome), qtd: q, un: limpar(un || '').replace(/^UN:?\s*/i, '') || 'UN', unit: vu, total: num(limpar(tot || '')) ?? (vu != null ? +(vu * q).toFixed(2) : null) });
  }
  if (itens.length) fonte = 'pagina';

  // 2) XML da nota (<det><prod>…)
  if (!itens.length && /<det[\s>]/.test(html)) {
    for (const d of html.split(/<det[\s>]/).slice(1)) {
      const nome = tag(d, 'xProd');
      if (!nome) continue;
      const q = num(tag(d, 'qCom').replace('.', ',')) || 1;
      const vu = num(tag(d, 'vUnCom').replace('.', ','));
      itens.push({ nome, qtd: q, un: tag(d, 'uCom') || 'UN', unit: vu, total: num(tag(d, 'vProd').replace('.', ',')) });
    }
    if (itens.length) fonte = 'xml';
  }

  // 3) Texto corrido (layouts diferentes): "NOME (Código: 1) Qtde.: 2 UN: UN Vl. Unit.: 4,58 Vl. Total 9,16"
  //    ou tabela "COD DESCRICAO QTD UN VL.UNIT VL.TOTAL"
  const texto = html.replace(/<br\s*\/?>|<\/(tr|p|div|li|h\d)>/gi, '\n').split('\n').map(limpar).filter(Boolean);
  if (!itens.length) {
    for (const l of texto) {
      let m = l.match(/^(.+?)\s*\(C[óo]d(?:igo)?\.?:?\s*[^)]*\)\s*Qtde\.?:?\s*([\d.,]+)\s*UN:?\s*(\S+)\s*Vl\.?\s*Unit\.?:?\s*([\d.,]+)(?:.*?([\d.,]+))?\s*$/i);
      if (m) { itens.push({ nome: m[1], qtd: num(m[2]) || 1, un: m[3], unit: num(m[4]), total: num(m[5]) }); continue; }
      m = l.match(/^(?:\d{1,3}\s+)?(\d{4,14})\s+(.+?)\s+([\d.,]+)\s+([A-Za-z]{1,4})\s+(?:[Xx]\s+)?([\d.,]+)\s+([\d.,]+)$/);
      if (m) itens.push({ nome: m[2], qtd: num(m[3]) || 1, un: m[4], unit: num(m[5]), total: num(m[6]) });
    }
    if (itens.length) fonte = 'texto';
  }
  itens = itens.filter((i) => i.nome && i.unit != null);

  // Cabeçalho: loja, endereço, data e total
  const tudo = texto.join('\n');
  const loja = limpar((html.match(/class="txtTopo"[^>]*>([\s\S]*?)<\//) || [])[1] || tag(html, 'xFant') || tag(html, 'xNome') || '');
  const endereco = (html.match(/<div class="text">([\s\S]*?)<\/div>/g) || []).map(limpar).find((t) => /,|\bPE\b|RECIFE|PAULISTA/i.test(t) && !/CNPJ/i.test(t))
    || [tag(html, 'xLgr'), tag(html, 'nro'), tag(html, 'xBairro'), tag(html, 'xMun')].filter(Boolean).join(', ');
  const dm = tudo.match(/Emiss[ãa]o:?\s*(\d{2})\/(\d{2})\/(\d{4})\s*(\d{2}):(\d{2})/i);
  let data = null;
  if (dm && dm.length > 5) data = `${dm[3]}-${dm[2]}-${dm[1]}T${dm[4]}:${dm[5]}:00-03:00`;
  else if (tag(html, 'dhEmi')) data = tag(html, 'dhEmi');
  const total = num((tudo.match(/Valor\s+a\s+pagar\s*R?\$?:?\s*([\d.,]+)/i) || tudo.match(/Valor\s+total\s*R?\$?:?\s*([\d.,]+)/i) || [])[1] || tag(html, 'vNF').replace('.', ','));
  const desconto = num((tudo.match(/Descontos?\s*R?\$?:?\s*([\d.,]+)/i) || [])[1]) || 0;
  const soma = +itens.reduce((s, i) => s + (i.total ?? i.unit * i.qtd), 0).toFixed(2);
  const qtdItens = num((tudo.match(/Qtd\.?\s*total\s*de\s*itens:?\s*([\d.,]+)/i) || [])[1]);

  return {
    loja, endereco, data, total, desconto, soma, fonte,
    conferido: total != null && Math.abs(soma - desconto - total) < 0.05 && (qtdItens == null || qtdItens === itens.length),
    qtdItens: qtdItens ?? itens.length,
    itens,
  };
}
