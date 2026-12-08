"""Delivery policy: whether an already decided advice may be notified now."""

from __future__ import annotations

import pytest

from custom_components.ventwise.application.notifications.policy import DeliveryRequest, evaluate_delivery
from ventwise_core import Action

pytestmark = pytest.mark.unit


def request(**overrides):
    values = dict(action=Action.OPEN, score=0.8, notification_enabled=True, channel_available=True,
                  stable_for_seconds=600, stability_seconds_required=300)
    values.update(overrides)
    return DeliveryRequest(**values)


def test_plain_advice_is_delivered():
    assert evaluate_delivery(request()).should_notify


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        (dict(action=Action.NONE), "no_recommendation"),
        (dict(notification_enabled=False), "notification_channel"),
        (dict(channel_available=False), "notification_channel"),
        (dict(duplicate=True), "duplicate"),
        (dict(quiet_hours_active=True), "quiet_hours"),
        (dict(stable_for_seconds=10), "stability"),
        (dict(cooldown_active=True), "cooldown"),
        (dict(score=0.1, minimum_score=0.35), "minimum_score"),
    ],
)
def test_each_filter_names_its_reason(overrides, reason):
    outcome = evaluate_delivery(request(**overrides))
    assert not outcome.should_notify and outcome.suppressed_by == reason


def test_safety_bypasses_stability_and_cooldown_but_quiet_hours_only_when_allowed():
    base = dict(is_safety=True, stable_for_seconds=0, cooldown_active=True)
    assert evaluate_delivery(request(**base)).should_notify
    quiet = request(quiet_hours_active=True, **base)
    assert evaluate_delivery(quiet).suppressed_by == "quiet_hours"
    assert evaluate_delivery(request(quiet_hours_active=True, safety_bypasses_quiet_hours=True, **base)).should_notify


def test_duplicate_safety_is_still_suppressed():
    assert evaluate_delivery(request(is_safety=True, duplicate=True)).suppressed_by == "duplicate"


def test_immediate_advice_skips_stability_and_cooldown_but_respects_quiet_hours():
    assert evaluate_delivery(request(immediate=True, stable_for_seconds=0, cooldown_active=True)).should_notify
    assert evaluate_delivery(request(immediate=True, quiet_hours_active=True)).suppressed_by == "quiet_hours"


def test_advice_already_notified_by_the_other_section_is_covered():
    outcome = evaluate_delivery(request(covered_by_other_section=True))
    assert not outcome.should_notify and outcome.suppressed_by == "covered"


def test_safety_and_immediate_advice_are_never_covered():
    assert evaluate_delivery(request(covered_by_other_section=True, is_safety=True)).should_notify
    assert evaluate_delivery(request(covered_by_other_section=True, immediate=True)).should_notify
