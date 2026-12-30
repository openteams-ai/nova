# Getting started

This takes a fresh clone to a running, empty organization with its agents ready to work. It needs Python 3.12 or later, Docker for
the database (or a MongoDB 7 replica set of your own), and [Ollama](https://ollama.com) with `qwen3.5:4b` pulled for
the agents to answer with (`ollama pull qwen3.5:4b`; step 3 says how to do without). It sees pictures too: an agent
that reads photos uses it, and scanned PDFs are read with `glm-ocr` (`ollama pull glm-ocr`) reading the pages.

## 1. Get the code

```sh
git clone https://github.com/openteams-ai/nova.git
cd nova
python3 -m venv .venv
. .venv/bin/activate
pip install -e .            # Nova is the standard library, pymongo, pypdf and mypy
```

That puts the `nova` command on your path. `python -m nova.cli` is the same command.

## 2. Start MongoDB

Nova keeps everything in MongoDB, and writes in transactions, so the server must be a replica set. One node will
do:

```sh
docker run -d --name nova-mongo -p 127.0.0.1:27017:27017 mongo:7.0 --replSet rs0 --bind_ip_all
docker exec nova-mongo mongosh --quiet --eval \
  'rs.initiate({_id: "rs0", members: [{_id: 0, host: "localhost:27017"}]})'
```

If the second command says the connection was refused, the server is still starting: run it again.

Nova looks for `mongodb://127.0.0.1:27017/?replicaSet=rs0&directConnection=true` by default. To use another
server, set `NOVA_DATABASE` to its URI. The database is named `nova` unless the URI names one or
`NOVA_DATABASE_NAME` does.

## 3. Set up an organization

```sh
nova init --name "Northside Station" --timezone America/Halifax --owner "Your Name"   # nothing in it yet; you are its first owner
# or from an overlay, by example name (from overlays/) or by path: nova init --overlay openteams --owner "Your Name"
nova verify                 # check the track: its hash chain, seals and signatures
```

With a name and a time zone, `init` starts an organization that holds Setup, you, and nothing else: you add modules, people and
spaces from its own pages. With an overlay, the overlay's groups, agents, workflows, types and skills are in force from the start, and
there are no records and no people but you. (Behind Tapas, `NOVA_TAPAS_OWNER` names the first owner instead of `--owner`: their first visit makes them
the owner. See [Nova as a Tapas app](tapas.md).) `init` prints what it set up (members and workflows). Each agent is given Nova's default model, a local model
through Ollama (`ollama/qwen3.5:4b`), written into its profile. If Ollama is not running, the agents pass their
work to people, saying the model could not be reached. To try Nova with no model at all, set
`NOVA_DEFAULT_MODEL=standin` before `init`: the agents then answer with **stand-ins**, fixed, deterministic
answers that ship with the modules and the overlay. `verify` should end with "chain, seals and signatures intact".

Nova also writes a `state/` directory beside you. It holds the key that signs the track (`state/.secret`) and
the track's anchors. It is gitignored; do not commit it.

## 4. Open it

```sh
nova serve --dev --agents   # http://127.0.0.1:8200/
```

`--dev` lets you sign in as any member without a passphrase, and only listens on this machine. Signing still asks for
the signer's passphrase, as it does in use: someone who has set none (under Your passphrase) leaves it empty (the box says it is optional in dev mode), and
someone who has set one gives it (then it is required, starred). `--agents` runs the
agents in the same process, so they take new work as it appears.

Sign in as the owner you named. An organization started from nothing shows Setup alone, and Setup's page says what to do next:

1. **Add a module** (`tasks`, then `dms`, then `sbir`, say). Its page says what it brings. Say that you have reviewed it, then install it: while nobody else
   is there, you do that alone, as the organization's owner, with a reason. The module makes its groups and puts you in those for people.
2. **Add people** and put them into groups, on **Team**. (Behind Tapas, or a cluster's gateway, people are not added: they are members from their
   first visit, with the groups their sign-in gives.)
3. **Make a first space**, once a module has brought one.

Agents are added on **Team** as well, and each gets its group and its skills on its own page. Somebody other than whoever adds an agent answers for it. What
an agent may read outside is approved under **Where data goes** in the organization settings, in the menu under your name. What the SBIR module's agents need is in [SBIR topics](sbir.md).

Load the documents and templates the work needs into the spaces (**Documents**), then start work with **Start work** or from a workflow's
page.

Things to try:

1. Open **Workflows** and pick one. Its page says, in words and as a diagram, how the work moves.
2. Open **Team** and pick an agent. It has a sponsor (one of the people in the group **Agent sponsors**), groups, skills, a risk limit and a kill switch.
3. Start a piece of work, open it, and read its History: every step and who did it, person or agent.
4. Open **Track**. Every event names the event that caused it.
5. Open **Edit workflow**, change something and save. Saving is a proposal: a change takes two policy owners, or the
   organization's owner alone, with a reason, which the track marks.

To see Nova with data already in it, load a saved organization: see "Showing Nova" in the [README](../README.md#showing-nova).

## 5. Set up another organization

The same core runs other kinds of organization. Each is an overlay on the base organization that requires the modules it runs
(the dms module and so on); [Customizing Nova](customizing.md) explains the layers. Each Nova install has its own database and its own state directory, so give a
second one both:

```sh
# an organisation whose work is SBIR opportunities: openteams is an overlay on the base organization that runs the
# sbir module (a month's batch of topics, an analyst agent that drafts, a submission for each topic picked, the agencies they come from)
NOVA_DATABASE_NAME=projects nova --state state-projects init --overlay openteams --owner "Your Name"
```

Serve one by passing the same two settings to `serve`:

```sh
NOVA_DATABASE_NAME=projects nova --state state-projects serve --dev --agents --port 8201
```

`init --force` replaces the Nova install in the database it is pointed at. It **drops that database**. `--state` does not
choose the database; `NOVA_DATABASE` and `NOVA_DATABASE_NAME` do. The anchors of the track it drops are
set aside in the state folder (`track.anchors.replaced-<time>`, kept, never deleted; anchors kept in a database get a marker
instead, and that database is never dropped), and the new install's start afresh.
Anchors that name nothing that database held (another database's, or one lost or replaced before) stay in force,
`init` warns, and the new install's Track page says the track does not verify until the file is moved aside.

## 6. Change an agent's model

An agent's profile names its model as `<backend>/<model>`:

| Model | What answers |
|---|---|
| `ollama/<model>` | a local model through Ollama (`OLLAMA_URL`, default `http://localhost:11434`). A new agent is given `NOVA_DEFAULT_MODEL`, else `ollama/qwen3.5:4b`. Every call asks Ollama for a 32k-token window (`OLLAMA_NUM_CTX`), and asks it to refuse a prompt the window does not hold rather than cut it: that work goes to a person. Nova sets no temperature or other sampling, so each model answers with the settings it ships with: greedy decoding (temperature 0) makes a model that thinks repeat itself. A model thinks before it answers only with `OLLAMA_THINK=1`; its thinking is shown as it comes, folded under the agent's work in the record's History, and a call whose thinking goes round in a loop is stopped |
| `standin` | the fixed answers a module or overlay ships, with no model |
| `litellm/<model>` | a model behind your LiteLLM proxy (`LITELLM_URL`, `LITELLM_API_KEY`) |
| `anthropic/<model>` | Claude through the Anthropic API (`ANTHROPIC_API_KEY`). It sends data off the premises, so it is refused unless the server sets `NOVA_ALLOW_EXTERNAL_MODELS=1` and the organization has approved it for that agent, by its overlay or by a second policy owner ([overlays.md](overlays.md#models-off-the-premises-modelshosted)). By default it is sent words alone: a file stays on the premises, read here, and Claude is given the values read from it, unless the overlay's entry says `"files": true` for that agent ([overlays.md](overlays.md#models-off-the-premises-modelshosted)) |

On a GPU with 8 GB, Ollama keeps more of a model on the GPU when its context cache is 8-bit: start the Ollama server
with `OLLAMA_KV_CACHE_TYPE=q8_0` (it needs flash attention, which Ollama turns on for the models that support it). With
the Ollama snap: `sudo snap set ollama kv-cache-type=q8_0`, then `sudo snap restart ollama`.

A profile is under change control, like everything else an agent may do. One policy owner proposes the change and
another approves it:

```sh
nova member profile sbir-analyst --model ollama/qwen3.5:4b --as sophie
nova member approve-profile sbir-analyst 2 --as daniel    # 2: the version the first command printed
```

The agent's page under **Team** does the same in the browser. There the model is picked from a list of the models
Nova can reach now: what Ollama has installed, what your LiteLLM proxy serves (when `LITELLM_URL` is set), Claude's
models (when models off the premises are allowed), and `standin`. The model for pictures, and the model that reads
pictures, list only those that can see. A server that does not answer is named under the list.

## 7. Run it for real

Outside `--dev`, people sign in with their member id and a passphrase, and Nova should get its signing key from
the environment (`NOVA_SECRET`), not from `state/.secret`.

`deploy/docker-compose.yml` runs Nova with its MongoDB:

```sh
cp deploy/env.example deploy/.env      # then set NOVA_SECRET in it
docker compose -f deploy/docker-compose.yml run --rm hub init --name "Northside Station" --timezone America/Halifax --owner "Your Name"
docker compose -f deploy/docker-compose.yml up hub
```

`deploy/env.example` also names, commented, what internet access needs: `NOVA_ALLOW_INTERNET`. Set it for every process that ticks the
clock or runs agents (`nova serve`, `nova tick` from cron, `nova agents run`), not only the web server; the compose file's
`hub` and `agents` services both read `deploy/.env`.

To change what is installed once the organization is running (a newer overlay or module, a module or agent an overlay now names), see
"Change what is already installed" in [Customizing Nova](customizing.md): an overlay upgrade adds no member and installs no module.
An update of Nova itself changes neither: the overlay and the modules in force run from the copies the organization keeps, and
a newer version waits until a policy owner reviews it and another upgrades to it.

The first member admin makes their own one-time setup code from the command line (`--as` is themselves), and sets a passphrase with it at
`/setup`:

```sh
docker compose -f deploy/docker-compose.yml run --rm hub member passphrase-link sophie --as sophie
```

After that, they give everyone else a code from that person's page in the team, shown once, and each person sets a passphrase only they
know. A code for somebody who owns policy or manages members does nothing until a second policy owner approves it on the same page. Whoever
gets a code is told at their next sign-in who gave it and when.

The README covers the rest of the stack (Keycloak, OpenFGA, LiteLLM, Collabora, Kubernetes), and backup and
restore.

## 8. Run the tests

```sh
pip install -e '.[dev]'
python -m pytest -q tests/test_web.py   # the unit tests of a file your change touches: they need no server
scripts/test-parallel.sh                # every unit test, on all cores

scripts/test-mongo.sh        # for the integration tests: a one-node replica set in Docker on 127.0.0.1:27118
python -m pytest -q --integration tests/test_web.py   # the file's integration tests too, on that MongoDB
```

The unit tests run on a stand-in for MongoDB in memory. The integration tests need more: a real MongoDB, a browser, Collabora,
docker or helm. Before a merge, `pytest --critical
--integration` runs the files of `tests/critical.txt` and the test files your branch added or changed, as GitHub Actions
(`.github/workflows/tests.yml`) does on every pull request and push to main; every test runs there each night.
`scripts/test-parallel.sh` runs the tests in shards and keeps the hubs it builds in `~/.cache/nova/test-hubs`, so the next run
starts from them; a change to the code, a pack or the test that builds a hub (or a new day) builds that hub again, and
`NOVA_SNAPSHOTS_FRESH=1` builds every hub anew.

## Where next

- [Customizing Nova](customizing.md): make it your own organization, from the settings pages to an overlay and a module of
  your own.
- [Writing workflows](workflows.md): the reference for workflows, blocks, conditions and risk.
- [Overlays and modules](overlays.md): setting up an organization, and the language of record types, workflows and views.
- [The booking portal](portal.md): the public pages for the people an organization serves.
- `AGENTS.md`: ground rules for changing the core, and where each rule lives in the code.
