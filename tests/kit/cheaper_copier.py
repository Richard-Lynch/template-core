"""copier without the work it repeats: the same renders for a fraction of the CPU time.

Importing this patches Jinja in this process, for the tests alone (tests/kit/render.py). What it
writes doesn't change: tests/test_kit.py renders with and without. A project's own `copier update`,
such as in `make update`, runs in a process of its own and is as released.
"""

from types import CodeType

from jinja2 import Environment, nodes


def compile_each_source_once() -> None:
    """Keep Jinja's compiled code for as long as this process runs.

    copier compiles every path part, file and question again in every render, thousands of small
    sources, and these tests render the same template hundreds of times. The code depends on the
    source and the environment's syntax alone. The extensions still see every source: copier's
    `yield` resets its state there.
    """
    compiled: dict[tuple[object, ...], CodeType] = {}
    original = Environment.compile

    def compile_once(
        self: Environment,
        source: str | nodes.Template,
        name: str | None = None,
        filename: str | None = None,
    ) -> CodeType:
        if not isinstance(source, str):
            return original(self, source, name, filename)
        key = (
            source,
            name,
            type(self),
            tuple(sorted(self.extensions)),
            *(self.block_start_string, self.block_end_string),
            *(self.variable_start_string, self.variable_end_string),
            *(self.comment_start_string, self.comment_end_string),
            *(self.line_statement_prefix, self.line_comment_prefix),
            *(self.trim_blocks, self.lstrip_blocks, self.newline_sequence),
            *(self.keep_trailing_newline, self.optimized, self.finalize, self.is_async),
            self.autoescape,
        )
        if key in compiled:
            self.preprocess(source, name, filename)
            return compiled[key]
        compiled[key] = code = original(self, source, name, filename)
        return code

    # Without `raw` and `defer_init`, which nothing here passes: a caller that did would fail.
    # pyrefly: ignore[bad-assignment] the two parameters left out
    Environment.compile = compile_once


compile_each_source_once()
