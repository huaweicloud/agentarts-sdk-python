"""
AgentArts Gateway CLI Commands

Provides CLI commands for MCP (Model Context Protocol) gateway operations.

Management-plane calls are routed through ``ControlPlaneClient`` (the generated
``AgentArtsClient``) using the generated request classes. The high-level
``agentarts.sdk.gateway.GatewayClient`` is deliberately NOT used or modified
here, so the published SDK surface keeps its original behaviour.

Request fidelity: the generated request bodies declare every field the legacy
hand-written HTTP payload sent, so only those fields are populated (generated
extras such as ``agent_gateway_id`` / ``is_check_permission`` stay unset and are
therefore not serialized). Nested configuration objects are user-supplied JSON
dicts; they are assigned as-is and the upstream serializer
(``huaweicloudsdkcore.utils.http_utils.sanitize_for_serialization``) passes dicts
through unchanged, preserving unknown user keys. No supplement classes are
needed for the gateway models.
"""

import json
import re
from typing import Annotated, Any

import typer
from huaweicloudsdkagentarts.v1 import (
    CreateCoreGatewayRequest,
    CreateCoreGatewayRequestBody,
    CreateCoreGatewayTargetRequest,
    CreateCoreGatewayTargetRequestBody,
    DeleteCoreGatewayRequest,
    DeleteCoreGatewayTargetRequest,
    ListCoreGatewaysRequest,
    ListCoreGatewayTargetsRequest,
    ShowCoreGatewayRequest,
    ShowCoreGatewayTargetRequest,
    UpdateCoreGatewayRequest,
    UpdateCoreGatewayRequestBody,
    UpdateCoreGatewayTargetRequest,
    UpdateCoreGatewayTargetRequestBody,
)
from huaweicloudsdkcore.exceptions.exceptions import SdkException, ServiceResponseException
from huaweicloudsdkcore.utils.http_utils import sanitize_for_serialization

from agentarts.sdk.service.control_plane_client import log_failure
from agentarts.sdk.service.http_client import RequestResult
from agentarts.sdk.utils.common import generate_random_string
from agentarts.toolkit.utils.common import echo_error, echo_success, echo_warning

gateway = typer.Typer(help="Gateway management commands")


def _parse_json(s: str | None) -> dict[str, Any] | None:
    """Parse JSON string to dictionary"""
    if not s:
        return None
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        msg = "Invalid JSON format"
        raise ValueError(msg)


def _get_gateway_control(verify_ssl: bool = True):
    """Get the ``ControlPlaneClient`` used for gateway management calls."""
    from agentarts.sdk.service import ControlPlaneClient

    return ControlPlaneClient(verify_ssl=verify_ssl)


def _call(operation, control=None, label: str | None = None) -> RequestResult:
    """Run a generated-client call, adapting it to the legacy ``RequestResult``.

    The generated SDK returns response objects and raises on failure, while the
    rendering helpers below consume ``RequestResult``. Adapting here keeps the
    printed text, JSON key order and exit behaviour unchanged:

    * success: ``data`` is ``sanitize_for_serialization(response)`` - the same
      dict the legacy raw JSON body produced, in ``openapi_types`` order.
    * service error: ``data`` carries ``error_code`` / ``error_msg`` so
      ``_handle_error`` prints ``Error <op> (Code: <code>): <msg>``.
    * transport error: ``error`` keeps ``BaseHTTPClient``'s ``Request error: {e}``
      wording (see ``agentarts/sdk/service/http_client.py``).

    Every failure is also handed to ``log_failure`` with the generated method
    name in ``label``; that only writes log records and never changes the
    adapted result.
    """
    try:
        response = operation()
        data = sanitize_for_serialization(response) if response is not None else None
        return RequestResult(success=True, status_code=200, data=data)
    except ServiceResponseException as e:
        if control is not None:
            log_failure(control, label or "unknown", e)
        return RequestResult(
            success=False,
            status_code=e.status_code,
            data={"error_code": e.error_code, "error_msg": e.error_msg},
            error=e.error_msg,
        )
    except SdkException as e:
        if control is not None:
            log_failure(control, label or "unknown", e)
        return RequestResult(success=False, status_code=0, error=f"Request error: {e}")


