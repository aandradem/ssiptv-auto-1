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
RE_NOVELA = re.compile(r"\b(novela|novelas|folhetim|cap[íi]tulo)\b", re.I)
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

MAPA_STREAMING = [
    (re.compile(r"\b(netflix|nflx)\b", re.I), "Netflix"),
    (re.compile(r"\b(prime\s*video|amazon\s*prime|amzn)\b", re.I), "Prime Video"),
    (re.compile(r"\b(disney\+?|disney\s*plus)\b", re.I), "Disney+"),
    (re.compile(r"\b(max|hbo\s*max|hbo)\b", re.I), "Max / HBO"),
    (re.compile(r"\b(apple\s*tv\+?|tv\+)\b", re.I), "Apple TV+"),
    (re.compile(r"\b(globoplay|gplay)\b", re.I), "Globoplay"),
    (re.compile(r"\b(paramount\+?|paramount)\b", re.I), "Paramount+"),
    (re.compile(r"\b(star\+?|star\s*plus)\b", re.I), "Star+"),
    (re.compile(r"\b(crunchyroll|funimation|hidive)\b", re.I), "Crunchyroll"),
    (re.compile(r"\b(pluto\s*tv|rakuten|looke|claro\s*tv\+?)\b", re.I), "Outras Plataformas"),
]

MAPA_NOVELAS_CATS = [
    (re.compile(r"\b(biblic|bíblic|record|genesis|reis)\b", re.I), "Novelas Bíblicas"),
    (re.compile(r"\b(turc|turquia|ottoman)\b", re.I), "Novelas Turcas"),
    (re.compile(r"\b(mexican|televisa|latina|espanhol)\b", re.I), "Novelas Mexicanas"),
    (re.compile(r"\b(classica|clássica|vale\s*a\s*pena|retr[oô]|anos\s*(80|90|2000))\b", re.I), "Novelas Clássicas"),
]

MAPA_FILMES_CANONICAS = [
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
]

MAPA_STREAMS_BLOCOS = [
    (re.compile(r"\b(24h|maratona|filmes e s[eé]ries)\b", re.I), "Canais 24h"),
    (re.compile(r"\b(esporte|sport|futebol|ufc|combate|premiere|espn|sportv|dazn|goat|caze)\b", re.I), "Esportes"),
    (re.compile(r"\b(noticia|notícia|news|jornal|cnn|globonews|band news|jovem pan)\b", re.I), "Notícias"),
    (re.compile(r"\b(infantil|kids|cartoon|gloob|discovery kids|nick|anime|desenho)\b", re.I), "Infantil"),
    (re.compile(r"\b(documentario|documentário|history|discovery|nat geo|animal planet)\b", re.I), "Documentários"),
    (re.compile(r"\b(abertos?|tv aberta|globo|sbt|record|band|rede tv|cultura|tv brasil)\b", re.I), "Canais Abertos"),
]

MAPA_SERIES_CATS = [
    (re.compile(r"\b(dorama|k-?drama|kdrama|coreia|asiatic)\b", re.I), "Doramas e K-Dramas"),
    (re.compile(r"\b(anime|otaku|crunchyroll)\b", re.I), "Animes"),
    (re.compile(r"\b(infantil|kids|animacao|animação|desenho)\b", re.I), "Infantil e Animação"),
    (re.compile(r"\b(sci-?fi|ficcao|ficção|fantasia|terror|horror)\b", re.I), "Ficção e Fantasia"),
    (re.compile(r"\b(crime|policial|investigacao|investigação|suspense|thriller)\b", re.I), "Crime e Suspense"),
    (re.compile(r"\b(comedia|comédia|sitcom)\b", re.I), "Comédia"),
    (re.compile(r"\b(documentario|documentário|docuserie|docussérie)\b", re.I), "Documentários"),
    (re.compile(r"\b(drama|romance)\b", re.I), "Drama"),
]


@dataclass
class ItemM3U:
    tipo: str  # "stream" | "video" | "series" | "novela"
    titulo: str
    url: str
    grupo: str
    plataforma: str = ""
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


def resolver_logo_local(nome: str, repo_root: Path, base_url: str) -> str:
    logos_dir = repo_root / "logos"
    if not logos_dir.exists():
        return ""
    base_slug = re.sub(r"[^a-z0-9]+", "_", slugify(nome, 60).replace("-", "_")).strip("_")
    for cand in (f"{base_slug}.png", f"{base_slug.replace('__', '_')}.png"):
        if (logos_dir / cand).exists():
            return f"{base_url.rstrip('/')}/logos/{cand}"
    return ""


