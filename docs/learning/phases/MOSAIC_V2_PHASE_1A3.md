# MOSAIC v2 Phase 1A-3 — SQLCipher at rest

Status: implementation and deterministic verification complete; live Keychain and owner-database migration acceptance remain unverified. This guide records the current source and test evidence.

## 1. Problem

Persistent SQLite files store MOSAIC personal data without page encryption. This phase adds an opt-in SQLCipher connection and a deliberate migration path.

## 2. Why it matters

File permissions limit ordinary access but do not encrypt database contents at rest. SQLCipher encrypts database pages when opened with the correct key.

## 3. Prerequisites

The project environment already has the declared `sqlcipher3` dependency. A persistent database needs a 32-byte key encoded as 64 hexadecimal characters. Native personal mode obtains a separate key from macOS Keychain. No package was installed and no live Keychain operation was performed here.

## 4. Technologies

`sqlcipher3.dbapi2` supplies the DB-API connection, SQLCipher and FTS5. `scripts/native/keychain.py` uses the existing macOS Keychain integration. Python’s standard-library SQLite remains the implementation for memory and keyless paths.

## 5. Selection rationale and trade-offs

Keeping the existing keyless test path avoids forcing secrets into test fixtures. The migration is explicit because automatically replacing an existing plaintext database would be surprising and dangerous. A timestamped backup protects the original file, but remains plaintext and must be protected by its private directory permissions.

## 6. Architecture and data flow

`Settings.from_env` reads `MOSAIC_DB_KEY`, or asks the Keychain in native personal mode. `main.create_app` passes the key to `Database`. `Database` validates it, takes the established owner lock, applies `PRAGMA key` before schema access, and migrates/checks the database. Recovery snapshots use the same key. The manual CLI calls `migrate_plaintext_to_sqlcipher` and never accepts a key on the command line.

## 7. Algorithm

Migration checks a regular private source and acquires the database lock. It distinguishes a SQLite header from an encrypted file, creates a timestamped SQLite backup, exports the Schema-10 database with `sqlcipher_export`, restores `user_version`, checks integrity, schema objects and user-table row counts, then atomically replaces the source and syncs its parent directory.

## 8. Chronological implementation

The connection gained key validation and driver selection; native Keychain received a distinct service/account; native acceptance and recovery snapshot paths pass the key without logging it. Then the migration helper and fixture tests were added. A migration probe showed that export omitted `user_version`, so the helper explicitly sets version 10 before validation. No app or migration against personal data was run.

## 9. Important code

- [`Database`](../../../backend/app/database.py): keyed driver selection, PRAGMA ordering, existing lock and safe error categories.
- [`Settings`](../../../backend/app/core/config.py): environment and native Keychain key source; `repr=False` on the key field.
- [`database_key`](../../../scripts/native/keychain.py): distinct native key item.
- [`migrate_plaintext_to_sqlcipher`](../../../backend/app/security/db_encryption.py): backup, export, verification and replacement.
- [Migration CLI](../../../scripts/native/migrate_database.py): explicit operator entry point.
- [Focused tests](../../../backend/tests/test_db_encryption.py): disposable records and paths.

## 10. Communication

The backend receives a typed `Settings.database_key`; it is not sent to the frontend or prompts. The native acceptance service adds the key only to the backend child environment. Recovery snapshot helpers receive it as an in-process argument.

## 11. Commands

From repository root, the manual operation is `backend/.venv/bin/python scripts/native/migrate_database.py --path <private-db-path>`. Full verification commands are backend pytest, contract `--check`, frontend `typecheck` and `test:integration`, and `cargo check` plus `cargo test` in `src-tauri/`. These full commands are pending final execution for this phase.

## 12. Errors, causes and solutions

Wrong keys and corrupt encrypted files produce a sanitized `database_key_invalid_or_file_corrupt` category. The implementation probe found `sqlcipher_export` did not preserve `user_version`; migration now sets it before verification. A hyphenated FTS test string was split into tokens; tests use ordinary word tokens. A new test fixture explicitly applies private file permissions before opening its persistent database.

## 13. Performance experiments

No throughput, host-memory, or latency benchmark was performed. A direct disposable runtime probe verified SQLCipher 4.22.0 and an FTS5 create/query. That is functional evidence only.

## 14. Security and privacy

Key values are excluded from Settings representations and sanitized errors. The CLI does not accept a key argument. Wrong key/corruption messages do not include database bytes or file content. Migration backups are plaintext by design and created in the source directory with restrictive permissions; users must retain the backup safely. SQLCipher does not encrypt filenames, file sizes, or all filesystem metadata. Keychain use and actual user-file recovery have not been physically verified.

## 15. Testing

Backend pytest: 956 passed, 2 deselected. Contract: version 1.0.3, 130 paths and 170 operations verified. Frontend: TypeScript passed and 162 Node tests passed. Rust: `cargo check` passed and 10 tests passed. The focused disposable run reported 16 passed across encryption, Keychain and personal recovery modules. It covers raw-byte absence of the synthetic note, wrong-key failure, both FTS indexes, schema/table preservation and backup presence. There were no test failures.

## 16. Git evidence

The starting baseline was `dc84114fa92ea00691e939c7c9ee5b0b6692b1ce` on `main`; the worktree was clean before edits. Two commits and remote evidence are pending at this guide update.

## 17. Limitations

Existing plaintext databases remain plaintext until the explicit helper is run. Native Keychain reads/writes, actual native startup with an encrypted database, owner migration and physical recovery are pending. Database key rotation and backup encryption are not implemented.

## 18. Rebuilding exercise

Create a temporary Schema-10 database using `Database`, insert synthetic text, checkpoint it, and verify the phrase is absent from raw bytes. Open it with a different disposable key and confirm the sanitized exception. Migrate a separate temporary plaintext fixture and compare schema-object definitions and row counts. Never use a personal database.

## 19. Educational content

Show the connection boundary, then a disposable plaintext-to-encrypted migration with its retained backup. Explain why a wrong key must fail before application queries and why a successful FTS query confirms the encrypted driver still supports the existing search tables. Do not show real records or keys.

## 20. Evidence labels and acceptance

**Verified in source/probes:** current code paths, SQLCipher 4.22.0 import, FTS5 query, focused synthetic tests and all deterministic suites listed above. **Not verified:** real Keychain operation, native process startup, user database migration, and performance. Update this section and [`PROJECT_STATE.md`](../../PROJECT_STATE.md) with commit and remote evidence after publication.
