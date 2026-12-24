**An integration's remaining failures no longer show a URL or a password**
(https://github.com/Richard-Lynch/template-core/issues/365). A request that fails in a task group
inside `translate` now raises one of the port's errors, not a group with the full URL in it; a group
is left only if something else failed too (a bug), with the port's error beside it. An answer that
can't be decoded, too many redirects and a URL that can't be requested are the port's base error, and
an id that can't be sent is its not-found error. `make_client` refuses a mistyped base URL, which
could show part of its password, with an error that doesn't quote it. **It also refuses two kinds
that worked before:** one that isn't `http` or `https` (an empty one still works in `make_client`),
and one with an unescaped `@` after the host: write it as `%40`. **In an existing integration
module, change `settings.py` by hand,** so that a mistyped base URL stops the app at startup: import
`BaseUrl` from `outbound.http`, write `base_url: BaseUrl` for `base_url: str` (not if yours may be
empty: `BaseUrl` refuses that), and add `hide_input_in_errors=True` to `model_config`. Without that
last one, the message for a missing credential prints the base URL, password included. With it, the
message, the traceback and the logs don't; a Logfire span or `logfire.exception()` that records the
error still has the value in the error's data, so don't read settings inside one.