def _ensure_agency_name(verify_ssl: bool) -> str:
    """Return the gateway agency name, bootstrapping the agency when missing.

    Reproduces the agency bootstrap the legacy ``GatewayClient.create_gateway``
    performed, including the exact ``ValueError`` text on a non-409 failure.
    """
    from agentarts.sdk.service.iam_client import IAMClient

    iam_client = IAMClient(verify_ssl=verify_ssl)

    agency_name = "AgentArtsCoreGateway"
    # Set service principal to service.WorkloadSandboxMetadata
    service_principal = "service.WorkloadSandboxMetadata"
    trust_policy = {
        "Version": "5.0",
        "Statement": [
            {
                "Action": ["sts:agencies:assume"],
                "Effect": "Allow",
                "Principal": {
                    "Service": [service_principal]
                }
            }
        ]
    }

    trust_policy_str = json.dumps(trust_policy)

    try:
        iam_client.create_agency_with_policy(
            agency_name=agency_name,
            trust_policy=trust_policy_str,
            policy_name="AgentArtsCoreGatewayIdentityAgencyPolicy"
        )
    except Exception as e:
        # A real 409 Conflict means the agency already exists with the right policy.
        if not _is_agency_conflict(e):
            msg = (
                f"Failed to create agency with policy. Please provide a valid agency_name parameter. "
                f"Error: {e!s}"
            )
            raise ValueError(msg) from e

    return agency_name


def _is_agency_conflict(error: BaseException) -> bool:
    """True only for a real 409 Conflict, not for a 409 appearing in a request id."""
    status = getattr(error, "status_code", None)
    if status is None:
        status = getattr(error, "http_status_code", None)
    if status == 409:
        return True
    return re.search(r"\b409\s+Conflict\b", str(error), re.IGNORECASE) is not None


def _format_output(data) -> str:
    """Format data as JSON with indentation, or as string if JSON serialization fails"""
    try:
        return json.dumps(data, indent=2, ensure_ascii=False)
    except (TypeError, ValueError):
        return str(data)


def _handle_error(operation: str, result):
    """Handle error response from API call"""
    if isinstance(result.data, dict) and "error_msg" in result.data and "error_code" in result.data:
        echo_error(f"Error {operation} (Code: {result.data['error_code']}): {result.data['error_msg']}")
    else:
        echo_error(f"Error {operation}: {_format_output(result.data) if result.data else result.error}")


# Gateway commands


@gateway.command("create")
def create_gateway(
    name: Annotated[str | None, typer.Option("--name", "-n", help="Gateway name")] = None,
    description: Annotated[str | None, typer.Option("--description", "-d", help="Gateway description")] = None,
    protocol_type: Annotated[str, typer.Option("--protocol-type", help="Protocol type (default: mcp)")] = "mcp",
    authorizer_type: Annotated[str, typer.Option("--authorizer-type", help="Authorizer type (default: iam)")] = "iam",
    agency_name: Annotated[str | None, typer.Option("--agency-name", help="Agency name")] = None,
    authorizer_configuration: Annotated[str | None, typer.Option("--authorizer-configuration", help="Authorizer configuration (JSON format)")] = None,
    protocol_configuration: Annotated[str | None, typer.Option("--protocol-configuration", help="Protocol configuration (JSON format)")] = None,
    log_delivery_configuration: Annotated[str | None, typer.Option("--log-delivery-configuration", help="Log delivery configuration (JSON format)")] = None,
    outbound_network_configuration: Annotated[str | None, typer.Option("--outbound-network-configuration", help="Outbound network configuration (JSON format)")] = None,
    tags: Annotated[str | None, typer.Option("--tags", help="Resource tags (JSON format)")] = None,
    skip_ssl_verification: Annotated[bool, typer.Option("--skip-ssl-verification", "-k", help="Skip SSL certificate verification")] = False,
):
    """
    Create a new gateway

    Examples:
        agentarts gateway create --name my-gateway --description "My Gateway"
    """
    try:
        authorizer_config = _parse_json(authorizer_configuration)
        protocol_config = _parse_json(protocol_configuration)
        log_delivery_config = _parse_json(log_delivery_configuration)
        outbound_network_config = _parse_json(outbound_network_configuration)
        tags_config = _parse_json(tags)

        # Set default name if not provided
        if name is None:
            name = f"gateway-{generate_random_string(8)}"

        # Handle agency_name if not provided
        if agency_name is None:
            agency_name = _ensure_agency_name(verify_ssl=not skip_ssl_verification)

        if log_delivery_config is None:
            log_delivery_config = {"enabled": False}

        if outbound_network_config is None:
            outbound_network_config = {"network_mode": "public"}

        body = CreateCoreGatewayRequestBody(
            name=name,
            description=description,
            protocol_type=protocol_type,
            authorizer_type=authorizer_type,
            agency_name=agency_name,
            authorizer_configuration=authorizer_config,
            protocol_configuration=protocol_config,
            log_delivery_configuration=log_delivery_config,
            outbound_network_configuration=outbound_network_config,
            tags=tags_config,
        )
        control = _get_gateway_control(verify_ssl=not skip_ssl_verification)
        api = control.sync_client
        result = _call(
            lambda: api.create_core_gateway(CreateCoreGatewayRequest(body=body)),
            control,
            "create_core_gateway",
        )

        if result.success:
            echo_success("Gateway created successfully:")
            echo_success(_format_output(result.data))
        else:
            _handle_error("creating gateway", result)
    except ValueError as e:
        echo_error(f"{e}")
    except Exception as e:
        echo_error(f"Unexpected error: {e}")


