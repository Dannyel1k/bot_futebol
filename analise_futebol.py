#!/usr/bin/env python3
"""Triagem estatística diária de jogos de futebol (API-Football v3) -> Telegram."""

import os
import re
import sys
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import requests

# ============================ CONFIGURAÇÕES ============================
QTD_CURTA = 3                    # jogos do bilhete curto
QTD_BINGO = 8                    # jogos do bilhete maior
MAX_REQUISICOES_PREDICTION = 15  # trava p/ nunca estourar as 100 req/dia do plano grátis
TIMEZONE = "America/Recife"
PROB_MINIMA = 45                 # % que separa os jogos prioritários dos de completar a lista
FAVORITO_FORTE = 55              # % a partir da qual o favorito é considerado forte (só p/ o selo)
PAUSA_ENTRE_REQUISICOES = 6.5    # segundos; mantém abaixo de 10 req/min do plano grátis

API_BASE = "https://v3.football.api-sports.io"

# IDs oficiais da API-Football v3: {id: "nome"}
LIGAS_PRIORIDADE_1 = {
    71: "Brasileirão Série A", 72: "Brasileirão Série B", 73: "Copa do Brasil",
    612: "Copa do Nordeste", 629: "Supercopa do Brasil",
    13: "Libertadores", 11: "Sul-Americana", 541: "Recopa Sul-Americana",
    2: "Champions League", 3: "Europa League", 848: "Conference League",
    39: "Premier League", 140: "LaLiga", 135: "Serie A (Itália)",
    78: "Bundesliga", 61: "Ligue 1", 94: "Liga Portugal", 88: "Eredivisie",
    1: "Copa do Mundo", 4: "Eurocopa", 9: "Copa América", 5: "Liga das Nações UEFA",
}

LIGAS_PRIORIDADE_2 = {
    # Estaduais do Brasil e afins
    603: "Baiano", 624: "Carioca", 604: "Cearense", 477: "Gauchão",
    621: "Mineiro",  # VERIFICAR: 629 (que você passou) é a Supercopa; veja nota no README/resposta
    618: "Paranaense", 475: "Paulista", 476: "Copinha", 74: "Brasileirão Feminino",
    # Segundas divisões europeias e copas
    40: "Championship", 45: "FA Cup", 48: "EFL Cup", 141: "LaLiga 2",
    143: "Copa del Rey", 79: "2. Bundesliga", 81: "DFB Pokal", 137: "Coppa Italia",
    96: "Taça de Portugal", 89: "Eerste Divisie",
    # Outras ligas
    128: "Liga Profissional Argentina", 1032: "Copa da Liga Argentina",
    239: "Primera A Colômbia", 242: "Liga Pro Equador", 250: "Primera Paraguai",
    268: "Liga Uruguai", 265: "Primera Chile", 262: "Liga MX", 253: "MLS",
    307: "Saudi Pro League", 98: "J1 League", 292: "K League 1", 203: "Süper Lig",
    144: "Jupiler Pro League", 179: "Premiership Escócia", 207: "Superliga Suíça",
    218: "Bundesliga Áustria", 119: "Superliga Dinamarca", 113: "Allsvenskan",
    103: "Eliteserien", 106: "Ekstraklasa", 283: "Superliga Romênia",
    197: "Superliga Grécia", 235: "Premier League Rússia", 286: "Superliga Sérvia",
    17: "Liga dos Campeões AFC", 12: "Liga dos Campeões CAF", 6: "Copa das Nações Africanas",
}

BANDEIRAS = {
    "Brazil": "🇧🇷", "England": "🏴󠁧󠁢󠁥󠁮󠁧󠁿", "Spain": "🇪🇸", "Italy": "🇮🇹", "Germany": "🇩🇪",
    "France": "🇫🇷", "Portugal": "🇵🇹", "Netherlands": "🇳🇱", "Argentina": "🇦🇷",
    "Colombia": "🇨🇴", "Ecuador": "🇪🇨", "Paraguay": "🇵🇾", "Uruguay": "🇺🇾",
    "Chile": "🇨🇱", "Mexico": "🇲🇽", "USA": "🇺🇸", "Saudi-Arabia": "🇸🇦",
    "Japan": "🇯🇵", "South-Korea": "🇰🇷", "Turkey": "🇹🇷", "Belgium": "🇧🇪",
    "Scotland": "🏴󠁧󠁢󠁳󠁣󠁴󠁿", "Switzerland": "🇨🇭", "Austria": "🇦🇹", "Denmark": "🇩🇰",
    "Sweden": "🇸🇪", "Norway": "🇳🇴", "Poland": "🇵🇱", "Romania": "🇷🇴",
    "Greece": "🇬🇷", "Russia": "🇷🇺", "Serbia": "🇷🇸", "World": "🌍", "Europe": "🇪🇺",
}
# =======================================================================

