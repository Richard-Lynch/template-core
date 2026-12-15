**Compose wiring comes from each layer's exports, and no layer names another**
(https://github.com/Richard-Lynch/template-core/issues/142, D151): each layer that gives the others'
services something ships `<layer>/exports` (db: `DATABASE_URL`; a python app: `API_URL`), and
`tools/dev.py env` joins them into the gitignored `.exports`, every compose service's `env_file`.
Web without a python app no longer proxies to a `dev:8000` that does not exist, and with db its
`web` service now gets `DATABASE_URL`. Vite's proxy target is now `API_URL`, not `WEB_API_URL`: if
your own `web/vite.config.ts` or code reads `WEB_API_URL`, read `API_URL` when you take this
release. The next `make` (or `devcontainer up`) rewrites `.exports` and recreates the containers.
