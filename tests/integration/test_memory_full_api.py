"""Full memory API surface integration tests (ALLOW_CREATE tier).

Covers the APIs added to align the Python SDK with the AgentArts Memory
OpenAPI surface:

- session: enable_session_auth, session multi-value list filter
- messages: message-level id, cursor pagination (order / sort_by / next_cursor)
- memory records: create_memory / update_memory (direct write path)
- profile memories: create / list / get / update / delete (data plane)
- profile templates: create / list / get / update / delete (control plane)

Self-contained: uses the shared ``memory_space`` fixture (created by the
conftest with its own data-plane API key) and cascades cleanup through
``delete_space``. Additional resources (template, profile) are torn down
explicitly and again by the space cascade.
"""

from __future__ import annotations

import pytest
from uuid import uuid4

from agentarts.sdk import MemoryClient
from agentarts.sdk.memory import (
    AsyncMemoryClient,
    CreateMemoryRequest,
    CreateProfileMemRequest,
    CreateProfileTemplateRequest,
    MemoryListFilter,
    MemorySearchFilter,
    ProfileMemValue,
    ProfileTemplateSchema,
    TextMessage,
    UpdateMemoryRequest,
    UpdateProfileMemRequest,
    UpdateProfileTemplateRequest,
)
from agentarts.sdk.service.memory_service import MemoryAPIException
from tests.integration._helpers import unique_name

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def data_client(memory_space) -> MemoryClient:
    """Data-plane client authenticated with the Space's own API key."""
    return MemoryClient(api_key=memory_space.api_key)


@pytest.fixture(scope="module")
def control_client() -> MemoryClient:
    """Control-plane client (AK/SK from env) for profile templates."""
    return MemoryClient()


@pytest.fixture(scope="module")
def actor_id(run_id) -> str:
    return unique_name("full-api-actor", run_id)


# --------------------------------------------------------------------------- #
# Session / message extensions
# --------------------------------------------------------------------------- #


class TestSessionExtensions:
    def test_session_auth_and_scope_round_trip(self, data_client, memory_space, actor_id):
        # enable_session_auth is rejected with a domain-level 400 on spaces whose
        # domain has session auth disabled. That specific rejection is itself
        # proof that enable_session_auth=True reached the backend — only it may
        # fall back to the unauthenticated path; anything else must fail loud.
        try:
            session = data_client.create_memory_session(
                space_id=memory_space.id,
                actor_id=actor_id,
                meta={"title": "full-api-session"},
                scope={"actor_id": actor_id},
                enable_session_auth=True,
            )
            # TODO(domain): assert session.api_key once the domain enables
            # session auth; the create response must carry it when requested.
        except MemoryAPIException as e:
            if "session auth is not enabled" not in str(e):
                raise
            session = data_client.create_memory_session(
                space_id=memory_space.id,
                actor_id=actor_id,
                meta={"title": "full-api-session"},
                scope={"actor_id": actor_id},
            )

        assert session.id
        assert session.actor_id == actor_id
        assert session.scope == {"actor_id": actor_id}

        fetched = data_client.get_session(memory_space.id, session.id)
        assert fetched.id == session.id
        assert fetched.scope == {"actor_id": actor_id}

        data_client.delete_session(memory_space.id, session.id)

    def test_list_sessions_multi_value_filter(self, data_client, memory_space, actor_id):
        session = data_client.create_memory_session(space_id=memory_space.id, actor_id=actor_id)
        try:
            result = data_client.list_sessions(
                memory_space.id, actor_id=actor_id, session_ids=[session.id]
            )
            assert any(item.id == session.id for item in result.items)
        finally:
            data_client.delete_session(memory_space.id, session.id)


