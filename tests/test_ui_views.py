import gzip

import pandas as pd
from ui.data_service import nota_score, perche_petrolio
from ui.edges_view import EdgesView
from ui.how_view import HowView
from ui.result_view import ResultView


def test_perche_petrolio():
    assert "Tra pochi giorni anche il carburante costerà di più" in perche_petrolio({"esito": 1})
    assert "Il carburante non cambierà molto" in perche_petrolio({"esito": 0})
    assert "anche il carburante costerà di meno" in perche_petrolio({"esito": -1})


def test_nota_score():
    nota_err = nota_score("timeout connessione")
    assert "non raggiungibile" in nota_err
    assert "timeout connessione" in nota_err

    nota_cfg = nota_score("non configurato|SUPABASE_URL|nessuno")
    assert "non configurato" in nota_cfg
    assert "SUPABASE_URL" in nota_cfg


def test_how_view_init():
    hv = HowView(fonte="Dati MIMIT")
    assert hv.fonte == "Dati MIMIT"


def test_edges_view_empty_no_error(monkeypatch):
    import style
    called = []
    monkeypatch.setattr(style, "error_card", lambda msg: called.append(msg))
    ev = EdgesView(edges=pd.DataFrame(), origin=(43.0, 12.0))
    ev.render()
    assert len(called) == 1
    assert "Nessun arco da mostrare" in called[0]


def test_result_view_empty_no_error(monkeypatch):
    import style
    called = []
    monkeypatch.setattr(style, "error_card", lambda msg: called.append(msg))
    rv = ResultView(
        edges=pd.DataFrame(),
        info={},
        origin=(43.0, 12.0),
        raggio=20,
        ref_mode="mediana",
        show_all_lines=False,
        fonte="test",
    )
    rv.render()
    assert len(called) == 1
    assert "Nessun distributore da mostrare" in called[0]


def test_get_mimit_dataset_with_progress(monkeypatch):
    import ui.data_service as ds

    ds.clear_all_caches()
    progress_updates = []

    fake_anag = b"id;nome;lat;lon;comune\n1;Dist;43.1;12.1;Roma"
    fake_prezzi = b"id;carburante;prezzo;isSelf\n1;Benzina;1.75;1"

    monkeypatch.setattr(ds.fm, "download_csv", lambda name, timeout=60.0, on_progress=None: (
        fake_anag if "anagrafica" in name else fake_prezzi
    ))
    monkeypatch.setattr(ds.fm, "download_dati", lambda name, timeout=30.0, on_progress=None: (
        b"Estrazione del 2000-01-01\n" + (fake_anag if "anagrafica" in name else fake_prezzi)  # vecchia: scartata
    ))

    (anag_b, src_a), (prezzi_b, src_p) = ds.get_mimit_dataset(lambda pct, label: progress_updates.append(pct))

    assert anag_b == fake_anag
    assert prezzi_b == fake_prezzi
    assert src_a == "scaricato"
    assert src_p == "scaricato"
    assert ds.fonte_download() == ds.FONTE_SITO  # copia vecchia: scaricati dal MIMIT
    assert len(progress_updates) > 0
    assert progress_updates[0] == 0 and progress_updates[-1] == 100


def test_script_aggiorna_mimit(monkeypatch, tmp_path):
    import scripts.aggiorna_mimit as am
    from tests.test_fuel_model import ANAG, PREZZI

    fake_anag = ANAG.encode()
    fake_prezzi = PREZZI.encode()

    monkeypatch.setattr(am.fm, "download_csv", lambda name, timeout=60.0, on_progress=None: (
        fake_anag if "anagrafica" in name else fake_prezzi
    ))

    dest = tmp_path / "test_data"
    ret = am.main(["--dest", str(dest)])

    assert ret == 0
    assert gzip.decompress((dest / f"{am.fm.ANAG_FILE}.gz").read_bytes()) == fake_anag
    assert gzip.decompress((dest / f"{am.fm.PREZZI_FILE}.gz").read_bytes()) == fake_prezzi


