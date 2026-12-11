"""Errata de uma reunião: corrige termos já gravados e monta o e-mail de correção.

Uma troca é literal (diferencia maiúsculas) e vale para tudo o que a reunião
deixou: os arquivos de texto da pasta da execução (ata, transcrição, notas,
payload de ações, página exportada), a ata e o registro no `history.sqlite`, as
ações em `action_items` e o índice de busca. O e-mail lista só as trocas que
aparecem na ata, com as seções onde aparecem.
"""
from __future__ import annotations

import json
import logging
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import date as date_cls
from pathlib import Path

from wendes.datefmt import format_date

log = logging.getLogger(__name__)

# Arquivos que não são texto da reunião (áudio, segredos).
_SKIP = {"recording.wav", "admin_code.txt"}
_SENT_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}):\d{2}\S* .*Ata enviada para")


@dataclass
class ErrataResult:
    # caminho relativo à pasta da execução -> ocorrências trocadas
    files: dict[str, int] = field(default_factory=dict)
    db: dict[str, int] = field(default_factory=dict)
    # troca -> seções da ata onde aparecia (vazia: não está na ata)
    ata_sections: dict[tuple[str, str], list[str]] = field(default_factory=dict)
    missing: list[tuple[str, str]] = field(default_factory=list)


def parse_pairs(raw: list[str]) -> list[tuple[str, str]]:
    """["errado=certo", ...] -> [("errado", "certo"), ...]"""
    pairs = []
    for item in raw:
        wrong, sep, right = item.partition("=")
        if not sep or not wrong.strip():
            raise ValueError(f"troca inválida (use \"errado=certo\"): {item!r}")
        if wrong.strip() == right.strip():
            raise ValueError(f"troca sem efeito (os dois lados são iguais): {item!r}")
        pairs.append((wrong.strip(), right.strip()))
    return pairs


def _replace(text: str, pairs: list[tuple[str, str]]) -> tuple[str, int]:
    total = 0
    for wrong, right in pairs:
        total += text.count(wrong)
        text = text.replace(wrong, right)
    return text, total


def ata_sections(ata: str, needle: str) -> list[str]:
    """Seções (##) da ata em que o termo aparece, na ordem da ata."""
    found: list[str] = []
    current = "Cabeçalho"
    for line in ata.splitlines():
        if line.startswith("## "):
            current = line[3:].strip()
        elif needle in line and current not in found:
            found.append(current)
    return found


def _text_files(run_dir: Path) -> list[Path]:
    out = []
    for path in sorted(run_dir.rglob("*")):
        if not path.is_file() or path.name in _SKIP:
            continue
        try:
            path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        out.append(path)
    return out


def _db_targets(db: sqlite3.Connection):
    """(rótulo, tabela, coluna, WHERE, params) que pertencem à reunião."""
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    targets = [
        ("ata", "meetings", "ata_markdown", "date = ? AND started_at = ?"),
        ("registro", "meetings", "record_json", "date = ? AND started_at = ?"),
    ]
    if "action_items" in tables:
        for col in ("descricao", "evidencia"):
            targets.append(
                (f"ações ({col})", "action_items", col,
                 "meeting_date = ? AND meeting_started_at = ?")
            )
    return [t for t in targets if t[1] in tables]


def apply_errata(
    db: sqlite3.Connection,
    run_dir: Path,
    date: str,
    started_at: str,
    pairs: list[tuple[str, str]],
    *,
    write: bool = True,
) -> ErrataResult:
    """Aplica as trocas na reunião. Com write=False só conta (simulação).

    Se alguma troca não aparecer em lugar nenhum, nada é gravado e ela volta
    em `missing` (provável erro de digitação).
    """
    res = ErrataResult()
    seen: set[tuple[str, str]] = set()

    new_files: dict[Path, str] = {}
    for path in _text_files(run_dir):
        text = path.read_text(encoding="utf-8")
        for pair in pairs:
            if pair[0] in text:
                seen.add(pair)
        fixed, n = _replace(text, pairs)
        if not n:
            continue
        if path.suffix == ".json":
            json.loads(fixed)  # a troca não pode quebrar o JSON
        new_files[path] = fixed
        res.files[str(path.relative_to(run_dir))] = n

    params = (date, started_at)
    db_updates = []
    for label, table, col, where in _db_targets(db):
        rows = db.execute(f"SELECT rowid, {col} FROM {table} WHERE {where}", params).fetchall()
        count = 0
        for rowid, value in rows:
            if not value:
                continue
            for pair in pairs:
                if pair[0] in value:
                    seen.add(pair)
            fixed, n = _replace(value, pairs)
            if n:
                count += n
                db_updates.append((table, col, rowid, fixed))
        if count:
            res.db[label] = res.db.get(label, 0) + count

    ata_file = run_dir / "ata.md"
    ata = ata_file.read_text(encoding="utf-8") if ata_file.exists() else ""
    for pair in pairs:
        res.ata_sections[pair] = ata_sections(ata, pair[0])
    res.missing = [p for p in pairs if p not in seen]
    if not write or res.missing:
        return res

    for path, text in new_files.items():
        path.write_text(text, encoding="utf-8")
    for table, col, rowid, value in db_updates:
        db.execute(f"UPDATE {table} SET {col} = ? WHERE rowid = ?", (value, rowid))
    db.commit()
    log.info("Errata aplicada em %s: arquivos %s, banco %s", run_dir, res.files, res.db)
    return res


def last_sent(run_dir: Path) -> tuple[str, str] | None:
    """(data, HH:MM) do último envio da ata registrado no run.log."""
    log_file = run_dir / "run.log"
    if not log_file.exists():
        return None
    found = None
    for line in log_file.read_text(encoding="utf-8", errors="replace").splitlines():
        m = _SENT_RE.match(line)
        if m:
            found = (m.group(1), m.group(2))
    return found


def _md_cell(text: str) -> str:
    return text.replace("|", "\\|")


def errata_markdown(
    date: str,
    rows: list[tuple[str, str, list[str]]],
    *,
    date_format: str = "",
    sent: tuple[str, str] | None = None,
    today: str | None = None,
) -> str:
    """Corpo do e-mail: tabela "Onde se lê / Leia-se / Seção"."""
    shown = format_date(date, date_format)
    today = today or date_cls.today().isoformat()
    if sent is None:
        quando = ""
    elif sent[0] == today:
        quando = f" hoje às {sent[1]}"
    else:
        quando = f" em {format_date(sent[0], date_format)} às {sent[1]}"
    lines = [
        f"## Correção da ata de {shown}",
        "",
        f"A ata enviada{quando} tinha alguns termos transcritos errado."
        " Seguem as correções:",
        "",
        "| Onde se lê | Leia-se | Seção |",
        "|---|---|---|",
    ]
    for wrong, right, sections in rows:
        lines.append(f"| {_md_cell(wrong)} | {_md_cell(right)} | {_md_cell(', '.join(sections))} |")
    lines += [
        "",
        "O restante da ata continua valendo.",
        "",
        "---",
        "",
        "_Nota enviada por Wendes._",
        "",
    ]
    return "\n".join(lines)