FOOTBALL_API_KEY = os.environ.get("FOOTBALL_API_KEY", "")
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")

TZ = ZoneInfo(TIMEZONE)
HEADERS = {"x-apisports-key": FOOTBALL_API_KEY}


def api_get(endpoint: str, params: dict) -> dict:
    r = requests.get(f"{API_BASE}{endpoint}", headers=HEADERS, params=params, timeout=30)
    r.raise_for_status()
    data = r.json()
    erros = data.get("errors")
    if erros:  # a API devolve [] ou {} quando está tudo certo
        raise RuntimeError(f"Erro da API em {endpoint}: {erros}")
    restante = r.headers.get("x-ratelimit-requests-remaining")
    if restante is not None:
        print(f"[info] {endpoint}: requisições restantes hoje = {restante}")
    return data


def buscar_jogos_do_dia() -> list[dict]:
    hoje = datetime.now(TZ).date()
    data = api_get("/fixtures", {
        "date": hoje.isoformat(), "timezone": TIMEZONE, "status": "NS",
    })

    jogos = []
    for item in data.get("response", []):
        liga_id = item["league"]["id"]
        if liga_id in LIGAS_PRIORIDADE_1:
            prioridade = 1
        elif liga_id in LIGAS_PRIORIDADE_2:
            prioridade = 2
        else:
            continue

        inicio = datetime.fromisoformat(item["fixture"]["date"]).astimezone(TZ)
        if inicio.date() != hoje:  # descarta qualquer jogo fora do dia local
            continue

        jogos.append({
            "id": item["fixture"]["id"],
            "inicio": inicio,
            "prioridade": prioridade,
            "liga": item["league"]["name"],
            "pais": item["league"].get("country", ""),
            "casa": item["teams"]["home"]["name"],
            "fora": item["teams"]["away"]["name"],
        })

    jogos.sort(key=lambda j: (j["prioridade"], j["inicio"]))
    return jogos[:MAX_REQUISICOES_PREDICTION]


def pct(valor) -> int:
    m = re.search(r"\d+", str(valor or ""))
    return int(m.group()) if m else 0


def analisar(jogos: list[dict]) -> list[dict]:
    """Devolve TODOS os jogos com previsão, do mais provável para o menos provável.

    Modo flexível: nada é descartado por causa do PROB_MINIMA. Como o ranking é
    ordenado pela maior probabilidade, quem está acima do corte vem sempre antes
    de quem está abaixo; os de baixo só entram para completar a lista.
    """
    candidatos = []
    for j in jogos:
        time.sleep(PAUSA_ENTRE_REQUISICOES)  # evita erro 429 (limite de 10 req/min)
        try:
            resp = api_get("/predictions", {"fixture": j["id"]}).get("response", [])
        except Exception as e:
            print(f"[aviso] predictions falhou p/ fixture {j['id']}: {e}")
            continue
        if not resp:
            continue
        pred = resp[0].get("predictions", {})
        percent = pred.get("percent", {})
        casa, empate, fora = (pct(percent.get("home")), pct(percent.get("draw")),
                              pct(percent.get("away")))
        maior = max(casa, fora)
        if maior == 0:  # sem previsão utilizável
            continue
        j = dict(j)
        j.update({
            "p_casa": casa, "p_empate": empate, "p_fora": fora,
            "prob": maior,
            "lado": j["casa"] if casa >= fora else j["fora"],
            "advice": pred.get("advice") or "Sem conselho da API",
        })
        candidatos.append(j)

    candidatos.sort(key=lambda j: (-j["prob"], j["prioridade"], j["inicio"]))
    return candidatos


def esc(texto: str) -> str:
    """Escapa caracteres especiais do Markdown (legado) do Telegram."""
    return re.sub(r"([_*`\[])", r"\\\1", str(texto))