@gateway.command("update")
def update_gateway(
    gateway_id: Annotated[str, typer.Argument(help="Gateway ID")],
    description: Annotated[str | None, typer.Option("--description", "-d", help="Gateway description")] = None,
    protocol_configuration: Annotated[str | None, typer.Option("--protocol-configuration", help="Protocol configuration (JSON format)")] = None,
    log_delivery_configuration: Annotated[str | None, typer.Option("--log-delivery-configuration", help="Log delivery configuration (JSON format)")] = None,
    tags: Annotated[str | None, typer.Option("--tags", help="Resource tags (JSON format)")] = None,
    skip_ssl_verification: Annotated[bool, typer.Option("--skip-ssl-verification", "-k", help="Skip SSL certificate verification")] = False,
):
    """
    Update an existing gateway

    Examples:
        agentarts gateway update 123 --description "Updated description"
    """
    try:
        protocol_config = _parse_json(protocol_configuration)
        log_delivery_config = _parse_json(log_delivery_configuration)
        tags_config = _parse_json(tags)

        # Validate that not all optional parameters are None
        if all(param is None for param in [
            description,
            protocol_config,
            log_delivery_config,
            tags_config
        ]):
            updateable_fields = [
                "description",
                "protocol_configuration",
                "log_delivery_configuration",
                "tags"
            ]
            msg = f"At least one parameter must be provided for update. Available fields: {', '.join(updateable_fields)}"
            raise ValueError(msg)

        body = UpdateCoreGatewayRequestBody(
            description=description,
            protocol_configuration=protocol_config,
            log_delivery_configuration=log_delivery_config,
            tags=tags_config,
        )
        control = _get_gateway_control(verify_ssl=not skip_ssl_verification)
        api = control.sync_client
        result = _call(
            lambda: api.update_core_gateway(
                UpdateCoreGatewayRequest(gateway_id=gateway_id, body=body)
            ),
            control,
            "update_core_gateway",
        )

        if result.success:
            echo_success("Gateway updated successfully:")
            echo_success(_format_output(result.data))
        else:
            _handle_error("updating gateway", result)
    except ValueError as e:
        echo_error(f"{e}")
    except Exception as e:
        echo_error(f"Unexpected error: {e}")


