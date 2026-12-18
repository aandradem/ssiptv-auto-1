import json
import os
import re
import unicodedata
from collections import defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path

ATTR_RE = re.compile(r'([a-zA-Z0-9_-]+)="([^"]*)"')
ATTR_RESIDUAL_RE = re.compile(
    r'\b(?:tvg-[a-zA-Z0-9_-]+|audio-track|group-title|description|aspect-ratio)\s*=\s*(?:"[^"]*"|\'[^\']*\'|[^\s,]+)',
    re.I,
)
ANO_RE = re.compile(r"\b(19\d{2}|20\d{2})\b")
ANO_PAREN_RE = re.compile(r"[\[(]\s*((?:19|20)\d{2})\s*[\])]")
EP_EXPL_RE = re.compile(r"(?:\b[ST](\d{1,2})\s*E(\d{1,4})\b|\b(\d{1,2})x(\d{1,4})\b)", re.I)
CORTE_SERIE_RE = re.compile(
    r"\s*[-–|]?\s*(?:\b[ST]\d{1,2}\s*E\d{1,4}\b|\b0*\d{1,2}x\d{1,4}\b|(?:EP\.?|EPIS[ÓO]DIO|CAP\.?|CAP[ÍI]TULO)\s*\d+|TEMPORADA\s*\d+).*$",
    re.I,
)
TAG_LIMPAR_RE = re.compile(
    r"[\[\(][^\]\)]*(2160p|1080p|720p|480p|4k|uhd|hdr|bluray|blu-ray|web-?dl|webrip|hdrip|dublado|dual|legendado|leg|pt-?br)[^\]\)]*[\]\)]",
    re.I,
)
RE_ADULTO = re.compile(
    r"\b(xxx|adulto|porn|erotic|erotico|erótico|hentai|playboy|xvideos|xnxx|redtube|cam4|chaturbate|onlyfans|18\+)\b",
    re.I,
)
RE_TOKEN_QUERY = re.compile(r"([?&])(token|expires|hash|sig|auth|play_token)=[^&]+", re.I)

TAG_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("4K", re.compile(r"\b(4k|2160p|uhd)\b", re.I)),
    ("FHD 1080p", re.compile(r"\b(fhd|full\s*hd|1080p)\b", re.I)),
    ("HD 720p", re.compile(r"\b(hd|720p)\b", re.I)),
    ("Dublado", re.compile(r"\b(dublado|dub|pt-?br)\b", re.I)),
    ("Dual Áudio", re.compile(r"\b(dual|dual\s*audio|dual\s*áudio)\b", re.I)),
    ("Legendado", re.compile(r"\b(legendado|leg)\b", re.I)),
    ("Nacional", re.compile(r"\b(nacional|brasil|br)\b", re.I)),
]

PESO_QUALIDADE = {"4K": 4, "FHD 1080p": 3, "HD 720p": 2, "Dublado": 1, "Dual Áudio": 1}

MAPA_CATEGORIAS_CANONICAS = [
    (re.compile(r"\b(lancamento|lançamento|novidade|recem)\b", re.I), "Lançamentos"),
    (re.compile(r"\b(acao|ação|action)\b", re.I), "Ação"),
    (re.compile(r"\b(aventura|adventure)\b", re.I), "Aventura"),
    (re.compile(r"\b(comedia|comédia|comedy)\b", re.I), "Comédia"),
    (re.compile(r"\b(drama)\b", re.I), "Drama"),
    (re.compile(r"\b(terror|horror)\b", re.I), "Terror"),
    (re.compile(r"\b(suspense|thriller)\b", re.I), "Suspense"),
    (re.compile(r"\b(ficcao|ficção|sci[- ]?fi)\b", re.I), "Ficção Científica"),
    (re.compile(r"\b(animacao|animação|infantil|kids|desenho)\b", re.I), "Animação e Infantil"),
    (re.compile(r"\b(romance|romantico|romântico)\b", re.I), "Romance"),
    (re.compile(r"\b(documentario|documentário|doc)\b", re.I), "Documentário"),
    (re.compile(r"\b(guerra|historia|história|war)\b", re.I), "Guerra e História"),
    (re.compile(r"\b(policial|crime)\b", re.I), "Crime e Policial"),
    (re.compile(r"\b(fantasia|fantasy)\b", re.I), "Fantasia"),
    (re.compile(r"\b(faroeste|western)\b", re.I), "Faroeste"),
    (re.compile(r"\b(nacional|brasil)\b", re.I), "Nacionais"),
    (re.compile(r"\b(esporte|sport|futebol)\b", re.I), "Esportes"),
    (re.compile(r"\b(noticia|notícia|news|jornal)\b", re.I), "Notícias"),
    (re.compile(r"\b(abertos?|tv aberta)\b", re.I), "Canais Abertos"),
]


