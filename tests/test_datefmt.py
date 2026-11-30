from __future__ import annotations

from conftest import make_cfg
from wendes.datefmt import format_date
from wendes.distribution.email import ata_subject


def test_format_date_padrao_e_iso():
    assert format_date("2026-07-03") == "2026-07-03"


def test_format_date_com_formato():
    assert format_date("2026-07-03", "%d/%m/%Y") == "03/07/2026"


def test_format_date_fora_do_formato_volta_igual():
    assert format_date("", "%d/%m/%Y") == ""
    assert format_date("amanhã", "%d/%m/%Y") == "amanhã"


def test_date_format_no_assunto_do_email():
    cfg = make_cfg()
    assert ata_subject(cfg, "2026-07-03").endswith("2026-07-03")
    cfg.date_format = "%d/%m/%Y"
    assert ata_subject(cfg, "2026-07-03").endswith("03/07/2026")
