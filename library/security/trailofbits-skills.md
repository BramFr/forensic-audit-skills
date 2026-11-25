# Deep Security Engineering & Verification

Clean-room methodology for threat modeling, static-analysis triage, cryptographic hygiene, and supply-chain verification.

## Analysis Workflow
#schema:phase|objective|method|deliverable
1. Trust Boundaries|Map actors, entry points, privilege transitions, assets|Enumerate external inputs, IPC, storage, and signing keys|Attack surface inventory with trust levels
2. Invariant Derivation|Define properties that must hold under adversarial input|State conservation, auth monotonicity, bounds, non-bypassability|Test-ready security invariants list
3. Variant Hunting|Find all sibling instances of any discovered flaw|AST/pattern sweep across every module sharing the sink|Exhaustive sink-to-source coverage table
4. Crypto & Parsing|Verify primitive selection, nonce uniqueness, canonical parsing|Check AEAD use, key separation, strict parser rejection|Zero custom crypto or ambiguous dual-parsing
5. Supply Chain|Verify pinned commits/hashes, lockfiles, build isolation|Audit CI workflows, install hooks, unpinned actions/deps|Pinned immutable SHA/hash verification

## Strict Verification Rules
- Confirm every theoretical finding with a concrete, minimal proof-of-concept trace or unit regression test in an isolated sandbox.
- Report unverified paths explicitly as hypotheses; verify `state_before != state_after` after applying any remediation.
