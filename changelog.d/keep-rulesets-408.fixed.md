**`make repo-apply` no longer deletes a ruleset it doesn't know**
(https://github.com/Richard-Lynch/template-core/issues/408): it stops, with nothing changed, when GitHub has
one that no file in `.github/rulesets/` declares. `ARGS="--delete-ruleset <name>"` deletes it, printing its
JSON first. Two new questions declare the rules of a repo that comes from ansible-devkit: `release_app_id`
(only that GitHub App and the admins create release tags) and `admin_bypass` (the admins may bypass the
rulesets; off by default).
