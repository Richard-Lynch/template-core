**A wrong or missing setting no longer shows other settings' values**
(https://github.com/Richard-Lynch/template-core/issues/368). When one variable was missing, the
error that stops the app printed everything the app's `Settings` had read, a credential of yours
included, also one typed `SecretStr`; for a wrong value it printed that value. A new app's error
names the setting and what is wrong with it, and `tests/test_app.py` fails for any settings class in
the app that would show more. **In an existing repo, change yours by hand:** `settings.py` is yours,
so in `src/<package>/settings.py` add `hide_input_in_errors=True,` to `SettingsConfigDict(...)`, and
do the same in every other class of yours that inherits from `BaseSettings`. Logfire still records
the value in the error's data if you read settings inside a span; the template doesn't.
