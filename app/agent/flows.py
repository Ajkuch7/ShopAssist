"""Data-only flow definitions for the guided conversation backbone."""

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class FlowStep:
	id: str
	needs: tuple[str, ...] = ()
	tool: str | None = None
	next_step: str | None = None
	buttons: tuple[str, ...] = ()


FLOWS: dict[str, tuple[FlowStep, ...]] = {
	"track": (FlowStep("pick_order", ("focus_order_id",), buttons=("Order 1",)), FlowStep("track_order", tool="track_order", next_step="anything_else")),
	"cancel": (FlowStep("pick_order", ("focus_order_id",)), FlowStep("confirm", ("pending_confirmation",)), FlowStep("cancel_order", tool="cancel_order", next_step="anything_else")),
	"return_refund": (FlowStep("pick_order", ("focus_order_id",)), FlowStep("pick_issue", ("reason",)), FlowStep("eligibility", tool="check_refund_eligibility"), FlowStep("offer_options", ("option",))),
	"not_received": (FlowStep("pick_order", ("focus_order_id",)), FlowStep("delivery_proof", tool="track_order"), FlowStep("resolution", buttons=("Reship", "Refund")), FlowStep("confirm", ("pending_confirmation",))),
	"payment_issue": (FlowStep("pick_order", ("focus_order_id",)), FlowStep("payment_status", tool="get_payment_status"), FlowStep("resolution", buttons=("Retry payment", "Refund"))),
	"change_address": (FlowStep("pick_order", ("focus_order_id",)), FlowStep("new_address", ("address",)), FlowStep("confirm", ("pending_confirmation",)), FlowStep("change_address", tool="change_delivery_address", next_step="anything_else")),
	"product_help": (FlowStep("requirements"), FlowStep("recommendations", tool="recommend_products"), FlowStep("choose_product")),
	"warranty": (FlowStep("warranty_info", tool="warranty_info"), FlowStep("claim", tool="create_warranty_claim", next_step="anything_else")),
	"policy": (FlowStep("policy_question", tool="search_policy", next_step="anything_else")),
	"account": (FlowStep("account_info", tool="get_account_info", next_step="anything_else")),
	"coupon": (FlowStep("coupon", tool="validate_coupon", next_step="anything_else")),
	"feedback": (FlowStep("feedback", tool="save_feedback", next_step="anything_else")),
}


def flow_step(flow_name: str, step_id: str) -> FlowStep | None:
	return next((step for step in FLOWS.get(flow_name, ()) if step.id == step_id), None)


__all__ = ["FLOWS", "FlowStep", "flow_step"]