@dataclass
class ItemM3U:
    tipo: str
    titulo: str
    url: str
    grupo: str
    logo: str = ""
    tvg_id: str = ""
    tvg_name: str = ""
    audio_track: str = "por"
    description: str = ""
    serie_nome: str = ""
    temporada: str = "Temporada 01"
    ano: int = 0
    tags: list[str] = None  # type: ignore

    def __post_init__(self) -> None:
        if self.tags is None:
            self.tags = []


def slugify(texto: str, limite: int = 80) -> str:
    norm = unicodedata.normalize("NFKD", texto or "")
    sem_acentos = "".join(ch for ch in norm if not unicodedata.combining(ch))
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", sem_acentos.lower()).strip("-")
    if len(slug) > limite:
        slug = slug[:limite].rstrip("-")
    return slug or "geral"


def normalizar_categoria(grupo: str, tipo: str) -> str:
    limpo = re.sub(
        r"^\s*(filmes?|cinema|series?|séries?|canais?|tv)\s*[-–|:/•]*\s*",
        "",
        grupo or "",
        flags=re.I,
    )
    limpo = re.sub(
        r"\s*[-–|:/•]\s*(4k|fhd|full\s*hd|hd|sd|dublado|legendado|dual)\s*$",
        "",
        limpo,
        flags=re.I,
    )
    limpo = re.sub(r"\s{2,}", " ", limpo).strip(" -–|:/•")
    for pat, canonica in MAPA_CATEGORIAS_CANONICAS:
        if pat.search(limpo or grupo or ""):
            return canonica
    if not limpo:
        return "Filmes Gerais" if tipo == "video" else ("Séries Gerais" if tipo == "series" else "Canais Gerais")
    return limpo


def sanitizar_descricao(texto: str, limite: int = 220) -> str:
    limpo = re.sub(r"<[^>]+>|[\r\n\t]+", " ", texto or "")
    limpo = limpo.replace('"', "'")
    limpo = re.sub(r"\s{2,}", " ", limpo).strip()
    if len(limpo) > limite:
        return limpo[: limite - 1].rsplit(" ", 1)[0].rstrip(" ,;:-") + "…"
    return limpo


def limpar_titulo(raw_titulo: str) -> str:
    t = ATTR_RESIDUAL_RE.sub(" ", raw_titulo or "")
    t = re.sub(r"https?://\S+", " ", t)
    t = re.sub(r"\s{2,}", " ", t).strip(" -–|:•\"'")
    return t or "Sem título"


def normalizar_url_chave(url: str) -> str:
    if "?" not in url:
        return url.strip().lower()
    base, query = url.split("?", 1)
    query_limpa = RE_TOKEN_QUERY.sub("", f"?{query}").lstrip("?&")
    return f"{base.strip().lower()}?{query_limpa}" if query_limpa else base.strip().lower()


def extrair_ano_seguro(titulo: str, grupo: str) -> int:
    m_paren = ANO_PAREN_RE.findall(titulo or "")
    if m_paren:
        ano = int(m_paren[-1])
        if 1920 <= ano <= 2030:
            return ano
    anos = [int(a) for a in ANO_RE.findall(f"{titulo} {grupo}") if 1920 <= int(a) <= 2030]
    return anos[-1] if anos else 0


def extrair_tags(titulo: str, grupo: str) -> list[str]:
    alvo = f"{grupo} {titulo}"
    return [nome for nome, pat in TAG_PATTERNS if pat.search(alvo)]