class TestMessageExtensions:
    def test_message_id_and_cursor_pagination(self, data_client, memory_space):
        session = data_client.create_memory_session(space_id=memory_space.id)
        fixed_id = unique_name("fixed-msg", "")
        try:
            batch = data_client.add_messages(
                space_id=memory_space.id,
                session_id=session.id,
                messages=[
                    # skip_extract: stored but excluded from memory extraction
                    TextMessage(
                        role="user",
                        content="full api message zero",
                        id=fixed_id,
                        skip_extract=True,
                    ),
                    *[
                        TextMessage(role="user", content=f"full api message {i}")
                        for i in range(1, 5)
                    ],
                ],
                # custom_extract_prompt requires is_force_extract=True server-side
                is_force_extract=True,
                custom_extract_prompt="Only extract long-term preferences; ignore e2e noise",
            )
            assert len(batch.items) == 5
            assert batch.items[0].id == fixed_id
            # message-level id and skip_extract both echoed by the backend
            assert batch.items[0].skip_extract is True
            assert batch.items[1].skip_extract is False

            # descending order by seq: newest first
            desc = data_client.list_messages(
                memory_space.id, session.id, limit=10, order="desc", sort_by="seq"
            )
            assert len(desc.items) == 5
            assert desc.items[0].seq > desc.items[4].seq

            # cursor pagination: pages of 2 until has_more is False
            seen, cursor, pages = [], None, 0
            while pages < 10:
                page = data_client.list_messages(
                    memory_space.id,
                    session.id,
                    limit=2,
                    order="asc",
                    sort_by="seq",
                    cursor=cursor,
                )
                seen.extend(page.items)
                pages += 1
                if not page.has_more:
                    break
                assert page.next_cursor
                cursor = page.next_cursor
            assert len(seen) == 5
            assert pages >= 3
        finally:
            data_client.delete_session(memory_space.id, session.id)


# --------------------------------------------------------------------------- #
# Memory records
# --------------------------------------------------------------------------- #


class TestMemoryRecordLifecycle:
    def test_create_update_search_delete(self, data_client, memory_space, actor_id):
        # Obtain a strategy_id from the space's builtin strategies (the create
        # API requires one; the conftest space enables "semantic").
        space = data_client.get_space(memory_space.id)
        strategies = space.memory_strategies_builtin or []
        strategy_id = None
        for item in strategies:
            if isinstance(item, dict):
                candidate = item.get("id") or item.get("strategy_id")
                if candidate:
                    strategy_id = candidate
                    break
        if strategy_id is None:
            pytest.fail(
                "space info carries no strategy id for create_memory — "
                "backend response shape changed?"
            )

        created = data_client.create_memory(
            memory_space.id,
            CreateMemoryRequest(
                content="full api marker: user prefers Java",
                strategy_type="semantic",
                strategy_id=strategy_id,
                actor_id=actor_id,
                meta={"fact": "full-api-marker"},
            ),
        )
        assert created.id
        assert created.content == "full api marker: user prefers Java"
        assert created.meta == {"fact": "full-api-marker"}

        fetched = data_client.get_memory(memory_space.id, created.id)
        assert fetched.id == created.id

        updated = data_client.update_memory(
            memory_space.id,
            created.id,
            UpdateMemoryRequest(
                content="full api marker: user prefers Java and Kotlin",
                meta={"fact": "full-api-marker", "revision": "2"},
            ),
        )
        assert updated.content == "full api marker: user prefers Java and Kotlin"

        # search recall of a freshly created record is eventually consistent
        # (vector index lag) — poll briefly, and skip the recall assertion if
        # the backend has not indexed the record yet; the lifecycle itself
        # (create/get/update/delete) is already fully asserted above.
        import os

        from tests.integration._helpers import wait_for

        def _hit() -> bool:
            resp = data_client.search_memories(
                memory_space.id,
                MemorySearchFilter(
                    query="Java",
                    actor_id=actor_id,
                    only_actived=True,
                    rerank=True,
                    top_k=10,
                ),
            )
            return any(r["record"].get("id") == created.id for r in resp.results)

        # A recall timeout must fail the test, not skip it green: an unverified
        # recall path is a real regression signal.
        wait_for(
            _hit,
            timeout=int(os.getenv("AGENTARTS_TEST_MEMORY_WAIT", "45")),
            interval=5,
            desc="created memory recalled by search",
        )

        data_client.delete_memory(memory_space.id, created.id)
        with pytest.raises(MemoryAPIException) as excinfo:
            data_client.get_memory(memory_space.id, created.id)
        assert excinfo.value.status_code == 404


# --------------------------------------------------------------------------- #
# Profile templates (control plane) + profile memories (data plane)
# --------------------------------------------------------------------------- #


