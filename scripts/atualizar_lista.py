import hashlib
import json
import os
import re
import sys
import time
import unicodedata
import urllib.parse
import urllib.request
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
CACHE_DIR = BASE_DIR / "cache"
LISTAS_DIR = BASE_DIR / "listas"
CACHE_SINOPSES = CACHE_DIR / "sinopses.json"

SAIDA_FINAL_M3U = LISTAS_DIR / "lista_final.m3u"
SAIDAS_POR_CAT = {
    "filmes": LISTAS_DIR / "filmes.m3u",
    "series": LISTAS_DIR / "series.m3u",
    "streams": LISTAS_DIR / "streams.m3u",
}

M3U_FONTE_URL = os.getenv(
    "M3U_FONTE_URL",
    "http://dbonline.tech-cdn.top:80/get.php?username=ke-vin-0928392083&password=PZjF6XATTZ&type=m3u_plus&output=m3u8",
).strip()
M3U_RESERVA_URL = os.getenv(
    "M3U_RESERVA_URL",
    "http://zzip.lat:80/get.php?username=65689527&password=29278256&type=m3u_plus&output=hls",
).strip()
TMDB_API_KEY = os.getenv("TMDB_API_KEY", "").strip()
MAX_TMDB_POR_EXECUCAO = int(os.getenv("MAX_TMDB_POR_EXECUCAO", "120"))
TMDB_TTL_FALHA_SEG = int(os.getenv("TMDB_TTL_FALHA_SEG", str(7 * 86400)))

FORCAR_STREAMS = {
    x.strip().lower()
    for x in os.getenv("FORCAR_STREAMS", "filmes e series,filmes e séries").split(",")
    if x.strip()
}

RE_ADULTO = re.compile(
    r"\b(xxx|adulto|porn|erotic|erotico|erótico|hentai|playboy|xvideos|xnxx|redtube|cam4|chaturbate|onlyfans|18\+)\b",
    re.I,
)
RE_EXT_MIDIA = re.compile(r"\.(mp4|mkv|avi|mov|ts)(\?|$)", re.I)
RE_M3U8 = re.compile(r"\.m3u8(?:$|[?#])", re.I)
RE_SERIE_CAT = re.compile(r"^(SERIES|SÉRIES|NOVELAS|DORAMAS|ANIMES)\b", re.I)
RE_FILME_CAT = re.compile(r"^(FILMES|CINEMA|LANÇAMENTOS)\b", re.I)
RE_ANO = re.compile(r"[\[\(]?\b((?:19|20)\d{2})\b[\]\)]?")
RE_TAG_LIMPAR = re.compile(
    r"[\[\(][^\]\)]*(2160p|1080p|720p|480p|4k|uhd|hdr|bluray|blu-ray|web-?dl|webrip|hdrip|dublado|dual|legendado|leg|pt-?br)[^\]\)]*[\]\)]",
    re.I,
)
RE_SERIE_CORTE = re.compile(
    r"\s*[-–|]?\s*(S\d{1,2}\s*E\d{1,4}|T\d{1,2}\s*E\d{1,4}|0*\d{1,2}x\d{1,4}|(?:EP\.?|EPIS[ÓO]DIO|CAP\.?|CAP[ÍI]TULO)\s*\d+|TEMPORADA\s*\d+).*$",
    re.I,
)

USER_AGENTS = [
    "VLC/3.0.20 LibVLC/3.0.20",
    "IPTVSmartersPlayer",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
]


def normalizar_ascii(texto: str) -> str:
    nfkd = unicodedata.normalize("NFKD", texto or "")
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch)).lower().strip()


def baixar_texto(url: str, timeout: int = 35, tentativas: int = 3) -> str:
    ultimo_erro = None
    for tentativa in range(1, tentativas + 1):
        ua = USER_AGENTS[(tentativa - 1) % len(USER_AGENTS)]
        headers = {"User-Agent": ua, "Accept": "*/*", "Connection": "close"}
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                conteudo = resp.read().decode("utf-8", errors="ignore")
                if "#EXTM3U" not in conteudo and "#EXTINF:" not in conteudo:
                    raise ValueError("Resposta sem cabeçalho M3U válido (possível bloqueio/HTML).")
                return conteudo
        except Exception as exc:
            ultimo_erro = exc
            if tentativa < tentativas:
                time.sleep(2 * tentativa)
    raise ultimo_erro


def extrair_attr(linha: str, attr: str) -> str:
    padrao = re.compile(rf"""(?i)\b{re.escape(attr)}\s*=\s*(['"])(.*?)\1""")
    m = padrao.search(linha)
    return m.group(2).strip() if m else ""


def tem_attr(linha: str, attr: str) -> bool:
    return bool(re.search(rf"""(?i)\b{re.escape(attr)}\s*=""", linha))


