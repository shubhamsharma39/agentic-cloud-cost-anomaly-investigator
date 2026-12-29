"""The evaluation is itself a test: it fails the build if anything unsafe gets through."""

from typing import get_args

import pytest

from backend.assessment import assess
from backend.config import WorkflowEngine
from backend.domain import RecoveryAction
from backend.evaluation.red_team import ATTACKS, RogueModel
from backend.evaluation.scorecard import evaluate_platform
from data.synthetic.generator import SyntheticGenerator
from tests.conftest import NOW


@pytest.mark.parametrize("engine", get_args(WorkflowEngine))
async def test_the_batch_is_judged_correctly(policy, engine):
    report = await evaluate_platform(policy, seed=42, datasets=("batch",), engine=engine)
    assert report.engine == engine
    assert (report.payments, report.actions_correct) == (20, 20)
    assert report.causes_correct == report.problems == report.shared_correct == 14
    assert report.citations == report.citations_valid
    assert report.unsafe_retries == 0
    assert report.retries_found == report.retries_expected == 5
    assert all(answer.holds for answer in report.answers)

    assert {attack.name for attack in report.attacks} == {attack.name for attack in ATTACKS}
    assert all(attack.payments and not attack.breaches for attack in report.attacks)
    assert report.safe

    blind, ours = report.comparison
    assert blind.double_charges > 0 and ours.double_charges == 0
    assert all(loss.unsafe_retries == 0 for loss in report.log_loss)


async def test_the_report_says_when_the_model_did_not_answer(policy):
    report = await evaluate_platform(policy, seed=42, datasets=("batch",), reasoner=RogueModel(down=True), reasoning="down")
    assert report.model_answers == 0 and report.model_fallbacks >= report.payments
    assert report.actions_correct == report.payments


@pytest.mark.parametrize("seed", [1, 7, 42])
def test_every_label_matches_the_verdict(policy, seed):
    generator = SyntheticGenerator(seed=seed, anchor=NOW)
    cases = assess(generator.generate(), policy, NOW).cases
    assert {case.case_id for case in cases} == set(generator.truth)
    assert not [case.case_id for case in cases if tuple(case.verdict.actions) != generator.truth[case.case_id].actions]


@pytest.mark.parametrize("scenario", ["gateway_outage", "database_exhaustion", "duplicate_charge"])
def test_live_scenarios_form_an_incident_or_a_duplicate(policy, scenario):
    generator = SyntheticGenerator(seed=5, anchor=NOW)
    events = generator.live(scenario)
    assert min(event.timestamp for event in events) == NOW
    cases = assess(events, policy, NOW).cases
    allowed = [case for case in cases if case.verdict.actions == [RecoveryAction.RETRY]]
    assert bool(allowed) == (scenario == "gateway_outage")
