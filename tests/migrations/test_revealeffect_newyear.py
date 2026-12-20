import importlib.util
from io import StringIO
from pathlib import Path

from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext

from nani_pix_bot.models.enums import RevealEffect


def test_newyear_reveal_migration_appends_values_and_clears_unsupported_slot() -> None:
    path = (
        Path(__file__).parents[2]
        / "migrations/versions/91d7a24cb5f0_add_newyear_reveal_transitions.py"
    )
    spec = importlib.util.spec_from_file_location("newyear_reveal_migration", path)
    assert spec is not None
    assert spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    output = StringIO()
    ctx = MigrationContext.configure(
        dialect_name="mysql",
        opts={"as_sql": True, "literal_binds": True, "output_buffer": output},
    )
    with Operations.context(ctx):
        migration.upgrade()
        migration.downgrade()
    upgrade, cleanup, downgrade = output.getvalue().strip().split(";")[:3]
    assert ",".join(f"'{member.name}'" for member in RevealEffect) in upgrade
    assert "DELETE FROM reveal_video" in cleanup
    for member in migration._NEWYEAR:
        assert f"'{member}'" in cleanup
        assert f"'{member}'" not in downgrade
