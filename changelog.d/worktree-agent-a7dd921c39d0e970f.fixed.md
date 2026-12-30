An idle generated stack costs less: its Postgres is probed once a minute after it has started, and web and worker no longer restart with the Docker engine (they still restart after a crash).
