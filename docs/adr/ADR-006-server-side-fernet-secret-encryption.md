# ADR-006: Server-Side Fernet Secret Encryption and Write-Only Key Management

## Status
Accepted

## Context
FIDP supports dynamic LLM provider configuration (OpenAI, Anthropic, Google, local). Storing plaintext API keys in the database poses a major security liability (NFR-SEC-1).

## Decision
We implement server-side Fernet encryption at-rest (`fidp_api.security.CredentialVault`):
- Keys are encrypted using AES-128-CBC and authenticated with HMAC-SHA256 via a master key (`FIDP_MASTER_KEY`).
- Database records store only ciphertext and `last4` characters.
- API endpoints never return decrypted keys (`ProviderCredentialView` contains only metadata).

## Consequences
- **Positive:** Database leaks do not expose plaintext provider API keys.
- **Positive:** Clean client audit experience displaying masked credentials.
- **Negative:** Loss of the master key makes stored credentials unrecoverable.