class TestProfileLifecycle:
    def test_template_and_profile_mem_full_chain(
        self, control_client, data_client, memory_space, actor_id
    ):
        template = control_client.create_profile_template(
            memory_space.id,
            CreateProfileTemplateRequest(
                name=unique_name("user-profile", ""),
                scope_keys=["actor_id"],
                description="full api test template",
                prompt="Only record long-term stable profile facts.",
                schema=[
                    ProfileTemplateSchema(
                        name="preferred_language",
                        type="enum",
                        description="preferred programming language",
                        updatable=True,
                        options=["java", "python", "go"],
                    ),
                    ProfileTemplateSchema(name="response_style", type="text"),
                ],
                enabled=True,
            ),
        )
        assert template.template_id
        assert template.scope_keys == ["actor_id"]
        # The create response does not echo enabled (per API doc); show does.
        shown = control_client.get_profile_template(memory_space.id, template.template_id)
        assert shown.prompt == "Only record long-term stable profile facts."
        assert shown.enabled is True
        assert len(shown.schema or []) == 2

        templates = control_client.list_profile_templates(memory_space.id, scope_keys=["actor_id"])
        assert any(item.template_id == template.template_id for item in templates.items)

        updated = control_client.update_profile_template(
            memory_space.id,
            template.template_id,
            UpdateProfileTemplateRequest(description="full api updated template"),
        )
        assert updated.description == "full api updated template"

        # ---- profile memory lifecycle on the data plane ----
        scope = f"actor_id:{actor_id}"
        profile = data_client.create_profile_mem(
            memory_space.id,
            CreateProfileMemRequest(
                template_id=template.template_id,
                scope=scope,
                schema=[
                    ProfileMemValue(name="preferred_language", value="java"),
                    ProfileMemValue(name="response_style", value="concise"),
                ],
            ),
        )
        assert profile.profile_id
        assert profile.scope == scope
        language = (profile.schema or [])[0]
        assert language.name == "preferred_language"
        assert language.value == "java"
        assert language.options == ["java", "python", "go"]

        fetched = data_client.get_profile_mem(memory_space.id, profile.profile_id)
        assert fetched.profile_id == profile.profile_id
        assert (fetched.schema or [])[1].value == "concise"

        listed = data_client.list_profile_mems(
            memory_space.id, template_id=template.template_id, scope=scope
        )
        assert any(item.profile_id == profile.profile_id for item in listed.items)

        updated_profile = data_client.update_profile_mem(
            memory_space.id,
            profile.profile_id,
            UpdateProfileMemRequest(
                schema=[ProfileMemValue(name="preferred_language", value="go")]
            ),
        )
        assert (updated_profile.schema or [])[0].value == "go"
        assert (updated_profile.schema or [])[1].value == "concise"

        data_client.delete_profile_mem(memory_space.id, profile.profile_id)
        with pytest.raises(MemoryAPIException) as excinfo:
            data_client.get_profile_mem(memory_space.id, profile.profile_id)
        assert excinfo.value.status_code == 404

        # ---- template teardown: disable, then delete ----
        disabled = control_client.update_profile_template(
            memory_space.id,
            template.template_id,
            UpdateProfileTemplateRequest(enabled=False),
        )
        assert disabled.enabled is False
        control_client.delete_profile_template(memory_space.id, template.template_id)
        remaining = control_client.list_profile_templates(memory_space.id)
        assert not any(item.template_id == template.template_id for item in remaining.items)


