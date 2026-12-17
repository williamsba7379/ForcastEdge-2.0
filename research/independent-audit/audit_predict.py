"""Public predictor entry point for the independent B / B-FO / B-SO audit."""
from __future__ import annotations

from typing import Any, Dict

from audit_first_order import first_order_context
from audit_second_order import finish_prediction


def predict_three_models(pregame: Dict[str, Any]) -> Dict[str, Any]:
    """Predict Model B, B-FO, and B-SO from one pregame snapshot."""
    ctx = first_order_context(pregame)
    if ctx.get("skipped") is not None:
        return ctx["skipped"]
    return finish_prediction(pregame, ctx)
