"""Ata do modo assist com notas vazias (daily de 08/12/2026).

Numa reunião longa, a janela de transcrição de cada rodada das notas ficava do
tamanho do contexto inteiro; as operações não cabiam em OPS_MAX_TOKENS, o JSON
saía cortado e a rodada (ou o catch-up inteiro) se perdia. A ata saía só com as
pendências antigas, e o resumo falava só delas.
"""
from __future__ import annotations

import json
import re

from conftest import FakeLlm, make_cfg
from wendes.assistant import finalize
from wendes.assistant.budget import estimate_tokens
from wendes.assistant.finalize import build_ata, catch_up_notes, finalize_assist
from wendes.assistant.notes import (
    WINDOW_MAX_TOKENS,
    Notes,
    NotesUpdater,
    PrevPending,
    has_content,
)
from wendes.assistant.state import MeetingState
from wendes.facilitator.state_machine import MeetingRecord, PersonRecord
from wendes.speech.stt_batch import TranscriptSegment

PEOPLE = ["Fulana da Silva", "Beltrano Souza"]
FALA = ("ontem terminei a revisão do módulo de intimações e hoje sigo com os testes "
        "de integração do serviço de comunicação, sem impedimentos por enquanto")


class TruncatingLlm(FakeLlm):
    """Notas: JSON válido só se a janela tiver até `max_lines` falas (acima disso a
    resposta "estoura" max_tokens e sai cortada, como no LLM real)."""

    def __init__(self, max_lines: int = 8, summary: str = "Resumo da transcrição."):
        super().__init__()
        self.max_lines = max_lines
        self.summary = summary

    def ask(self, prompt, **kwargs):
        self.prompts.append(prompt)
        self.kwargs.append(kwargs)
        if "NOTAS VIVAS" in prompt:
            trecho = prompt.split("<transcricao>")[-1]
            stamps = re.findall(r"^\[(\d\d:\d\d)\]", trecho, re.M)
            if len(stamps) > self.max_lines:
                return ('{"ops": [{"op": "add_point", "topico": "Status", "texto": "a"}, '
                        '{"op": "add_po')
            return json.dumps({"ops": [
                {"op": "add_point", "topico": f"Status {stamps[0]}", "texto": "andamento",
                 "ts": stamps[0]},
            ]})
        return self.summary


def _long_state(run, n=120, source="live"):
    st = MeetingState(run, run_id="r", date="2026-12-08", started_at="10:33")
    for i in range(n):
        st.add_segment(i * 20.0, i * 20.0 + 18, FALA, source=source)
    return st


def _pending():
    return [PrevPending(id="P1", descricao="Entregar relatório dos acertos",
                        meeting_date="2026-12-07")]


def test_janela_de_cada_rodada_tem_teto(tmp_path):
    st = _long_state(tmp_path)
    upd = NotesUpdater(st, None, FakeLlm(), system="sys", context_tokens=32000)
    _, chosen = upd.build_prompt(st.segments)
    used = sum(estimate_tokens(s.line("não identificado")) + 1 for s in chosen)
    assert 1 < len(chosen) < len(st.segments)
    assert used <= WINDOW_MAX_TOKENS


def test_catch_up_de_reuniao_longa_reduz_a_janela_e_cobre_tudo(tmp_path):
    cfg = make_cfg(data_dir=str(tmp_path / "data"))
    st = _long_state(tmp_path)
    rec = MeetingRecord(date="2026-12-08", started_at="10:33")
    llm = TruncatingLlm(max_lines=8)
    rounds = catch_up_notes(cfg, llm, st, rec, max_rounds=100)
    notes = json.loads((tmp_path / "notes.json").read_text(encoding="utf-8"))
    assert rounds >= 120 // 8
    assert notes["_ultimo_segmento"] == 120  # nenhuma fala ficou para trás
    assert notes["topicos"]
    assert len(llm.prompts) < 4 * rounds  # a janela reduzida não volta logo ao teto


def test_llm_sempre_invalido_nao_trava_o_catch_up(tmp_path):
    cfg = make_cfg(data_dir=str(tmp_path / "data"))
    st = _long_state(tmp_path)
    llm = FakeLlm(responses=["lixo"])
    rec = MeetingRecord(date="2026-12-08", started_at="10:33")
    assert catch_up_notes(cfg, llm, st, rec, max_rounds=100) == 0
    assert len(llm.prompts) <= 2 * finalize.MAX_CATCH_UP_FAILURES


async def test_ao_vivo_trecho_que_sempre_falha_e_pulado(tmp_path):
    st = MeetingState(tmp_path, run_id="r", date="2026-12-08", started_at="10:33")
    st.add_segment(0, 2, "bom dia")
    upd = NotesUpdater(st, None, FakeLlm(), system="sys")
    upd.fail_round(list(st.segments))
    assert upd.last_seg_id == 0  # primeira falha: tenta de novo
    upd.fail_round(list(st.segments))
    assert upd.last_seg_id == 1 and upd.skipped == 1 and not upd.has_new()


