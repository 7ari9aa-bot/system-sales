"""مين بيشتغل لما الـworkspace بيتعمل، والترتيب اللي بيتشغل بيه.

الـworkspace من غير صف تثبيت واحد بيبقى "مش مرخّص" في نظر بوابة التطبيقات، والبواية بترفضه
(صح: متجر مايشغّلش تطبيق ما اشتراهوش). بس الصف بيتعمل في طبقة التطبيقات، والـworkspace بيتعمل
في identity اللي مش مسموح لها تستورد الطبقة دي. الحل: core بيملك الخيط، والتطبيقات بتسجّل فيه.

من غير الخيط ده، متجر تخطّى شاشة الإعداد أو دخل على شاشة على طول بيفضل بـzero installations،
فكل راوتر محمي بيرد 403 workspace_not_configured، والشاشة اللي كانت هتثبّت التطبيق محمية هي كمان،
فمفيش مخرج. اختبار live-api للتسجيل هو اللي كشفها.
"""

from __future__ import annotations

import pathlib
import uuid

from app.core import workspace_hooks


class TestTheRegistry:
    def test_every_hook_runs_in_registration_order(self) -> None:
        seen: list[str] = []

        async def first(session, *, tenant_id, workspace_id) -> None:  # noqa: ANN001
            seen.append("first")

        async def second(session, *, tenant_id, workspace_id) -> None:  # noqa: ANN001
            seen.append("second")

        original = workspace_hooks._hooks[:]
        workspace_hooks._hooks[:] = []
        try:
            workspace_hooks.register_workspace_created_hook(first)
            workspace_hooks.register_workspace_created_hook(second)
            import asyncio

            asyncio.run(
                workspace_hooks.workspace_created(
                    object(), tenant_id=uuid.uuid4(), workspace_id=uuid.uuid4()
                )
            )
        finally:
            workspace_hooks._hooks[:] = original

        assert seen == ["first", "second"]

    def test_registering_the_same_hook_twice_runs_it_once(self) -> None:
        async def hook(session, *, tenant_id, workspace_id) -> None:  # noqa: ANN001
            return None

        original = workspace_hooks._hooks[:]
        workspace_hooks._hooks[:] = []
        try:
            workspace_hooks.register_workspace_created_hook(hook)
            workspace_hooks.register_workspace_created_hook(hook)
            assert workspace_hooks._hooks == [hook]
        finally:
            workspace_hooks._hooks[:] = original


class TestTheWiring:
    """الخيط لازم يكون موصول من الطرفين، وإلا الـregistry مجرد كود ميت."""

    BACKEND = pathlib.Path(__file__).resolve().parents[1]

    def test_creating_a_workspace_runs_the_hooks(self) -> None:
        source = (self.BACKEND / "app/platform/identity/services/hierarchy.py").read_text(
            encoding="utf-8"
        )
        assert "await workspace_created(session, tenant_id=tenant_id, workspace_id=ws.id)" in source

    def test_the_applications_layer_registers_the_installer(self) -> None:
        source = (self.BACKEND / "app/platform/applications/install.py").read_text(encoding="utf-8")
        assert "register_workspace_created_hook(_install_after_workspace_created)" in source

    def test_importing_the_applications_layer_leaves_a_hook_installed(self) -> None:
        import app.platform.applications.install  # noqa: F401

        assert workspace_hooks._hooks, "no workspace-created hook is registered"
