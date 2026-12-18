import os
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass

ATTR_RE = re.compile(r'([a-zA-Z0-9_-]+)="([^"]*)"')
ANO_RE = re.compile(r"\b(19\d{2}|20\d{2})\b")
EP_RE = re.compile(
    r"(?:(?:S|T)(\d{1,2})\s*E(\d{1,4})|(\d{1,2})x(\d{1,4}))",
    re.I,
)
CORTE_SERIE_RE = re.compile(
    r"\s*[-–|]?\s*(?:S\d{1,2}\s*E\d{1,4}|T\d{1,2}\s*E\d{1,4}|0*\d{1,2}x\d{1,4}|(?:EP\.?|EPIS[ÓO]DIO|CAP\.?|CAP[ÍI]TULO)\s*\d+|TEMPORADA\s*\d+).*$",
    re.I,
)
TAG_LIMPAR_RE = re.compile(
    r"[\[\(][^\]\)]*(2160p|1080p|720p|480p|4k|uhd|hdr|bluray|blu-ray|web-?dl|webrip|hdrip|dublado|dual|legendado|leg|pt-?br)[^\]\)]*[\]\)]",
    re.I,
)


@dataclass
class ItemM3U:
    tipo: str  # "stream" | "video" | "series"
    titulo: str
    url: str
    grupo: str
    logo: str = ""
    tvg_id: str = ""
    tvg_name: str = ""
    audio_track: str = "por"
    description: str = ""
    serie_nome: str = ""
    temporada: str = "Temporada 1"


def slugify(texto: str) -> str:
    norm = unicodedata.normalize("NFKD", texto or "")
    sem_acentos = "".join(ch for ch in norm if not unicodedata.combining(ch))
    return re.sub(r"[^a-zA-Z0-9]+", "-", sem_acentos.lower()).strip("-") or "geral"


def sanitizar_descricao(texto: str, limite: int = 220) -> str:
    limpo = re.sub(r"<[^>]+>|[\r\n\t]+", " ", texto or "")
    limpo = limpo.replace('"', "'")
    limpo = re.sub(r"\s{2,}", " ", limpo).strip()
    if len(limpo) > limite:
        return limpo[: limite - 1].rsplit(" ", 1)[0].rstrip(" ,;:-") + "…"
    return limpo


def extrair_serie_e_temp(titulo: str, grupo: str) -> tuple[str, str]:
    m = EP_RE.search(titulo or "")
    temp_num = "1"
    if m:
        temp_num = str(int(m.group(1) or m.group(3) or "1"))
    nome = TAG_LIMPAR_RE.sub(" ", titulo or "")
    nome = CORTE_SERIE_RE.sub("", nome)
    nome = re.sub(r"\s{2,}", " ", nome).strip(" -–|:•")
    if not nome:
        nome = grupo or "Série"
    return nome, f"Temporada {int(temp_num):02d}"


def parsear_m3u(conteudo: str) -> list[ItemM3U]:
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
        titulo = extinf.split(",", 1)[1].strip() if "," in extinf else "Sem título"
        grupo = (attrs.get("group-title") or grupo_ext or "Geral").strip()
        url_low = linha.lower()

        if EP_RE.search(titulo) or "/series/" in url_low:
            tipo = "series"
        elif "/movie/" in url_low or re.search(r"\.(mp4|mkv|avi|mov)(\?|$)", url_low):
            tipo = "video"
        else:
            tipo = "stream"

        desc_raw = attrs.get("description") or attrs.get("tvg-desc") or ""
        if not desc_raw and tipo in ("video", "series"):
            ano = ANO_RE.search(titulo)
            desc_raw = f"{titulo} ({ano.group(1)}) — {grupo}." if ano else f"{titulo} — {grupo}."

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
            )
        )
        extinf = None
    return itens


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
    with open(entrada_m3u, "r", encoding="utf-8-sig", errors="replace") as f:
        itens = parsear_m3u(f.read())

    streams = [i for i in itens if i.tipo == "stream"]
    series = [i for i in itens if i.tipo == "series"]
    filmes = [i for i in itens if i.tipo == "video"]

    base_url = base_url.rstrip("/")
    capas_base = capas_base.rstrip("/")

    # Nível 3: Canais ao vivo
    escrever_m3u(
        os.path.join(saida_dir, "streams.m3u"),
        ['#EXTM3U size="Medium" background="#0d0d0d"']
        + [l for it in streams for l in montar_extinf(it, "stream")],
    )

    # Nível 2 & 3: Filmes por categoria (+ Lançamentos 2026 no topo)
    por_cat: dict[str, list[ItemM3U]] = defaultdict(list)
    lanc_2026: list[ItemM3U] = []
    for f in filmes:
        por_cat[f.grupo].append(f)
        if "2026" in f.titulo or "2026" in f.grupo:
            lanc_2026.append(f)

    cat_lines = ['#EXTM3U size="Medium" background="#0d0d0d"']
    if lanc_2026:
        escrever_m3u(
            os.path.join(saida_dir, "filmes", "lancamentos-2026.m3u"),
            ['#EXTM3U size="Big" background="#0d0d0d"']
            + [l for it in lanc_2026 for l in montar_extinf(it, "video")],
        )
        cat_lines.extend([
            f'#EXTINF:0 type="playlist" tvg-logo="{capas_base}/lancamentos-2026.png" description="Destaques de 2026 ({len(lanc_2026)}).",Lançamentos 2026',
            f"{base_url}/filmes/lancamentos-2026.m3u",
        ])

    for grupo in sorted(por_cat.keys(), key=str.lower):
        slug = slugify(grupo)
        lista_cat = por_cat[grupo]
        escrever_m3u(
            os.path.join(saida_dir, "filmes", f"{slug}.m3u"),
            ['#EXTM3U size="Big" background="#0d0d0d"']
            + [l for it in lista_cat for l in montar_extinf(it, "video")],
        )
        cat_lines.extend([
            f'#EXTINF:0 type="playlist" tvg-logo="{capas_base}/{slug}.png" description="{sanitizar_descricao(grupo, 80)} ({len(lista_cat)}).",{grupo}',
            f"{base_url}/filmes/{slug}.m3u",
        ])
    escrever_m3u(os.path.join(saida_dir, "categorias_filmes.m3u"), cat_lines)

    # Nível 2, 3 e 4: Séries -> Série -> Temporada -> Episódios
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
            eps = temps[nome_temp]
            total_eps += len(eps)
            escrever_m3u(
                os.path.join(saida_dir, "series", slug_serie, f"{slug_temp}.m3u"),
                ['#EXTM3U size="Medium" background="#0d0d0d"']
                + [l for ep in eps for l in montar_extinf(ep, "video")],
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

    # Nível 1: Menu principal
    escrever_m3u(
        os.path.join(saida_dir, "index.m3u"),
        [
            '#EXTM3U size="Big" background="#0d0d0d"',
            f'#EXTINF:0 type="playlist" description="Canais ao vivo ({len(streams)}).",Canais ao Vivo',
            f"{base_url}/streams.m3u",
            f'#EXTINF:0 type="playlist" description="Filmes por categoria ({len(filmes)}).",Filmes',
            f"{base_url}/categorias_filmes.m3u",
            f'#EXTINF:0 type="playlist" description="Séries por temporada ({len(series_map)} títulos).",Séries',
            f"{base_url}/series_index.m3u",
        ],
    )