def test_ata_com_notas_vazias_resume_a_transcricao_e_nao_as_pendencias(tmp_path):
    cfg = make_cfg(data_dir=str(tmp_path / "data"))
    st = _long_state(tmp_path, n=3)
    (tmp_path / "notes.json").write_text(Notes(pendencias_anteriores=_pending())
                                         .model_dump_json())
    rec = MeetingRecord(date="2026-12-08", started_at="10:33",
                        people=[PersonRecord(name=p, present=True) for p in PEOPLE])
    llm = FakeLlm(routes={"a partir da transcrição": ["Equipe atualizou intimações."]})
    ata = build_ata(cfg, llm, rec, st, room_url="sala", duration_s=2746)
    assert "Equipe atualizou intimações." in ata
    assert "resumo feito direto da transcrição" in ata
    assert not any("notas finais" in p for p in llm.prompts)
    assert "Entregar relatório dos acertos" in ata  # segue na seção própria


def test_resumo_das_notas_ignora_pendencias_intocadas(tmp_path):
    cfg = make_cfg(data_dir=str(tmp_path / "data"))
    notes = Notes(pendencias_anteriores=_pending())
    assert not has_content(notes)
    from wendes.assistant.notes import Op, apply_ops

    apply_ops(notes, [Op(op="add_decision", texto="Congelar a main")])
    llm = FakeLlm(responses=["Decidiram congelar a main."])
    assert finalize.ata_summary(cfg, llm, notes) == "Decidiram congelar a main."
    assert "Congelar a main" in llm.prompts[0]
    assert "Entregar relatório" not in llm.prompts[0]


def test_resumo_de_transcricao_longa_em_partes(tmp_path):
    cfg = make_cfg(data_dir=str(tmp_path / "data"), llm={"context_tokens": 4096})
    st = _long_state(tmp_path, n=200)
    llm = FakeLlm(routes={"Junte-os": ["Resumo final."], "parte": ["Resumo de uma parte."]})
    assert finalize.transcript_summary(cfg, llm, st) == "Resumo final."
    parts = [p for p in llm.prompts if "(parte " in p]
    assert len(parts) >= 2
    assert all(estimate_tokens(p) < 4096 for p in parts)


def test_so_gravacao_ponta_a_ponta_gera_topicos(tmp_path, monkeypatch):
    """Cenário de hoje: reunião só gravada, 45 min, LLM que corta JSON grande."""
    cfg = make_cfg(data_dir=str(tmp_path / "data"))
    run = tmp_path / "run"
    run.mkdir()
    st = MeetingState(run, run_id="r", date="2026-12-08", started_at="10:33")
    (run / "notes.json").write_text(Notes(pendencias_anteriores=_pending()).model_dump_json())
    batch = [TranscriptSegment(i * 20.0, i * 20.0 + 18, FALA) for i in range(135)]
    monkeypatch.setattr(finalize, "batch_transcript", lambda cfg, run_dir, wav: batch)
    rec = MeetingRecord(date="2026-12-08", started_at="10:33")
    path = finalize_assist(cfg, None, run, rec, run / "recording.wav", distribute=False,
                           llm=TruncatingLlm(max_lines=10), state=st)
    ata = path.read_text(encoding="utf-8")
    assert "Nenhum tópico registrado." not in ata
    assert "### Status 00:00" in ata
    assert "a partir da transcrição da gravação" in ata


def test_resposta_cortada_nao_vira_zero_operacoes():
    """Log de 08/12: "Notas: 0 operação(ões) aplicada(s), 0 descartada(s)". O JSON
    cortado fazia o extract_json achar o primeiro op como "objeto", que validava
    como OpsResponse vazio; agora é inválido e a janela é reduzida."""
    from wendes.assistant.llm_queue import ask_json
    from wendes.assistant.notes import OpsResponse

    cut = ('{"ops": [{"op": "add_point", "topico": "Status", "texto": "ok", "ts": "00:10"},'
           ' {"op": "add_po')
    assert ask_json(FakeLlm(responses=[cut]), "p", OpsResponse) is None
    assert ask_json(FakeLlm(responses=["{}"]), "p", OpsResponse) is None
    ok = ask_json(FakeLlm(responses=['{"ops": []}']), "p", OpsResponse)
    assert ok is not None and ok.ops == []


def test_resummarize_de_so_gravacao_refaz_as_notas(tmp_path, monkeypatch):
    """Na ata de 08/12, notes.json ficou com o cursor no fim do lote; no resummarize
    os ids do lote recomeçam em 1 e o catch-up pulava tudo."""
    cfg = make_cfg(data_dir=str(tmp_path / "data"))
    run = tmp_path / "run"
    run.mkdir()
    pend = _pending()
    pend[0].status = "mencionada"
    old = {**Notes(pendencias_anteriores=pend).model_dump(), "_ultimo_segmento": 135}
    (run / "notes.json").write_text(json.dumps(old))
    batch = [TranscriptSegment(i * 20.0, i * 20.0 + 18, FALA) for i in range(30)]
    monkeypatch.setattr(finalize, "batch_transcript", lambda cfg, run_dir, wav: batch)
    rec = MeetingRecord(date="2026-12-08", started_at="10:33")
    path = finalize_assist(cfg, None, run, rec, run / "recording.wav", distribute=False,
                           llm=TruncatingLlm(max_lines=10))  # state=None: resummarize
    ata = path.read_text(encoding="utf-8")
    assert "Nenhum tópico registrado." not in ata
    notes = json.loads((run / "notes.json").read_text())
    assert notes["_ultimo_segmento"] == 30
    assert notes["pendencias_anteriores"][0]["descricao"] == "Entregar relatório dos acertos"
    assert notes["pendencias_anteriores"][0]["status"] == "sem_mencao"
