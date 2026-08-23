"""Calculation tool — pure functions for business logic computations.

Every function takes the resolved rule set from the precedence engine
and the snapshot time explicitly as parameters. No function calls
datetime.now() — all time references use the dataset's snapshot time.

This is the most testable layer: pure inputs → deterministic outputs,
no LLM, no network, no side effects.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, Optional

from src.reliability.precedence import ResolvedRule


@dataclass
class CancellationResult:
    """Result of a cancellation eligibility check."""
    eligible: bool
    fee_inr: float
    reason: str
    order_status: str
    source_document: str


@dataclass
class FailedPickupCreditResult:
    """Result of a failed-pickup credit eligibility check."""
    eligible: bool
    credit_inr: float
    reason: str
    delay_hours: float
    threshold_hours: float
    requires_manager_approval: bool
    source_document: str


@dataclass
class SLABreachResult:
    """Result of an SLA breach check."""
    breached: bool
    target: str
    elapsed_minutes: float
    severity: str
    reason: str
    source_document: str


def _parse_dt(dt_str: Optional[str]) -> Optional[datetime]:
    """Parse a datetime string from the database."""
    if not dt_str:
        return None
    for fmt in ["%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S"]:
        try:
            return datetime.strptime(dt_str, fmt)
        except ValueError:
            continue
    return None


def check_cancellation(
    order: Dict[str, Any],
    resolved: ResolvedRule,
    snapshot_time: datetime,
) -> CancellationResult:
    """Determine if an order can be cancelled and what fee applies.

    Uses the resolved rule set (from precedence engine) to determine
    whether the customer's agreement waives fees or if SOP defaults apply.
    All time calculations use snapshot_time, never wall-clock time.
    """
    status = order.get('status', '').upper()
    rules = resolved.rule_values

    # DELIVERED — cannot cancel
    if status == 'DELIVERED':
        return CancellationResult(
            eligible=False,
            fee_inr=0,
            reason="Order has been delivered and cannot be cancelled.",
            order_status=status,
            source_document=resolved.source_document,
        )

    # PICKED_UP — cannot cancel (use return-to-origin)
    if status == 'PICKED_UP':
        return CancellationResult(
            eligible=False,
            fee_inr=0,
            reason="Order has been picked up. Use the return-to-origin workflow instead.",
            order_status=status,
            source_document=resolved.source_document,
        )

    # DRAFT — free cancellation
    if status == 'DRAFT':
        return CancellationResult(
            eligible=True,
            fee_inr=0,
            reason="Draft orders can be cancelled with no fee.",
            order_status=status,
            source_document=resolved.source_document,
        )

    # BOOKED — check time since booking and agreement terms
    if status == 'BOOKED':
        # Check if agreement waives cancellation fee entirely
        if rules.get('booked_fee_waived', False):
            return CancellationResult(
                eligible=True,
                fee_inr=0,
                reason=(
                    f"Cancellation allowed with no fee per agreement "
                    f"({resolved.source_document}). Agreement waives "
                    f"cancellation fee for BOOKED shipments before pickup."
                ),
                order_status=status,
                source_document=resolved.source_document,
            )

        # Standard SOP logic: free within 30 min of booking, INR 250 after
        booked_at = _parse_dt(order.get('booked_at'))
        cancel_at = _parse_dt(order.get('cancellation_requested_at'))

        if not booked_at or not cancel_at:
            # Use snapshot_time as the reference if cancel time not available
            cancel_at = cancel_at or snapshot_time

        minutes_since_booking = (cancel_at - booked_at).total_seconds() / 60

        if minutes_since_booking <= 30:
            return CancellationResult(
                eligible=True,
                fee_inr=0,
                reason=(
                    f"Cancellation within 30 minutes of booking "
                    f"({minutes_since_booking:.0f} min). No fee."
                ),
                order_status=status,
                source_document=resolved.source_document,
            )
        else:
            fee = rules.get('booked_after_30min_fee', 250)
            return CancellationResult(
                eligible=True,
                fee_inr=fee,
                reason=(
                    f"Cancellation after 30 minutes ({minutes_since_booking:.0f} min "
                    f"since booking). Fee of INR {fee} applies per {resolved.source_document}."
                ),
                order_status=status,
                source_document=resolved.source_document,
            )

    # Unknown status
    return CancellationResult(
        eligible=False,
        fee_inr=0,
        reason=f"Unknown order status: {status}",
        order_status=status,
        source_document=resolved.source_document,
    )


def check_failed_pickup_credit(
    order: Dict[str, Any],
    resolved: ResolvedRule,
    snapshot_time: datetime,
) -> FailedPickupCreditResult:
    """Determine if a failed-pickup service credit is warranted.

    Checks: delay threshold (hours past pickup window end), carrier fault,
    customer fault, and calculates credit amount using the winning rule source.
    """
    rules = resolved.rule_values

    # Check carrier fault
    carrier_fault = bool(order.get('carrier_fault'))
    customer_fault = bool(order.get('customer_fault'))

    if not carrier_fault:
        return FailedPickupCreditResult(
            eligible=False, credit_inr=0,
            reason="Carrier is not at fault — no credit applicable.",
            delay_hours=0, threshold_hours=0,
            requires_manager_approval=False,
            source_document=resolved.source_document,
        )

    if customer_fault:
        return FailedPickupCreditResult(
            eligible=False, credit_inr=0,
            reason="Customer-caused issue present — no credit applicable.",
            delay_hours=0, threshold_hours=0,
            requires_manager_approval=False,
            source_document=resolved.source_document,
        )

    # Calculate delay
    window_end = _parse_dt(order.get('pickup_window_end'))
    pickup_actual = _parse_dt(order.get('pickup_actual_at'))

    if not window_end:
        return FailedPickupCreditResult(
            eligible=False, credit_inr=0,
            reason="Pickup window end time not available.",
            delay_hours=0, threshold_hours=0,
            requires_manager_approval=False,
            source_document=resolved.source_document,
        )

    # Use actual pickup time if available, otherwise snapshot_time
    reference_time = pickup_actual if pickup_actual else snapshot_time
    delay_hours = (reference_time - window_end).total_seconds() / 3600

    # Get threshold from resolved rules
    threshold = rules.get('delay_threshold_hours', 2)

    if delay_hours < threshold:
        return FailedPickupCreditResult(
            eligible=False, credit_inr=0,
            reason=(
                f"Pickup delay ({delay_hours:.1f}h) is below the "
                f"{threshold}h threshold. No credit yet."
            ),
            delay_hours=delay_hours, threshold_hours=threshold,
            requires_manager_approval=False,
            source_document=resolved.source_document,
        )

    # Calculate credit amount
    shipment_fee = float(order.get('shipment_fee_inr', 0))
    fixed_credit = rules.get('credit_amount_fixed')

    if fixed_credit is not None:
        credit = float(fixed_credit)
    else:
        # Formula: min(500, shipment_fee * 10%)
        max_credit = rules.get('credit_max_inr', 500)
        pct = rules.get('credit_pct', 0.10)
        credit = min(max_credit, shipment_fee * pct)

    # Manager approval threshold
    approval_threshold = rules.get('manager_approval_threshold_inr', 1000)
    needs_approval = credit > approval_threshold

    return FailedPickupCreditResult(
        eligible=True,
        credit_inr=credit,
        reason=(
            f"Pickup delayed {delay_hours:.1f}h (threshold: {threshold}h). "
            f"Carrier at fault, no customer fault. "
            f"Credit: INR {credit:.0f} per {resolved.source_document}."
        ),
        delay_hours=delay_hours,
        threshold_hours=threshold,
        requires_manager_approval=needs_approval,
        source_document=resolved.source_document,
    )


def check_sla_breach(
    ticket: Dict[str, Any],
    account: Dict[str, Any],
    resolved: ResolvedRule,
    snapshot_time: datetime,
    severity: str = "P3",
) -> SLABreachResult:
    """Check if the SLA first-response target is breached for a ticket.

    Uses the resolved SLA targets (which may come from an agreement
    or the default policy) and the snapshot time for elapsed time calculation.
    """
    rules = resolved.rule_values
    plan = account.get('plan', 'Standard')

    # Get target for this severity
    # Check if the rules have plan-level targets (policy defaults) or direct targets (agreement)
    if plan in rules and isinstance(rules[plan], dict):
        target_str = rules[plan].get(severity, "")
    elif severity in rules:
        target_str = rules[severity]
    else:
        target_str = ""

    if not target_str:
        return SLABreachResult(
            breached=False, target="unknown", elapsed_minutes=0,
            severity=severity,
            reason=f"No SLA target defined for {severity}/{plan}.",
            source_document=resolved.source_document,
        )

    # Parse target to minutes
    target_minutes = _parse_target_to_minutes(target_str)

    # Calculate elapsed time since ticket creation
    created = _parse_dt(ticket.get('created_at'))
    if not created:
        return SLABreachResult(
            breached=False, target=target_str, elapsed_minutes=0,
            severity=severity,
            reason="Ticket creation time not available.",
            source_document=resolved.source_document,
        )

    elapsed = (snapshot_time - created).total_seconds() / 60

    breached = elapsed > target_minutes

    return SLABreachResult(
        breached=breached,
        target=target_str,
        elapsed_minutes=elapsed,
        severity=severity,
        reason=(
            f"{'BREACHED' if breached else 'Within target'}. "
            f"Elapsed: {elapsed:.0f}min, Target: {target_str} "
            f"({target_minutes:.0f}min). Source: {resolved.source_document}."
        ),
        source_document=resolved.source_document,
    )


def _parse_target_to_minutes(target: str) -> float:
    """Parse an SLA target string like '30 minutes, 24x7' to minutes.

    Handles: '15 minutes', '1 hour', '2 hours', '2 business hours',
    '1 business day', '2 business days'.
    """
    lower = target.lower().strip()

    # Remove qualifiers like "24x7"
    lower = lower.replace(", 24x7", "").replace(",24x7", "").strip()

    if "minute" in lower:
        # "15 minutes" or "30 minutes"
        num = float(''.join(c for c in lower.split("minute")[0] if c.isdigit() or c == '.'))
        return num

    if "hour" in lower:
        num = float(''.join(c for c in lower.split("hour")[0].split("business")[0]
                          if c.isdigit() or c == '.'))
        # Business hours = assume 8-hour workday, but for SLA breach
        # we use actual elapsed time for simplicity
        return num * 60

    if "day" in lower:
        num = float(''.join(c for c in lower.split("day")[0].split("business")[0]
                          if c.isdigit() or c == '.'))
        # 1 business day = 8 hours = 480 min (for breach checking)
        return num * 8 * 60

    return float('inf')  # Can't parse → never breached
