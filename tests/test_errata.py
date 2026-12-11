from __future__ import annotations

import json

import pytest

from conftest import make_cfg
from test_email import FakeSMTP, smtp  # noqa: F401 — fixture
from wendes.distribution.email import send_errata
from wendes.facilitator.state_machine import MeetingRecord
from wendes.history.errata import (
    apply_errata,
    ata_sections,
    errata_markdown,
    last_sent,
    parse_pairs,
)
from wendes.history.store import HistoryStore

ATA = """# Ata da reunião — 03/07/2026

## Resumo

Decidir entre SEI ou WSCI.

## Ações

| # | Ação |
|---|---|
| A1 | Avaliar o WSCI |

## Perguntas em aberto

- Usar o WSCI?
"""


@pytest.fixture
def meeting(cfg):
    store = HistoryStore(cfg)
    rec = MeetingRecord(date="2026-07-03", started_at="09:30", mode="assist")
    store.save(rec, ATA)
    run = store.run_dir("2026-07-03", "09:30")
    (run / "transcript.txt").write_text("[ 10.0s] vamos usar o WSCI\n", encoding="utf-8")
    (run / "notes.json").write_text(
        json.dumps({"acoes": [{"descricao": "Avaliar o WSCI"}]}, ensure_ascii=False),
        encoding="utf-8",
    )
    (run / "recording.wav").write_bytes(b"RIFF\x00\x00WSCI")
    (run / "run.log").write_text(
        "2026-07-03 10:20:46,359 INFO wendes.distribution.email: Ata enviada para ['x']\n",
        encoding="utf-8",
    )
    store.db.execute(
        "CREATE TABLE action_items (id INTEGER PRIMARY KEY AUTOINCREMENT, meeting_date TEXT,"
        " meeting_started_at TEXT, descricao TEXT, evidencia TEXT)"
    )
    store.db.execute(
        "INSERT INTO action_items (meeting_date, meeting_started_at, descricao)"
        " VALUES ('2026-07-03', '09:30', 'Avaliar o WSCI'), ('2026-07-02', '09:30', 'WSCI')"
    )
    store.db.commit()
    return store, run


def test_parse_pairs():
    assert parse_pairs(["WSCI=WSSEI", " a b = c "]) == [("WSCI", "WSSEI"), ("a b", "c")]
    with pytest.raises(ValueError):
        parse_pairs(["sem-igual"])
    with pytest.raises(ValueError):
        parse_pairs(["=x"])
    with pytest.raises(ValueError):
        parse_pairs(["WSSEI=WSSEI"])


def test_ata_sections():
    assert ata_sections(ATA, "WSCI") == ["Resumo", "Ações", "Perguntas em aberto"]
    assert ata_sections(ATA, "03/07") == ["Cabeçalho"]
    assert ata_sections(ATA, "nada") == []


def test_aplica_em_arquivos_e_banco_da_reuniao(meeting):
    store, run = meeting
    res = apply_errata(store.db, run, "2026-07-03", "09:30", [("WSCI", "WSSEI")])
    assert res.missing == []
    assert res.files == {"ata.md": 3, "notes.json": 1, "transcript.txt": 1}
    assert res.db == {"ata": 3, "ações (descricao)": 1}
    assert "WSCI" not in (run / "ata.md").read_text(encoding="utf-8")
    assert (run / "recording.wav").read_bytes().endswith(b"WSCI")  # áudio intocado
    assert "WSCI" not in store.db.execute("SELECT ata_markdown FROM meetings").fetchone()[0]
    rows = dict(store.db.execute("SELECT meeting_date, descricao FROM action_items"))
    assert rows == {"2026-07-03": "Avaliar o WSSEI", "2026-07-02": "WSCI"}  # outra reunião


def test_simulacao_nao_grava(meeting):
    store, run = meeting
    res = apply_errata(store.db, run, "2026-07-03", "09:30", [("WSCI", "WSSEI")], write=False)
    assert res.files["ata.md"] == 3
    assert "WSCI" in (run / "ata.md").read_text(encoding="utf-8")


def test_troca_nao_encontrada_nao_grava_nada(meeting):
    store, run = meeting
    res = apply_errata(
        store.db, run, "2026-07-03", "09:30", [("WSCI", "WSSEI"), ("XPTO", "Y")]
    )
    assert res.missing == [("XPTO", "Y")]
    assert "WSCI" in (run / "ata.md").read_text(encoding="utf-8")


def test_troca_que_quebra_json_aborta(meeting):
    store, run = meeting
    with pytest.raises(json.JSONDecodeError):
        apply_errata(store.db, run, "2026-07-03", "09:30", [('o WSCI"', "x")])
    assert "WSCI" in (run / "ata.md").read_text(encoding="utf-8")


def test_last_sent(meeting):
    _, run = meeting
    assert last_sent(run) == ("2026-07-03", "10:20")
    (run / "run.log").unlink()
    assert last_sent(run) is None


def test_markdown_da_errata():
    md = errata_markdown(
        "2026-07-03", [("WSCI", "WSSEI", ["Resumo", "Ações"])],
        date_format="%d/%m/%Y", sent=("2026-07-03", "10:20"), today="2026-07-03",
    )
    assert "## Correção da ata de 03/07/2026" in md
    assert "A ata enviada hoje às 10:20 tinha" in md
    assert "| WSCI | WSSEI | Resumo, Ações |" in md
    outro_dia = errata_markdown(
        "2026-07-03", [], date_format="%d/%m/%Y", sent=("2026-07-03", "10:20"),
        today="2026-07-04",
    )
    assert "enviada em 03/07/2026 às 10:20" in outro_dia
    assert "A ata enviada tinha" in errata_markdown("2026-07-03", [], sent=None)


def test_send_errata(smtp):  # noqa: F811
    cfg = make_cfg(distribution={"email_enabled": True, "email_to": ["a@x"],
                                 "email_from": "w@x"})
    assert send_errata(cfg, "## Correção", "2026-07-03")
    msg = FakeSMTP.sent[-1]
    assert msg["Subject"].startswith("Correção: Ata da Daily — Equipe Teste")
    assert msg["To"] == "a@x"


def test_send_errata_desabilitado(smtp):  # noqa: F811
    cfg = make_cfg(distribution={"email_enabled": False})
    assert not send_errata(cfg, "x", "2026-07-03")
    assert FakeSMTP.sent == []
