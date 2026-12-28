"""Fail-closed plaintext SQLite to SQLCipher migration for Schema 10 files."""

from datetime import datetime, timezone
from pathlib import Path
import os
import secrets
import sqlite3
import stat

from app.database import SCHEMA_VERSION
from app.security.file_lock import acquire_file_lock

SQLITE_HEADER = b'SQLite format 3\x00'


class DatabaseMigrationError(ValueError):
    """Migration could not prove a safe, complete encrypted replacement."""


def _key_hex(key: str | bytes) -> str:
    if isinstance(key, bytes) and len(key) == 32:
        return key.hex()
    if isinstance(key, str) and len(key) == 64 and all(c in '0123456789abcdefABCDEF' for c in key):
        return key
    raise DatabaseMigrationError('database_key_invalid')


def _quoted(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def _inventory(connection) -> tuple[list[tuple[str, str, str, str | None]], dict[str, int]]:
    objects = [tuple(row) for row in connection.execute(
        "SELECT type,name,tbl_name,sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' ORDER BY type,name")]
    tables = [row[0] for row in connection.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    counts = {name: connection.execute(f'SELECT count(*) FROM {_quoted(name)}').fetchone()[0]
              for name in tables}
    return objects, counts


def _cipher_connection(path: Path, key_hex: str):
    try:
        from sqlcipher3 import dbapi2
    except ImportError:
        raise DatabaseMigrationError('sqlcipher_unavailable') from None
    connection = dbapi2.connect(str(path), timeout=10)
    connection.execute(f'PRAGMA key = "x\'{key_hex}\'"')
    return connection


def _validate_encrypted(path: Path, key_hex: str) -> tuple[list, dict[str, int]]:
    try:
        connection = _cipher_connection(path, key_hex)
        try:
            integrity = connection.execute('PRAGMA integrity_check').fetchone()
            version = connection.execute('PRAGMA user_version').fetchone()[0]
            if integrity is None or integrity[0] != 'ok' or version != SCHEMA_VERSION:
                raise DatabaseMigrationError('encrypted_database_verification_failed')
            return _inventory(connection)
        finally:
            connection.close()
    except DatabaseMigrationError:
        raise
    except Exception:
        raise DatabaseMigrationError('database_key_invalid_or_file_corrupt') from None


def migrate_plaintext_to_sqlcipher(path: str | Path, key: str | bytes) -> dict[str, object]:
    """Back up and atomically encrypt one private Schema-10 SQLite database.

    No source file is replaced until the encrypted copy passes integrity,
    schema-object, and per-table row-count comparisons.
    """
    target = Path(path).absolute()
    key_hex = _key_hex(key)
    try:
        info = target.lstat()
        parent = target.parent.stat()
    except OSError:
        raise DatabaseMigrationError('database_source_unavailable') from None
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1
            or info.st_mode & 0o077 or info.st_uid != parent.st_uid or parent.st_mode & 0o022
            or target.is_symlink()):
        raise DatabaseMigrationError('database_source_not_private')

    lock_path = target.with_name(target.name + '.backend.lock')
    try:
        lock = acquire_file_lock(lock_path)
    except (OSError, BlockingIOError):
        raise DatabaseMigrationError('database_in_use_or_lock_unsafe') from None
    temporary: Path | None = None
    try:
        with target.open('rb') as raw:
            header = raw.read(len(SQLITE_HEADER))
        if header != SQLITE_HEADER:
            _validate_encrypted(target, key_hex)
            return {'status': 'already_encrypted', 'backup_path': None}

        try:
            source = sqlite3.connect(target.as_uri() + '?mode=ro', uri=True, timeout=10)
            source.execute('PRAGMA query_only=ON')
            version = source.execute('PRAGMA user_version').fetchone()[0]
            if version != SCHEMA_VERSION:
                raise DatabaseMigrationError('database_schema_must_be_10')
            source_objects, source_counts = _inventory(source)
        except DatabaseMigrationError:
            raise
        except sqlite3.Error:
            raise DatabaseMigrationError('plaintext_database_corrupt') from None

        stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
        backup = target.with_name(f'{target.name}.plaintext-backup-{stamp}.sqlite3')
        try:
            descriptor = os.open(backup, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
            os.close(descriptor)
            backup_connection = sqlite3.connect(backup)
            try:
                source.backup(backup_connection)
                backup_connection.commit()
            finally:
                backup_connection.close()
            os.chmod(backup, 0o600)
        except OSError:
            source.close()
            raise DatabaseMigrationError('plaintext_backup_failed') from None
        source.close()

        try:
            checkpoint = sqlite3.connect(target, timeout=10)
            try:
                result = checkpoint.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone()
                if not result or result[0] != 0:
                    raise DatabaseMigrationError('plaintext_checkpoint_failed')
            finally:
                checkpoint.close()
        except DatabaseMigrationError:
            raise
        except sqlite3.Error:
            raise DatabaseMigrationError('plaintext_checkpoint_failed') from None

        temporary = target.with_name(f'.{target.name}.cipher-{secrets.token_hex(12)}.tmp')
        descriptor = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        os.close(descriptor)
        try:
            from sqlcipher3 import dbapi2
            exporter = dbapi2.connect(str(target), timeout=10)
            try:
                exporter.execute('ATTACH DATABASE ? AS encrypted KEY ?',
                                 (str(temporary), f"x'{key_hex}'"))
                exporter.execute("SELECT sqlcipher_export('encrypted')").fetchone()
                exporter.execute(f'PRAGMA encrypted.user_version={SCHEMA_VERSION}')
                exporter.execute('DETACH DATABASE encrypted')
            finally:
                exporter.close()
        except Exception:
            raise DatabaseMigrationError('sqlcipher_export_failed') from None

        try:
            encrypted_objects, encrypted_counts = _validate_encrypted(temporary, key_hex)
            if encrypted_objects != source_objects or encrypted_counts != source_counts:
                raise DatabaseMigrationError('encrypted_database_mismatch')
            with temporary.open('rb') as encrypted_file:
                if encrypted_file.read(len(SQLITE_HEADER)) == SQLITE_HEADER:
                    raise DatabaseMigrationError('encrypted_database_header_invalid')
            descriptor = os.open(temporary, os.O_RDONLY | os.O_NOFOLLOW)
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
            os.replace(temporary, target)
            temporary = None
            directory = os.open(target.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        except DatabaseMigrationError:
            raise
        except OSError:
            raise DatabaseMigrationError('encrypted_database_replace_failed') from None
        return {'status': 'encrypted', 'backup_path': str(backup),
                'schema_version': SCHEMA_VERSION, 'table_count': len(encrypted_counts),
                'object_count': len(encrypted_objects)}
    finally:
        if temporary is not None:
            for suffix in ('', '-wal', '-shm', '-journal'):
                try:
                    temporary.with_name(temporary.name + suffix).unlink()
                except FileNotFoundError:
                    pass
        os.close(lock)
