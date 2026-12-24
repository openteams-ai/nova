# Nova's Helm chart

Nova in one pod, its MongoDB (a one-node replica set) on a persistent volume, and Nova's state and the track's anchors on
volumes of their own. `values.yaml` says what each setting does. On Nebari, see `deploy/nebari/nova.nebari-config.yaml`.

```sh
kubectl create secret generic nova-secret --from-literal=NOVA_SECRET="$(openssl rand -hex 32)"
helm install my deploy/helm/nova --set image.repository=<registry>/nova --set image.tag=<tag>
```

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
- with `NOVA_ALLOW_INTERNET`: public addresses on ports 443 and 80, for the pages agents read.

Rules apply to a whole pod: Nova's container can reach what SearXNG's can. What an agent may read is held by Nova itself (the
`internet` settings), not by the network. SearXNG needs no way in, so add no rule and no Service for port 8888. In
a cluster that reaches the web only through a proxy, name it in `search.env` (`HTTPS_PROXY`, and `NO_PROXY: 127.0.0.1`) and
allow the proxy instead.
