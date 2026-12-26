# Peer forecast-challenge reconciliation (WP1)

Offline, zero AI calls, zero external calls. Recorded 7.5.4A.1 benchmark cases were replayed through the corrected methodology (`challenge_independent_forecast`, methodology `wp1_historical_divergence_vs_forward_challenge`).

| Ticker | Before | After | Material before → after | Notes |
| --- | --- | --- | --- | --- |
| RACE | insufficient_evidence / material=False | insufficient_comparable_evidence / material=False | False → False | Acquire economically comparable peers with verified revenue growth before challenging the forecast. |
| ADBE | unresolved / material=True | unresolved_disagreement / material=False | True → False | Resolve why peer history and management guidance point in opposite directions versus the standalone forecast. |
| NFLX | challenged / material=True | historical_peer_divergence / material=False | True → False | Investigate whether the divergence reflects market-share change, structural competitive difference or incompatible peer economics; do not treat it as a contradiction without forwar |
| ASML | challenged / material=True | historical_peer_divergence / material=False | True → False | Investigate whether the divergence reflects market-share change, structural competitive difference or incompatible peer economics; do not treat it as a contradiction without forwar |
| TSM | insufficient_evidence / material=False | insufficient_comparable_evidence / material=False | False → False | Acquire economically comparable peers with verified revenue growth before challenging the forecast. |
| JPM | insufficient_evidence / material=False | insufficient_comparable_evidence / material=False | False → False | Acquire economically comparable peers with verified revenue growth before challenging the forecast. |
| O | insufficient_evidence / material=False | insufficient_comparable_evidence / material=False | False → False | Acquire economically comparable peers with verified revenue growth before challenging the forecast. |
| DAL | corroborated / material=False | historical_peer_consistency / material=False | False → False |  |
| XOM | insufficient_evidence / material=False | insufficient_comparable_evidence / material=False | False → False | Acquire economically comparable peers with verified revenue growth before challenging the forecast. |

## Interpretation

- Historical peer divergence (ASML, NFLX) is now an investigative question, not a material forecast contradiction.
- Mixed-direction disagreement (ADBE: peers above, management guidance below) is preserved as `unresolved_disagreement`, not a material challenge.
- DAL consistency remains corroborated; insufficient-sample cases remain insufficient.
- A material challenge now requires comparable forward peer evidence, traceable economic evidence or corroborated guidance against a sufficiently broad and comparable peer sample.
- The frozen standalone forecast hash is unchanged for every case.