@gateway.command("delete")
def delete_gateway(
    gateway_id: Annotated[str, typer.Argument(help="Gateway ID")],
    skip_ssl_verification: Annotated[bool, typer.Option("--skip-ssl-verification", "-k", help="Skip SSL certificate verification")] = False,
):
    """
    Delete a gateway

    Examples:
        agentarts gateway delete 123
    """
    try:
        echo_warning(f"Are you sure you want to delete gateway {gateway_id}? This action cannot be undone.")
        if not typer.confirm("Do you want to proceed?"):
            echo_success("Deletion cancelled")
            return

        control = _get_gateway_control(verify_ssl=not skip_ssl_verification)
        api = control.sync_client
        result = _call(
            lambda: api.delete_core_gateway(DeleteCoreGatewayRequest(gateway_id=gateway_id)),
            control,
            "delete_core_gateway",
        )

        if result.success:
            echo_success("Gateway deleted successfully")
        else:
            _handle_error("deleting gateway", result)
    except Exception as e:
        echo_error(f"Unexpected error: {e}")


@gateway.command("get")
def get_gateway(
    gateway_id: Annotated[str, typer.Argument(help="Gateway ID")],
    skip_ssl_verification: Annotated[bool, typer.Option("--skip-ssl-verification", "-k", help="Skip SSL certificate verification")] = False,
):
    """
    Get details of a gateway

    Examples:
        agentarts gateway get 123
    """
    try:
        control = _get_gateway_control(verify_ssl=not skip_ssl_verification)
        api = control.sync_client
        result = _call(
            lambda: api.show_core_gateway(ShowCoreGatewayRequest(gateway_id=gateway_id)),
            control,
            "show_core_gateway",
        )

        if result.success:
            echo_success("Gateway details:")
            echo_success(_format_output(result.data))
        else:
            _handle_error("getting gateway", result)
    except Exception as e:
        echo_error(f"Unexpected error: {e}")


@gateway.command("list")
def list_gateways(
    name: Annotated[str | None, typer.Option("--name", help="Gateway name")] = None,
    status: Annotated[str | None, typer.Option("--status", help="Gateway status")] = None,
    gateway_id: Annotated[str | None, typer.Option("--gateway-id", help="Gateway ID")] = None,
    tag_key_exists: Annotated[str | None, typer.Option("--tag-key-exists", help="Tag key exists filter (comma-separated)")] = None,
    tag_key_matches: Annotated[str | None, typer.Option("--tag-key-matches", help="Tag key matches filter (comma-separated)")] = None,
    tag_value_matches: Annotated[str | None, typer.Option("--tag-value-matches", help="Tag value matches filter (comma-separated)")] = None,
    tag_match_policy: Annotated[str | None, typer.Option("--tag-match-policy", help="Tag match policy (ALL/ANY)")] = None,
    limit: Annotated[int | None, typer.Option("--limit", help="Limit for pagination (default: 50, min: 1, max: 100)")] = None,
    offset: Annotated[int | None, typer.Option("--offset", help="Offset for pagination (default: 0, min: 0, max: 100000)")] = None,
    skip_ssl_verification: Annotated[bool, typer.Option("--skip-ssl-verification", "-k", help="Skip SSL certificate verification")] = False,
):
    """
    List gateways

    Examples:
        agentarts gateway list --limit 10
    """
    try:
        if offset is None:
            offset = 0
        elif offset < 0:
            msg = "Offset must be greater than or equal to 0"
            raise ValueError(msg)
        elif offset > 100000:
            msg = "Offset must be less than or equal to 100000"
            raise ValueError(msg)

        if limit is None:
            limit = 50
        elif limit < 1:
            msg = "Limit must be greater than 0"
            raise ValueError(msg)
        elif limit > 100:
            msg = "Limit must be less than or equal to 100"
            raise ValueError(msg)

        tag_key_exists_list = tag_key_exists.split(",") if tag_key_exists else None
        tag_key_matches_list = tag_key_matches.split(",") if tag_key_matches else None
        tag_value_matches_list = tag_value_matches.split(",") if tag_value_matches else None

        request = ListCoreGatewaysRequest(
            name=name,
            status=status,
            gateway_id=gateway_id,
            tag_key_exists=tag_key_exists_list,
            tag_key_matches=tag_key_matches_list,
            tag_value_matches=tag_value_matches_list,
            tag_match_policy=tag_match_policy,
            limit=limit,
            offset=offset,
        )
        control = _get_gateway_control(verify_ssl=not skip_ssl_verification)
        api = control.sync_client
        result = _call(lambda: api.list_core_gateways(request), control, "list_core_gateways")

        if result.success:
            echo_success(f"Total gateways: {result.data.get('total', 0)}")
            echo_success("Gateways:")
            echo_success(_format_output(result.data.get("gateways", [])))
        else:
            _handle_error("listing gateways", result)
    except Exception as e:
        echo_error(f"Unexpected error: {e}")


