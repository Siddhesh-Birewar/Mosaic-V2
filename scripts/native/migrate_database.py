"""Owner-run plaintext-to-SQLCipher migration using a Keychain-held key."""

import argparse
import json
import os
from pathlib import Path
import pwd
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'backend'))

from app.security.db_encryption import DatabaseMigrationError, migrate_plaintext_to_sqlcipher
from scripts.native.keychain import CredentialUnavailable, database_key
from scripts.native.personal_path import personal_database


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Back up and encrypt the Schema-10 MOSAIC personal database')
    parser.add_argument('--path', type=Path, help='owner-held database path; defaults to MOSAIC personal storage')
    args = parser.parse_args(argv)
    try:
        target = args.path or personal_database(Path(pwd.getpwuid(os.getuid()).pw_dir))
        result = migrate_plaintext_to_sqlcipher(target, database_key())
    except (CredentialUnavailable, DatabaseMigrationError, OSError, ValueError):
        print('Database migration refused; check Keychain access, private storage, Schema 10, and database integrity.')
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
