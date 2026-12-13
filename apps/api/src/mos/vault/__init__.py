"""The credential vault (backlog 2.4.5): platform sign-ins stored encrypted, per credential.

Envelope encryption: each stored credential gets its own data key from AWS KMS, bound to
its organization and integration account by the KMS encryption context, and the secret is
sealed with AES-256-GCM under that key. Only the wrapped data key is kept. Decrypting needs
``kms:Decrypt`` on the vault key, which only the connector worker's role holds: the API
seals new credentials but cannot open them, and agents never reach this module (an
import-linter contract and a Semgrep rule keep it that way).
"""