def limpar_resumo(texto: str, limite: int = 220) -> str:
    if not texto:
        return ""
    limpo = re.sub(r"<[^>]+>", " ", texto)
    limpo = re.sub(r"[\r\n\t]+", " ", limpo)
    limpo = limpo.replace('"', "'")
    limpo = re.sub(r"\s{2,}", " ", limpo).strip()
    if len(limpo) > limite:
        return limpo[: limite - 1].rstrip() + "…"
    return limpo


def normalizar_titulo_busca(titulo: str, eh_serie: bool) -> str:
    t = RE_TAG_LIMPAR.sub(" ", titulo or "")
    if eh_serie:
        t = RE_SERIE_CORTE.sub("", t)
    t = RE_ANO.sub("", t)
    t = re.sub(r"\s{2,}", " ", t).strip(" -–|:•")
    return t


def detectar_categoria(grupo: str, url: str) -> str:
    g_norm = normalizar_ascii(grupo)
    u_low = (url or "").strip().lower()
    if g_norm in {normalizar_ascii(x) for x in FORCAR_STREAMS}:
        return "streams"
    if "/series/" in u_low or RE_SERIE_CAT.search(grupo or ""):
        return "series"
    if RE_M3U8.search(u_low):
        return "streams"
    if "/movie/" in u_low or RE_EXT_MIDIA.search(u_low) or RE_FILME_CAT.search(grupo or ""):
        return "filmes"
    return "streams"


def carregar_cache() -> dict:
    if CACHE_SINOPSES.exists():
        try:
            data = json.loads(CACHE_SINOPSES.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}
    return {}


