#!/usr/bin/env bash
# Make the local Tapas twin (make up in a worktree of Tapas at powershift's commit) behave like powershift for Nova
# (docs/plans/nova-in-tapas.md, Phase 4I; docs/tapas-laptop.md). Safe to run again; run it after every `make up`.
#
#   scripts/tapas-twin.sh            settings, laptop data network, test accounts
#   NOVA_TWIN_NO_DATA_ALLOW=1 scripts/tapas-twin.sh
#                                    the same, but pods may NOT reach the laptop data services (the policy proof)
#
# What it does, over the twin's Helm release:
#   - path mode on an apps host, Keycloak the only sign-in (local sign-in off), idle stop may be Off, the container
#     template offered, sizes small 1/2Gi, medium 2/4Gi, large 4/16Gi, app card pictures on (what powershift shows a
#     signed-in person; its public /api/openapi.json lists the picture route);
#   - networkPolicy.egress.allowClusterCIDRs = exactly the laptop data services' addresses, each a /32;
#   - the twin's k3s container joined to the data network (the addresses pods reach);
#   - connectors on (Nova over MCP from Tapas, docs/tapas.md): Tapas may call Nova's apps and Keycloak inside the
#     cluster (connectors.internalHosts), a connector rules file that refuses nothing (with none, Tapas refuses every
#     call), and a NetworkPolicy that lets the apps reach Keycloak's Service (Nova reads its signing keys there);
#   - the test accounts in Keycloak, passwords in ~/.config/nova/twin/ (0600), never printed;
#   - the Keycloak client nova-connector (audience mapper, basic scope), its secret in ~/.config/nova/twin/ (0600).
# scripts/tapas-local.sh connect then registers the connector in Tapas and connects a person.
# Until powershift's own Helm values come (Phase 4G), these are the settings its API shows.
set -euo pipefail

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
PY=${NOVA_PY:-$here/../.venv/bin/python}
[ -x "$PY" ] || PY=$HOME/source/practice-hub/.venv/bin/python
TWIN=${NOVA_TWIN_DIR:-$HOME/source/tapas-twin}
PASSWORDS=${NOVA_TWIN_PASSWORDS:-$HOME/.config/nova/twin}
[ -f "$TWIN/.dev/kind.env" ] || { echo "no twin at $TWIN: run JAVO_KEYCLOAK=1 JAVO_HTTP_PORT=8090 JAVO_KEYCLOAK_PORT=8091 make up there" >&2; exit 1; }
# shellcheck disable=SC1091
. "$TWIN/.dev/kind.env"
export KUBECONFIG="$TWIN/.dev/kubeconfig"
case "$JAVO_HTTP_PORT" in 8080 | 9980 | 11434) echo "refusing port $JAVO_HTTP_PORT" >&2; exit 1 ;; esac

"$here/laptop-data.sh" attach

cidrs='[]'
if [ -z "${NOVA_TWIN_NO_DATA_ALLOW:-}" ]; then
  cidrs="[$(for a in $("$here/laptop-data.sh" addrs); do printf '"%s/32",' "$a"; done | sed 's/,$//')]"
fi

# the hosts a connector may call inside the cluster: Nova's apps, and Keycloak (the token URL the connector uses, and
# the issuer's host, which Tapas's gateway dials to Keycloak's Service)
hosts=$("$PY" "$here/tapas-twin-users.py" --app-hosts "$JAVO_KEYCLOAK_PORT" nova nova-staging)
internal="[$(for h in $hosts keycloak.localhost keycloak.javo-keycloak.svc.cluster.local; do printf '"%s",' "$h"; done | sed 's/,$//')]"

values=$(umask 077; mktemp)
trap 'rm -f "$values"' EXIT
cat >"$values" <<YAML
sizes:
  - {name: small, displayName: Small, cpu: "1", memory: 2Gi}
  - {name: medium, displayName: Medium, cpu: "2", memory: 4Gi}
  - {name: large, displayName: Large, cpu: "4", memory: 16Gi}
defaultSize: small
customSize:
  enabled: false
containerImages:
  enabled: true
  allowedRegistries: []
networkPolicy:
  egress:
    allowClusterCIDRs: $cidrs
config:
  auth:
    local:
      enabled: false
  urls:
    mode: path
  idleStop:
    defaultMinutes: 0
    minMinutes: 10
    maxMinutes: 10080
    allowOff: true
  api:
    docs:
      enabled: false
  thumbnails:
    enabled: true
  connectors:
    enabled: true
    internalHosts: $internal
connectorPolicy:
  rules:
    nova.rego: |
      # METADATA
      # title: Nova twin rules
      # description: Nothing is refused on the laptop twin.
      package tapas.rules.nova

      # METADATA
      # title: Never
      # description: Never fires.
      deny contains rego.metadata.rule() if false
YAML

helm upgrade javo "$TWIN/deploy/helm/javo" --namespace javo-system --reuse-values -f "$values" \
  --force-conflicts --wait --timeout 4m >/dev/null
echo "twin settings applied; pods may reach: $cidrs; connectors may call: $internal"

# the apps reach Keycloak's Service (Nova checks a connector's tokens against its signing keys)
kubectl apply -f - >/dev/null <<YAML
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: nova-keycloak-egress
  namespace: javo-apps
spec:
  podSelector: {}
  policyTypes: [Egress]
  egress:
    - to:
        - namespaceSelector:
            matchLabels:
              kubernetes.io/metadata.name: javo-keycloak
      ports:
        - {protocol: TCP, port: 8080}
YAML
echo "apps may reach Keycloak's Service (NetworkPolicy nova-keycloak-egress)"

"$PY" "$here/tapas-twin-users.py" "$TWIN" "$JAVO_KEYCLOAK_PORT" "$PASSWORDS" "$JAVO_HTTP_PORT"
echo "twin: http://javo.localhost:$JAVO_HTTP_PORT (apps on http://apps.localhost:$JAVO_HTTP_PORT), API port $JAVO_API_PORT"