def selo(prob: int) -> str:
    if prob >= FAVORITO_FORTE:
        return "🟢"
    if prob >= PROB_MINIMA:
        return "🟡"
    return "🔴"


def linha(j: dict) -> str:
    bandeira = BANDEIRAS.get(j["pais"], "🌍")
    return (
        f"⏰ {j['inicio']:%H:%M} | {bandeira} {esc(j['liga'])}\n"
        f"⚽ {esc(j['casa'])} x {esc(j['fora'])}\n"
        f"{selo(j['prob'])} {esc(j['advice'])} — *{j['prob']}%* ({esc(j['lado'])})\n"
        f"📊 Casa {j['p_casa']}% | Empate {j['p_empate']}% | Fora {j['p_fora']}%"
    )


def montar_mensagem(candidatos: list[dict]) -> str:
    hoje = datetime.now(TZ)
    acima = sum(1 for j in candidatos if j["prob"] >= PROB_MINIMA)
    cab = (f"📅 *Triagem estatística — {hoje:%d/%m/%Y}*\n"
           f"{len(candidatos)} jogos analisados, {acima} com favorito ≥ {PROB_MINIMA}%\n")
    legenda = (f"\n🟢 favorito forte (≥{FAVORITO_FORTE}%) | 🟡 provável (≥{PROB_MINIMA}%) "
               f"| 🔴 equilibrado (<{PROB_MINIMA}%)")
    aviso = ("\n⚠️ _Apenas uma triagem estatística matemática. "
             "Não garante resultado. Jogue com responsabilidade._")

    curta = candidatos[:QTD_CURTA]
    bingo = candidatos[:QTD_BINGO]
    return (
        cab
        + f"\n🎯 *Seleção Curta (Top {len(curta)} mais prováveis)*\n\n"
        + "\n\n".join(linha(j) for j in curta)
        + f"\n\n🔥 *Bingo do Dia (Top {len(bingo)} mais prováveis)*\n\n"
        + "\n\n".join(linha(j) for j in bingo)
        + "\n" + legenda + "\n" + aviso
    )


def enviar_telegram(texto: str, tentativas: int = 3, pausa: float = 3.0) -> None:
    ultimo_erro = None
    for n in range(1, tentativas + 1):
        try:
            r = requests.post(
                f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage",
                json={"chat_id": TELEGRAM_CHAT_ID, "text": texto,
                      "parse_mode": "Markdown", "disable_web_page_preview": True},
                timeout=15,
            )
            if r.ok:
                return
            ultimo_erro = RuntimeError(f"Telegram recusou a mensagem: {r.status_code} {r.text}")
        except requests.RequestException as e:
            ultimo_erro = e
        print(f"[aviso] envio ao Telegram falhou (tentativa {n}/{tentativas}): {ultimo_erro}")
        if n < tentativas:
            time.sleep(pausa)
    raise RuntimeError(f"Não foi possível enviar ao Telegram após {tentativas} tentativas: {ultimo_erro}")


def main() -> int:
    faltando = [n for n, v in [("FOOTBALL_API_KEY", FOOTBALL_API_KEY),
                               ("TELEGRAM_TOKEN", TELEGRAM_TOKEN),
                               ("TELEGRAM_CHAT_ID", TELEGRAM_CHAT_ID)] if not v]
    if faltando:
        print(f"Variáveis de ambiente ausentes: {', '.join(faltando)}")
        return 1

    jogos = buscar_jogos_do_dia()
    print(f"[info] {len(jogos)} jogos filtrados (máx. {MAX_REQUISICOES_PREDICTION})")
    if not jogos:
        print("[info] Nenhum jogo das ligas selecionadas hoje. Encerrando sem enviar mensagem.")
        return 0
    candidatos = analisar(jogos)
    acima = sum(1 for j in candidatos if j["prob"] >= PROB_MINIMA)
    print(f"[info] {len(candidatos)} jogos com previsão, {acima} com probabilidade >= {PROB_MINIMA}%")
    if not candidatos:
        print("[info] Nenhum jogo com previsão disponível. Encerrando sem enviar mensagem.")
        return 0
    enviar_telegram(montar_mensagem(candidatos))
    print("[ok] Mensagem enviada.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
