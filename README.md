# Runtime state

This branch stores mutable workflow state (Telegram publication markers and schedule comparison snapshots). It is intentionally separate from `main` so routine state updates do not pollute the application history.

Do not delete this branch; the scheduled workflow reads and writes it.
