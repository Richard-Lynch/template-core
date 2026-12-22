`make bootstrap` waits for every CI run on the first commit and fails naming any that is not green; a first image-cache push that ghcr denies is rerun once.
