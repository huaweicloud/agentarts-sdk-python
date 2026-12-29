"""Manage sandbox skills with the AgentArts SDK skill module."""

import argparse
import os
import time

from agentarts.sdk import InstallProgress, InstallState, SkillManager
from agentarts.sdk.service import RuntimeClient
from agentarts.sdk.skill import (
    DEFAULT_WORKSPACE_DIR,
    SkillContent,
    SkillMetaData,
)

TERMINAL_STATES = {
    InstallState.DONE,
    InstallState.FAIL,
    InstallState.CANCELLED,
    InstallState.UNKNOWN,
}


def require_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"Environment variable {name} is required")
    return value


def wait_for_install(
    manager: SkillManager,
    session_id: str,
    workspace_dir: str,
    skill_id: str,
) -> InstallProgress:
    """Poll the asynchronous installation and return its terminal progress."""
    last_status = None
    while True:
        progress = manager.install_progress(session_id, workspace_dir, skill_id)
        status = (progress.state, progress.stage)
        if status != last_status:
            stage = progress.stage.value if progress.stage else "-"
            percent = f"{progress.percent:.1f}%" if progress.percent is not None else "-"
            print(f"Install: state={progress.state.value}, stage={stage}, progress={percent}")
            last_status = status
        if progress.state in TERMINAL_STATES:
            return progress
        time.sleep(2)


def run_skill_workflow(
    manager: SkillManager,
    session_id: str,
    workspace_dir: str,
    meta: SkillMetaData,
    *,
    force: bool = False,
    uninstall: bool = False,
) -> SkillContent:
    """Prepare skills for an agent and return the instructions it can use."""
    skill_id = meta.skill_id
    if not skill_id:
        raise ValueError("meta.skill_id is required")

    config = manager.get_config(session_id, workspace_dir)
    config.include_orphan_skills = True
    config.max_results = 100
    manager.set_config(session_id, config)

    environment = manager.check_env(session_id, tools=["curl", "tar"])
    print(f"Sandbox tools: {environment.tools}")

    install_id = manager.install(session_id, workspace_dir, meta, force=force)
    print(f"Accepted install {install_id} for skill {skill_id}")
    progress = wait_for_install(manager, session_id, workspace_dir, skill_id)
    if progress.state is not InstallState.DONE:
        raise RuntimeError(
            f"Skill installation ended with {progress.state.value}: {progress.error or 'no details'}"
        )

    skills = manager.list(session_id, workspace_dir)
    for item in skills.items:
        print(f"Skill: {item.skill_id}, on_disk={item.on_disk}, path={item.directory_path}")

    skill = manager.get(session_id, workspace_dir, skill_id)
    print(f"Instructions loaded from {skill.directory_path}:\n{skill.instructions}")

    if uninstall:
        manager.uninstall(session_id, workspace_dir, skill_id)
        print(f"Uninstalled skill {skill_id}")

    return skill


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--force", action="store_true", help="Replace an existing skill")
    parser.add_argument(
        "--uninstall",
        action="store_true",
        help="Uninstall the skill after demonstrating list and get",
    )
    args = parser.parse_args()

    bearer_token = require_env("BEARER_TOKEN")
    agent_name = require_env("AGENTARTS_AGENT_NAME")
    session_id = require_env("AGENTARTS_SESSION_ID")
    workspace_dir = os.getenv("AGENTARTS_WORKSPACE_DIR", DEFAULT_WORKSPACE_DIR)
    meta = SkillMetaData(
        skill_id=require_env("AGENTARTS_SKILL_ID"),
        download_url=require_env("AGENTARTS_SKILL_DOWNLOAD_URL"),
        check_sum=os.getenv("AGENTARTS_SKILL_CHECK_SUM"),
        check_sum_alg=os.getenv("AGENTARTS_SKILL_CHECK_SUM_ALG", "sha256"),
    )

    runtime_client = RuntimeClient(access_token=bearer_token)
    manager = SkillManager(
        runtime_client=runtime_client,
        bearer_token=bearer_token,
        agent_name=agent_name,
        endpoint=os.getenv("AGENTARTS_ENDPOINT_NAME"),
    )
    try:
        run_skill_workflow(
            manager,
            session_id,
            workspace_dir,
            meta,
            force=args.force,
            uninstall=args.uninstall,
        )
    finally:
        manager.close()


if __name__ == "__main__":
    main()
