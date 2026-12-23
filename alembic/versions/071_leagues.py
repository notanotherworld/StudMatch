"""Keep league history and settled prizes across downgrades."""
revision = '071_leagues'
down_revision = '070_shadow_payout'


def upgrade():
    from alembic import op
    from database.league_schema import upgrade_leagues

    upgrade_leagues(op.get_bind())


def downgrade():
    pass
