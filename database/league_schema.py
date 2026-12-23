"""Shared transactional PostgreSQL setup for Alembic and startup."""
from sqlalchemy import text


def upgrade_leagues(conn):
    from database.models import LeagueClose, LeagueEvent, LeaguePrize

    postgres = conn.dialect.name == 'postgresql'
    if postgres:
        # Serialize installation and block score writes until the baseline is visible.
        conn.execute(text('LOCK TABLE profiles IN SHARE ROW EXCLUSIVE MODE'))
    for model in (LeagueEvent, LeaguePrize, LeagueClose):
        model.__table__.create(conn, checkfirst=True)
    if not postgres:
        return
    conn.execute(text("""
        CREATE OR REPLACE FUNCTION record_league_rating() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'INSERT' THEN
                INSERT INTO league_events (user_id, at, before, after)
                VALUES (NEW.user_id, clock_timestamp(), NEW.rating_score, NEW.rating_score);
            ELSIF OLD.rating_score IS DISTINCT FROM NEW.rating_score THEN
                INSERT INTO league_events (user_id, at, before, after)
                VALUES (NEW.user_id, clock_timestamp(), OLD.rating_score, NEW.rating_score);
            END IF;
            RETURN NEW;
        END $$
    """))
    conn.execute(text("""
        CREATE OR REPLACE TRIGGER league_rating AFTER INSERT OR UPDATE OF rating_score
        ON profiles FOR EACH ROW EXECUTE FUNCTION record_league_rating()
    """))
    conn.execute(text("""
        INSERT INTO league_events (user_id, at, before, after)
        SELECT p.user_id, statement_timestamp(), p.rating_score, p.rating_score
        FROM profiles p WHERE NOT EXISTS (
            SELECT 1 FROM league_events e WHERE e.user_id = p.user_id
        )
    """))
