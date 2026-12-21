from sqlalchemy import inspect


def upgrade(conn):
    pg = conn.dialect.name == 'postgresql'
    if pg:
        conn.exec_driver_sql('SELECT pg_advisory_xact_lock(610061)')
    cols = {c['name'] for c in inspect(conn).get_columns('chat_messages')}
    for key, typ in [('client_message_id', 'UUID' if pg else 'CHAR(32)'),
                     ('delivered_at', 'TIMESTAMPTZ' if pg else 'DATETIME')]:
        if key not in cols:
            conn.exec_driver_sql(f'ALTER TABLE chat_messages ADD COLUMN {key} {typ}')
    conn.exec_driver_sql('CREATE UNIQUE INDEX IF NOT EXISTS uq_chat_client ON chat_messages(match_id,sender_id,client_message_id)')
    conn.exec_driver_sql('CREATE INDEX IF NOT EXISTS ix_chat_cursor ON chat_messages(match_id,created_at,id)')


def extend(conn):
    pg = conn.dialect.name == 'postgresql'
    if pg:
        conn.exec_driver_sql('SELECT pg_advisory_xact_lock(610061)')
    cols = {c['name'] for c in inspect(conn).get_columns('chat_messages')}
    stamp = 'TIMESTAMPTZ' if pg else 'DATETIME'
    for key, typ in [('reply_to_id','UUID' if pg else 'CHAR(32)'), ('edited_at',stamp),
                     ('deleted_at',stamp), ('reactions','JSON'), ('media_type','VARCHAR(128)'), ('media_key','TEXT')]:
        if key not in cols:
            conn.exec_driver_sql(f'ALTER TABLE chat_messages ADD COLUMN {key} {typ}')
    if 'is_read' in cols:
        conn.exec_driver_sql('CREATE INDEX IF NOT EXISTS ix_chat_unread ON chat_messages(match_id,is_read,sender_id)')


def ensure(conn):
    upgrade(conn)
    extend(conn)
