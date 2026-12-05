# Historical case definitions

Files here preserve the exact, hash-validated definitions used by scored
sessions. The current case catalog loads only `cases/JAN-*.json`; these files
are selected only when a stored session's `case_hash` matches their SHA-256.

Do not edit an archived definition. A corrected scenario is a new current
version with a new hash. Removing an archived definition makes historical
replay, bundle export, and reports for its sessions unavailable.
