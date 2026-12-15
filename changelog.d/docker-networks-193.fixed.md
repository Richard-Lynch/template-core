**A checkout without db or web makes no Docker network**
(https://github.com/Richard-Lynch/template-core/issues/193, D147): its lone `dev` service runs on
Docker's default bridge, so parallel worktrees no longer use up the daemon's ~31 address pools
("all predefined address pools have been fully subnetted"). `tools/dev.py` removes the network
such a checkout made before, the first time it takes the project down (the update itself triggers
that: compose.yaml changed). With db or web, each checkout keeps one network.
