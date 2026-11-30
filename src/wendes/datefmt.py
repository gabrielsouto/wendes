"""Formatação de datas para leitura humana (ata, assunto do e-mail).

Internamente (pastas em data/, banco, CLI) a data continua ISO (AAAA-MM-DD);
`date_format` do config.yaml só muda como ela aparece para as pessoas.
"""
from __future__ import annotations

from datetime import date as Date

DEFAULT_DATE_FORMAT = "%Y-%m-%d"


def format_date(iso: str, fmt: str = DEFAULT_DATE_FORMAT) -> str:
    """Formata uma data ISO com `fmt` (strftime). Fora do formato ISO, volta como veio."""
    try:
        return Date.fromisoformat(str(iso).strip()).strftime(fmt or DEFAULT_DATE_FORMAT)
    except ValueError:
        return str(iso)