class TestMemoryListFilterForwarding:
    """Verify sort_by / sort_order / memory_type actually reach the backend.

    The service-layer filter whitelist silently dropped these before the fix.
    """

    def test_list_memories_sorted_desc(self, data_client, memory_space, actor_id):
        space = data_client.get_space(memory_space.id)
        strategy_id = None
        for item in space.memory_strategies_builtin or []:
            if isinstance(item, dict):
                candidate = item.get("id") or item.get("strategy_id")
                if candidate:
                    strategy_id = candidate
                    break
        if strategy_id is None:
            pytest.fail(
                "space info carries no strategy id for create_memory — "
                "backend response shape changed?"
            )

        created_ids = []
        for i in range(2):
            record = data_client.create_memory(
                memory_space.id,
                CreateMemoryRequest(
                    content=f"sort order marker {i}",
                    strategy_type="semantic",
                    strategy_id=strategy_id,
                    actor_id=actor_id,
                ),
            )
            created_ids.append(record.id)

        try:
            # list_memories is read-after-write eventually consistent (probe
            # showed ~2s index lag) — poll until both records are visible.
            from tests.integration._helpers import wait_for

            wait_for(
                lambda: all(
                    any(
                        item.id == memory_id
                        for item in data_client.list_memories(
                            memory_space.id,
                            filters=MemoryListFilter(
                                actor_id=actor_id, sort_by="created_at", sort_order="desc"
                            ),
                        ).items
                    )
                    for memory_id in created_ids
                ),
                timeout=30,
                interval=2,
                desc="created memories visible in list_memories",
            )

            listed = data_client.list_memories(
                memory_space.id,
                filters=MemoryListFilter(
                    actor_id=actor_id,
                    memory_type="memory",
                    sort_by="created_at",
                    sort_order="desc",
                ),
            )
            items = [item for item in listed.items if item.id in created_ids]
            assert len(items) == 2
            timestamps = [item.created_at or "" for item in items]
            assert timestamps == sorted(
                timestamps, reverse=True
            ), "created_at must be non-increasing for sort_order=desc"

            asc = data_client.list_memories(
                memory_space.id,
                filters=MemoryListFilter(actor_id=actor_id, sort_by="created_at", sort_order="asc"),
            )
            asc_items = [item for item in asc.items if item.id in created_ids]
            asc_ts = [item.created_at or "" for item in asc_items]
            assert asc_ts == sorted(asc_ts), "created_at must be non-decreasing for asc"
        finally:
            for memory_id in created_ids:
                data_client.delete_memory(memory_space.id, memory_id)


class TestScopeFilterForwarding:
    """Negative scope forwarding: a legal key with an impossible value must
    filter the results to empty. If the SDK dropped the scope parameter the
    results would stay non-empty — the non-empty -> empty contrast proves the
    parameter reaches the backend on both search and list paths."""

    def test_scope_filters_results_to_empty(self, data_client, memory_space, actor_id):
        space = data_client.get_space(memory_space.id)
        strategy_id = None
        for item in space.memory_strategies_builtin or []:
            if isinstance(item, dict):
                candidate = item.get("id") or item.get("strategy_id")
                if candidate:
                    strategy_id = candidate
                    break
        if strategy_id is None:
            pytest.fail(
                "space info carries no strategy id for create_memory — "
                "backend response shape changed?"
            )

        created = data_client.create_memory(
            memory_space.id,
            CreateMemoryRequest(
                content="scope forwarding marker: user prefers Java",
                strategy_type="semantic",
                strategy_id=strategy_id,
                actor_id=actor_id,
            ),
        )
        from tests.integration._helpers import wait_for

        try:
            impossible_scope = {"actor_id": f"no-such-actor-{uuid4().hex[:8]}"}

            # Baseline without scope: the record is visible on both paths
            # (search recall is eventually consistent — poll briefly).
            wait_for(
                lambda: any(
                    r["record"].get("id") == created.id
                    for r in data_client.search_memories(
                        memory_space.id,
                        MemorySearchFilter(query="Java", actor_id=actor_id, top_k=10),
                    ).results
                ),
                timeout=30,
                interval=2,
                desc="baseline search recall without scope",
            )
            # list_memories is read-after-write eventually consistent — poll
            # the baseline here too, otherwise the lag flakes this assertion.
            wait_for(
                lambda: any(
                    item.id == created.id
                    for item in data_client.list_memories(
                        memory_space.id, filters=MemoryListFilter(actor_id=actor_id)
                    ).items
                ),
                timeout=30,
                interval=2,
                desc="baseline list visibility without scope",
            )

            # With the impossible scope value the record must disappear on
            # both paths (scope mismatch filters it out).
            scoped_search = data_client.search_memories(
                memory_space.id,
                MemorySearchFilter(
                    query="Java", actor_id=actor_id, top_k=10, scope=impossible_scope
                ),
            )
            assert not any(
                r["record"].get("id") == created.id for r in scoped_search.results
            ), "search scope filter did not exclude the scope-mismatched record"

            scoped_list = data_client.list_memories(
                memory_space.id,
                filters=MemoryListFilter(actor_id=actor_id, scope=impossible_scope),
            )
            assert not any(
                item.id == created.id for item in scoped_list.items
            ), "list scope filter did not exclude the scope-mismatched record"
        finally:
            data_client.delete_memory(memory_space.id, created.id)


# --------------------------------------------------------------------------- #
# AsyncMemoryClient full API surface (async transport path)
# --------------------------------------------------------------------------- #


