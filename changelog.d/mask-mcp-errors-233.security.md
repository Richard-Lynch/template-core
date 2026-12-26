**An MCP client no longer gets the text of an unexpected error**
(https://github.com/Richard-Lynch/template-core/issues/233), which can hold a database URL, a query
or a record. It now sees only `Error calling tool 'x'`, and the server's log has the full error.
The update does this for an existing repo, for the root server and every module's: the owned
`module.py` changes FastMCP's default, so there is nothing to add to your servers, and FastMCP's
startup warning about a server without `mask_error_details` goes away. **Check two things:** a tool
that relied on, say, a `ValueError`'s message reaching the client must raise `ToolError` (or
`ResourceError`, `PromptError`) instead, as must a test that expects that text; and a server you
create before `module.py` is imported isn't covered. A server that sets `mask_error_details` itself
keeps its choice, and so does `FASTMCP_MASK_ERROR_DETAILS`. `docs/template/python.md` lists what can
still pass.
