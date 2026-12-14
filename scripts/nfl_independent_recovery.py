#!/usr/bin/env python3
"""Request recovery from a scheduler outside GitHub Actions; no scheduler is provisioned here."""
import argparse
import datetime as dt
import subprocess

from nfl_wednesday_delivery import confirm_empty_slate, find_archive, gate, stamp

WORKFLOW = "model-c-draft.yml"
SLOTS = {"prepare": 40, "deliver": 7, "verify": 30}


def dispatch(repo, ref, operation, now, runner=None):
    """Require an explicit target; acceptance is not proof the run started or delivered."""
    if not repo or not ref:
        raise ValueError("An explicit repository and ref are required")
    slot = SLOTS[operation]
    times = gate(now, slot)
    if operation == "verify" and now >= times[30] + dt.timedelta(minutes=10):
        raise ValueError("Independent verification request is outside the alert window")
    target_day = times[0].date().isoformat()
    invoke = runner or subprocess.run
    invoke(["gh", "api", "--method", "POST",
            f"repos/{repo}/actions/workflows/{WORKFLOW}/dispatches",
            "-f", f"ref={ref}", "-f", f"inputs[operation]=recovery-{operation}",
            "-f", f"inputs[eastern_date]={target_day}"], timeout=20, check=True)
    return target_day


def verify_receipt(repo, ref, now):
    times = gate(now, SLOTS["verify"])
    name = "nfl-review-" + times[0].date().isoformat()
    receipt = find_archive(name, times, now, repo=repo, ref=ref)
    if receipt is None:
        if confirm_empty_slate(times[0]):
            return
        raise ValueError("DEADLINE_MISSED: no verified Wednesday review publication")
    item = receipt[2]
    if stamp(item["created_at"]) < times[0]:
        raise ValueError("DEADLINE_VERIFICATION_FAILED: publication precedes the cutoff")
    print(f"PUBLICATION_VERIFIED: artifact {item['id']}; {item['created_at']}; {item['digest']}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--ref", required=True)
    parser.add_argument("operation", choices=(*SLOTS, "check-receipt"))
    args = parser.parse_args()
    now = dt.datetime.now(dt.timezone.utc)
    if args.operation == "check-receipt":
        verify_receipt(args.repo, args.ref, now)
        return
    day = dispatch(args.repo, args.ref, args.operation, now)
    print(f"RECOVERY_DISPATCH_ACCEPTED: {day} {args.operation}; run and delivery not yet verified")


if __name__ == "__main__":
    main()
