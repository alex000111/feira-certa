// Leitor de nota fiscal (NFC-e) do Feira Certa.
// Recebe o endereço do QR code da nota, busca a página oficial na Sefaz
// e devolve os itens em JSON para o app. Só busca sites de Sefaz.

const SEFAZ = /(^|\.)(sefaz|fazenda|sef|sefa|sefin|set|svrs)\.[a-z]{2}\.gov\.br$|(^|\.)nfce\.[a-z.]+\.gov\.br$/i;
const SYNC_CODE = /^[A-Z0-9_-]{4,32}$/;
const MAX_SYNC_BYTES = 262144;
const SYNC_TTL = 180 * 86400; // 180 dias sem uso

function mergeMap(a = {}, b = {}, del = {}) {
  const out = {};
  const keys = new Set([...Object.keys(a), ...Object.keys(b)]);
  for (const k of keys) {
    const dt = del[k] || 0;
    const va = a[k], vb = b[k];
    const ta = va ? (va.mod || va.data || va.criado || 1) : 0;
    const tb = vb ? (vb.mod || vb.data || vb.criado || 1) : 0;
    const best = tb >= ta ? vb : va;
    const bestT = Math.max(ta, tb);
    if (best && bestT > dt) out[k] = best;
  }
  return out;
}

function mergeHist(a = [], b = [], del = {}) {
  const m = new Map();
  for (const x of [...a, ...b]) {
    if (!x || !x.id) continue;
    if ((del['h:' + x.id] || 0) >= (x.data || 1)) continue;
    const cur = m.get(x.id);
    if (!cur || (x.data || 0) > (cur.data || 0)) m.set(x.id, x);
  }
  return [...m.values()].sort((x, y) => (y.data || 0) - (x.data || 0)).slice(0, 40);
}

function mergeModelos(a = [], b = [], del = {}) {
  const m = new Map();
  for (const x of [...a, ...b]) {
    if (!x || !x.id) continue;
    const t = x.mod || x.criado || 1;
    if ((del['m:' + x.id] || 0) >= t) continue;
    const cur = m.get(x.id);
    if (!cur || t >= (cur.mod || cur.criado || 0)) m.set(x.id, x);
  }
  return [...m.values()].slice(0, 20);
}

function mergeLojas(a = [], b = [], del = {}) {
  const m = new Map();
  for (const x of [...a, ...b]) {
    if (!x || !x.id || !x.nome) continue;
    const t = x.mod || x.criado || 1;
    if ((del['l:' + x.id] || 0) >= t) continue;
    const cur = m.get(x.id);
    if (!cur || t >= (cur.mod || cur.criado || 0)) m.set(x.id, x);
  }
  return [...m.values()].slice(0, 30);
}

function mergeAlertas(a = [], b = [], del = {}) {
  const m = new Map();
  for (const x of [...a, ...b]) {
    if (!x || !x.id || !x.nome) continue;
    const t = x.mod || x.criado || 1;
    if ((del['a:' + x.id] || 0) >= t) continue;
    const cur = m.get(x.id);
    if (!cur || t >= (cur.mod || cur.criado || 0)) m.set(x.id, x);
  }
  return [...m.values()].slice(0, 30);
}

function mergeMembros(a = {}, b = {}) {
  const out = {};
  const keys = new Set([...Object.keys(a || {}), ...Object.keys(b || {})]);
  for (const k of keys) {
    const va = a?.[k], vb = b?.[k];
    const ta = va ? (va.visto || 0) : 0;
    const tb = vb ? (vb.visto || 0) : 0;
    const best = tb >= ta ? vb : va;
    if (best && best.nome) out[k] = best;
  }
  const entries = Object.entries(out).sort((x, y) => (y[1].visto || 0) - (x[1].visto || 0)).slice(0, 15);
  return Object.fromEntries(entries);
}

function mergeSync(prev, next) {
  const p = prev || {};
  const n = next || {};
  const now = Date.now();
  const cutoff = now - 60 * 86400 * 1000;
  const del = {};
  for (const src of [p.del || {}, n.del || {}]) {
    for (const [k, v] of Object.entries(src)) {
      if (typeof v === 'number' && v > cutoff) del[k] = Math.max(del[k] || 0, v);
    }
  }
  const metaAt = Math.max(p.metaAt || 0, n.metaAt || 0);
  const meta = (n.metaAt || 0) >= (p.metaAt || 0) ? (n.meta ?? null) : (p.meta ?? null);
  return {
    items: mergeMap(p.items, n.items, del),
    prices: mergeMap(p.prices, n.prices, del),
    hist: mergeHist(p.hist, n.hist, del),
    modelos: mergeModelos(p.modelos, n.modelos, del),
    lojas: mergeLojas(p.lojas, n.lojas, del),
    alertas: mergeAlertas(p.alertas, n.alertas, del),
    membros: mergeMembros(p.membros, n.membros),
    meta,
    metaAt,
    del,
    updatedAt: now,
  };
}

export default {
  async fetch(req, env) {
    const cors = {
      'Access-Control-Allow-Origin': '*',
      'Access-Control-Allow-Methods': 'GET, PUT, OPTIONS',
      'Access-Control-Allow-Headers': 'Content-Type',
      'Content-Type': 'application/json; charset=utf-8',
    };
    if (req.method === 'OPTIONS') return new Response(null, { headers: cors });
    const responder = (obj, status = 200) => new Response(JSON.stringify(obj), { status, headers: cors });

    const reqUrl = new URL(req.url);
    const syncMatch = reqUrl.pathname.match(/^\/sync\/([^/]+)$/);
    if (syncMatch) {
      if (!env || !env.FEIRA_SYNC) return responder({ erro: 'Sincronização não configurada no servidor.' }, 503);
      const code = decodeURIComponent(syncMatch[1]).trim().toUpperCase();
      if (!SYNC_CODE.test(code)) return responder({ erro: 'Código da família inválido (use 4 a 32 letras ou números).' }, 400);
      const key = 'fam:' + code;

      if (req.method === 'GET') {
        const cur = await env.FEIRA_SYNC.get(key, 'json');
        return responder({ ok: true, code, data: cur || null, updatedAt: cur ? cur.updatedAt || 0 : 0 });
      }
      if (req.method === 'PUT') {
        const raw = await req.text();
        if (raw.length > MAX_SYNC_BYTES) return responder({ erro: 'Dados muito grandes para sincronizar.' }, 413);
        let body;
        try { body = JSON.parse(raw); } catch { return responder({ erro: 'JSON inválido.' }, 400); }
        const cur = await env.FEIRA_SYNC.get(key, 'json');
        const merged = mergeSync(cur, body);
        const out = JSON.stringify(merged);
        if (out.length > MAX_SYNC_BYTES) return responder({ erro: 'Limite de armazenamento do grupo atingido.' }, 413);
        await env.FEIRA_SYNC.put(key, out, { expirationTtl: SYNC_TTL });
        return responder({ ok: true, code, data: merged, updatedAt: merged.updatedAt });
      }
      return responder({ erro: 'Método não permitido.' }, 405);
    }

    const alvo = reqUrl.searchParams.get('url');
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
