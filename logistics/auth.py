"""Microsoft sign-in (MSAL, authorization code flow) for @greenhouse.ca accounts."""
import msal

from .config import Settings
from .rights import email_allowed

SCOPES = ["User.Read"]


def _app(s: Settings) -> msal.ConfidentialClientApplication:
    return msal.ConfidentialClientApplication(
        s.azure_client_id, authority=s.authority, client_credential=s.azure_client_secret)


def start_flow(s: Settings) -> dict:
    """Returns the flow dict to keep in the session; flow['auth_uri'] is where to send the browser."""
    return _app(s).initiate_auth_code_flow(SCOPES, redirect_uri=s.azure_redirect_uri, prompt="select_account")


def finish_flow(s: Settings, flow: dict, query: dict) -> dict:
    """Completes sign-in. Returns {email, name, oid} or raises PermissionError."""
    result = _app(s).acquire_token_by_auth_code_flow(flow, query)
    if "error" in result:
        raise PermissionError(result.get("error_description") or result["error"])
    return user_from_claims(result.get("id_token_claims") or {}, s)


def user_from_claims(claims: dict, s: Settings) -> dict:
    """Checks the token belongs to the Greenhouse tenant and an allowed email domain."""
    if s.azure_tenant_id and claims.get("tid") != s.azure_tenant_id:
        raise PermissionError("This account is not in the Greenhouse Microsoft tenant.")
    email = (claims.get("preferred_username") or claims.get("email") or claims.get("upn") or "").lower()
    if not email_allowed(email, s.allowed_email_domain):
        raise PermissionError(f"Only @{s.allowed_email_domain} accounts can open this dashboard.")
    return {"email": email, "name": claims.get("name") or email, "oid": claims.get("oid") or ""}