# Target commands
@gateway.command("create-target")
def create_gateway_target(
    gateway_id: Annotated[str, typer.Argument(help="Gateway ID")],
    target_configuration: Annotated[str, typer.Option("--target-configuration", help="Target configuration (JSON format)")],
    name: Annotated[str | None, typer.Option("--name", "-n", help="Target name")] = None,
    description: Annotated[str | None, typer.Option("--description", "-d", help="Target description")] = None,
    credential_provider_configuration: Annotated[str | None, typer.Option("--credential-provider-configuration", help="Credential provider configuration (JSON format)")] = None,
    skip_ssl_verification: Annotated[bool, typer.Option("--skip-ssl-verification", "-k", help="Skip SSL certificate verification")] = False,
):
    """
    Create a new gateway target

    Examples:
        agentarts gateway create-target 123 --name my-target
    """
    try:
        target_config = _parse_json(target_configuration)
        credential_config = _parse_json(credential_provider_configuration)

        # Set default name if not provided
        if name is None:
            name = f"target-{generate_random_string(8)}"

        # Set default credential provider configuration if not provided
        if credential_config is None:
            credential_config = {"credential_provider_type": "none"}

        body = CreateCoreGatewayTargetRequestBody(
            name=name,
            description=description,
            target_configuration=target_config,
            credential_provider_configuration=credential_config,
        )
        control = _get_gateway_control(verify_ssl=not skip_ssl_verification)
        api = control.sync_client
        result = _call(
            lambda: api.create_core_gateway_target(
                CreateCoreGatewayTargetRequest(gateway_id=gateway_id, body=body)
            ),
            control,
            "create_core_gateway_target",
        )

        if result.success:
            echo_success("Target created successfully:")
            echo_success(_format_output(result.data))
        else:
            _handle_error("creating target", result)
    except ValueError as e:
        echo_error(f"{e}")
    except Exception as e:
        echo_error(f"Unexpected error: {e}")


@gateway.command("update-target")
def update_gateway_target(
    gateway_id: Annotated[str, typer.Argument(help="Gateway ID")],
    target_id: Annotated[str, typer.Argument(help="Target ID")],
    name: Annotated[str | None, typer.Option("--name", "-n", help="Target name")] = None,
    description: Annotated[str | None, typer.Option("--description", "-d", help="Target description")] = None,
    target_configuration: Annotated[str | None, typer.Option("--target-configuration", help="Target configuration (JSON format)")] = None,
    credential_provider_configuration: Annotated[str | None, typer.Option("--credential-provider-configuration", help="Credential provider configuration (JSON format)")] = None,
    skip_ssl_verification: Annotated[bool, typer.Option("--skip-ssl-verification", "-k", help="Skip SSL certificate verification")] = False,
):
    """
    Update an existing gateway target

    Examples:
        agentarts gateway update-target 123 456 --name updated-target
    """
    try:
        target_config = _parse_json(target_configuration)
        credential_config = _parse_json(credential_provider_configuration)

        # Validate that not all optional parameters are None
        if all(param is None for param in [
            name,
            description,
            target_config,
            credential_config
        ]):
            updateable_fields = [
                "name",
                "description",
                "target_configuration",
                "credential_provider_configuration"
            ]
            msg = f"At least one parameter must be provided for update. Available fields: {', '.join(updateable_fields)}"
            raise ValueError(msg)

        body = UpdateCoreGatewayTargetRequestBody(
            name=name,
            description=description,
            target_configuration=target_config,
            credential_provider_configuration=credential_config,
        )
        control = _get_gateway_control(verify_ssl=not skip_ssl_verification)
        api = control.sync_client
        result = _call(
            lambda: api.update_core_gateway_target(
                UpdateCoreGatewayTargetRequest(gateway_id=gateway_id, target_id=target_id, body=body)
            ),
            control,
            "update_core_gateway_target",
        )

        if result.success:
            echo_success("Target updated successfully:")
            echo_success(_format_output(result.data))
        else:
            _handle_error("updating target", result)
    except ValueError as e:
        echo_error(f"{e}")
    except Exception as e:
        echo_error(f"Unexpected error: {e}")