def test_get_mimit_dataset_usa_copia_dati_di_oggi(monkeypatch):
    import ui.data_service as ds

    ds.clear_all_caches()
    oggi = pd.Timestamp.now(tz="Europe/Rome")
    giorno = ds.ultimo_rilascio_mimit(oggi)
    copia = f"Estrazione del {giorno - pd.Timedelta(days=1):%Y-%m-%d}\nid|x\n".encode()

    def mimit_non_serve(*a, **k):
        raise AssertionError("con la copia di oggi non si scarica dal MIMIT")

    monkeypatch.setattr(ds.fm, "download_csv", mimit_non_serve)
    monkeypatch.setattr(ds.fm, "download_dati", lambda name, timeout=30.0, on_progress=None: copia)
    (anag_b, src_a), (prezzi_b, src_p) = ds.get_mimit_dataset()
    assert anag_b == copia and prezzi_b == copia and src_a == src_p == "scaricato"
    assert ds.fonte_download() == ds.FONTE_DATI
    ds.clear_all_caches()


def test_dati_freschi():
    from ui.data_service import dati_freschi

    alle_10 = pd.Timestamp("2026-10-11 10:00", tz="Europe/Rome")
    alle_8 = pd.Timestamp("2026-10-11 08:00", tz="Europe/Rome")
    # il MIMIT data i file con il giorno prima: quelli pubblicati l'11 dicono «Estrazione del 2026-10-10»
    assert dati_freschi(b"Estrazione del 2026-10-10\nid|x", alle_10)
    assert not dati_freschi(b"Estrazione del 2026-10-09\nid|x", alle_10)
    assert dati_freschi(b"Estrazione del 2026-10-09\nid|x", alle_8)  # prima delle 9 vale quella di ieri
    assert not dati_freschi(b"Estrazione del 2026-10-08\nid|x", alle_8)
    assert not dati_freschi(b"senza data\nid|x", alle_10)


def test_mappa_leaflet():
    import re
    import warnings

    from ui.map_leaflet import build_fuel_map, map_html

    edges = pd.DataFrame({
        "rank": [1, 2], "bandiera": ["Q8", "IP"], "nome": ["Q8 Uno", "IP <Due>"], "indirizzo": ["Via A", "Via B"],
        "comune": ["ROMA", "ROMA"], "prezzo": [1.8, 1.9], "dist_km": [1.2, 2.5], "risparmio": [1.5, -0.4],
        "score": [1.5, -0.4], "lat": [41.90, 41.91], "lon": [12.50, 12.51],
    })
    with warnings.catch_warnings():
        warnings.simplefilter("error")  # niente avvisi, per esempio su tile che chiedono una chiave
        html = map_html(build_fuel_map((41.895, 12.49), edges, best_route=[[12.49, 41.895], [12.50, 41.90]]))
    assert html.count("L.circleMarker(") == 3  # due distributori e la posizione
    assert "https://www.google.com/maps/dir/?api=1&amp;destination=41.900000,12.500000" in html \
        or "https://www.google.com/maps/dir/?api=1&destination=41.900000,12.500000" in html
    assert "IP &lt;Due&gt;" in html and "IP <Due>" not in html  # nomi dal CSV MIMIT sempre escapati
    assert "L.polyline(" in html and "fitBounds" in html
    assert "tile.openstreetmap.org" in html and "cartocdn" not in html  # CARTO ora chiede una chiave
    # inquadratura sul percorso verso il migliore, non su tutti i distributori (il secondo è a 41,91 / 12,51)
    limiti = re.search(r"fitBounds\(\s*(\[\[.*?\]\])", html, re.S).group(1)
    assert "41.91" not in limiti and "12.51" not in limiti and '"maxZoom": 16' in html
    assert '"animate": false' in html  # si apre già inquadrata, senza l'animazione dello zoom
    script = re.findall(r'<script src="([^"]+)"', html)
    assert len(script) == 2 and any("leaflet@" in s for s in script) and any("jquery" in s for s in script)


def test_origine_da_ip():
    from ui.data_service import ROMA, origine_da_ip

    origine, nota = origine_da_ip({"lat": "43.11", "lon": "12.39", "citta": "Perugia", "paese": "IT"})
    assert origine == (43.11, 12.39) and nota == "Perugia (stima)"
    # fuori dall'Italia, errore del servizio o risposta strana: Roma
    for dato in ({"lat": 48.85, "lon": 2.35, "citta": "Paris"}, {"errore": "TypeError: Failed to fetch"}, "x", {}):
        origine, nota = origine_da_ip(dato)
        assert origine == ROMA and nota == "Roma (ripiego)"


