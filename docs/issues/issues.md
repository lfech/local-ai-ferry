# Problems to resolve

### Problems to resolve (do not remove header)

- A restore spanning several research volumes may leave earlier volumes populated if a later archive write
  fails. The next attempt rejects those volumes as nonempty even though the credentials can still be pending.
  Decide whether to track and resume partial restores or roll back volumes created by the current restore.
  Pre-existing volumes need an explicit preservation guarantee in either design.

### Deferred items

+ [Deferred Ministral tool calls](../records/development.md#deferred-ministral-3b-tool-calls)

### Static analysis warnings

### Complexity audit
