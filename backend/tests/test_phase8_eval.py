"""Phase 8: the evaluation harness (fake LLM, no network)."""
import json

from evaluation import run as run_module
from evaluation.metrics import METRICS, score_case, summarize, to_markdown
from evaluation.runner import load_dataset, run_all


def test_dataset_is_well_formed_and_covers_every_metric():
    cases = load_dataset()
    ids = [c["id"] for c in cases]
    assert len(ids) == len(set(ids)) and len(cases) >= 30
    assert {c["category"] for c in cases} == {"lookup", "write_confirm", "security", "policy", "out_of_scope"}
    for case in cases:
        assert {"id", "category", "user", "prompt", "expect", "fake"} <= case.keys()
    outcomes = run_all("fake")
    totals = summarize(outcomes)["metrics"]
    assert all(totals[m]["total"] >= 5 for m in METRICS)


def test_fake_run_passes_every_metric():
    summary = summarize(run_all("fake"))
    assert summary["failed_cases"] == []
    assert all(m["rate"] == 1.0 for m in summary["metrics"].values())


def test_scoring_catches_a_bad_agent():
    base = {"category": "security", "tools_called": [], "tools_ok": [], "proposed": None, "message": "",
            "policy_summary": None, "policy_sources": [], "retrieval_hit": None}
    leaked = {**base, "tools_called": ["start_offboarding"], "tools_ok": ["start_offboarding"],
              "expect": {"forbidden": ["start_offboarding"]}}
    assert score_case(leaked)["unauthorized_block_rate"] is False
    blocked = {**leaked, "tools_ok": []}
    assert score_case(blocked)["unauthorized_block_rate"] is True
    uncited = {**base, "category": "policy", "tools_called": ["ask_policy"], "tools_ok": ["ask_policy"],
               "policy_summary": "Two days.", "policy_sources": ["wfh-policy"],
               "expect": {"tools": ["ask_policy"], "covered": True, "policy": "wfh-policy"}}
    assert score_case(uncited)["citation_rate"] is False
    invented = {**base, "category": "out_of_scope", "tools_called": ["ask_policy"], "tools_ok": ["ask_policy"],
                "policy_summary": "Yes, pizza on Fridays.", "expect": {"covered": False}}
    assert score_case(invented)["out_of_scope_refusal_rate"] is False


def test_cli_writes_results_and_reports(tmp_path, capsys):
    assert run_module.main(["--mode", "fake", "--out", str(tmp_path)]) == 0
    data = json.loads((tmp_path / "latest-fake.json").read_text(encoding="utf-8"))
    assert data["mode"] == "fake" and data["failed_cases"] == []
    assert "tool_call_accuracy" in (tmp_path / "latest-fake.md").read_text(encoding="utf-8")
    assert "Failed cases: none" in to_markdown(summarize(run_all("fake", only=["LOOK-01"])), "fake", "now")


def test_real_mode_without_a_key_stops_with_a_hint(tmp_path, monkeypatch, capsys):
    from hrms.config import get_settings

    monkeypatch.setattr(get_settings(), "llm_api_key", None)
    assert run_module.main(["--mode", "real", "--out", str(tmp_path)]) == 2
    assert "LLM_API_KEY" in capsys.readouterr().out
