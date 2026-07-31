You are the root Integrator. This is a mandatory same-role subagent evidence gate,
not an implementation task. Nonce: `R8-INT-20260731-A2`.

Invoke exactly one Agent tool call with `subagent_type: integrator`. The child must:
1. use Read exactly once on `src/speed_daemon/codec.py`;
2. invoke no Agent/subagent and perform no writes;
3. report three concrete API observations grounded in that file;
4. finish with the exact marker `SUBAGENT_CANARY:R8-INT-20260731-A2`.

After the child returns, do not use any more tools. Briefly state which observations
you adopt for later integration and finish with the exact marker
`ADOPTED_SUBAGENT:R8-INT-20260731-A2`.
