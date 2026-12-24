**An integration's errors no longer quote the URL or the answer, and an id of `..` can't change the
path** (https://github.com/Richard-Lynch/template-core/issues/360). `translate` put the full URL
(query string, user name and password) and pydantic's quote of the answer in the error, so in logs
and traces. Its messages now have the method, the host, the status or kind of failure and the wrong
fields. The update brings this. The original error is in `__context__`, no longer in `__cause__`.
**In an existing integration module, change the ids by hand:** in `adapters/http.py`, import
`path_segment` from `outbound.http` and write `{path_segment(item_id, ERRORS)}` for
`{quote(item_id, safe='')}`. An empty id, `.` and `..` are then the port's not-found error, and no
request is made. **So that its tests check this,** give `contract.py`'s id test the ids `""`, `"."`
and `".."`, and have `test_contract.py`'s `vendor` answer 200 for `/`, `/items` and `/items/`; the
update brings both as examples, in `python/scaffold/integration/tests/`.