def detectar_plataforma(texto: str) -> str:
    for pat, nome in MAPA_STREAMING:
        if pat.search(texto or ""):
            return nome
    return "Outras Plataformas"


def normalizar_novela_cat(grupo: str, titulo: str) -> str:
    alvo = f"{grupo} {titulo}"
    for pat, cat in MAPA_NOVELAS_CATS:
        if pat.search(alvo):
            return cat
    return "Novelas Atuais"


def normalizar_categoria(grupo: str, tipo: str, titulo: str = "") -> str:
    if tipo == "novela":
        return normalizar_novela_cat(grupo, titulo)
    limpo = re.sub(r"^\s*(filmes?|cinema|series?|séries?|novelas?|canais?|tv)\s*[-–|:/•]*\s*", "", grupo or "", flags=re.I)
    limpo = re.sub(r"\s*[-–|:/•]\s*(4k|fhd|full\s*hd|hd|sd|dublado|legendado|dual)\s*$", "", limpo, flags=re.I)
    limpo = re.sub(r"\s{2,}", " ", limpo).strip(" -–|:/•")
    mapa = MAPA_SERIES_CATS if tipo == "series" else MAPA_FILMES_CANONICAS
    for pat, canonica in mapa:
        if pat.search(f"{limpo} {grupo}"):
            return canonica
    if not limpo:
        return "Séries Gerais" if tipo == "series" else ("Filmes Gerais" if tipo == "video" else "Variedades")
    return limpo


