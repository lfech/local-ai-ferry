# Problems to resolve

### Problems to resolve (do not remove header)

- With `[login] enabled = true`, OpenLIT's sign-in page still shows its email and password form, although
  the server refuses every password; only the round provider button above it signs in. Proposed fix: a
  third build-time patch of OpenLIT's client page that hides the form when `/api/auth/providers` lacks the
  password provider, or a note on the page. [Login service](../open-webui.md#one-sign-in-through-the-login-service)

### Deferred items

+ [Deferred Ministral tool calls](../records/development.md#deferred-ministral-3b-tool-calls)

### Static analysis warnings

### Complexity audit