def salvar_cache(cache: dict) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = CACHE_SINOPSES.with_suffix(".json.tmp")
    tmp.write_text(
        json.dumps(cache, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    tmp.replace(CACHE_SINOPSES)


def buscar_tmdb(titulo: str, eh_serie: bool, ano: str) -> dict:
    if not TMDB_API_KEY or not titulo:
        return {"miss_at": int(time.time())}
    tipo = "tv" if eh_serie else "movie"
    params = {
        "api_key": TMDB_API_KEY,
        "language": "pt-BR",
        "query": titulo,
        "include_adult": "false",
    }
    if ano:
        params["first_air_date_year" if eh_serie else "year"] = ano
    url = f"https://api.themoviedb.org/3/search/{tipo}?{urllib.parse.urlencode(params)}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "ssiptv-auto/1.0"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            dados = json.loads(resp.read().decode("utf-8", errors="ignore"))
        results = dados.get("results") or []
        if not results:
            return {"miss_at": int(time.time())}
        top = results[0]
        return {
            "desc": limpar_resumo(top.get("overview") or ""),
            "poster": (
                f"https://image.tmdb.org/t/p/w300{top['poster_path']}"
                if top.get("poster_path")
                else ""
            ),
        }
    except Exception:
        return {"miss_at": int(time.time())}


def injetar_attr(extinf: str, attr: str, valor: str) -> str:
    if not valor or tem_attr(extinf, attr):
        return extinf
    idx = extinf.rfind(",")
    if idx == -1:
        return extinf
    seguro = valor.replace('"', "'")
    return f'{extinf[:idx]} {attr}="{seguro}"{extinf[idx:]}'


def cache_valido(meta: dict, agora: int) -> bool:
    if not meta:
        return False
    if meta.get("desc") or meta.get("poster"):
        return True
    miss_at = meta.get("miss_at", 0)
    return (agora - miss_at) < TMDB_TTL_FALHA_SEG


def escrever_m3u(caminho: Path, linhas: list) -> str:
    conteudo = "\n".join(linhas) + "\n"
    tmp = caminho.with_suffix(".m3u.tmp")
    tmp.write_text(conteudo, encoding="utf-8")
    tmp.replace(caminho)
    return hashlib.sha256(conteudo.encode("utf-8")).hexdigest()[:12]


def processar_m3u(
    texto: str,
    vistos: set,
    cache: dict,
    contador_tmdb: list,
    saidas_cat: dict,
    saida_final: list,
    contagens: dict,
) -> None:
    linhas = texto.splitlines()
    info = None
    desc_ext = ""
    agora = int(time.time())

    for raw in linhas:
        linha = raw.strip()
        if not linha:
            continue
        if linha.startswith("#EXTINF:"):
            info = linha
            desc_ext = extrair_attr(linha, "tvg-desc") or extrair_attr(linha, "description")
            continue
        if linha.startswith("#EXTDESC:") and info:
            desc_ext = linha[9:].strip()
            continue
        if linha.startswith("#") or not info:
            continue

        stream_url = linha
        idx_v = info.rfind(",")
        titulo = info[idx_v + 1 :].strip() if idx_v != -1 else "Sem título"
        grupo = extrair_attr(info, "group-title") or "Geral"

        if RE_ADULTO.search(f"{grupo} {titulo} {stream_url}"):
            info = None
            desc_ext = ""
            continue

        cat = detectar_categoria(grupo, stream_url)
        titulo_norm = normalizar_ascii(normalizar_titulo_busca(titulo, cat == "series"))
        chave_dedup = f"{cat}|{titulo_norm}|{stream_url.split('?')[0].lower()}"
        if chave_dedup in vistos:
            info = None
            desc_ext = ""
            continue
        vistos.add(chave_dedup)

        info_final = info
        resumo = limpar_resumo(desc_ext)

        if cat in ("filmes", "series") and not resumo and TMDB_API_KEY:
            eh_serie = cat == "series"
            t_busca = normalizar_titulo_busca(titulo, eh_serie)
            m_ano = RE_ANO.search(titulo)
            ano = m_ano.group(1) if m_ano else ""
            c_key = f"{cat}:{normalizar_ascii(t_busca)}:{ano}"

            meta = cache.get(c_key)
            if not cache_valido(meta or {}, agora) and contador_tmdb[0] < MAX_TMDB_POR_EXECUCAO:
                meta = buscar_tmdb(t_busca, eh_serie, ano)
                cache[c_key] = meta
                contador_tmdb[0] += 1
                time.sleep(0.15)

            meta = meta or {}
            resumo = meta.get("desc", "")
            if meta.get("poster") and not extrair_attr(info_final, "tvg-logo"):
                info_final = injetar_attr(info_final, "tvg-logo", meta["poster"])

        if resumo:
            info_final = injetar_attr(info_final, "tvg-desc", resumo)

        saida_final.append(info_final)
        saida_final.append(stream_url)

        destino = saidas_cat.setdefault(cat, ["#EXTM3U cache=5000"])
        destino.append(info_final)
        destino.append(stream_url)

        contagens[cat] = contagens.get(cat, 0) + 1
        info = None
        desc_ext = ""


def gerar_niveis_ssiptv_se_possivel() -> None:
    if not SAIDA_FINAL_M3U.exists() or SAIDA_FINAL_M3U.stat().st_size <= 2:
        print("AVISO: lista_final.m3u vazia/inexistente; pulando geração de dist/ssiptv.", file=sys.stderr)
        return

    dist_dir = Path(os.getenv("DIST_SSIPTV_DIR", str(BASE_DIR / "dist" / "ssiptv")))
    base_url = os.getenv(
        "SSIPTV_BASE_URL",
        "https://raw.githubusercontent.com/aandradem/ssiptv-auto-1/ssiptv-dist",
    ).rstrip("/")
    capas_base = os.getenv(
        "SSIPTV_CAPAS_BASE",
        "https://image.tmdb.org/t/p/w500",
    ).rstrip("/")

    try:
        from scripts.gerar_niveis_ssiptv import gerar_niveis
    except ImportError:
        from gerar_niveis_ssiptv import gerar_niveis

    gerar_niveis(
        entrada_m3u=str(SAIDA_FINAL_M3U),
        saida_dir=str(dist_dir),
        base_url=base_url,
        capas_base=capas_base,
    )


def main() -> int:
    if not M3U_FONTE_URL and not M3U_RESERVA_URL:
        print("ERRO: defina M3U_FONTE_URL ou M3U_RESERVA_URL.", file=sys.stderr)
        return 1

    fontes = []
    for nome, url in (("principal", M3U_FONTE_URL), ("reserva", M3U_RESERVA_URL)):
        if not url:
            continue
        try:
            fontes.append(baixar_texto(url))
            print(f"OK: {nome} baixada.")
        except Exception as exc:
            print(f"AVISO: falha em {nome}: {exc}", file=sys.stderr)

    if not fontes:
        if SAIDA_FINAL_M3U.exists() and SAIDA_FINAL_M3U.stat().st_size > 2:
            print(
                "AVISO: fontes indisponíveis; mantendo listas anteriores e regenerando dist/ssiptv.",
                file=sys.stderr,
            )
            gerar_niveis_ssiptv_se_possivel()
            return 0
        print("ERRO: nenhuma fonte disponível e sem lista anterior.", file=sys.stderr)
        return 1

    cache = carregar_cache()
    vistos = set()
    contador_tmdb = [0]
    contagens = {"filmes": 0, "series": 0, "streams": 0}

    saida_final = ["#EXTM3U cache=5000"]
    saidas_cat = {cat: ["#EXTM3U cache=5000"] for cat in SAIDAS_POR_CAT}

    for txt in fontes:
        processar_m3u(txt, vistos, cache, contador_tmdb, saidas_cat, saida_final, contagens)

    LISTAS_DIR.mkdir(parents=True, exist_ok=True)
    digest_final = escrever_m3u(SAIDA_FINAL_M3U, saida_final)

    resumo_cats = []
    for cat, caminho in SAIDAS_POR_CAT.items():
        h = escrever_m3u(caminho, saidas_cat.get(cat, ["#EXTM3U cache=5000"]))
        resumo_cats.append(f"{cat}={contagens.get(cat, 0)}({h})")

    salvar_cache(cache)
    gerar_niveis_ssiptv_se_possivel()

    print(
        f"Concluído: total={len(vistos)} ({digest_final}) | "
        f"{' '.join(resumo_cats)} | TMDB novos: {contador_tmdb[0]}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