def classificar_bloco_stream(grupo: str, titulo: str) -> str:
    alvo = f"{grupo} {titulo}"
    for pat, bloco in MAPA_STREAMS_BLOCOS:
        if pat.search(alvo):
            return bloco
    return "Variedades"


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
        nome = grupo or "Título"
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

        if RE_ADULTO.search(alvo_filtro) or any(b in grupo_low for b in bloquear_grupos) or any(t in alvo_filtro for t in bloquear_termos):
            extinf = None
            continue

        if grupo_low.startswith(("filme", "cinema", "lançamento", "lancamento")):
            tipo = "video"
        elif RE_NOVELA.search(f"{grupo_bruto} {titulo}"):
            tipo = "novela"
        elif EP_EXPL_RE.search(titulo) or "/series/" in linha.lower():
            tipo = "series"
        elif "/movie/" in linha.lower() or re.search(r"\.(mp4|mkv|avi|mov)(\?|$)", linha.lower()):
            tipo = "video"
        else:
            tipo = "stream"

        if tipo == "stream":
            grupo = classificar_bloco_stream(grupo_bruto, titulo)
            plataforma = ""
        elif tipo == "novela":
            grupo = normalizar_categoria(grupo_bruto, tipo, titulo)
            plataforma = ""
        elif tipo == "series":
            grupo = normalizar_categoria(grupo_bruto, tipo, titulo)
            plataforma = detectar_plataforma(f"{grupo_bruto} {titulo} {linha}")
        else:
            grupo = normalizar_categoria(grupo_bruto, tipo, titulo)
            plataforma = ""

        ano = extrair_ano_seguro(titulo, grupo_bruto) if tipo in ("video", "series", "novela") else 0
        tags = extrair_tags(titulo, grupo_bruto) if tipo == "video" else []
        desc_raw = attrs.get("description") or attrs.get("tvg-desc") or ""
        if not desc_raw and tipo in ("video", "series", "novela"):
            desc_raw = f"{titulo} ({ano}) — {grupo}." if ano else f"{titulo} — {grupo}."

        logo = (attrs.get("tvg-logo") or "").strip().replace("/t/p/original/", "/t/p/w500/")
        serie_nome, temporada = ("", "Temporada 01")
        if tipo in ("series", "novela"):
            serie_nome, temporada = extrair_serie_e_temp(titulo, grupo_bruto)

        itens.append(
            ItemM3U(
                tipo=tipo,
                titulo=titulo,
                url=linha,
                grupo=grupo,
                plataforma=plataforma,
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


def mesclar_itens(base: list[ItemM3U], novos: list[ItemM3U], bloquear_grupos: set[str], bloquear_termos: set[str]) -> list[ItemM3U]:
    mapa: dict[str, ItemM3U] = {}
    for it in base:
        alvo = f"{it.grupo} {it.titulo} {it.url}".lower()
        if RE_ADULTO.search(alvo) or any(b in it.grupo.lower() for b in bloquear_grupos) or any(t in alvo for t in bloquear_termos):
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
            if not novo.plataforma:
                novo.plataforma = atual.plataforma
            if len(atual.description) > len(novo.description):
                novo.description = atual.description
            novo.tags = sorted(set((atual.tags or []) + (novo.tags or [])))
            mapa[k] = novo
        else:
            if not atual.logo and novo.logo:
                atual.logo = novo.logo
            if not atual.plataforma and novo.plataforma:
                atual.plataforma = novo.plataforma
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


def montar_extinf(item: ItemM3U, tipo_ssiptv: str, logo_fallback: str = "") -> list[str]:
    logo = item.logo or logo_fallback
    partes = [f'#EXTINF:0 type="{tipo_ssiptv}"']
    if item.tvg_id:
        partes.append(f'tvg-id="{item.tvg_id}"')
    if item.tvg_name:
        partes.append(f'tvg-name="{item.tvg_name}"')
    if logo:
        partes.append(f'tvg-logo="{logo}"')
    if tipo_ssiptv in ("stream", "video") and item.audio_track:
        partes.append(f'audio-track="{item.audio_track}"')
    if item.description:
        partes.append(f'description="{item.description}"')
    return [f"{' '.join(partes)},{item.titulo}", f"#EXTGRP:{item.grupo}", item.url]


def construir_indices_episodios(
    itens_ep: list[ItemM3U],
    saida_dir: str,
    base_url: str,
    subpasta_index: str,
    logo_map: dict[str, str],
) -> tuple[dict[str, dict[str, list[ItemM3U]]], list[str], int]:
    grupos_map: dict[str, dict[str, dict[str, list[ItemM3U]]]] = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    titulos = set()
    for ep in itens_ep:
        chave_g = ep.plataforma if subpasta_index == "streaming" else ep.grupo
        grupos_map[chave_g][ep.serie_nome][ep.temporada].append(ep)
        titulos.add(ep.serie_nome)
        if ep.logo and ep.serie_nome not in logo_map:
            logo_map[ep.serie_nome] = ep.logo

    index_lines = ['#EXTM3U size="Medium" background="#0d0d0d"']
    for nome_grupo in sorted(grupos_map.keys(), key=lambda g: (1 if g == "Outras Plataformas" else 0, g.lower())):
        slug_g = slugify(nome_grupo)
        series_dict = grupos_map[nome_grupo]
        grupo_index_lines = ['#EXTM3U size="Medium" background="#0d0d0d"']

        for nome_serie in sorted(series_dict.keys(), key=str.lower):
            slug_serie = slugify(nome_serie)
            temps = series_dict[nome_serie]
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
                logo_t = logo_map.get(nome_serie, "")
                attr_t = f' tvg-logo="{logo_t}"' if logo_t else ""
                temp_index_lines.extend([
                    f'#EXTINF:0 type="playlist"{attr_t} description="{nome_serie} - {nome_temp} ({len(eps)} ep).",{nome_temp}',
                    f"{base_url}/series/{slug_serie}/{slug_temp}.m3u",
                ])

            escrever_m3u(os.path.join(saida_dir, "series", slug_serie, "index.m3u"), temp_index_lines)
            logo_s = logo_map.get(nome_serie, "")
            attr_s = f' tvg-logo="{logo_s}"' if logo_s else ""
            grupo_index_lines.extend([
                f'#EXTINF:0 type="playlist"{attr_s} description="{len(temps)} temp, {total_eps} ep.",{nome_serie}',
                f"{base_url}/series/{slug_serie}/index.m3u",
            ])

        pasta_alvo = "series_streaming" if subpasta_index == "streaming" else ("novelas_cats" if subpasta_index == "novelas" else "series_cats")
        escrever_m3u(os.path.join(saida_dir, pasta_alvo, f"{slug_g}.m3u"), grupo_index_lines)
        index_lines.extend([
            f'#EXTINF:0 type="playlist" description="{nome_grupo} ({len(series_dict)} títulos).",{nome_grupo}',
            f"{base_url}/{pasta_alvo}/{slug_g}.m3u",
        ])

    return grupos_map, index_lines, len(titulos)


def gerar_niveis(entrada_m3u: str, saida_dir: str, base_url: str, capas_base: str) -> None:
    repo_root = Path(__file__).resolve().parent.parent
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
    novelas = [i for i in itens if i.tipo == "novela"]
    filmes = sorted([i for i in itens if i.tipo == "video"], key=lambda x: (-x.ano, x.titulo.lower()))

    base_url = base_url.rstrip("/")
    capas_base = capas_base.rstrip("/")

    # Índice Geral
    geral_lines = ['#EXTM3U size="Medium" background="#0d0d0d"']
    for it in streams + filmes + series + novelas:
        geral_lines.extend(montar_extinf(it, "stream" if it.tipo == "stream" else "video"))
    escrever_m3u(os.path.join(saida_dir, "indice_geral.m3u"), geral_lines)

    # Canais ao vivo
    streams_lines = ['#EXTM3U size="Medium" background="#0d0d0d"']
    for it in streams:
        streams_lines.extend(montar_extinf(it, "stream", resolver_logo_local(it.titulo, repo_root, base_url)))
    escrever_m3u(os.path.join(saida_dir, "streams.m3u"), streams_lines)
    escrever_m3u(os.path.join(saida_dir, "aovivo.m3u"), streams_lines)

    por_bloco: dict[str, list[ItemM3U]] = defaultdict(list)
    for st in streams:
        por_bloco[st.grupo].append(st)
    blocos_index = ['#EXTM3U size="Medium" background="#0d0d0d"']
    for bloco in sorted(por_bloco.keys(), key=str.lower):
        slug = slugify(bloco)
        lista_b = por_bloco[bloco]
        escrever_m3u(os.path.join(saida_dir, "canais", f"{slug}.m3u"), ['#EXTM3U size="Medium" background="#0d0d0d"'] + [l for it in lista_b for l in montar_extinf(it, "stream", resolver_logo_local(it.titulo, repo_root, base_url))])
        blocos_index.extend([f'#EXTINF:0 type="playlist" description="{bloco} ({len(lista_b)} canais).",{bloco}', f"{base_url}/canais/{slug}.m3u"])
    escrever_m3u(os.path.join(saida_dir, "canais_blocos.m3u"), blocos_index)

    # Filmes
    por_cat: dict[str, list[ItemM3U]] = defaultdict(list)
    por_faixa_ano: dict[str, list[ItemM3U]] = defaultdict(list)
    por_tag: dict[str, list[ItemM3U]] = defaultdict(list)
    for f in filmes:
        por_cat[f.grupo].append(f)
        por_faixa_ano[faixa_ano(f.ano)].append(f)
        for tag in f.tags:
            por_tag[tag].append(f)

    ordem_anos = ["2026 - Lançamentos", "2025", "2024", "2020 a 2023", "2010 a 2019", "Clássicos até 2009", "Sem ano definido"]
    anos_lines = ['#EXTM3U size="Medium" background="#0d0d0d"']
    for faixa in ordem_anos:
        lista_a = por_faixa_ano.get(faixa, [])
        if not lista_a:
            continue
        slug = slugify(faixa)
        escrever_m3u(os.path.join(saida_dir, "anos", f"{slug}.m3u"), ['#EXTM3U size="Big" background="#0d0d0d"'] + [l for it in lista_a for l in montar_extinf(it, "video")])
        anos_lines.extend([f'#EXTINF:0 type="playlist" description="{faixa} ({len(lista_a)}).",{faixa}', f"{base_url}/anos/{slug}.m3u"])
    escrever_m3u(os.path.join(saida_dir, "filmes_por_ano.m3u"), anos_lines)

    tags_lines = ['#EXTM3U size="Medium" background="#0d0d0d"']
    for tag in sorted(por_tag.keys(), key=lambda t: (-PESO_QUALIDADE.get(t, 0), t.lower())):
        lista_t = por_tag[tag]
        slug = slugify(tag)
        escrever_m3u(os.path.join(saida_dir, "tags", f"{slug}.m3u"), ['#EXTM3U size="Big" background="#0d0d0d"'] + [l for it in lista_t for l in montar_extinf(it, "video")])
        tags_lines.extend([f'#EXTINF:0 type="playlist" description="Tag {tag} ({len(lista_t)}).",{tag}', f"{base_url}/tags/{slug}.m3u"])
    escrever_m3u(os.path.join(saida_dir, "filmes_por_tag.m3u"), tags_lines)

    grupos_ord = sorted(por_cat.keys(), key=lambda g: (0 if g == "Lançamentos" else 1, g.lower()))
    cat_lines = ['#EXTM3U size="Medium" background="#0d0d0d"']
    for grupo in grupos_ord:
        slug = slugify(grupo)
        lista_cat = por_cat[grupo]
        escrever_m3u(os.path.join(saida_dir, "filmes", f"{slug}.m3u"), ['#EXTM3U size="Big" background="#0d0d0d"'] + [l for it in lista_cat for l in montar_extinf(it, "video")])
        cat_lines.extend([f'#EXTINF:0 type="playlist" tvg-logo="{capas_base}/{slug}.png" description="{sanitizar_descricao(grupo, 80)} ({len(lista_cat)}).",{grupo}', f"{base_url}/filmes/{slug}.m3u"])
    escrever_m3u(os.path.join(saida_dir, "categorias_filmes.m3u"), cat_lines)

    # Séries (por categoria e por streaming) + Novelas separadas
    logo_map: dict[str, str] = {}
    map_cats_s, series_cats_lines, total_series = construir_indices_episodios(series, saida_dir, base_url, "cats", logo_map)
    map_plat_s, series_plat_lines, _ = construir_indices_episodios(series, saida_dir, base_url, "streaming", logo_map)
    map_nov, novelas_lines, total_novelas = construir_indices_episodios(novelas, saida_dir, base_url, "novelas", logo_map)

    escrever_m3u(os.path.join(saida_dir, "series_categorias.m3u"), series_cats_lines)
    escrever_m3u(os.path.join(saida_dir, "series_por_streaming.m3u"), series_plat_lines)
    escrever_m3u(os.path.join(saida_dir, "novelas_index.m3u"), novelas_lines)

    # Resumo em catalogo.txt
    Path(saida_dir).mkdir(parents=True, exist_ok=True)
    resumo = [
        f"Total geral: {len(itens)}",
        f"Canais ao vivo: {len(streams)} (blocos: {len(por_bloco)})",
        f"Filmes: {len(filmes)} (categorias: {len(por_cat)})",
        f"Séries: {total_series} títulos (plataformas: {len(map_plat_s)}, categorias: {len(map_cats_s)}, episódios: {len(series)})",
        f"Novelas: {total_novelas} títulos (grupos: {len(map_nov)}, episódios: {len(novelas)})",
    ]
    (Path(saida_dir) / "catalogo.txt").write_text("\n".join(resumo) + "\n", encoding="utf-8")

    # Menu Principal
    escrever_m3u(
        os.path.join(saida_dir, "index.m3u"),
        [
            '#EXTM3U size="Big" background="#0d0d0d"',
            f'#EXTINF:0 type="playlist" description="Toda a base agregada ({len(itens)} itens).",Índice Geral (Toda a Base)',
            f"{base_url}/indice_geral.m3u",
            f'#EXTINF:0 type="playlist" description="Canais separados por bloco ({len(por_bloco)}).",Canais ao Vivo (Por Bloco)',
            f"{base_url}/canais_blocos.m3u",
            f'#EXTINF:0 type="playlist" description="Filmes por categoria ({len(filmes)}).",Filmes (Categorias)',
            f"{base_url}/categorias_filmes.m3u",
            f'#EXTINF:0 type="playlist" description="Filmes por faixa de ano.",Filmes (Por Ano)',
            f"{base_url}/filmes_por_ano.m3u",
            f'#EXTINF:0 type="playlist" description="Filmes por qualidade/áudio/tags.",Filmes (Por Tags)',
            f"{base_url}/filmes_por_tag.m3u",
            f'#EXTINF:0 type="playlist" description="Séries por plataforma ({len(map_plat_s)}).",Séries por Streaming',
            f"{base_url}/series_por_streaming.m3u",
            f'#EXTINF:0 type="playlist" description="Séries por categoria ({len(map_cats_s)}).",Séries por Categoria',
            f"{base_url}/series_categorias.m3u",
            f'#EXTINF:0 type="playlist" description="Novelas separadas ({total_novelas} títulos).",Novelas',
            f"{base_url}/novelas_index.m3u",
        ],
    )
