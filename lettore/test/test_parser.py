"""Prova i lettori su pagine salvate (senza collegarsi ai siti)."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import piattaforme as p
from lettore import PAROLE

class Finta:
    def __init__(self, html, url): self.text, self.url = html, url
class Sess:
    def __init__(self, html, url): self.r = Finta(html, url)
    def get(self, url, **k): return self.r

D = Path(__file__).parent

def test_serviziononline():
    u = "https://servizi.comune.follina.tv.it/ServiziOnLine/AlboPretorio/AlboPretorio"
    atti = p.leggi_serviziononline(Sess((D/"follina.html").read_text(), u), u)
    assert len(atti) == 3, atti
    a = atti[0]
    assert a["id"] == "2026/946" and a["data"] == "17/12/2026" and a["tipo"] == "Determinazioni"
    assert a["oggetto"].startswith("Spazio Giovani") and a["_urlkey"] == "14966"
    assert atti[2]["tipo"] == "Anagrafe Elettorale"

def test_halley():
    u = "https://servizionline.comune.casalesulsile.tv.it/mc/mc_p_ricerca.php"
    atti = p.leggi_halley(Sess((D/"casale.html").read_text(), u), u, pagine=1)
    assert len(atti) == 2, atti
    a = atti[0]
    assert a["id"] == "22782" and a["data"] == "21/12/2026" and a["fine"] == "05/01/2027"
    assert a["tipo"].upper() == "AVVISO" and a["_doc"][0]["url"].endswith("mc_attachment.php?x=&mc=77938")

def test_hypersic():
    u = "https://servizionline.hspromilaprod.hypersicapp.net/cmsscorze/portale/albopretorio/albopretorioconsultazione.aspx?P=400"
    atti = p.leggi_hypersic(Sess((D/"scorze.html").read_text(), u), u)
    assert len(atti) == 2, atti
    assert atti[1]["id"] == "8500" and atti[1]["data"] == "21/12/2026" and atti[1]["fine"] == "29/12/2026"
    assert PAROLE.search(atti[1]["oggetto"]) and not PAROLE.search(atti[0]["oggetto"])

def test_maggioli():
    u = "https://moglianoveneto.trasparenza-valutazione-merito.it/web/trasparenza/papca-ap/-/papca/igrid/22484/10497"
    atti = p.leggi_maggioli(Sess((D/"mogliano.html").read_text(), u), u, pagine=1)
    assert len(atti) == 1, atti
    a = atti[0]
    assert a["id"] == "1857225" and a["data"] == "21/12/2026" and a["fine"] == "05/01/2027"
    assert a["link"].endswith("display/1857225?p_p_state=pop_up")

def test_filtro():
    si = ["Bando per l'assegnazione dei posteggi liberi nel mercato settimanale",
          "Avviso pubblico concessioni di posteggio su aree pubbliche - fiera di San Martino",
          "Graduatoria commercio su aree pubbliche"]
    no = ["Modifica temporanea della viabilità lungo via San Michele",
          "REVISIONE SEMESTRALE DELLE LISTE ELETTORALI",
          "Spazio Giovani - impegno di spesa"]
    assert all(PAROLE.search(x) for x in si)
    assert not any(PAROLE.search(x) for x in no)

if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            f(); print("ok", n)
