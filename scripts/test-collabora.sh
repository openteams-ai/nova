#!/bin/sh
# The test Collabora (the container nova-test-collabora on 127.0.0.1:19981, never 9980), made once. Its welcome dialog is
# switched off with --o:home_mode.enable=true, the same switch as deploy/docker-compose.yml and scripts/tapas-start.sh
# (in CODE 26.04.7.1 home mode is what turns the first-run dialog off; welcome.enable changes nothing, see
# tests/test_tapas_image.py).
# Each test serves its files on a port of its own, so Collabora is told to take them from this machine on any port (an
# address without one): left to itself it keeps to the first address it is asked for, port and all, since CODE 26.04.7.
#   scripts/test-collabora.sh        make it if it is not there, else start it
set -e
image="${NOVA_TEST_COLLABORA_IMAGE:-collabora/code:26.04.7.1.1}"
if is="$(docker inspect -f '{{.Config.Image}}' nova-test-collabora 2>/dev/null)"; then
    [ "${is##*:}" = "${image##*:}" ] || echo "nova-test-collabora is $is, not $image: to move it, docker rm -f nova-test-collabora and run this again" >&2
    exec docker start nova-test-collabora
fi
bridge="${NOVA_TEST_BRIDGE:-$(docker network inspect bridge -f '{{(index .IPAM.Config 0).Gateway}}')}"
exec docker run -d --name nova-test-collabora --cap-add MKNOD -p 127.0.0.1:19981:9980 \
    -e dictionaries=en -e "aliasgroup1=http://${bridge:-172.17.0.1}" \
    -e "extra_params=--o:ssl.enable=false --o:ssl.termination=false --o:home_mode.enable=true" "$image"
