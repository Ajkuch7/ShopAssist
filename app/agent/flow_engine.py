"""Generic helpers for advancing data-defined flow steps."""

from typing import Any

from app.agent.flows import FlowStep


def needs_step(step: FlowStep, collected: dict[str, Any]) -> bool:
	return any(collected.get(key) in (None, "", []) for key in step.needs)


def next_needed(steps: tuple[FlowStep, ...], collected: dict[str, Any]) -> FlowStep | None:
	return next((step for step in steps if needs_step(step, collected)), None)


__all__ = ["needs_step", "next_needed"]