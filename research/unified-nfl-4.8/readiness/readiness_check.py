"""Offline readiness gate. Accepts metadata only; never reads environment values."""
import unittest

REQUIRED = frozenset({'SUPABASE_URL', 'SUPABASE_PUBLISHABLE_KEY',
    'RESEARCH45_WORKER_KEY', 'RESEARCH42_RECEIPT_KEY', 'RESEARCH42_WORKER_HMAC'})
GATES = ('owner_remedy_verified', 'all_seven_schedulers_preserved',
    'restricted_rpc_verified', 'independent_signer_verified',
    'document_binding_verified', 'real_acquisition_verified',
    'restart_and_deadline_verified', 'receipt_and_phone_verified')


def readiness(direct_names, group_names=None, evidence=None):
    """Return a fail-closed decision; only literal True satisfies a gate."""
    known = set(direct_names) | set(group_names or ())
    missing = sorted(REQUIRED - known)
    evidence = evidence or {}
    blockers = [name for name in GATES if evidence.get(name) is not True]
    if missing:
        blockers.append('required_config_names_unverified')
    if group_names is None:
        blockers.append('linked_groups_unverified')
    if known & {'RESEARCH48_ATTESTATION_KEY', 'RESEARCH48_ATTESTATION_KEY_FILE',
                 'RESEARCH48_SIGNER_KEY', 'RESEARCH48_SIGNER_KEY_FILE'}:
        blockers.append('signing_key_on_publication_worker')
    if known & {'RESEARCH45_ENQUEUER_KEY', 'RESEARCH45_INTAKE_KEY'}:
        blockers.append('enqueuer_key_on_publication_worker')
    return {'status': 'NO-GO' if blockers else 'READY_FOR_APPROVAL',
            'missing_names': missing, 'blockers': blockers,
            'research_only': True, 'wager': 'NO BET'}


class Tests(unittest.TestCase):
    def setUp(self):
        self.good = dict.fromkeys(GATES, True)

    def test_current_render_names(self):
        result = readiness({'SUPABASE_URL', 'SUPABASE_PUBLISHABLE_KEY'})
        self.assertEqual(len(result['missing_names']), 3)
        self.assertEqual(result['status'], 'NO-GO')

    def test_groups_unknown(self):
        self.assertIn('linked_groups_unverified', readiness(REQUIRED, evidence=self.good)['blockers'])

    def test_group_names_resolve(self):
        self.assertEqual(readiness([], REQUIRED, self.good)['status'], 'READY_FOR_APPROVAL')

    def test_each_gate_required(self):
        for gate in GATES:
            with self.subTest(gate=gate):
                self.assertEqual(readiness(REQUIRED, [], {**self.good, gate: False})['status'], 'NO-GO')

    def test_string_true_rejected(self):
        self.assertEqual(readiness(REQUIRED, [], {**self.good, GATES[0]: 'true'})['status'], 'NO-GO')

    def test_signer_secret_forbidden(self):
        for name in ('RESEARCH48_ATTESTATION_KEY', 'RESEARCH48_ATTESTATION_KEY_FILE',
                     'RESEARCH48_SIGNER_KEY', 'RESEARCH48_SIGNER_KEY_FILE'):
            with self.subTest(name=name):
                self.assertIn('signing_key_on_publication_worker',
                              readiness(REQUIRED | {name}, [], self.good)['blockers'])

    def test_enqueuer_secret_forbidden(self):
        for name in ('RESEARCH45_ENQUEUER_KEY', 'RESEARCH45_INTAKE_KEY'):
            with self.subTest(name=name):
                self.assertIn('enqueuer_key_on_publication_worker',
                              readiness(REQUIRED | {name}, [], self.good)['blockers'])

    def test_never_authorizes_deploy(self):
        self.assertEqual(readiness(REQUIRED, [], self.good)['status'], 'READY_FOR_APPROVAL')
        self.assertEqual(readiness(REQUIRED, [], self.good)['wager'], 'NO BET')


if __name__ == '__main__':
    unittest.main(verbosity=2)
