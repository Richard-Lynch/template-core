`docs/template/python.md` says what to do when pytest stops with `ImportPathMismatchError` naming the
same path twice (https://github.com/Richard-Lynch/template-core/issues/295): run it again, since it
can happen for a moment on Docker's shared folders. If it keeps failing, look for two test files
with the same module name.
