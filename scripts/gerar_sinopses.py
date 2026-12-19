import json
import os
import re
import time
import unicodedata
from pathlib import Path
import urllib.parse
import urllib.request

TMDB_API_KEY = os.getenv("TMDB_API_KEY", "").strip()
M3U_FONTE_URL = os.getenv("M3U_FONTE_URL", "").strip()
M3U_RESERVA_URL = os.getenv("M3U_RESERVA_URL", "").strip()
SAIDA_JSON = Path("cache/sinopses.json")

MAX_NOVOS_POR_RUN = int(os.getenv("MAX_SINOPSES_RUN", "200"))

RE_CORTE = re.compile(
    r"\s*[-–|]?\s*(?:S\d{1,2}\s*E\d{1,4}|T\d{1,2}\s*E\d{1,4}|0*\d{1,2}x\d{1,4}|(?:EP\.?|EPIS[ÓO]DIO|CAP\.?|CAP[ÍI]TULO|C)\s*\d+|TEMPORADA\s*\d+|#\s*\d+).*$",
    re.I,
)
RE_ANO = re.compile(r"[\[\(]?((?:19|20)\d{2})[\]\)]?\s*$")
RE_TAGS = re.compile(
    r"[\[\(][^\]\)]*(2160p|1080p|720p|480p|4k|uhd|hdr|dublado|dual|legendado|leg|pt-?br)[^\]\)]*[\]\)]",
    re.I,
)
RE_SERIE_GRUPO = re.compile(r"^(SERIES|SÉRIES|NOVELAS|DORAMAS|ANIMES)\b", re.I)
RE_FILME_GRUPO = re.compile(r"^(FILMES|CINEMA|LANÇAMENTOS)\b", re.I)


def normalizar(txt: str) -> str:
    txt = unicodedata.normalize("NFD", txt or "")
    txt = "".join(c for c in txt if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", txt).strip().lower()


def limpar_titulo(titulo: str, eh_serie: bool) -> str:
    t = RE_TAGS.sub(" ", titulo or "")
    if eh_serie:
        t = RE_CORTE.sub("", t)
    t = RE_ANO.sub("", t)
    return re.sub(r"\s{2,}", " ", t).strip(" -–|:")


def baixar_m3u(url: str, timeout: int = 30) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "VLC/3.0.20"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def carregar_m3u() -> str:
    for nome, url in [("M3U_FONTE_URL", M3U_FONTE_URL), ("M3U_RESERVA_URL", M3U_RESERVA_URL)]:
        if url.startswith("http"):
            try:
                print(f"Baixando lista de {nome}...")
                return baixar_m3u(url)
            except Exception as e:
                print(f"Falha ao baixar {nome}: {e}")

    for local in [Path("listas/lista_final.m3u"), Path("listas/entrada.m3u")]:
        if local.exists():
            print(f"Usando fallback local: {local}")
            return local.read_text(encoding="utf-8", errors="replace")

    raise FileNotFoundError(
        "Nenhuma origem M3U disponível (M3U_FONTE_URL, M3U_RESERVA_URL ou arquivo local)."
    )


def buscar_tmdb(titulo: str, tipo: str, ano: str = "") -> str:
    if not TMDB_API_KEY:
        return ""
    endpoint = "tv" if tipo == "series" else "movie"
    params = {
        "api_key": TMDB_API_KEY,
        "query": titulo,
        "language": "pt-BR",
        "include_adult": "false",
    }
    if ano:
        params["first_air_date_year" if tipo == "series" else "year"] = ano

    url = f"https://api.themoviedb.org/3/search/{endpoint}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        results = data.get("results") or []
        if results and results[0].get("overview"):
            return str(results[0]["overview"]).replace("\n", " ").strip()
    except Exception as e:
        print(f"Aviso TMDb ({titulo}): {e}")
    return ""


def main():
    SAIDA_JSON.parent.mkdir(parents=True, exist_ok=True)
    sinopses = {}
    if SAIDA_JSON.exists():
        try:
            sinopses = json.loads(SAIDA_JSON.read_text(encoding="utf-8"))
        except Exception:
            sinopses = {}

    texto = carregar_m3u()
    itens = {}
    info = None

    for linha in texto.splitlines():
        linha = linha.strip()
        if linha.startswith("#EXTINF:"):
            info = linha
        elif linha and not linha.startswith("#") and info:
            url_lower = linha.lower()
            m_grupo = re.search(r'group-title="([^"]*)"', info)
            grupo = m_grupo.group(1) if m_grupo else ""
            titulo_bruto = info.rsplit(",", 1)[-1].strip() if "," in info else ""

            eh_serie = "/series/" in url_lower or bool(RE_SERIE_GRUPO.search(grupo))
            eh_filme = (not eh_serie) and (
                "/movie/" in url_lower or bool(RE_FILME_GRUPO.search(grupo))
            )

            if eh_serie or eh_filme:
                m_ano = RE_ANO.search(titulo_bruto)
                ano = m_ano.group(1) if m_ano else ""
                nome_limpo = limpar_titulo(titulo_bruto, eh_serie)
                chave = normalizar(nome_limpo)
                if chave and chave not in sinopses and chave not in itens:
                    itens[chave] = (nome_limpo, "series" if eh_serie else "filmes", ano)
            info = None

    print(f"Novos títulos sem sinopse encontrados: {len(itens)}")
    novos = 0
    for chave, (nome_limpo, tipo, ano) in list(itens.items())[:MAX_NOVOS_POR_RUN]:
        resumo = buscar_tmdb(nome_limpo, tipo, ano)
        if resumo:
            sinopses[chave] = resumo
            novos += 1
        time.sleep(0.15)

    SAIDA_JSON.write_text(
        json.dumps(sinopses, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"Salvo {SAIDA_JSON} com {len(sinopses)} sinopses ({novos} novas).")


if __name__ == "__main__":
    main()
