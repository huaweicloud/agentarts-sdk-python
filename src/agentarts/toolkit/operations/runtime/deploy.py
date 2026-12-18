"""Deploy operation implementation"""

from enum import Enum
from pathlib import Path
from typing import Any

from rich.console import Console
from rich.panel import Panel

from agentarts.sdk.service.control_plane_client import log_failure
from agentarts.sdk.service.swr_client import SWRClient
from agentarts.sdk.utils.constant import get_region
from agentarts.toolkit.operations.runtime.config import (
    get_agent,
    get_config_file_path,
    load_config,
)
from agentarts.toolkit.operations.runtime.invoke import _access_endpoint_of, _show_runtime_detail
from agentarts.toolkit.utils.common import (
    echo_error,
    echo_info,
    echo_success,
)
from agentarts.toolkit.utils.runtime.container import (
    build_docker_image,
    check_docker_available,
    check_dockerfile_exists,
    login_to_registry,
    push_image,
    run_container,
    tag_image,
)

console = Console()


class DeployMode(str, Enum):
    """Deploy mode."""

    LOCAL = "local"
    CLOUD = "cloud"


def _build_java_artifact(name: str) -> bool:
    """Build the Java fat jar (``target/<name>.jar``) via ``mvn package``.

    The Dockerfile copies this jar into a JRE image, so it must exist before
    ``docker build``. Mirrors the Java toolkit CLI's deploy build step.
    """
    import subprocess
    import sys

    mvn = "mvn.cmd" if sys.platform == "win32" else "mvn"
    console.print("[bold cyan]Building Java artifact (mvn package)...[/bold cyan]")
    try:
        result = subprocess.run(
            [mvn, "-q", "-B", "-DskipTests", "package"],
            timeout=900,
            check=False,
        )
    except FileNotFoundError:
        echo_error(f"Cannot run Maven ('{mvn}' not found). Install Maven and ensure it is on PATH.")
        return False
    except subprocess.TimeoutExpired:
        echo_error("Maven package timed out after 900s")
        return False
    if result.returncode != 0:
        echo_error(f"Maven package failed (exit {result.returncode})")
        return False

    jar = Path("target") / f"{name}.jar"
    if not jar.exists():
        echo_error(f"Expected jar not found after build: {jar}")
        console.print("[dim]Check the pom.xml <finalName> matches the agent name.[/dim]")
        return False
    return True


def _show_access_endpoint(control: Any, runtime_id: str | None) -> str | None:
    """Best-effort top-level ``access_endpoint`` of a runtime, for the deploy summary.

    The generated create/update responses do not declare ``access_endpoint``, so
    it is read from the generated ``show_core_runtime`` called right after the
    create/update. A failed show call or an empty value only omits the
    "Access Endpoint" summary line; it never fails the deploy.
    """
    if not runtime_id:
        return None
    try:
        detail = _show_runtime_detail(control.sync_client, runtime_id)
    except Exception as e:
        log_failure(control, "show_core_runtime", e)
        return None
    return _access_endpoint_of(detail)


