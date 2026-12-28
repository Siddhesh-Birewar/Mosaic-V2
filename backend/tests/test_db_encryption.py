"""Disposable SQLCipher and Schema-10 migration coverage; no owner database access."""

import sqlite3
from pathlib import Path

import pytest

from app.core.config import Settings
from app.database import Database, DatabaseKeyError, SCHEMA_VERSION
from app.security.db_encryption import DatabaseMigrationError, migrate_plaintext_to_sqlcipher

KEY = '12' * 32
WRONG_KEY = '34' * 32


def add_fixture_rows(database: Database) -> None:
    database.connection.execute(
        "INSERT INTO notes(id,title,content,created_at,updated_at) VALUES(?,?,?,?,?)",
        ('note-fixture', 'Migration note', 'cipher-private-note-token', 'now', 'now'))
    database.connection.execute(
        "INSERT INTO personal_calendar_events(id,title,starts_at,ends_at,created_at,updated_at,revision) VALUES(?,?,?,?,?,?,?)",
        ('event-fixture', 'Migration event', '2030-01-01T10:00:00+00:00',
         '2030-01-01T11:00:00+00:00', 'now', 'now', 1))
    database.connection.execute(
        "INSERT INTO knowledge_fts(chunk_id,text) VALUES(?,?)",
        ('chunk-fixture', 'cipher-knowledge-search-token'))
    database.connection.commit()


def test_sqlcipher_persistent_database_hides_note_text_and_rejects_wrong_key(tmp_path):
    path = tmp_path / 'encrypted.sqlite3'
    database = Database(path, KEY)
    add_fixture_rows(database)
    assert database.connection.execute('PRAGMA journal_mode').fetchone()[0] == 'wal'
    assert database.connection.execute('PRAGMA foreign_keys').fetchone()[0] == 1
    assert database.checkpoint()
    database.close()

    assert b'cipher-private-note-token' not in path.read_bytes()
    for sidecar in tmp_path.glob(path.name + '-*'):
        assert b'cipher-private-note-token' not in sidecar.read_bytes()
    with pytest.raises(DatabaseKeyError, match='database_key_invalid_or_file_corrupt'):
        Database(path, WRONG_KEY)


def test_encrypted_database_supports_both_fts5_indexes(tmp_path):
    path = tmp_path / 'fts.sqlite3'
    database = Database(path, KEY)
    add_fixture_rows(database)
    knowledge = database.connection.execute(
        "SELECT text FROM knowledge_fts WHERE knowledge_fts MATCH ?", ('knowledge',)).fetchone()
    personal = database.connection.execute(
        "SELECT content FROM personal_notes_fts WHERE personal_notes_fts MATCH ?", ('private',)).fetchone()
    assert knowledge[0] == 'cipher-knowledge-search-token'
    assert personal[0] == 'cipher-private-note-token'
    database.close()


def test_plaintext_schema10_migration_keeps_objects_rows_fts_and_backup(tmp_path):
    path = tmp_path / 'migrate.sqlite3'
    plaintext = Database(path)
    add_fixture_rows(plaintext)
    before_objects = plaintext.connection.execute(
        "SELECT type,name,tbl_name,sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' ORDER BY type,name").fetchall()
    before_counts = {row[0]: plaintext.connection.execute(
        'SELECT count(*) FROM "' + row[0].replace('"', '""') + '"').fetchone()[0]
        for row in plaintext.connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
    assert plaintext.connection.execute('PRAGMA user_version').fetchone()[0] == SCHEMA_VERSION
    plaintext.close()

    result = migrate_plaintext_to_sqlcipher(path, KEY)
    assert result['status'] == 'encrypted'
    backup = Path(result['backup_path'])
    assert backup.is_file() and backup.stat().st_mode & 0o077 == 0
    with sqlite3.connect(backup) as restored_plaintext:
        assert restored_plaintext.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
        assert restored_plaintext.execute('SELECT content FROM notes').fetchone()[0] == 'cipher-private-note-token'

    encrypted = Database(path, KEY)
    after_objects = encrypted.connection.execute(
        "SELECT type,name,tbl_name,sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' ORDER BY type,name").fetchall()
    after_counts = {row[0]: encrypted.connection.execute(
        'SELECT count(*) FROM "' + row[0].replace('"', '""') + '"').fetchone()[0]
        for row in encrypted.connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
    assert [tuple(row) for row in after_objects] == [tuple(row) for row in before_objects]
    assert after_counts == before_counts
    assert encrypted.connection.execute('PRAGMA user_version').fetchone()[0] == SCHEMA_VERSION
    assert encrypted.connection.execute(
        "SELECT text FROM knowledge_fts WHERE knowledge_fts MATCH ?", ('knowledge',)).fetchone()[0] == 'cipher-knowledge-search-token'
    assert encrypted.connection.execute(
        "SELECT content FROM personal_notes_fts WHERE personal_notes_fts MATCH ?", ('private',)).fetchone()[0] == 'cipher-private-note-token'
    encrypted.close()


def test_native_settings_resolve_database_key_from_keychain_without_repr_leak(monkeypatch):
    from scripts.native import keychain
    monkeypatch.setenv('MOSAIC_NATIVE_PERSONAL_DATA', '1')
    monkeypatch.delenv('MOSAIC_DB_KEY', raising=False)
    monkeypatch.setattr(keychain, 'database_key', lambda: bytes.fromhex(KEY))
    settings = Settings.from_env()
    assert settings.database_key == KEY
    assert KEY not in repr(settings)


def test_encrypted_native_snapshot_keeps_backup_encrypted(tmp_path):
    from scripts.native.recovery import snapshot
    path = tmp_path / 'encrypted-source.sqlite3'
    database = Database(path, KEY)
    add_fixture_rows(database)
    database.checkpoint()
    database.close()
    backup = tmp_path / 'backup.sqlite3'
    snapshot(path, backup, KEY)
    restored = Database(backup, KEY)
    assert restored.connection.execute('SELECT content FROM notes').fetchone()[0] == 'cipher-private-note-token'
    restored.close()
    assert b'cipher-private-note-token' not in backup.read_bytes()


def test_migration_refuses_non_schema10_before_creating_backup(tmp_path):
    path = tmp_path / 'old.sqlite3'
    with sqlite3.connect(path) as connection:
        connection.execute('CREATE TABLE example(value TEXT)')
        connection.execute('PRAGMA user_version=9')
    path.chmod(0o600)
    with pytest.raises(DatabaseMigrationError, match='database_schema_must_be_10'):
        migrate_plaintext_to_sqlcipher(path, KEY)
    assert not list(tmp_path.glob(path.name + '.plaintext-backup-*'))
