"""Remote-control security contract for this app: no surface for any of the three controls.

This is a local Streamlit dashboard. It serves no HTTP route of its own beyond Streamlit's, so a
control is exempt below only where the code has no such surface; the markers are what the security
ratchet reads. A change that adds such a surface replaces the matching marker with the real check
from `fleet_ratchets.security_contract` (`assert_redirect_to_metadata_refused`,
`assert_replayed_delivery_refused`, `assert_ticket_single_use`). Contract: docs/ratchets/safety/security-ratchet.md.
"""

# security-contract-exempt: redirect: no outbound fetch of a URL a request, a payload or a stored user setting names; the only hosts reached are the Frankfurter base constants in src/payments/fx_rates.py and the operator's ACCOUNTING_BASE_URL environment value joined to fixed paths in src/payments/accounting_api_client.py, so nothing an outside caller controls can steer a fetch or a redirect

# security-contract-exempt: replay: the app receives no webhook; Stripe payments are pulled by the app through the Stripe API client (src/payments/stripe_client.py), never pushed to a route of its own

# security-contract-exempt: ticket: the app serves no WebSocket route and mints no socket ticket; Streamlit's own session socket is the framework's, and the app registers no handler beside it
