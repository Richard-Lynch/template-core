**An integration's remaining failures no longer show a URL or a password**
(https://github.com/Richard-Lynch/template-core/issues/365). A request that fails in a task group
inside `translate` now raises one of the port's errors, not a group with the full URL in it; a group
is left only if something else failed too (a bug), with the port's error beside it. An answer that
can't be decoded, too many redirects and a URL that can't be requested are the port's base error, and
an id that can't be sent is its not-found error. `make_client` refuses a mistyped base URL, which
could show part of its password, with an error that doesn't quote it. It also refuses one that isn't
`http` or `https` (empty is fine), and one with an `@` in its path after a host with a port or a user
name: write `%40` there. **In an existing integration module, change `settings.py` by hand,** so that
a mistyped base URL stops the app at startup: import `BaseUrl` from `outbound.http`, write
`base_url: BaseUrl` for `base_url: str`, and add `hide_input_in_errors=True` to `model_config`.
Without that last one, a missing credential prints the base URL, password included.