def create_agentarts_runtime(
    agent_name: str,
    swr_image: str,
    region: str,
    agent_config: Any | None = None,
    description: str | None = None,
    verify_ssl: bool | str = True,
) -> dict[str, Any] | None:
    """
    Create or update the AgentArts runtime through ``ControlPlaneClient``.

    Uses ``ControlPlaneClient`` (generated ``create_core_runtime`` /
    ``update_core_runtime``); the request-side supplement class carries the
    field the generated create model does not declare yet. The returned dict is
    the serialized create/update response; when the best-effort ``show_core_runtime``
    made right after it succeeds, it also carries the runtime's top-level
    ``access_endpoint`` (read by the deploy summary).

    Args:
        agent_name: Agent name
        swr_image: SWR image URL
        region: Huawei Cloud region
        agent_config: Agent configuration from yaml
        description: Agent description (overrides config)

    Returns:
        Agent dict if successful, None otherwise
    """
    console.print(f"[bold cyan]Creating AgentArts runtime: [cyan]{agent_name}[/cyan]...")

    control = None
    operation = None
    try:
        from huaweicloudsdkagentarts.v1 import (
            CreateCoreRuntimeRequest,
            CreateCoreRuntimeRequestBody,
            ListCoreRuntimesRequest,
            UpdateCoreRunInvokeConfig,
            UpdateCoreRuntimeRequest,
            UpdateCoreRuntimeRequestBody,
        )
        from huaweicloudsdkcore.utils.http_utils import sanitize_for_serialization

        from agentarts.sdk.service import ControlPlaneClient
        from agentarts.sdk.service.control_plane_supplement import (
            CreateCoreRuntimeInvokeConfigSupplement,
        )

        control = ControlPlaneClient(region, verify_ssl=verify_ssl)
        api = control.sync_client

        artifact_source_config = None
        invoke_config = {}
        network_config = None
        identity_config = None
        observability_config = None
        storage_config = None
        lifecycle_config = None
        env_vars = None
        tags_config = None
        execution_agency_name = None
        agent_gateway_id = None
        arch = None

        if agent_config is not None:
            runtime_cfg = agent_config.runtime

            if runtime_cfg.arch:
                arch = runtime_cfg.arch.value

            if runtime_cfg.artifact_source:
                artifact_source_config = runtime_cfg.artifact_source.to_dict()
                artifact_source_config["url"] = swr_image

            if runtime_cfg.invoke_config:
                invoke_config = {
                    "protocol": runtime_cfg.invoke_config.protocol,
                    "port": runtime_cfg.invoke_config.port,
                }
                if runtime_cfg.invoke_config.file_transfer_config:
                    invoke_config["file_transfer_config"] = {
                        "enabled": runtime_cfg.invoke_config.file_transfer_config.enabled,
                    }
                if runtime_cfg.invoke_config.url_match_type:
                    invoke_config["url_match_type"] = runtime_cfg.invoke_config.url_match_type

            if runtime_cfg.network_config:
                network_config = runtime_cfg.network_config.to_dict()

            if runtime_cfg.identity_configuration:
                identity_config = runtime_cfg.identity_configuration.to_dict()

            if runtime_cfg.observability:
                observability_config = runtime_cfg.observability.to_dict()

            if runtime_cfg.storage_config:
                sc = runtime_cfg.storage_config.to_dict()
                # Validate sfs_turbo: mount_path is required when sfs_turbo_id is set.
                st_list = sc.get("sfs_turbo") or []
                if st_list:
                    st = st_list[0]
                    if st.get("sfs_turbo_id"):
                        if not st.get("mount_path"):
                            msg = "storage_config.sfs_turbo.mount_path is required when sfs_turbo_id is set"
                            raise ValueError(msg)
                if sc:
                    storage_config = sc

            if runtime_cfg.lifecycle_config:
                lc = runtime_cfg.lifecycle_config.to_dict()
                if lc:
                    lifecycle_config = lc

            if runtime_cfg.environment_variables:
                env_vars = [{"key": kv.key, "value": kv.value} for kv in runtime_cfg.environment_variables if kv.value]

            if runtime_cfg.tags:
                tags_config = [{"key": kv.key, "value": kv.value} for kv in runtime_cfg.tags if kv.value]

            execution_agency_name = runtime_cfg.execution_agency_name
            agent_gateway_id = runtime_cfg.agent_gateway_id

        if not artifact_source_config:
            artifact_source_config = {
                "url": swr_image,
                "commands": [],
            }

        if not invoke_config:
            invoke_config = {
                "protocol": "HTTP",
                "port": 8080,
                "file_transfer_config": {"enabled": False},
                "url_match_type": "ACCURATE_MATCH",
            }

        agent_description = description or f"Agent created by AgentArts SDK Toolkit, deployed from {swr_image}"

        # Same upsert decision as the previous implementation: exact-name lookup
        # first, update when the runtime exists, create otherwise.
        operation = "list_core_runtimes"
        listing = api.list_core_runtimes(
            ListCoreRuntimesRequest(name=agent_name, match_type="EXACT")
        )
        existing = next((item for item in (listing.items or []) if item.name == agent_name), None)

        # Bind the config dicts with the upstream binder; the request-side
        # supplement class carries the field the generated create model does not
        # declare yet (url_match_type).
        artifact_source = api._deserialize(artifact_source_config, "CoreRunArtifactSource")
        network = api._deserialize(network_config, "CoreRunOutboundNetwork") if network_config else None
        observability = api._deserialize(observability_config, "CoreRunObservability") if observability_config else None
        storage = api._deserialize(storage_config, "CoreRunStorageConfig") if storage_config else None
        lifecycle = api._deserialize(lifecycle_config, "CoreRunLifecycleConfig") if lifecycle_config else None
        environment_variables = api._deserialize(env_vars, "list[CoreRunEnvironmentVariable]") if env_vars is not None else None
        tags = api._deserialize(tags_config, "list[CoreRunTagItem]") if tags_config is not None else None

        if existing is not None:
            operation = "update_core_runtime"
            # Aligned with the upstream update definition: only port/protocol are sent, and
            # network_config/agent_gateway_id/arch are create-only (not sent on update).
            invoke_update = UpdateCoreRunInvokeConfig(
                port=invoke_config.get("port"),
                protocol=invoke_config.get("protocol"),
            )
            body = UpdateCoreRuntimeRequestBody(
                description=agent_description,
                artifact_source=artifact_source,
                environment_variables=environment_variables,
                invoke_config=invoke_update,
                observability=observability,
                storage_config=storage,
                tags=tags,
                execution_agency_name=execution_agency_name,
                lifecycle_config=lifecycle,
            )
            request = UpdateCoreRuntimeRequest(runtime_id=existing.id, body=body)
            response = api.update_core_runtime(request)
        else:
            operation = "create_core_runtime"
            identity = api._deserialize(identity_config, "CoreRunIdentityCreateReqBody") if identity_config else None
            invoke_create = api._deserialize(invoke_config, CreateCoreRuntimeInvokeConfigSupplement)
            body = CreateCoreRuntimeRequestBody(
                name=agent_name,
                description=agent_description,
                artifact_source=artifact_source,
                environment_variables=environment_variables,
                identity_configuration=identity,
                execution_agency_name=execution_agency_name,
                network_config=network,
                agent_gateway_id=agent_gateway_id,
                invoke_config=invoke_create,
                observability=observability,
                storage_config=storage,
                tags=tags,
                arch=arch,
                lifecycle_config=lifecycle,
            )
            request = CreateCoreRuntimeRequest(body=body)
            response = api.create_core_runtime(request)

        agent = sanitize_for_serialization(response)
        agent_id = agent.get("id")

        # The generated create/update responses do not declare access_endpoint;
        # the deploy summary reads it from a best-effort show call for the
        # runtime that was just updated (known id) or created (response id).
        runtime_id = existing.id if existing is not None else agent_id
        access_endpoint = _show_access_endpoint(control, runtime_id)
        if access_endpoint:
            agent["access_endpoint"] = access_endpoint

        latest_version = agent.get("latest_version")

        echo_success(f"Runtime '{agent_name}({latest_version})'created/updated successfully with [dim]ID: {agent_id}[/dim]")
        return agent

    except Exception as e:
        if control is not None and operation is not None:
            log_failure(control, operation, e)
        echo_error(f"Failed to create runtime: {e}")
        return None


