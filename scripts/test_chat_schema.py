import pytest
from sqlalchemy import create_engine
from database.models import ChatMessage


def test_upgrade():
    assert 'client_message_id' in ChatMessage.__table__.c
    assert set('reply_to_id deleted_at edited_at reactions media_type media_key'.split()) <= set(ChatMessage.__table__.c.keys())
    from database.chat_schema import extend
    from database.chat_schema import upgrade
    from sqlalchemy.exc import IntegrityError
    with create_engine('sqlite://').begin() as conn:
        q = conn.exec_driver_sql
        q('CREATE TABLE chat_messages(id TEXT PRIMARY KEY,match_id TEXT,sender_id BIGINT,created_at DATETIME,text TEXT)')
        q("INSERT INTO chat_messages VALUES ('1','m',1,NULL,'old')")
        upgrade(conn)
        upgrade(conn)
        extend(conn)
        extend(conn)
        assert q('SELECT text,reply_to_id,media_key,reactions FROM chat_messages').one()==('old',None,None,None)
        assert q('SELECT text,client_message_id,delivered_at FROM chat_messages').one()==('old',None,None)
        q("INSERT INTO chat_messages(id,match_id,sender_id,client_message_id) VALUES ('2','m',1,'x')")
        with pytest.raises(IntegrityError):
            q("INSERT INTO chat_messages(id,match_id,sender_id,client_message_id) VALUES ('3','m',1,'x')")