def faixa_ano(ano: int) -> str:
    if ano == 2026:
        return "2026 - Lançamentos"
    if ano == 2025:
        return "2025"
    if ano == 2024:
        return "2024"
    if 2020 <= ano <= 2023:
        return "2020 a 2023"
    if 2010 <= ano <= 2019:
        return "2010 a 2019"
    if 1920 <= ano <= 2009:
        return "Clássicos até 2009"
    return "Sem ano definido"


def extrair_serie_e_temp(titulo: str, grupo: str) -> tuple[str, str]:
    m = EP_EXPL_RE.search(titulo or "")
    temp_num = 1
    if m:
        temp_num = int(m.group(1) or m.group(3) or 1)
    nome = TAG_LIMPAR_RE.sub(" ", titulo or "")
    nome = CORTE_SERIE_RE.sub("", nome)
    nome = limpar_titulo(nome)
    if not nome or nome == "Sem título":
        nome = grupo or "Série"
    return nome, f"Temporada {temp_num:02d}"


def chave_episodio(titulo: str) -> tuple[int, int, str]:
    m = EP_EXPL_RE.search(titulo or "")
    if m:
        t = int(m.group(1) or m.group(3) or 1)
        e = int(m.group(2) or m.group(4) or 0)
        return (t, e, titulo.lower())
    return (99, 9999, titulo.lower())


def parsear_m3u(conteudo: str, bloquear_grupos: set[str], bloquear_termos: set[str]) -> list[ItemM3U]:
    itens: list[ItemM3U] = []
    extinf: str | None = None
    grupo_ext = "Geral"

    for raw in conteudo.splitlines():
        linha = raw.strip()
        if not linha or linha.startswith("#EXTM3U"):
            continue
        if linha.startswith("#EXTINF:"):
            extinf = linha
            grupo_ext = "Geral"
            continue
        if linha.startswith("#EXTGRP:"):
            grupo_ext = linha.split(":", 1)[1].strip() or "Geral"
            continue
        if linha.startswith("#"):
            continue
        if extinf is None:
            continue

        attrs = dict(ATTR_RE.findall(extinf))
        titulo_raw = extinf.rsplit(",", 1)[1].strip() if "," in extinf else "Sem título"
        titulo = limpar_titulo(titulo_raw)
        grupo_bruto = (attrs.get("group-title") or grupo_ext or "Geral").strip()
        grupo_low = grupo_bruto.lower()
        alvo_filtro = f"{grupo_bruto} {titulo} {linha}".lower()

        if RE_ADULTO.search(alvo_filtro):
            extinf = None
            continue
        if any(b in grupo_low for b in bloquear_grupos):
            extinf = None
            continue
        if any(t in alvo_filtro for t in bloquear_termos):
            extinf = None
            continue

        if grupo_low.startswith(("filme", "cinema", "lançamento", "lancamento")):
            tipo = "video"
        elif EP_EXPL_RE.search(titulo) or "/series/" in linha.lower():
            tipo = "series"
        elif "/movie/" in linha.lower() or re.search(r"\.(mp4|mkv|avi|mov)(\?|$)", linha.lower()):
            tipo = "video"
        else:
            tipo = "stream"

        grupo = normalizar_categoria(grupo_bruto, tipo)
        ano = extrair_ano_seguro(titulo, grupo_bruto) if tipo in ("video", "series") else 0
        tags = extrair_tags(titulo, grupo_bruto) if tipo == "video" else []
        desc_raw = attrs.get("description") or attrs.get("tvg-desc") or ""
        if not desc_raw and tipo in ("video", "series"):
            desc_raw = f"{titulo} ({ano}) — {grupo}." if ano else f"{titulo} — {grupo}."

        logo = (attrs.get("tvg-logo") or "").strip().replace("/t/p/original/", "/t/p/w500/")
        serie_nome, temporada = ("", "Temporada 01")
        if tipo == "series":
            serie_nome, temporada = extrair_serie_e_temp(titulo, grupo)

        itens.append(
            ItemM3U(
                tipo=tipo,
                titulo=titulo,
                url=linha,
                grupo=grupo,
                logo=logo,
                tvg_id=(attrs.get("tvg-id") or "").strip(),
                tvg_name=(attrs.get("tvg-name") or "").strip(),
                audio_track=(attrs.get("audio-track") or "por").strip(),
                description=sanitizar_descricao(desc_raw),
                serie_nome=serie_nome,
                temporada=temporada,
                ano=ano,
                tags=tags,
            )
        )
        extinf = None
    return itens


