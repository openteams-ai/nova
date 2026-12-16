#!/bin/sh
# The test Collabora (the container nova-test-collabora on 127.0.0.1:19981, never 9980), made once. Its welcome dialog is
# switched off with --o:home_mode.enable=true, the same switch as deploy/docker-compose.yml and scripts/tapas-start.sh
# (in CODE 26.04.5.2 home mode is what turns the first-run dialog off; welcome.enable changes nothing, see
# tests/test_tapas_image.py).
#   scripts/test-collabora.sh        make it if it is not there, else start it
set -e
if docker inspect nova-test-collabora >/dev/null 2>&1; then exec docker start nova-test-collabora; fi
exec docker run -d --name nova-test-collabora --cap-add MKNOD -p 127.0.0.1:19981:9980 \
    -e dictionaries=en \
    -e "extra_params=--o:ssl.enable=false --o:ssl.termination=false --o:home_mode.enable=true" \
    "${NOVA_TEST_COLLABORA_IMAGE:-collabora/code:26.04.5.2.1}"
