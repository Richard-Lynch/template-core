**The devcontainer stops in a second or two instead of ten, and no longer collects zombies**
(https://github.com/Richard-Lynch/template-core/issues/313,
https://github.com/Richard-Lynch/template-core/issues/300): `dev`, the app's `worker` and web's
Vite service run under Docker's init (`init: true`), which passes the stop signal on and reaps
orphaned processes. Postgres is unchanged and still shuts down cleanly. Nothing to do: the next
`make` on the host recreates the container, and its volumes are kept.
