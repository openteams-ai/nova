# Nova's Helm chart

Nova in one pod, its MongoDB (a one-node replica set) on a persistent volume, and Nova's state and the track's anchors on
volumes of their own. `values.yaml` says what each setting does. On Nebari, see `deploy/nebari/nova.nebari-config.yaml`
and, for a cluster with Nebari's operator, `deploy/nebari/nova.nebariapp.yaml`.

```sh
kubectl create secret generic nova-secret --from-literal=NOVA_SECRET="$(openssl rand -hex 32)"
helm install my deploy/helm/nova --set image.repository=<registry>/nova --set image.tag=<tag> \
  --set organization.name="Northside Station" --set organization.timezone=America/Halifax
```

The organization starts with nothing in it but Setup and its first owner, who adds modules, people and spaces from there. Set
`overlay` or `seed.path` in place of `organization` to start from one of those.

## One sign-in on a cluster

Off by default: people then sign in to Nova with a passphrase, also where the cluster's gateway has signed them in with
Keycloak already. With this on, Nova takes the gateway's sign-in, and people sign in once:

```yaml
gatewaySignIn:
  enabled: true
  issuer: https://keycloak.<your-domain>/realms/<realm>   # exactly as the realm's tokens name it
  client: nova-nova                                       # the gateway's client at Keycloak
  owner: jo.tremblay                                      # the first owner's Keycloak username, for a fresh install
```

**The gateway** must send people to Keycloak and pass their access token on, as `Authorization: Bearer`. On Nebari that is
a `NebariApp` (`deploy/nebari/nova.nebariapp.yaml`) with `enforceAtGateway: true` and `forwardAccessToken: true`:

- Nebari's operator makes the client and names it `<namespace>-<the NebariApp's name>`. The Secret `<name>-oidc-client`
  holds that name (`client-id`) and the realm (`issuer-url`).
- The token holds the person's groups, by a mapper the operator puts on that client: no scope to ask for. If you write
  `keycloakConfig.protocolMappers` yourself, the operator adds none: include a group membership mapper with the claim name
  `groups` in the access token.
- If Nova's pod can't reach the issuer's address, set `gatewaySignIn.jwksUrl` to the realm's keys inside the cluster:
  `http://<keycloak's service>:8080/realms/<realm>/protocol/openid-connect/certs`.
- Leave `/logout` to the gateway. An install with passphrases may have a route that sends it to Nova: remove that route.

**What Nova checks** on every request: the realm's signature, the issuer, the times (60 seconds' leeway), that it is an
access token, and that it was made for the gateway's client (`azp`). It does not ask the audience: Keycloak writes
`account` there, whichever client the token is for. A request without such a token is a 401, also one from inside the cluster
that goes past the gateway. The gateway renews a token by itself. When the person's session at Keycloak is over, it sends them
to sign in.

**Who people are.** A person's first visit makes them a member, by their identity at Keycloak and never by a name or an
email. Their name follows Keycloak, and so does their email if Keycloak has verified it. Someone switched off in Nova stays off.
The one `owner` names is made a fresh install's first owner at their first visit, in every group a person may be in. Until there is an owner nobody else gets
in, so set it for a fresh install. Where the organization asks before joining, someone new waits on the Team page until a
member admin adds them. In an organization that has people already, someone who signs in this way starts as a new member,
without the groups or the history of the member they were. Whoever holds the server gives them their groups (`nova member
groups` and `approve-groups`).

**Groups.** Settings > Groups from signing in says which groups here each Keycloak group gives, by its full path
(`/finance/analysts`, written there as `finance/analysts`). A policy owner proposes the list and a second one approves it. It is
read at every visit: who leaves a group at Keycloak loses here what only it gave. A group that is not on the list gives nothing.

**Passphrases, setup codes and `/login` are off**, and Sign out goes to the gateway, which signs the person out of Keycloak.
A signature asks for no passphrase: it records that the person was signed in through the gateway, who they are there, and the
realm and client of the token Nova checked.

**API tokens.** The gateway replaces the `Authorization` a client sends, and sends one that has not signed in to Keycloak. So
Nova's own tokens (`nova_...`) work inside the cluster, at Nova's Service (`http://<release>-nova:8200`), and on an address the
gateway leaves open. Only `/mcp` can be left open (`routing.publicRoutes` in the `NebariApp`): it takes no page sign-in, and
each call must carry a token. Never leave `/api` open: Nova's pages call it with the gateway's sign-in, which an open address
does not get.

`KEYCLOAK_URL` (the older Keycloak adapter) can't be set with it, and the gateway's client can't be one of
`NOVA_MODEL_CLIENTS`: Nova says so and does not start.

## Web search for agents

Off by default. An agent that searches the web asks SearXNG, a search service that passes the question to public search
engines. The chart can run one, or use one you run. An agent searches only when all three of these are set:

