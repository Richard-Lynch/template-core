**An app can get `DATABASE_URL` from a secret file, and your code can ask for the address**
(https://github.com/Richard-Lynch/template-core/issues/246,
https://github.com/Richard-Lynch/template-core/issues/251). Without the variable, the server, the
worker, the migrations and the commands read `/run/secrets/DATABASE_URL`, where Docker mounts a
service's secrets, so the password isn't in the container's environment. The variable wins, and
with neither the app stops and names both. `app_database_url()` gives the checked address, from
either, as SQLAlchemy's `URL`, which prints `***` for the password. `docs/template/db.md` has a
compose example. **In an existing repo, change yours by hand if you want either:** `db.py` is yours,
and without the edit it works as before. First make the edit for
https://github.com/Richard-Lynch/template-core/issues/281, if you haven't: this one replaces the two
lines it gives for `DatabaseSettings` and keeps the rest. Then, in `modules/common/adapters/db.py`,
import `Path` from pathlib, `PydanticBaseSettingsSource` and `SecretsSettingsSource` from
pydantic_settings, and `URL` and `make_url` from sqlalchemy. Put `SECRETS_DIR` above
`DatabaseSettings`, replace the class's `model_config` and `database_url` with these and the method,
add the function at the end of the file, and let `make_engine` take one (`url: str | URL`):

```python
SECRETS_DIR = Path("/run/secrets")


    model_config = SettingsConfigDict(
        frozen=True,
        extra="ignore",
        hide_input_in_errors=True,
        title=f"variable DATABASE_URL or file {SECRETS_DIR / 'DATABASE_URL'}, for DatabaseSettings",
    )
    database_url: PostgresDsn = Field(validation_alias="DATABASE_URL", repr=False)

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        del file_secret_settings  # it warns when the directory is missing
        sources = (init_settings, env_settings, dotenv_settings)
        if "DATABASE_URL" in env_settings() or not SECRETS_DIR.is_dir():
            return sources
        return (*sources, SecretsSettingsSource(settings_cls, SECRETS_DIR, case_sensitive=True))


def app_database_url() -> URL:
    return make_url(DatabaseSettings().sqlalchemy_url)
```