class TestAsyncFullApi:
    @pytest.mark.asyncio
    async def test_async_memory_record_lifecycle(self, memory_space, actor_id):
        space = MemoryClient(api_key=memory_space.api_key).get_space(memory_space.id)
        strategy_id = None
        for item in space.memory_strategies_builtin or []:
            if isinstance(item, dict):
                candidate = item.get("id") or item.get("strategy_id")
                if candidate:
                    strategy_id = candidate
                    break
        if strategy_id is None:
            pytest.fail(
                "space info carries no strategy id for create_memory — "
                "backend response shape changed?"
            )

        async with AsyncMemoryClient(api_key=memory_space.api_key) as client:
            created = await client.create_memory(
                memory_space.id,
                CreateMemoryRequest(
                    content="async marker: user prefers Rust",
                    strategy_type="semantic",
                    strategy_id=strategy_id,
                    actor_id=actor_id,
                ),
            )
            assert created.id
            assert created.content == "async marker: user prefers Rust"

            fetched = await client.get_memory(memory_space.id, created.id)
            assert fetched.id == created.id

            updated = await client.update_memory(
                memory_space.id,
                created.id,
                UpdateMemoryRequest(content="async marker: user prefers Zig"),
            )
            assert updated.content == "async marker: user prefers Zig"

            await client.delete_memory(memory_space.id, created.id)
            with pytest.raises(MemoryAPIException) as excinfo:
                await client.get_memory(memory_space.id, created.id)
            assert excinfo.value.status_code == 404

    @pytest.mark.asyncio
    async def test_async_profile_mem_and_cursor(self, memory_space, actor_id):
        control = MemoryClient()
        template = control.create_profile_template(
            memory_space.id,
            CreateProfileTemplateRequest(
                name=unique_name("async-profile", ""),
                scope_keys=["actor_id"],
                prompt="async full api template",
                schema=[
                    ProfileTemplateSchema(
                        name="preferred_language", type="enum", options=["java", "python", "go"]
                    ),
                ],
                enabled=True,
            ),
        )
        try:
            async with AsyncMemoryClient(api_key=memory_space.api_key) as client:
                scope = f"actor_id:{actor_id}"
                profile = await client.create_profile_mem(
                    memory_space.id,
                    CreateProfileMemRequest(
                        template_id=template.template_id,
                        scope=scope,
                        schema=[ProfileMemValue(name="preferred_language", value="java")],
                    ),
                )
                assert profile.profile_id
                assert profile.scope == scope

                fetched = await client.get_profile_mem(memory_space.id, profile.profile_id)
                assert fetched.profile_id == profile.profile_id

                listed = await client.list_profile_mems(
                    memory_space.id, template_id=template.template_id, scope=scope
                )
                assert any(item.profile_id == profile.profile_id for item in listed.items)

                updated = await client.update_profile_mem(
                    memory_space.id,
                    profile.profile_id,
                    UpdateProfileMemRequest(
                        schema=[ProfileMemValue(name="preferred_language", value="go")]
                    ),
                )
                assert (updated.schema or [])[0].value == "go"

                await client.delete_profile_mem(memory_space.id, profile.profile_id)
                with pytest.raises(MemoryAPIException) as excinfo:
                    await client.get_profile_mem(memory_space.id, profile.profile_id)
                assert excinfo.value.status_code == 404

                # async cursor pagination on the message path as well
                session = await client.create_memory_session(
                    space_id=memory_space.id, actor_id=actor_id
                )
                try:
                    await client.add_messages(
                        space_id=memory_space.id,
                        session_id=session.id,
                        messages=[
                            TextMessage(role="user", content=f"async msg {i}") for i in range(3)
                        ],
                    )
                    seen, cursor, pages = [], None, 0
                    while pages < 10:
                        page = await client.list_messages(
                            memory_space.id,
                            session.id,
                            limit=2,
                            order="asc",
                            sort_by="seq",
                            cursor=cursor,
                        )
                        seen.extend(page.items)
                        pages += 1
                        if not page.has_more:
                            break
                        cursor = page.next_cursor
                    assert len(seen) == 3
                finally:
                    await client.delete_session(memory_space.id, session.id)
        finally:
            control.update_profile_template(
                memory_space.id,
                template.template_id,
                UpdateProfileTemplateRequest(enabled=False),
            )
            control.delete_profile_template(memory_space.id, template.template_id)
