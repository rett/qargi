# Test-only keys of the check-record/1 conformance suite

TEST ONLY. These ed25519 keys are published on purpose, so anyone can sign with them. They sign nothing real: no commit,
release, check record or marshal record outside a test. Never list one of them in a real trust set
(`.check-record/allowed_signers`), in a marshal signers file, in CI settings or in any owner signers file that guards a real
repository.

They are committed because the conformance fixtures need fixed keys: the fixture base commit `B0` holds the public half of
`k-good` in its trust set, and its oids are fixed.

| File | Principal (the key comment) | Used for |
|---|---|---|
| `k-good`, `k-good.pub` | `qargi-00000000000000a1` | principal A: the key every fixture run signs with; listed in `B0`'s `allowed_signers` |
| `k-other`, `k-other.pub` | `qargi-00000000000000b2` | principal B: a second signer (listed only in `BK`), and the "not in the signers" key |
| `owner`, `owner.pub` | `check-record-test-owner` | the owner key of the bootstrap rule (spec 10.4): it signs the bootstrap commit in group Y |
| `owner.signers` | | the owner signers file of group Y, held outside the fixture repository: `owner` for namespace `git` |

- The private keys have no passphrase. git keeps them at mode 0644; a fixture copies a key and sets the copy to mode 0600 before
  it is used (spec 10.1 refuses a key with group or other permission bits).
- The reference verifier (`../verify-record.py`) and its tests (`tests/test_check_record_verifier.py`) use the same keys.
- The policy fixtures of group Y (Y08 to Y28, `../ERRATA.md` E2) also sign as hardware security keys: `../skforge.py` derives two
  test-only credentials (`sk-ssh-ed25519@openssh.com` and `sk-ecdsa-sha2-nistp256@openssh.com`) from fixed public labels, so no
  private key of them is stored here and anyone can sign with them. The same rule holds: never list one of them in an owner
  signers file that guards a real repository.
