#!/bin/sh
# managed by template-core: stop an unused checkout's stack, leaving its data in place.
# Usage: sh stop-when-idle.sh [env-file]. Other sessions and intervening pids count as use.
# Mark, look, ask Docker, then look again so a bridged command is refused or prevents a stop.
# Functions are parsed before main runs: the checkout can disappear while this script runs.
# IDLE_* paths and interval are test seams, not user settings.

main() {
    env_file=${1:-.env}
    interval=${IDLE_CHECK_SECONDS:-30}
    proc=${IDLE_PROC:-/proc}
    marker=${IDLE_MARKER:-/dev/shm/template-core-stopping}
    minutes=60 idle=0 failures=0 warned=no
    read_stat "$$"
    own_session=$session
    last_pid
    while :; do
        previous=$last
        sleep "$interval" &
        sleeper=$!
        wait "$sleeper"
        read_setting
        busy=no
        if in_use; then busy=yes; fi
        last_pid
        # Even a process that has already exited consumes a pid.
        if [ "$busy" = yes ] || [ "$sleeper" -ne $((previous + 1)) ] || [ "$last" != "$sleeper" ]; then
            idle=0
        else
            idle=$((idle + interval))
        fi
        if [ "$minutes" -eq 0 ]; then idle=0; fi
        if [ "$minutes" -gt 0 ] && [ "$idle" -ge $((minutes * 60)) ]; then
            if [ -z "${CHECKOUT_ID:-}" ]; then
                if [ "$warned" = no ]; then
                    echo "devcontainer idle: CHECKOUT_ID is empty; stopping nothing" >&2
                    warned=yes
                fi
                idle=0
                continue
            fi
            : > "$marker" || exit 1
            busy=no
            if in_use; then busy=yes; fi
            last_pid
            if [ "$busy" = yes ] || [ "$last" != "$sleeper" ]; then
                rm -f "$marker"
                idle=0
            else
                docker_ok=yes
                other_containers || docker_ok=no
                # Docker's own processes consume pids, so only the session scan works here.
                busy=no
                if in_use; then busy=yes; fi
                if [ "$busy" = yes ] || { [ "$docker_ok" = yes ] && [ "$other_busy" = yes ]; }; then
                    rm -f "$marker"
                    idle=0
                    failures=0
                elif [ "$docker_ok" = yes ]; then
                    failures=0
                    echo "devcontainer idle: stopping the stack"
                    if [ -n "$others" ]; then
                        # shellcheck disable=SC2086 # Each container id is an argument.
                        selected_docker stop $others >/dev/null 2>&1 || :
                    fi
                    exit 0
                else
                    rm -f "$marker"
                    failures=$((failures + 1))
                    if [ "$failures" -ge 3 ]; then
                        echo "devcontainer idle: can't ask Docker; stopping dev" >&2
                        exit 0
                    fi
                fi
            fi
            last_pid
        fi
    done
}

read_setting() {
    # A missing or partially written file keeps the last complete value.
    [ -r "$env_file" ] || return
    while IFS= read -r line; do
        case $line in
            IDLE_STOP_MINUTES=*)
                value=${line#IDLE_STOP_MINUTES=}
                case $value in ''|*[!0-9]*) ;; *) minutes=$value ;; esac ;;
        esac
    done < "$env_file"
}

last_pid() {
    read -r _ _ _ _ last < "$proc/loadavg"
}

read_stat() {
    session='' state=''
    { IFS= read -r stat < "$proc/$1/stat"; } 2>/dev/null || return
    stat=${stat##*) }
    # shellcheck disable=SC2086 # Split fields after the command, which may contain ')'.
    set -- $stat
    state=$1 session=$4
}

in_use() {
    for path in "$proc"/[0-9]*/stat; do
        pid=${path%/stat}; pid=${pid##*/}
        read_stat "$pid"
        if [ -n "$session" ] && [ "$state" != Z ] && [ "$session" != "$own_session" ]; then
            return 0
        fi
    done
    return 1
}

selected_docker() {
    if [ "$docker_mode" = sudo ]; then
        timeout 60 sudo -n docker -H "${DOCKER_HOST:-unix:///var/run/docker.sock}" "$@"
    else
        timeout 60 docker -H "${DOCKER_HOST:-unix:///var/run/docker.sock}" "$@"
    fi
}

other_containers() {
    docker_mode=plain
    listing=$(selected_docker ps --filter "label=com.docker.compose.project=$CHECKOUT_ID" \
        --format '{{.ID}} {{.Label "com.docker.compose.service"}} {{.Label "com.docker.compose.oneoff"}}' 2>/dev/null) || {
        docker_mode=sudo
        listing=$(selected_docker ps --filter "label=com.docker.compose.project=$CHECKOUT_ID" \
            --format '{{.ID}} {{.Label "com.docker.compose.service"}} {{.Label "com.docker.compose.oneoff"}}' 2>/dev/null) || return 1
    }
    others= other_busy=no
    while IFS=' ' read -r id service oneoff; do
        [ -n "$id" ] || continue
        if [ "$oneoff" = True ] || [ "$oneoff" = true ]; then other_busy=yes; fi
        if [ "$service" != dev ] || [ "$oneoff" = True ] || [ "$oneoff" = true ]; then
            others="$others $id"
        fi
    done <<END
$listing
END
    if [ -n "$others" ]; then
        # shellcheck disable=SC2086 # Each container id is an argument.
        counts=$(selected_docker inspect -f '{{len .ExecIDs}}' $others 2>/dev/null) || return 1
        for count in $counts; do
            [ "$count" = 0 ] || other_busy=yes
        done
    fi
}

main "$@"