def deploy_project(
    agent_name: str | None = None,
    mode: DeployMode = DeployMode.CLOUD,
    image_tag: str = "latest",
    local_port: int | None = None,
    swr_org: str | None = None,
    swr_repo: str | None = None,
    description: str | None = None,
    skip_build: bool = False,
    skip_ssl_verification: bool = False,
) -> bool:
    """
    Deploy project.

    Args:
        agent_name: Agent name (uses default if None)
        mode: Deploy mode (local or swr)
        image_tag: Docker image tag
        local_port: Local port (for local mode)
        swr_org: SWR organization (overrides config)
        swr_repo: SWR repository (overrides config)
        description: Agent description (overrides config)
        skip_build: Skip build/push, use config URL directly
        skip_ssl_verification: Skip SSL verification

    Returns:
        True if successful, False otherwise
    """
    config_path = get_config_file_path()
    if not config_path.exists():
        echo_error("Configuration file not found")
        console.print("[dim]Run 'agentarts config' to create configuration first[/dim]")
        return False

    agent_config = get_agent(agent_name)
    if agent_config is None:
        echo_error(f"Agent '{agent_name or 'default'}' not found in configuration")
        return False

    actual_agent_name = agent_config.base.name or agent_name or "agent"
    region = agent_config.base.region or get_region()
    service_port = agent_config.runtime.invoke_config.port if agent_config.runtime.invoke_config else 8080

    echo_info("Deploy Configuration", f"[cyan]Agent:[/cyan] [white]{actual_agent_name}[/white]\n[cyan]Mode:[/cyan] [yellow]{mode.value}[/yellow]\n[cyan]Region:[/cyan] [yellow]{region}[/yellow]")

    if skip_build and mode == DeployMode.LOCAL:
        echo_error("--skip-build is only supported for cloud mode")
        console.print("[dim]For local mode, you need to build the image first[/dim]")
        return False

    if not skip_build:
        if not check_docker_available():
            echo_error("Docker is not available or not running")
            console.print("[dim]Please start Docker and try again[/dim]")
            return False

        if not check_dockerfile_exists():
            echo_error("Dockerfile not found in current directory")
            console.print("[dim]Run 'agentarts config' to generate Dockerfile first[/dim]")
            return False

        # Java projects are built into a shaded fat jar (target/<name>.jar)
        # before the Docker image is built; the Dockerfile only copies that jar
        # into a JRE image.
        language = agent_config.base.language
        if language and language.lower().startswith("java"):
            if not _build_java_artifact(actual_agent_name):
                return False

    if mode == DeployMode.LOCAL:
        if not check_docker_available():
            echo_error("Docker is not available or not running")
            console.print("[dim]Please start Docker and try again[/dim]")
            return False

        if not check_dockerfile_exists():
            echo_error("Dockerfile not found in current directory")
            console.print("[dim]Run 'agentarts config' to generate Dockerfile first[/dim]")
            return False

        local_image_name = f"{actual_agent_name}"
        local_full_image = f"{local_image_name}:{image_tag}"

        console.print(Panel(
            f"[bold]Step 1/2[/bold] Building Docker image\n[dim]Image: {local_full_image}[/dim]",
            title="[bold cyan]Deploy Progress[/bold cyan]",
            border_style="cyan",
        ))
        if not build_docker_image(local_image_name, image_tag):
            return False

        local_service_port = local_port or service_port
        console.print(Panel(
            f"[bold]Step 2/2[/bold] Starting local container\n[dim]Port: {local_service_port}[/dim]",
            title="[bold cyan]Deploy Progress[/bold cyan]",
            border_style="cyan",
        ))
        return run_container(
            image_name=local_image_name,
            image_tag=image_tag,
            port=local_service_port,
            container_name=actual_agent_name,
        )

    verify_ssl = not skip_ssl_verification

    config_artifact_url = None
    if agent_config.runtime and agent_config.runtime.artifact_source:
        config_artifact_url = agent_config.runtime.artifact_source.url

    if skip_build:
        if not config_artifact_url:
            echo_error("No artifact URL found in configuration file")
            console.print("[dim]When using --skip-build, you must set runtime.artifact_source.url in config file[/dim]")
            console.print("[dim]Example:[/dim]")
            console.print("[dim]  runtime:[/dim]")
            console.print("[dim]    artifact_source:[/dim]")
            console.print("[dim]      url: swr.cn-north-4.myhuaweicloud.com/org/repo:v1.0[/dim]")
            return False

        final_swr_image = config_artifact_url
        console.print(Panel(
            f"[bold]Step 1/2[/bold] Using existing image\n[dim]URL: {final_swr_image}[/dim]",
            title="[bold cyan]Deploy Progress[/bold cyan]",
            border_style="cyan",
        ))
        console.print("[dim]Skipping build and push (--skip-build enabled)[/dim]")
    else:
        final_swr_org = swr_org or agent_config.swr_config.organization
        final_swr_repo = swr_repo or agent_config.swr_config.repository

        if not final_swr_org or not final_swr_repo:
            echo_error("SWR organization and repository must be configured")
            console.print("[dim]Specify via --swr-org and --swr-repo options, or configure in yaml[/dim]")
            return False

        if config_artifact_url:
            final_swr_image = config_artifact_url
            console.print(Panel(
                f"[bold]Step 1/5[/bold] Using configured image URL\n[dim]URL: {final_swr_image}[/dim]",
                title="[bold cyan]Deploy Progress[/bold cyan]",
                border_style="cyan",
            ))
            console.print("[dim]Using artifact_source.url from configuration file[/dim]")
        else:
            if not check_docker_available():
                echo_error("Docker is not available or not running")
                console.print("[dim]Please start Docker and try again[/dim]")
                return False

            if not check_dockerfile_exists():
                echo_error("Dockerfile not found in current directory")
                console.print("[dim]Run 'agentarts config' to generate Dockerfile first[/dim]")
                return False

            local_image_name = f"{actual_agent_name}"
            local_full_image = f"{local_image_name}:{image_tag}"

            console.print(Panel(
                f"[bold]Step 1/5[/bold] Building Docker image\n[dim]Image: {local_full_image}[/dim]",
                title="[bold cyan]Deploy Progress[/bold cyan]",
                border_style="cyan",
            ))
            if not build_docker_image(local_image_name, image_tag):
                return False

            console.print(Panel(
                f"[bold]Step 2/5[/bold] Setting up SWR resources\n[dim]Organization: {final_swr_org}\n[dim]Repository: {final_swr_repo}[/dim]",
                title="[bold cyan]Deploy Progress[/bold cyan]",
                border_style="cyan",
            ))

            try:
                swr_client = SWRClient(region=region, verify_ssl=verify_ssl)

                if agent_config.swr_config.organization_auto_create:
                    org_result = swr_client.create_or_get_organization(final_swr_org)
                    if org_result is None:
                        echo_error(f"Failed to create/get organization '{final_swr_org}'")
                        return False
                    echo_success(f"Organization [cyan]{final_swr_org}[/cyan] ready")
                else:
                    org_result = swr_client.get_organization(final_swr_org)
                    if org_result is None:
                        echo_error(f"Organization '{final_swr_org}' not found")
                        console.print("[dim]Set organization_auto_create: true in config to auto-create[/dim]")
                        return False
                    echo_success(f"Using existing organization [cyan]{final_swr_org}[/cyan]")

                if agent_config.swr_config.repository_auto_create:
                    repo_result = swr_client.create_or_get_repository(final_swr_org, final_swr_repo)
                    if repo_result is None:
                        echo_error(f"Failed to create/get repository '{final_swr_org}/{final_swr_repo}'")
                        return False
                    echo_success(f"Repository [cyan]{final_swr_org}/{final_swr_repo}[/cyan] ready")
                else:
                    repo_result = swr_client.get_repository(final_swr_org, final_swr_repo)
                    if repo_result is None:
                        echo_error(f"Repository '{final_swr_org}/{final_swr_repo}' not found")
                        console.print("[dim]Set repository_auto_create: true in config to auto-create[/dim]")
                        return False
                    echo_success(f"Using existing repository [cyan]{final_swr_org}/{final_swr_repo}[/cyan]")

                console.print(Panel(
                    f"[bold]Step 3/5[/bold] Getting SWR credentials\n[dim]Registry: swr.{region}.myhuaweicloud.com[/dim]",
                    title="[bold cyan]Deploy Progress[/bold cyan]",
                    border_style="cyan",
                ))
                login_server, username, password = swr_client.create_swr_secret()
                if not username or not password:
                    echo_error("Failed to get SWR credentials")
                    return False

                if not login_to_registry(login_server, username, password):
                    echo_error("Failed to login to SWR")
                    return False

                final_swr_image = swr_client.get_full_image_name(final_swr_org, final_swr_repo, image_tag)

                console.print(Panel(
                    f"[bold]Step 4/5[/bold] Tagging and pushing image\n[dim]Source: {local_full_image}\n[dim]Target: {final_swr_image}[/dim]",
                    title="[bold cyan]Deploy Progress[/bold cyan]",
                    border_style="cyan",
                ))
                if not tag_image(local_full_image, final_swr_image):
                    echo_error("Failed to tag image")
                    return False

                if not push_image(final_swr_image):
                    echo_error("Failed to push image to SWR")
                    return False

                echo_success(f"Image deployed to [cyan]{final_swr_image}[/cyan]")

            except ImportError:
                echo_error("Huawei Cloud SDK not installed")
                console.print("[dim]Install huaweicloudsdkswr for SWR deployment functionality.[/dim]")
                return False
            except Exception as e:
                echo_error(f"SWR deployment failed: {e}")
                return False

    console.print(Panel(
        f"[bold]Step 5/5[/bold] Creating AgentArts runtime\n[dim]Agent: {actual_agent_name}\n[dim]Image: {final_swr_image}[/dim]",
        title="[bold cyan]Deploy Progress[/bold cyan]",
        border_style="cyan",
    ))
    agent = create_agentarts_runtime(
        agent_name=actual_agent_name,
        swr_image=final_swr_image,
        region=region,
        agent_config=agent_config,
        description=description,
        verify_ssl=verify_ssl,
    )

    if agent is None:
        return False

    runtime_id = agent.get("id")

    full_config = load_config()
    if full_config:
        agent_key = agent_name or full_config.default_agent or "default"
        if agent_key in (full_config.agents or {}):
            full_config.agents[agent_key].runtime.agent_id = runtime_id
            full_config.to_yaml(str(config_path))

    summary = (
        f"[cyan]Agent Name:[/cyan] [white]{actual_agent_name}[/white]\n"
        f"[cyan]Runtime ID:[/cyan] [white]{runtime_id}[/white]\n"
        f"[cyan]Image:[/cyan] [white]{final_swr_image}[/white]\n"
        f"[cyan]Region:[/cyan] [yellow]{region}[/yellow]\n"
    )
    # Top-level access_endpoint of the follow-up show_core_runtime call (see
    # create_agentarts_runtime); absent when that call failed or returned nothing.
    access_endpoint = agent.get("access_endpoint")
    if access_endpoint:
        summary += f"[cyan]Access Endpoint:[/cyan] [white]{access_endpoint}[/white]"

    console.print(Panel(
        summary,
        title="[bold green] Deployment complete! [/bold green]",
        border_style="green",
    ))

    return True