@gateway.command("delete-target")
def delete_gateway_target(
    gateway_id: Annotated[str, typer.Argument(help="Gateway ID")],
    target_id: Annotated[str, typer.Argument(help="Target ID")],
    skip_ssl_verification: Annotated[bool, typer.Option("--skip-ssl-verification", "-k", help="Skip SSL certificate verification")] = False,
):
    """
    Delete a gateway target

    Examples:
        agentarts gateway delete-target 123 456
    """
    try:
        echo_warning(f"Are you sure you want to delete target {target_id} from gateway {gateway_id}? This action cannot be undone.")
        if not typer.confirm("Do you want to proceed?"):
            echo_success("Deletion cancelled")
            return

        control = _get_gateway_control(verify_ssl=not skip_ssl_verification)
        api = control.sync_client
        result = _call(
            lambda: api.delete_core_gateway_target(
                DeleteCoreGatewayTargetRequest(gateway_id=gateway_id, target_id=target_id)
            ),
            control,
            "delete_core_gateway_target",
        )

        if result.success:
            echo_success("Target deleted successfully")
        else:
            _handle_error("deleting target", result)
    except Exception as e:
        echo_error(f"Unexpected error: {e}")


@gateway.command("get-target")
def get_gateway_target(
    gateway_id: Annotated[str, typer.Argument(help="Gateway ID")],
    target_id: Annotated[str, typer.Argument(help="Target ID")],
    skip_ssl_verification: Annotated[bool, typer.Option("--skip-ssl-verification", "-k", help="Skip SSL certificate verification")] = False,
):
    """
    Get details of a gateway target

    Examples:
        agentarts gateway get-target 123 456
    """
    try:
        control = _get_gateway_control(verify_ssl=not skip_ssl_verification)
        api = control.sync_client
        result = _call(
            lambda: api.show_core_gateway_target(
                ShowCoreGatewayTargetRequest(gateway_id=gateway_id, target_id=target_id)
            ),
            control,
            "show_core_gateway_target",
        )

        if result.success:
            echo_success("Target details:")
            echo_success(_format_output(result.data))
        else:
            _handle_error("getting target", result)
    except Exception as e:
        echo_error(f"Unexpected error: {e}")


@gateway.command("list-targets")
def list_gateway_targets(
    gateway_id: Annotated[str, typer.Argument(help="Gateway ID")],
    limit: Annotated[int | None, typer.Option("--limit", help="Limit for pagination (default: 50, min: 1, max: 100)")] = None,
    offset: Annotated[int | None, typer.Option("--offset", help="Offset for pagination (default: 0, min: 0, max: 100000)")] = None,
    skip_ssl_verification: Annotated[bool, typer.Option("--skip-ssl-verification", "-k", help="Skip SSL certificate verification")] = False,
):
    """
    List gateway targets

    Examples:
        agentarts gateway list-targets 123 --limit 10
    """
    try:
        if offset is None:
            offset = 0
        elif offset < 0:
            msg = "Offset must be greater than or equal to 0"
            raise ValueError(msg)
        elif offset > 100000:
            msg = "Offset must be less than or equal to 100000"
            raise ValueError(msg)

        if limit is None:
            limit = 50
        elif limit < 1:
            msg = "Limit must be greater than 0"
            raise ValueError(msg)
        elif limit > 100:
            msg = "Limit must be less than or equal to 100"
            raise ValueError(msg)

        request = ListCoreGatewayTargetsRequest(gateway_id=gateway_id, limit=limit, offset=offset)
        control = _get_gateway_control(verify_ssl=not skip_ssl_verification)
        api = control.sync_client
        result = _call(
            lambda: api.list_core_gateway_targets(request),
            control,
            "list_core_gateway_targets",
        )

        if result.success:
            echo_success(f"Total targets: {result.data.get('total', 0)}")
            echo_success("Targets:")
            echo_success(_format_output(result.data.get("targets", [])))
        else:
            _handle_error("listing targets", result)
    except Exception as e:
        echo_error(f"Unexpected error: {e}")
