"""Fixed ATS 3.4 secondary research models.

The model specifications are inherited unchanged from ATS 3.3 and ATS 3.2.
ATS 3.4 does not fit new coefficients, thresholds or calibrators.
"""
from ats2.quotes import candidate
from ats3.models import fit as ats3_fit
from ats31.models import build as build_base
from ats33 import models as ats33_models

SECONDARY_MODELS = (
    "movement",
    "ats33_market_disruption",
    "ats33_market_agreement_only",
    "ats32_market_trenches",
)
BASELINE_MODEL = "movement"
SECONDARY_CHALLENGERS = (
    "ats33_market_disruption",
    "ats33_market_agreement_only",
    "ats32_market_trenches",
)
MODES = ("full", "select")
SPECS = {
    "movement": ("movement",),
    "ats33_market_disruption": ("movement", "disruption"),
    "ats33_market_agreement_only": ("movement", "agreement"),
    "ats32_market_trenches": ("movement", "trenches"),
}


def load_historical():
    data = build_base()
    features = ats33_models.load_features()
    ats33_models.attach(data, features)
    return data


def has_blocks(row, model):
    return ats33_models.has_blocks(row, SPECS[model])


def fit_predict(train, test):
    """Fit each fixed model on train rows and return {model: {game: p}}."""
    out = {}
    for model, spec in SPECS.items():
        tr = [r for r in train if has_blocks(r, model)]
        te = [r for r in test if has_blocks(r, model)]
        if not tr or not te:
            out[model] = {}
            continue
        vals = ats3_fit(tr, te, spec)
        out[model] = {r["game"]: float(p) for r, p in zip(te, vals)}
    return out


def choose_side(p, mode, q):
    if p is None:
        return "PASS"
    if mode == "full":
        if p > 0.5:
            return "HOME"
        if p < 0.5:
            return "AWAY"
        return "PASS"
    if mode != "select":
        raise ValueError("unknown mode " + str(mode))
    if q is None:
        return "PASS"
    return candidate(p, q[1], q[2])