1. **A SearXNG.** One of:
   - `search.enabled: true` runs SearXNG as a second container in Nova's pod, from Nova's own image. It listens on
     `127.0.0.1:8888`, so only the pod reaches it. It has a read-only root, no capabilities, none of Nova's settings,
     secrets or volumes, and a key it makes at each start.
   - `search.url: http://searxng.search.svc:8080` uses a SearXNG you run, and adds nothing to the pod. It must answer in
     JSON: `search.formats: [html, json]` in its `settings.yml`.
2. **The server's key**, `NOVA_ALLOW_INTERNET: "1"` in `hub.env`. Turning on search does not set it: without it no agent
   is given any web tool.
3. **The organization's own `internet` settings**: which agents read the web, and `search` with its provider
   (`docs/customizing.md`, the web agents).

```yaml
search:
  enabled: true
hub:
  env:
    NOVA_ALLOW_INTERNET: "1"
```

and in the organization's settings:

```json
"internet": {
  "agents": ["researcher"],
  "search": { "provider": "searxng" }
}
```

The chart gives Nova the SearXNG's address as `NOVA_SEARCH_URL`. Agents' searches go there when the organization's settings
name the provider only, as here. A `url` in the settings stands over it.

To see that search answers, and which engines did not (`my-nova` is `<release>-nova`):

```sh
kubectl exec deploy/my-nova -c search -- python -c "
import json, urllib.request
d = json.load(urllib.request.urlopen('http://127.0.0.1:8888/search?q=nova&format=json', timeout=30))
print(len(d['results']), 'results; no answer from', d['unresponsive_engines'])"
```

Public engines refuse or slow down an address that asks a lot, and more often one in a cloud provider's range. When few
engines answer, the results are fewer and poorer: look with the command above. If SearXNG ends, its
container is started again, and Nova is out of service for that moment, since a pod is ready only when all its containers are.

### Which engines it asks

With `search.enabled`, SearXNG's own defaults with these changes, the same as in the Tapas app (`scripts/tapas-start.sh`):

| Engine | |
|---|---|
| Google (`google cse`) | the web; on by default |
| Yahoo | the web, for when Google refuses |
| arXiv, OpenAlex | papers, in every search. They come after the web's pages, and first when no web engine answers |
| Crossref | papers, but it takes 2 to 4 seconds: only in a search for papers |
| DuckDuckGo, Wikidata | off: a CAPTCHA or a time-out when a server asks |
| Bing | left off: it answers a server with pages that have nothing to do with the question |

`!science` before the words of a search asks the engines for papers alone: `!science photonic wire bonding`.

## Frames for agents

Off by default. With the address of the organization's Frames registry, a policy owner can pick Frames (context it keeps for its
agents) and a second approve them, on Settings, Frames (`docs/customizing.md`):

```yaml
frames:
  url: http://frames.frames.svc:8080/mcp
  tokenSecret:
    name: nova-frames    # kubectl create secret generic nova-frames --from-file=token=./token
```

The credential is that of an account that may only read in the registry. Nova signs in nowhere to get one: where the registry
takes only tokens that expire, have something renew the Secret. It is mounted as a file and read at each call, so a new one is
used within a minute or two, with no restart. While it is expired, agents go on with the Frames already approved, and Settings,
Frames says the registry refused Nova.

## Clusters with network policies

The chart has no NetworkPolicy. If your cluster denies traffic by default, allow Nova's pod
(`app.kubernetes.io/name: nova`, `app.kubernetes.io/component: hub`) to go out to:

- DNS (port 53, UDP and TCP);
- with `search.enabled`: public addresses on port 443, for the search engines;
- with `search.url`: your SearXNG, on its port. The way out to the search engines is then that SearXNG's;
- with `frames.url`: the Frames registry, on its port;
- with `gatewaySignIn.enabled`: Keycloak, for the realm's keys;
- with `NOVA_ALLOW_INTERNET`: public addresses on ports 443 and 80, for the pages agents read.

Rules apply to a whole pod: Nova's container can reach what SearXNG's can. What an agent may read is held by Nova itself (the
`internet` settings), not by the network. SearXNG needs no way in, so add no rule and no Service for port 8888. In
a cluster that reaches the web only through a proxy, name it in `search.env` (`HTTPS_PROXY`, and `NO_PROXY: 127.0.0.1`) for the
search engines and in `hub.env` for Nova itself, and allow the proxy instead:

```yaml
hub:
  env:
    HTTPS_PROXY: "http://proxy.example.org:3128"
    # every call Nova makes follows these, so name what is in the cluster and any other host to reach directly
    NO_PROXY: "127.0.0.1,localhost,.svc,.cluster.local,keycloak.example.org"
```

It is an HTTP proxy that takes `CONNECT`. Nova still looks each name up itself, so the pod needs DNS that answers for outside names
([Through a web proxy](../../../docs/customizing.md#through-a-web-proxy)).
