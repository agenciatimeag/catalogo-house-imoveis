#!/usr/bin/env python3
"""Varre o site da House Imóveis e gera uma lista de imóveis fácil de raspar.

Saídas (pasta docs/, publicada pelo GitHub Pages):
  imoveis.md    lista completa em Markdown
  index.html    catálogo completo, com dados estruturados schema.org (o que o Lemify lê)
  imovel/*.html uma página por imóvel, no mesmo formato do site da House
  sitemap.xml   lista de todas as páginas
  estado.json   estado do dia, usado para comparar com o dia seguinte

Uso:
  python3 varredura.py            # varre tudo
  python3 varredura.py --paginas 1  # só 1 página de cada (teste)
  python3 varredura.py --arquivo pagina.html  # teste sem acessar o site
"""
import argparse
import datetime as dt
import html
import json
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

BASE = "https://houseimoveis.imb.br"
LISTAGENS = [("/imoveis/a-venda", "Venda"), ("/imoveis/para-alugar", "Aluguel")]
UA = "HouseCatalogo/1.0 (catalogo diario de imoveis do proprio site)"
SAIDA = Path(__file__).parent / "docs"


PAUSA = 4  # segundos entre uma página e outra, para não pesar no site


class Bloqueado(Exception):
    pass


def baixar(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.read().decode("utf-8", errors="ignore")
    except urllib.error.HTTPError as e:
        if e.code in (403, 405, 429, 503):
            raise Bloqueado(f"o site respondeu {e.code} em {url}")
        raise


def limpa(t):
    return html.unescape(re.sub(r"<[^>]+>", " ", t)).split()


def texto(t):
    return " ".join(limpa(t))


def ler_pagina(h, finalidade):
    produtos = {}
    for b in re.findall(r'<script type="application/ld\+json"[^>]*>(.*?)</script>', h, re.S):
        if '"Product"' in b:
            try:
                d = json.loads(b, strict=False)
            except ValueError:
                continue
            url = (d.get("offers") or {}).get("url")
            if url:
                produtos[url] = d
    imoveis = []
    for card in re.split(r'<div class="thumbnail_one', h)[1:]:
        m = re.search(r'href="(/imovel/[^"#?]+-id-(\d+))"', card)
        if not m:
            continue
        link, cod = BASE + m.group(1), m.group(2)
        d = produtos.get(link, {})
        of = d.get("offers") or {}
        itens = [texto(x) for x in re.findall(r'<li class="flex-fill[^"]*"><span>(.*?)</span>', card)]
        def num(palavra):
            for x in itens:
                if palavra in x.lower():
                    n = re.search(r"\d+", x)
                    return int(n.group()) if n else None
        area = next((int(re.search(r"\d+", x).group()) for x in itens if "m²" in x and re.search(r"\d+", x)), None)
        titulo = re.search(r'<span class="color-primary">(.*?)</span>', card, re.S)
        endereco = re.search(r'property_card_address[^>]*title="([^"]*)"', card)
        selo = re.search(r'class="sale [^"]*">\s*(.*?)\s*</div>', card, re.S)
        rotulo = re.search(r'<span>([^<]*)</span>\s*<div class="property_pricing">\s*(.*?)\s*</div>', card, re.S)
        foto = d.get("image") or (re.search(r'<img[^>]+src="([^"]+)"', card) or [None, ""])[1].replace("_sm.", "_md.")
        desc = d.get("description") or texto((re.search(r'card_property_description">(.*?)</div>', card, re.S) or [None, ""])[1])
        nome = d.get("name", "")
        imoveis.append({
            "id": cod,
            "titulo": texto(titulo.group(1)) if titulo else nome,
            "tipo": nome.split(" em ")[0] if " em " in nome else (texto(titulo.group(1)).split(" à ")[0].split(" para ")[0] if titulo else "Imóvel"),
            "finalidade": finalidade,
            "bairro": html.unescape(endereco.group(1)).split(",")[0].strip() if endereco else "",
            "cidade": "Guarapari/ES",
            "preco": of.get("price"),
            "preco_texto": " ".join(x for x in (texto(rotulo.group(1)), texto(rotulo.group(2))) if x) if rotulo else "",
            "selo": texto(selo.group(1)) if selo else "",
            "quartos": d.get("numberOfBedrooms") or num("quarto"),
            "banheiros": d.get("numberOfBathroomsTotal") or num("banheiro"),
            "vagas": num("vaga"),
            "area_m2": area,
            "foto": foto,
            "descricao": " ".join(desc.split()),
            "link": link,
            "disponivel": "InStock" in str(of.get("availability", "InStock")),
        })
    return imoveis


def varrer(limite_paginas=0):
    """Lê só as páginas de listagem, uma de cada vez, com pausa entre elas."""
    todos = {}
    for caminho, finalidade in LISTAGENS:
        pagina = 1
        while True:
            h = baixar(f"{BASE}{caminho}?pagina={pagina}")
            # o mesmo imóvel pode estar à venda e para alugar: a chave inclui a finalidade
            achados = [i for i in ler_pagina(h, finalidade) if f"{finalidade}-{i['id']}" not in todos]
            if not achados:
                break
            for i in achados:
                todos[f"{finalidade}-{i['id']}"] = i
            print(f"  {finalidade}, página {pagina}: +{len(achados)} (total {len(todos)})", flush=True)
            if limite_paginas and pagina >= limite_paginas:
                break
            pagina += 1
            time.sleep(PAUSA)
        time.sleep(PAUSA)
    return todos


def reais(v):
    if v in (None, "", 0):
        return "Consulte"
    return "R$ " + f"{float(v):,.0f}".replace(",", ".")


def comparar(antes, agora):
    # estados antigos usavam só o código como chave
    a = {(k if "-" in k else f"{v['finalidade']}-{k}"): v for k, v in antes.get("imoveis", {}).items()}
    antes["imoveis"] = a
    b = agora
    novos = [i for i in b if i not in a]
    saiu = [i for i in a if i not in b]
    preco = [(i, a[i]["preco"], b[i]["preco"]) for i in b if i in a and a[i].get("preco") != b[i].get("preco")]
    return novos, saiu, preco


def gerar_md(imoveis, data, novos, saiu, preco, antes):
    linhas = [
        "# Catálogo de imóveis da House Imobiliária (Guarapari/ES)",
        "",
        f"Atualizado em {data}. Total de imóveis disponíveis: {len(imoveis)}.",
        f"Venda: {sum(1 for i in imoveis.values() if i['finalidade'] == 'Venda')}. "
        f"Aluguel: {sum(1 for i in imoveis.values() if i['finalidade'] == 'Aluguel')}.",
        "",
        "## O que mudou desde a última atualização",
        "",
        f"- Novos imóveis: {len(novos)}",
        f"- Saíram do site (vendidos, alugados ou retirados): {len(saiu)}",
        f"- Mudaram de preço: {len(preco)}",
    ]
    for i, p0, p1 in preco:
        linhas.append(f"  - {imoveis[i]['titulo']}: de {reais(p0)} para {reais(p1)}")
    if saiu:
        linhas.append("")
        linhas.append("Imóveis que não estão mais disponíveis:")
        for i in saiu:
            linhas.append(f"- {antes['imoveis'][i]['titulo']} (código {i}) — INDISPONÍVEL")
    linhas.append("")
    ordem = sorted(imoveis.values(), key=lambda x: (x["finalidade"], x["tipo"], x["bairro"], x["preco"] or 0))
    for im in ordem:
        detalhes = [f"**Código:** {im['id']}", f"**Finalidade:** {im['finalidade']}", f"**Tipo:** {im['tipo']}",
                    f"**Bairro:** {im['bairro']}, {im['cidade']}", f"**Preço:** {im.get('preco_texto') or reais(im['preco'])}"]
        if im.get("selo"):
            detalhes.append(f"**Destaque:** {im['selo']}")
        if im["quartos"]:
            detalhes.append(f"**Quartos:** {im['quartos']}")
        if im["banheiros"]:
            detalhes.append(f"**Banheiros:** {im['banheiros']}")
        if im.get("vagas"):
            detalhes.append(f"**Vagas:** {im['vagas']}")
        if im["area_m2"]:
            detalhes.append(f"**Área:** {im['area_m2']} m²")
        detalhes.append("**Status:** Disponível" if im["disponivel"] else "**Status:** Indisponível")
        linhas += [
            "---", "",
            f"## {im['titulo']}", "",
            f"![Foto]({im['foto']})", "",
            *[f"- {d}" for d in detalhes],
            f"- **Link:** {im['link']}", "",
            "**Descrição:**", "",
            im["descricao"] or "Sem descrição.", "",
        ]
    return "\n".join(linhas)


def md_para_html(md):
    """Conversor mínimo, só para o formato que gerar_md produz."""
    out, para = [], []

    def inline(t):
        t = html.escape(t)
        t = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", t)
        t = re.sub(r"(https?://[^\s<]+)", r'<a href="\1">\1</a>', t)
        return t

    def fecha():
        if para:
            out.append("<p>" + "<br>".join(inline(p) for p in para) + "</p>")
            para.clear()

    lista = False
    for linha in md.split("\n"):
        img = re.match(r"!\[(.*?)\]\((.+?)\)", linha)
        if linha.startswith("- ") or linha.startswith("  - "):
            fecha()
            if not lista:
                out.append("<ul>")
                lista = True
            out.append(f"<li>{inline(linha.strip()[2:])}</li>")
            continue
        if lista:
            out.append("</ul>")
            lista = False
        if not linha.strip():
            fecha()
        elif linha.startswith("# "):
            fecha(); out.append(f"<h1>{inline(linha[2:])}</h1>")
        elif linha.startswith("## "):
            fecha(); out.append(f"<h2>{inline(linha[3:])}</h2>")
        elif linha == "---":
            fecha(); out.append("<hr>")
        elif img:
            fecha(); out.append(f'<img src="{html.escape(img.group(2))}" alt="{html.escape(img.group(1))}" width="480">')
        else:
            para.append(linha)
    fecha()
    if lista:
        out.append("</ul>")
    return ("<!DOCTYPE html>\n<html lang=\"pt-BR\"><head><meta charset=\"utf-8\">"
            "<title>Catálogo de imóveis House Imobiliária</title>"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
            "<style>body{font-family:system-ui,sans-serif;max-width:820px;margin:2rem auto;padding:0 1rem;line-height:1.5;color:#222}"
            "img{max-width:100%;height:auto;border-radius:6px}hr{margin:2rem 0}</style>"
            "</head><body>\n" + "\n".join(out) + "\n</body></html>\n")


PUBLICO = "https://agenciatimeag.github.io/catalogo-house-imoveis"
CSS = ("body{font-family:system-ui,sans-serif;max-width:860px;margin:2rem auto;padding:0 1rem;line-height:1.5;color:#222}"
       "img{max-width:100%;height:auto;border-radius:6px}article{border-top:1px solid #ddd;padding:1.5rem 0}"
       "dl{display:grid;grid-template-columns:max-content 1fr;gap:.2rem 1rem}dt{font-weight:600}")


def produto_ld(im, url_pagina):
    """Dados estruturados no mesmo formato que o site da House usa (schema.org Product)."""
    tipo = {"Apartamento": "Apartment", "Casa": "House", "Casa de Condomínio": "House",
            "Cobertura": "Apartment", "Cobertura Duplex": "Apartment", "Kitnet": "Apartment"}.get(im["tipo"], "Place")
    d = {
        "@context": "https://schema.org",
        "@type": ["Product", tipo],
        "@id": url_pagina,
        "sku": im["id"],
        "name": im["titulo"],
        "category": f"{im['tipo']} para {im['finalidade'].lower()}",
        "image": im["foto"],
        "description": im["descricao"],
        "url": url_pagina,
        "offers": {
            "@type": "Offer",
            "priceCurrency": "BRL",
            "price": im["preco"],
            "availability": "https://schema.org/InStock",
            "url": im["link"],
        },
        "address": {"@type": "PostalAddress", "addressLocality": "Guarapari", "addressRegion": "ES",
                    "addressCountry": "BR", "streetAddress": f"{im['bairro']}, Guarapari-ES"},
    }
    if im.get("quartos"):
        d["numberOfBedrooms"] = im["quartos"]
    if im.get("banheiros"):
        d["numberOfBathroomsTotal"] = im["banheiros"]
    if im.get("area_m2"):
        d["floorSize"] = {"@type": "QuantitativeValue", "value": im["area_m2"], "unitCode": "MTK"}
    return d


def ficha(im):
    e = html.escape
    linhas = [("Código", im["id"]), ("Finalidade", im["finalidade"]), ("Tipo", im["tipo"]),
              ("Bairro", f"{im['bairro']}, {im['cidade']}"), ("Preço", im.get("preco_texto") or reais(im["preco"]))]
    for rot, ch, suf in (("Quartos", "quartos", ""), ("Banheiros", "banheiros", ""), ("Vagas", "vagas", ""), ("Área", "area_m2", " m²")):
        if im.get(ch):
            linhas.append((rot, f"{im[ch]}{suf}"))
    if im.get("selo"):
        linhas.append(("Destaque", im["selo"]))
    return "<dl>" + "".join(f"<dt>{e(a)}</dt><dd>{e(str(b))}</dd>" for a, b in linhas) + "</dl>"


def pagina(titulo, descricao, imagem, url, corpo, ld, extra_head=""):
    e = html.escape
    return (
        "<!DOCTYPE html>\n<html lang=\"pt-BR\"><head><meta charset=\"utf-8\">"
        f"<title>{e(titulo)}</title>"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        f"<meta name=\"description\" content=\"{e(descricao)}\">"
        f"<link rel=\"canonical\" href=\"{e(url)}\">"
        f"<meta property=\"og:type\" content=\"product\"><meta property=\"og:locale\" content=\"pt_BR\">"
        f"<meta property=\"og:title\" content=\"{e(titulo)}\"><meta property=\"og:description\" content=\"{e(descricao)}\">"
        f"<meta property=\"og:image\" content=\"{e(imagem)}\"><meta property=\"og:url\" content=\"{e(url)}\">"
        f"{extra_head}"
        f"<style>{CSS}</style>"
        "<script type=\"application/ld+json\">" + json.dumps(ld, ensure_ascii=False).replace("</", "<\\/") + "</script>"
        "</head><body>\n" + corpo + "\n</body></html>\n"
    )


def gerar_site(imoveis, data, md):
    e = html.escape
    pasta = SAIDA / "imovel"
    if pasta.exists():
        for f in pasta.glob("*.html"):
            f.unlink()
    pasta.mkdir(parents=True, exist_ok=True)
    ordem = sorted(imoveis.items(), key=lambda kv: (kv[1]["finalidade"], kv[1]["tipo"], kv[1]["bairro"], kv[1]["preco"] or 0))
    cards, itens_ld, urls = [], [], [f"{PUBLICO}/"]
    for pos, (chave, im) in enumerate(ordem, 1):
        url = f"{PUBLICO}/imovel/{chave}.html"
        urls.append(url)
        ld = produto_ld(im, url)
        itens_ld.append({"@type": "ListItem", "position": pos, "url": url, "item": ld})
        preco = im.get("preco_texto") or reais(im["preco"])
        corpo = (f"<p><a href=\"{PUBLICO}/\">← Catálogo completo</a></p>"
                 f"<h1>{e(im['titulo'])}</h1><p><strong>{e(preco)}</strong> · {e(im['bairro'])}, {e(im['cidade'])}</p>"
                 f"<img src=\"{e(im['foto'])}\" alt=\"{e(im['titulo'])}\" width=\"720\">{ficha(im)}"
                 f"<h2>Descrição</h2><p>{e(im['descricao'] or 'Sem descrição.')}</p>"
                 f"<p>Ver no site da House: <a href=\"{e(im['link'])}\">{e(im['link'])}</a></p>")
        desc = f"{im['titulo']} em {im['bairro']}, Guarapari/ES. {preco}. " + (im["descricao"] or "")[:200]
        extra = (f"<meta property=\"product:price:amount\" content=\"{im['preco'] or ''}\">"
                 "<meta property=\"product:price:currency\" content=\"BRL\">")
        (pasta / f"{chave}.html").write_text(pagina(f"{im['titulo']} | {preco}", desc, im["foto"], url, corpo, ld, extra), encoding="utf-8")
        cards.append(
            f"<article id=\"{chave}\"><h2><a href=\"imovel/{chave}.html\">{e(im['titulo'])}</a></h2>"
            f"<p><strong>{e(preco)}</strong> · {e(im['bairro'])}, {e(im['cidade'])}</p>"
            f"<img src=\"{e(im['foto'])}\" alt=\"{e(im['titulo'])}\" width=\"480\" loading=\"lazy\">{ficha(im)}"
            f"<p>{e(im['descricao'] or '')}</p>"
            f"<p>Link: <a href=\"{e(im['link'])}\">{e(im['link'])}</a></p></article>")
    venda = sum(1 for i in imoveis.values() if i["finalidade"] == "Venda")
    titulo = "Catálogo de imóveis da House Imobiliária (Guarapari/ES)"
    resumo = f"Atualizado em {data}. {len(imoveis)} imóveis disponíveis: {venda} à venda e {len(imoveis) - venda} para alugar."
    ld = {"@context": "https://schema.org", "@type": "ItemList", "name": titulo, "description": resumo,
          "numberOfItems": len(itens_ld), "itemListElement": itens_ld}
    mudancas = md.split("## O que mudou desde a última atualização", 1)[1].split("\n---", 1)[0] if "## O que mudou" in md else ""
    corpo = (f"<h1>{e(titulo)}</h1><p>{e(resumo)}</p>"
             "<h2>O que mudou desde a última atualização</h2><pre style=\"white-space:pre-wrap\">"
             f"{e(mudancas.strip())}</pre>" + "\n".join(cards))
    primeira = ordem[0][1]["foto"] if ordem else ""
    (SAIDA / "index.html").write_text(pagina(titulo, resumo, primeira, f"{PUBLICO}/", corpo, ld), encoding="utf-8")
    (SAIDA / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "".join(f"<url><loc>{u}</loc></url>\n" for u in urls) + "</urlset>\n", encoding="utf-8")
    (SAIDA / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {PUBLICO}/sitemap.xml\n", encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--paginas", type=int, default=0, help="limita páginas por finalidade (teste)")
    ap.add_argument("--arquivo", help="lê uma listagem salva em vez de acessar o site (teste)")
    args = ap.parse_args()
    SAIDA.mkdir(exist_ok=True)
    teste = bool(args.paginas or args.arquivo)

    if args.arquivo:
        lidos = {i["id"]: i for i in ler_pagina(Path(args.arquivo).read_text(encoding="utf-8", errors="ignore"), "Venda")}
    else:
        print("Lendo as listagens do site...", flush=True)
        try:
            lidos = varrer(args.paginas)
        except Bloqueado as e:
            print(f"PAROU: {e}. Nada foi alterado; a lista de ontem continua no ar.", flush=True)
            sys.exit(2)
    imoveis = {k: v for k, v in lidos.items() if v["disponivel"]}

    arquivo_estado = SAIDA / "estado.json"
    antes = json.loads(arquivo_estado.read_text(encoding="utf-8")) if arquivo_estado.exists() else {}
    if not teste and antes and len(imoveis) < 0.5 * len(antes.get("imoveis", {})):
        print(f"PAROU: só {len(imoveis)} imóveis lidos contra {len(antes['imoveis'])} ontem. "
              "Provável mudança no site; a lista de ontem continua no ar.", flush=True)
        sys.exit(3)
    if teste or not antes:
        novos, saiu, preco = [], [], []
    else:
        novos, saiu, preco = comparar(antes, imoveis)

    agora = dt.datetime.now(ZoneInfo("America/Sao_Paulo")).strftime("%d/%m/%Y às %H:%M")
    md = gerar_md(imoveis, agora, novos, saiu, preco, antes)
    (SAIDA / "imoveis.md").write_text(md, encoding="utf-8")
    gerar_site(imoveis, agora, md)
    if not teste:
        arquivo_estado.write_text(json.dumps({"data": agora, "imoveis": imoveis}, ensure_ascii=False), encoding="utf-8")
    print(f"Pronto: {len(imoveis)} imóveis | novos {len(novos)} | saíram {len(saiu)} | preço mudou {len(preco)}", flush=True)


if __name__ == "__main__":
    main()