def test_get_mimit_dataset_mimit_giu_poi_in_background(monkeypatch):
    """Copia vecchia e sito MIMIT che non risponde: copia con l'avviso; dopo 15 minuti la pagina usa subito la copia
    e il MIMIT si prova in background, uno alla volta; quando risponde, i suoi file prendono il posto della copia."""
    import ui.data_service as ds

    ds.clear_all_caches()
    copia = b"Estrazione del 2000-01-01\nid|x\n"
    tentativi, in_attesa = [], []

    def mimit_giu(name, timeout=60.0, on_progress=None):
        tentativi.append(name)
        raise OSError("timed out")

    monkeypatch.setattr(ds.fm, "download_csv", mimit_giu)
    monkeypatch.setattr(ds.fm, "download_dati", lambda name, timeout=30.0, on_progress=None: copia)
    monkeypatch.setattr(ds, "_in_background", in_attesa.append)  # i controlli partono quando lo dice il test
    (anag_b, _), (prezzi_b, _) = ds.get_mimit_dataset()
    assert anag_b == copia and prezzi_b == copia
    assert ds.dati_vecchi() and ds.fonte_download() == ds.FONTE_VECCHIA
    assert tentativi == [ds.ANAG_FILE] and in_attesa == []  # dopo il primo errore il secondo file non riprova

    # nei 15 minuti dopo la copia resta in memoria e il MIMIT non si riprova
    ds.get_mimit_dataset()
    assert tentativi == [ds.ANAG_FILE] and in_attesa == []

    # scaduta la pausa: la pagina usa subito la copia e il MIMIT si prova in background, una volta sola
    for name in list(ds._RIPROVA_MIMIT):
        ds._RIPROVA_MIMIT[name] = pd.Timestamp("2000-01-01", tz="Europe/Rome")
    ds._CONTROLLO_MIMIT["dopo"] = None
    (anag_b, _), (prezzi_b, _) = ds.get_mimit_dataset()
    assert anag_b == prezzi_b == copia and tentativi == [ds.ANAG_FILE] and len(in_attesa) == 1
    monkeypatch.setattr(ds.fm, "download_csv", lambda name, timeout=60.0, on_progress=None: b"nuovi|x")
    in_attesa.pop()()
    assert not ds.dati_vecchi() and ds.fonte_download() == ds.FONTE_SITO and not ds._CONTROLLO_MIMIT["giu"]
    (anag_b, _), (prezzi_b, _) = ds.get_mimit_dataset()  # il giro dopo usa i file del MIMIT
    assert anag_b == prezzi_b == b"nuovi|x"
    ds.clear_all_caches()


def test_copia_vecchia_non_sostituisce_il_mimit_appena_arrivato():
    import ui.data_service as ds

    ds.clear_all_caches()
    ora = pd.Timestamp.now(tz="Europe/Rome")
    ds._metti(ds.ANAG_FILE, b"mimit|x", ora, ds.FONTE_SITO)  # arrivato dal controllo in background
    assert ds._metti(ds.ANAG_FILE, b"vecchia|x", ora, ds.FONTE_VECCHIA) == b"mimit|x"
    assert ds.fonte_download() != ds.FONTE_VECCHIA and ds.ANAG_FILE not in ds._RIPROVA_MIMIT
    ds.clear_all_caches()


def test_get_mimit_dataset_mimit_giu_senza_copia(monkeypatch):
    import ui.data_service as ds

    ds.clear_all_caches()

    def giu(*a, **k):
        raise OSError("timed out")

    monkeypatch.setattr(ds.fm, "download_csv", giu)
    monkeypatch.setattr(ds.fm, "download_dati", giu)
    (anag_b, _), (prezzi_b, _) = ds.get_mimit_dataset()
    assert anag_b is None and prezzi_b is None
    assert ds.st.session_state["download_err"] == ["timed out"]
    ds.clear_all_caches()


def test_error_card_non_mostra_i_tag(monkeypatch):
    import style

    scritto = []
    monkeypatch.setattr(style, "html", scritto.append)
    style.error_card("riga 1<br><code>x</code>")
    assert scritto == ['<div class="x-err">riga 1<br><code>x</code></div>']