def chave_item(it: ItemM3U) -> str:
    return f"{it.tipo}|{slugify(it.titulo, 60)}|{it.ano}|{normalizar_url_chave(it.url)}"


def pontuar_item(it: ItemM3U) -> tuple:
    qual = sum(PESO_QUALIDADE.get(t, 0) for t in (it.tags or []))
    tem_por = 1 if (it.audio_track or "").lower() == "por" else 0
    tem_desc = 1 if it.description else 0
    tem_logo = 1 if it.logo else 0
    return (qual, tem_por, tem_desc, tem_logo)


def carregar_indice_base(caminho_json: Path) -> list[ItemM3U]:
    if not caminho_json.exists():
        return []
    try:
        dados = json.loads(caminho_json.read_text(encoding="utf-8"))
        if not isinstance(dados, list):
            return []
        return [ItemM3U(**row) for row in dados if isinstance(row, dict) and row.get("url")]
    except Exception:
        return []


def salvar_indice_base(caminho_json: Path, itens: list[ItemM3U]) -> None:
    caminho_json.parent.mkdir(parents=True, exist_ok=True)
    tmp = caminho_json.with_suffix(".json.tmp")
    tmp.write_text(json.dumps([asdict(it) for it in itens], ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(caminho_json)


def mesclar_itens(
    base: list[ItemM3U],
    novos: list[ItemM3U],
    bloquear_grupos: set[str],
    bloquear_termos: set[str],
) -> list[ItemM3U]:
    mapa: dict[str, ItemM3U] = {}
    for it in base:
        alvo = f"{it.grupo} {it.titulo} {it.url}".lower()
        if (
            RE_ADULTO.search(alvo)
            or any(b in it.grupo.lower() for b in bloquear_grupos)
            or any(t in alvo for t in bloquear_termos)
        ):
            continue
        mapa[chave_item(it)] = it

    for novo in novos:
        k = chave_item(novo)
        if k not in mapa:
            mapa[k] = novo
            continue
        atual = mapa[k]
        if pontuar_item(novo) > pontuar_item(atual):
            if not novo.logo:
                novo.logo = atual.logo
            if len(atual.description) > len(novo.description):
                novo.description = atual.description
            novo.tags = sorted(set((atual.tags or []) + (novo.tags or [])))
            mapa[k] = novo
        else:
            if not atual.logo and novo.logo:
                atual.logo = novo.logo
            if len(novo.description) > len(atual.description):
                atual.description = novo.description
            if not atual.ano and novo.ano:
                atual.ano = novo.ano
            atual.tags = sorted(set((atual.tags or []) + (novo.tags or [])))
    return list(mapa.values())


def escrever_m3u(caminho: str, linhas: list[str]) -> None:
    os.makedirs(os.path.dirname(caminho), exist_ok=True)
    with open(caminho, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(linhas).strip() + "\n")


def montar_extinf(item: ItemM3U, tipo_ssiptv: str) -> list[str]:
    partes = [f'#EXTINF:0 type="{tipo_ssiptv}"']
    if item.tvg_id:
        partes.append(f'tvg-id="{item.tvg_id}"')
    if item.tvg_name:
        partes.append(f'tvg-name="{item.tvg_name}"')
    if item.logo:
        partes.append(f'tvg-logo="{item.logo}"')
    if tipo_ssiptv in ("stream", "video") and item.audio_track:
        partes.append(f'audio-track="{item.audio_track}"')
    if item.description:
        partes.append(f'description="{item.description}"')
    return [f"{' '.join(partes)},{item.titulo}", f"#EXTGRP:{item.grupo}", item.url]


def gerar_niveis(entrada_m3u: str, saida_dir: str, base_url: str, capas_base: str) -> None:
    agregar = os.getenv("AGREGAR_BASE", "1") == "1"
    indice_json = Path(os.getenv("INDICE_GERAL_JSON", "cache/indice_geral.json"))
    bloquear_grupos = {x.strip().lower() for x in os.getenv("BLOQUEAR_GRUPOS", "").split(",") if x.strip()}
    bloquear_termos = {x.strip().lower() for x in os.getenv("BLOQUEAR_TERMOS", "").split(",") if x.strip()}

    with open(entrada_m3u, "r", encoding="utf-8-sig", errors="replace") as f:
        novos_itens = parsear_m3u(f.read(), bloquear_grupos, bloquear_termos)

    base_itens = carregar_indice_base(indice_json) if agregar else []
    itens = mesclar_itens(base_itens, novos_itens, bloquear_grupos, bloquear_termos)
    salvar_indice_base(indice_json, itens)

    streams = sorted([i for i in itens if i.tipo == "stream"], key=lambda x: (x.grupo.lower(), x.titulo.lower()))
    series = [i for i in itens if i.tipo == "series"]
    filmes = sorted([i for i in itens if i.tipo == "video"], key=lambda x: (-x.ano, x.titulo.lower()))

    base_url = base_url.rstrip("/")
    capas_base = capas_base.rstrip("/")

    geral_lines = ['#EXTM3U size="Medium" background="#0d0d0d"']
    for it in streams + filmes + series:
        geral_lines.extend(montar_extinf(it, "stream" if it.tipo == "stream" else "video"))
    escrever_m3u(os.path.join(saida_dir, "indice_geral.m3u"), geral_lines)

    escrever_m3u(
        os.path.join(saida_dir, "streams.m3u"),
        ['#EXTM3U size="Medium" background="#0d0d0d"'] + [l for it in streams for l in montar_extinf(it, "stream")],
    )

    por_cat: dict[str, list[ItemM3U]] = defaultdict(list)
    por_faixa_ano: dict[str, list[ItemM3U]] = defaultdict(list)
    por_tag: dict[str, list[ItemM3U]] = defaultdict(list)

    for f in filmes:
        por_cat[f.grupo].append(f)
        por_faixa_ano[faixa_ano(f.ano)].append(f)
        for tag in f.tags:
            por_tag[tag].append(f)

    ordem_anos = [
        "2026 - Lançamentos",
        "2025",
        "2024",
        "2020 a 2023",
        "2010 a 2019",
        "Clássicos até 2009",
        "Sem ano definido",
    ]
    anos_lines = ['#EXTM3U size="Medium" background="#0d0d0d"']
    for faixa in ordem_anos:
        lista_a = por_faixa_ano.get(faixa, [])
        if not lista_a:
            continue
        slug = slugify(faixa)
        escrever_m3u(
            os.path.join(saida_dir, "anos", f"{slug}.m3u"),
            ['#EXTM3U size="Big" background="#0d0d0d"'] + [l for it in lista_a for l in montar_extinf(it, "video")],
        )
        anos_lines.extend([
            f'#EXTINF:0 type="playlist" description="{faixa} ({len(lista_a)} títulos).",{faixa}',
            f"{base_url}/anos/{slug}.m3u",
        ])
    escrever_m3u(os.path.join(saida_dir, "filmes_por_ano.m3u"), anos_lines)

    tags_lines = ['#EXTM3U size="Medium" background="#0d0d0d"']
    for tag in sorted(por_tag.keys(), key=lambda t: (-PESO_QUALIDADE.get(t, 0), t.lower())):
        lista_t = por_tag[tag]
        slug = slugify(tag)
        escrever_m3u(
            os.path.join(saida_dir, "tags", f"{slug}.m3u"),
            ['#EXTM3U size="Big" background="#0d0d0d"'] + [l for it in lista_t for l in montar_extinf(it, "video")],
        )
        tags_lines.extend([
            f'#EXTINF:0 type="playlist" description="Tag {tag} ({len(lista_t)} títulos).",{tag}',
            f"{base_url}/tags/{slug}.m3u",
        ])
    escrever_m3u(os.path.join(saida_dir, "filmes_por_tag.m3u"), tags_lines)

    grupos_ord = sorted(por_cat.keys(), key=lambda g: (0 if g == "Lançamentos" else 1, g.lower()))
    cat_lines = ['#EXTM3U size="Medium" background="#0d0d0d"']
    for grupo in grupos_ord:
        slug = slugify(grupo)
        lista_cat = por_cat[grupo]
        escrever_m3u(
            os.path.join(saida_dir, "filmes", f"{slug}.m3u"),
            ['#EXTM3U size="Big" background="#0d0d0d"'] + [l for it in lista_cat for l in montar_extinf(it, "video")],
        )
        cat_lines.extend([
            f'#EXTINF:0 type="playlist" tvg-logo="{capas_base}/{slug}.png" description="{sanitizar_descricao(grupo, 80)} ({len(lista_cat)}).",{grupo}',
            f"{base_url}/filmes/{slug}.m3u",
        ])
    escrever_m3u(os.path.join(saida_dir, "categorias_filmes.m3u"), cat_lines)

    series_map: dict[str, dict[str, list[ItemM3U]]] = defaultdict(lambda: defaultdict(list))
    series_logo: dict[str, str] = {}
    for ep in series:
        series_map[ep.serie_nome][ep.temporada].append(ep)
        if ep.logo and ep.serie_nome not in series_logo:
            series_logo[ep.serie_nome] = ep.logo

    series_index_lines = ['#EXTM3U size="Medium" background="#0d0d0d"']
    for nome_serie in sorted(series_map.keys(), key=str.lower):
        slug_serie = slugify(nome_serie)
        temps = series_map[nome_serie]
        temp_index_lines = ['#EXTM3U size="Medium" background="#0d0d0d"']
        total_eps = 0

        for nome_temp in sorted(temps.keys()):
            slug_temp = slugify(nome_temp)
            eps = sorted(temps[nome_temp], key=lambda ep: chave_episodio(ep.titulo))
            total_eps += len(eps)
            escrever_m3u(
                os.path.join(saida_dir, "series", slug_serie, f"{slug_temp}.m3u"),
                ['#EXTM3U size="Medium" background="#0d0d0d"'] + [l for ep in eps for l in montar_extinf(ep, "video")],
            )
            logo_temp = series_logo.get(nome_serie, "")
            attr_logo = f' tvg-logo="{logo_temp}"' if logo_temp else ""
            temp_index_lines.extend([
                f'#EXTINF:0 type="playlist"{attr_logo} description="{nome_serie} - {nome_temp} ({len(eps)} episódios).",{nome_temp}',
                f"{base_url}/series/{slug_serie}/{slug_temp}.m3u",
            ])

        escrever_m3u(os.path.join(saida_dir, "series", slug_serie, "index.m3u"), temp_index_lines)
        logo_serie = series_logo.get(nome_serie, "")
        attr_logo_s = f' tvg-logo="{logo_serie}"' if logo_serie else ""
        series_index_lines.extend([
            f'#EXTINF:0 type="playlist"{attr_logo_s} description="{len(temps)} temporada(s), {total_eps} episódio(s).",{nome_serie}',
            f"{base_url}/series/{slug_serie}/index.m3u",
        ])
    escrever_m3u(os.path.join(saida_dir, "series_index.m3u"), series_index_lines)

    escrever_m3u(
        os.path.join(saida_dir, "index.m3u"),
        [
            '#EXTM3U size="Big" background="#0d0d0d"',
            f'#EXTINF:0 type="playlist" description="Toda a base agregada ({len(itens)} itens).",Índice Geral (Toda a Base)',
            f"{base_url}/indice_geral.m3u",
            f'#EXTINF:0 type="playlist" description="Canais ao vivo ({len(streams)}).",Canais ao Vivo',
            f"{base_url}/streams.m3u",
            f'#EXTINF:0 type="playlist" description="Filmes por categoria ({len(filmes)}).",Filmes (Categorias)',
            f"{base_url}/categorias_filmes.m3u",
            f'#EXTINF:0 type="playlist" description="Filmes separados por faixa de ano.",Filmes (Por Ano)',
            f"{base_url}/filmes_por_ano.m3u",
            f'#EXTINF:0 type="playlist" description="Filmes separados por qualidade/áudio/tags.",Filmes (Por Tags)',
            f"{base_url}/filmes_por_tag.m3u",
            f'#EXTINF:0 type="playlist" description="Séries por temporada ({len(series_map)} títulos).",Séries',
            f"{base_url}/series_index.m3u",
        ],
    )
