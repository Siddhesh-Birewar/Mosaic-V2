"""Narrow macOS generic-password storage for the native device identity.

No shell, owner application data, or credential output. Invoked by the owner launcher.
"""
import ctypes
import hashlib
import hmac
import secrets
import sys

SERVICE = b'local.mosaic.desktop.debug'
ACCOUNT = b'device-identity'
DATABASE_SERVICE = b'local.mosaic.desktop.database'
DATABASE_ACCOUNT = b'schema-10-encryption-key'


class CredentialUnavailable(RuntimeError):
    pass


def database_key() -> bytes:
    """Return or create a separate random 256-bit key for SQLCipher storage."""
    if sys.platform != 'darwin':
        raise CredentialUnavailable('macos_keychain_required')
    security = ctypes.CDLL('/System/Library/Frameworks/Security.framework/Security')
    security.SecKeychainFindGenericPassword.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_char_p,
        ctypes.c_uint32, ctypes.c_char_p, ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p]
    security.SecKeychainFindGenericPassword.restype = ctypes.c_int32
    security.SecKeychainItemFreeContent.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    security.SecKeychainAddGenericPassword.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_char_p,
        ctypes.c_uint32, ctypes.c_char_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_void_p]
    security.SecKeychainAddGenericPassword.restype = ctypes.c_int32
    length, data = ctypes.c_uint32(), ctypes.c_void_p()
    status = security.SecKeychainFindGenericPassword(None, len(DATABASE_SERVICE), DATABASE_SERVICE,
        len(DATABASE_ACCOUNT), DATABASE_ACCOUNT, ctypes.byref(length), ctypes.byref(data), None)
    if status == 0:
        try:
            if length.value != 32:
                raise CredentialUnavailable('keychain_database_key_invalid')
            return ctypes.string_at(data, length.value)
        finally:
            security.SecKeychainItemFreeContent(None, data)
    if status != -25300:
        raise CredentialUnavailable('keychain_access_denied')
    key = secrets.token_bytes(32)
    status = security.SecKeychainAddGenericPassword(None, len(DATABASE_SERVICE), DATABASE_SERVICE,
        len(DATABASE_ACCOUNT), DATABASE_ACCOUNT, len(key), key, None)
    if status != 0:
        raise CredentialUnavailable('keychain_database_key_not_saved')
    return key


def device_identity() -> bytes:
    if sys.platform != 'darwin':
        raise CredentialUnavailable('macos_keychain_required')
    security = ctypes.CDLL('/System/Library/Frameworks/Security.framework/Security')
    security.SecKeychainFindGenericPassword.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_char_p,
        ctypes.c_uint32, ctypes.c_char_p, ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p]
    security.SecKeychainFindGenericPassword.restype = ctypes.c_int32
    security.SecKeychainItemFreeContent.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    security.SecKeychainAddGenericPassword.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_char_p,
        ctypes.c_uint32, ctypes.c_char_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_void_p]
    security.SecKeychainAddGenericPassword.restype = ctypes.c_int32
    length, data = ctypes.c_uint32(), ctypes.c_void_p()
    status = security.SecKeychainFindGenericPassword(None, len(SERVICE), SERVICE, len(ACCOUNT), ACCOUNT,
        ctypes.byref(length), ctypes.byref(data), None)
    if status == 0:
        try:
            if length.value != 32:
                raise CredentialUnavailable('keychain_identity_invalid')
            return ctypes.string_at(data, length.value)
        finally:
            security.SecKeychainItemFreeContent(None, data)
    if status != -25300:  # errSecItemNotFound; locked/denied is never overwritten.
        raise CredentialUnavailable('keychain_access_denied')
    identity = secrets.token_bytes(32)
    status = security.SecKeychainAddGenericPassword(None, len(SERVICE), SERVICE, len(ACCOUNT), ACCOUNT,
        len(identity), identity, None)
    if status != 0:
        raise CredentialUnavailable('keychain_identity_not_saved')
    return identity


def launch_credential(identity: bytes) -> str:
    """Fresh per-launch credential; no enduring authorization from the device key alone."""
    if len(identity) != 32:
        raise CredentialUnavailable('keychain_identity_invalid')
    return hmac.new(identity, secrets.token_bytes(32), hashlib.sha256).hexdigest()
