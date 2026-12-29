"""Prova la lettura delle notizie dei siti comunali su pagine salvate, senza internet."""
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent))
import notizie as n

SITO = "https://www.comune.brugine.pd.it"

def test_ricerca():
    v = n.leggi_risultati((D / "notizie_ricerca.html").read_text(encoding="utf-8"), SITO)
    assert len(v) == 2 and all(n.utile(x) for x in v)
    assert v[0]["scaduta"] == datetime(2024, 8, 31) and v[0]["link"].startswith(SITO + "/novita/")
    assert n.leggi_risultati("<p>altro sito</p>", SITO) is None
    assert n.leggi_risultati("<p>risultati di ricerca 0</p>", SITO) == []

def test_notizia():
    d = n.leggi_notizia((D / "notizie_avviso.html").read_text(encoding="utf-8"), SITO)
    assert d["data"] == datetime(2024, 7, 11) and d["scadenza"] == datetime(2024, 8, 31)
    assert "bando" in d["allegati"][0]["url"] and len(d["allegati"]) == 3

def test_myportal():
    dati = json.loads((D / "notizie_myportal.json").read_text(encoding="utf-8"))
    v = n.leggi_myportal(dati, "https://www.comune.cartura.pd.it", n.codice("Cartura"))[0]
    assert v["link"].startswith("https://www.comune.cartura.pd.it/home/dettaglio/contenuto/avviso-pubblico")
    assert v["notizia"]["data"] == datetime(2025, 9, 23) and v["notizia"]["scadenza"] is None
    assert "/C_B848/" in v["notizia"]["allegati"][0]["url"] and v["notizia"]["allegati"][0]["nome"].startswith("avviso")
    assert n.codice("Zane'") and n.codice("Portobuffole'") and not n.codice("Inventato")

def test_filtro():
    f = lambda t, u="/novita/x/": n.utile({"titolo": t, "link": SITO + u})
    assert f("Avviso spostamento mercato settimanale")
    assert not f("Indagine di mercato per affidamento trasporto scolastico")
    assert not f("Regolamento dei posteggi", "/?post_type=documento_pubblico&p=5")

def test_rifiuti():
    nomi = {r["comune"] for r in n.comuni_senza_albo()}
    assert "Mira" not in nomi and "Nervesa della Battaglia" not in nomi and "Brugine" in nomi

class Finta:
    """Al posto di internet: una notizia aperta, una scaduta e una vecchia senza scadenza."""
    def get(self, url):
        oggi = datetime.now()
        g = lambda x: f"{x:%d/%m/%Y}"
        scheda = '<div class="cmp-card-latest-messages"><h3><a href="/novita/{0}/">Bando posteggi {0}</a></h3>{1}</div>'
        pagine = {"aperta": (g(oggi), g(oggi + timedelta(9))), "vecchia": (g(oggi - timedelta(400)), None)}
        if "?s=" in url:
            t = "risultati di ricerca 3" + scheda.format("aperta", "") + scheda.format("vecchia", "") + scheda.format("scaduta", "Scaduto il 01/02/2024")
        else:
            d, sc = pagine[url.rstrip("/").split("/")[-1]]   # "scaduta" non va nemmeno aperta
            t = f"<small>Data:</small><p>{d}</p>" + (f"<small>Notizia scaduta il:</small><p>{sc}</p>" if sc else "")
        return type("R", (), {"text": t})

def test_solo_aperte_e_niente_doppioni():
    n.Sessione = Finta
    r = {"provincia": "Padova", "comune": "Brugine", "sito": SITO, "tipo": "standard"}
    nuove, ricorda, errore = n.leggi_sito(r, set(), False)
    assert [x["oggetto"] for x in nuove] == ["Bando posteggi aperta"] and not errore
    assert len(ricorda) == 2 and n.leggi_sito(r, set(ricorda), False)[0] == []

if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f(); print("ok", k)
