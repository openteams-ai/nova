# Nova on a local Tapas, with data on the laptop

This is the laptop's setup for showing Nova: a **local copy of powershift** (Tapas at powershift's commit, in Docker),
and **Mongo and storage on the laptop's own disk**, outside the cluster. The laptop's data services stand in for what
the AWS build-out will provide later (below), so moving there changes URLs and keys, and nothing in Nova.

**The laptop holds invented data only,** loaded from a seed saved from a prepared, invented organization (README, "Showing Nova"). Never OpenTeams' real work: the
passwords are made-up files on a laptop, there is one member per replica set, and nothing is replicated or backed up
off the machine.

What each setting means, how people sign in, the prefix and the self-check's lines: `docs/tapas.md`.

Plan: `docs/plans/nova-in-tapas.md`, Phase 4I (the twin), 4A (the three Mongo users), 4C (the app's settings), 4E
(backups), 4F (moving an app by digest).

## What runs

| What | Where | Port |
|---|---|---|
| Tapas UI and the apps (`nova`, `nova-staging`) | `http://javo.localhost:8090`, apps on `http://apps.localhost:8090/u/<owner>/<app>/` | 8090 |
| The twin's Keycloak (the only sign-in) | `http://keycloak.localhost:8091/auth` | 8091 |
| The twin's Kubernetes API | `127.0.0.1` | 16090 |
| The local image registry (every Tapas checkout shares it; Nova's image goes only here) | `localhost:5001` | 5001 |
| Laptop Mongo, container `nova-laptop-mongo` | `127.0.0.1` for the laptop's CLI | 27200 |
| Laptop S3, container `nova-laptop-s3` | `127.0.0.1` for the laptop's CLI | 27201 |

Never port 8080, 9980 or 11434: other services use them.

Tools the twin needs on the laptop (installed once, for the user only): `helm` 4.3.1 and `kubectl` in `~/.local/bin`,
and Docker's `buildx` plugin in `~/.docker/cli-plugins`. Tapas's source is a second worktree of its checkout,
`~/source/tapas-twin`, at commit `00de5b8b` (the commit powershift runs). Its tracked files are never
changed; only the `.dev/` folder its own scripts make appears there.

## Bring it up

```sh
# 1. the laptop's data (Mongo, S3; makes the users and the env files; joins the twin when it runs)
scripts/laptop-data.sh up

# 2. the twin (first time: builds Tapas's image, about 5 minutes)
cd ~/source/tapas-twin
JAVO_KEYCLOAK=1 JAVO_HTTP_PORT=8090 JAVO_KEYCLOAK_PORT=8091 make up
cd -

# 3. powershift's settings over the twin, the data network, the test accounts (run after every `make up`)
scripts/tapas-twin.sh

# 4. the apps (builds Nova's image from this working tree, pushes it to localhost:5001, makes the apps by digest)
scripts/tapas-local.sh up all            # or: up staging | up nova [--owner alice]
scripts/tapas-local.sh status
scripts/tapas-local.sh logs nova

# 5. Tapas's chat reaching Nova over MCP (docs/tapas.md, "Nova over MCP from Tapas"): first, in Nova, two policy
#    owners switch on the servers the chat may reach for the members who may connect and the client nova-connector
#    (Settings, Connections); alice must be a member of Nova. Then:
scripts/tapas-local.sh connect           # registers the connector (as alice), connects her account, sets tool modes
```

Every script is safe to run again. Keycloak's realm is in memory, so after a restart of its pod `scripts/tapas-twin.sh`
makes the `nova-connector` client again, with the same secret (`~/.config/nova/twin/nova-connector.secret`); the
connections people made are then refused by Keycloak until they connect again (`connect --reconnect`).

## Bring it down

```sh
scripts/tapas-local.sh delete nova-staging      # an app
cd ~/source/tapas-twin && make down   # the whole twin: its apps, Keycloak and database go
scripts/laptop-data.sh down                      # stops Mongo and S3; the data stays
```

`make down` removes the twin and its volumes, not the laptop's data (in `~/.local/share/nova/laptop`, on the
laptop's disk, never `/tmp` or a tmpfs). The data containers keep their fixed addresses on their own Docker network, so
after the next `make up` and `scripts/tapas-twin.sh` the apps (made again by `tapas-local.sh up`) find their database
as it was. The `nova` app's data, loaded once, is still there.

## The two apps

| | `nova-staging` | `nova` |
|---|---|---|
| Data | mongod inside its pod, emptied at each start (`NOVA_DATABASE` is not set) | the laptop's Mongo and S3, kept |
| Organization | empty (the overlay's definitions, no people), set up at each start | the same; `nova init --if-new` sets it up once, and it lasts |
| Secrets (Tapas secrets, set by the script) | `NOVA_SECRET` (from `NOVA_STAGING_SECRET`) | `NOVA_SECRET`, `NOVA_DATABASE`, `NOVA_ANCHORS`, `NOVA_BACKUP_DATABASE`, `NOVA_BACKUP_S3_KEY_ID`, `NOVA_BACKUP_S3_SECRET` |

Both: `NOVA_AUTH=tapas`, `NOVA_PUBLIC_URL` (the app's address, checked against Tapas's `status.url`),
`NOVA_OVERLAY=openteams`, port 8200, size medium, idle stop Off, no API access. Shared with `alice` and `bob` (people
the twin knows), never `carol`. `NOVA_TAPAS_OWNER` is set with `--owner <username or Tapas name>` for both apps: that person's first visit makes them the owner, and everyone else asks to be admitted into groups. Both apps set `NOVA_SHARED_ORIGIN_OK=1`: they run in path mode.

On powershift a person enters secrets and sets sharing in the browser; the script does both here only because every
value is local and made up. The Tapas secrets are named like the variables.

## Test accounts

In the twin's Keycloak: `nova-service` (owns the apps, as on powershift), `alice`, `bob` (the testers), and `carol`
(the apps are not shared with her). Their passwords are generated into files of mode 0600 under
`~/.config/nova/twin/` (`<name>.password`) and never printed. Each account has a fixed id, so Tapas gives the same
person the same name after the twin is rebuilt (`nova-service-04c21ca5`, for one). The twin's Keycloak keeps its realm
in memory: after its pod restarts, `scripts/tapas-twin.sh` makes the accounts again.

**The API token** (`nova-service.token`, same folder, 0600, one day) comes from a password sign-in, as Tapas's own
end-to-end tests do: the gateway sends the script to Keycloak, the login form is filled in, the session cookie that
follows makes a read-write token with `POST /api/tokens`, and the token is kept in the file. It is made again when it
expires. Sharing takes people's Tapas names (`alice-a04b3dfd`), which Tapas knows after the person's first sign-in; the
script signs in as `alice` and `bob` to read them.

## Where the data and the keys live

| What | Where |
|---|---|
| Mongo's files (replica set `rs0`, keyfile, auth on) | `~/.local/share/nova/laptop/mongo` |
| The S3 bucket `nova-backups` | `~/.local/share/nova/laptop/s3/nova-backups` |
| Mongo's keyfile and the passwords for `root`, `nova`, `nova_anchors`, `nova_backup` | `~/.config/nova/laptop/*.secret`, `mongo.keyfile` (0600 or 0400) |
| The S3 key pair | `~/.config/nova/laptop/s3-key-id.secret`, `s3-secret.secret` |
| **The pod's env file** (what the apps get) | `~/.config/nova/laptop/pod.env` (0600) |
| **The laptop CLI's env file** | `~/.config/nova/laptop/cli.env` (0600) |
| The twin's test accounts and token, the apps' `NOVA_SECRET`s | `~/.config/nova/twin/` (0600) |
| Tapas's own dev passwords (Keycloak admin, alice, bob) | `~/source/tapas-twin/.dev/` |

Nothing secret is committed or printed. The env files are `KEY=VALUE` lines, not shell syntax (the URLs hold `&`):
read them, as `scripts/laptop-nova.sh` does, never `source` them.

### The variables (what Nova reads, and what the AWS build-out must also set)

| Variable | Laptop value (pod's view) | Notes |
|---|---|---|
| `NOVA_DATABASE` | `mongodb://nova:…@172.29.77.10:27017/nova?authSource=admin&replicaSet=rs0&directConnection=true` | `readWrite` on `nova` |
| `NOVA_ANCHORS` | `mongodb://nova_anchors:…@172.29.77.10:27017/nova_anchors?…` | only `find` and `insert` on `nova_anchors.anchors` (a custom role); the collection is made by root |
| `NOVA_BACKUP_DATABASE` | `mongodb://nova_backup:…@172.29.77.10:27017/nova?…` | the built-in `backup` role |
| `NOVA_BACKUP_S3_ENDPOINT` | `http://172.29.77.11:9000` | empty on AWS (the bucket's own regional endpoint) |
| `NOVA_BACKUP_S3_BUCKET` | `nova-backups` | |
| `NOVA_BACKUP_S3_REGION` | `us-east-2` | |
| `NOVA_BACKUP_S3_PATH_STYLE` | `1` | the laptop's server needs path-style addresses; unset on AWS |
| `NOVA_BACKUP_S3_KEY_ID`, `NOVA_BACKUP_S3_SECRET` | the key pair | the plan's names (Phase 4D) |

The CLI's env file has the same names with `127.0.0.1:27200` and `127.0.0.1:27201`, plus
`NOVA_LAPTOP_MONGO_ROOT` (the root user's URL, used only by `laptop-nova.sh --root`, never by an app). The plan's
table of secrets calls the three Mongo URLs `NOVA_MONGO_URL`, `NOVA_ANCHORS_URL` and `NOVA_BACKUP_MONGO_URL`; this
setup uses the names above (`NOVA_DATABASE`, `NOVA_ANCHORS`, `NOVA_BACKUP_DATABASE`), which Nova's CLI already reads
for the first. The S3 names are proposals; Phase 4E's code should read them.

## How state goes into the laptop Nova

The laptop's Nova CLI runs on the laptop against `127.0.0.1:27200`, the same database the `nova` app uses.
`scripts/laptop-nova.sh` loads `cli.env`, sets `NOVA_SECRET` to the app's secret (so what it writes verifies in the app)
and runs `python -m nova.cli`:

```sh
# set the organization up, empty (the app does this at its first start; by hand it is the same call)
scripts/laptop-nova.sh init --overlay openteams --if-new

# a backup into a new directory, and a restore from it (stop the app first; restart it after)
scripts/laptop-nova.sh backup ~/.local/share/nova/laptop/backups/2026-12-09
scripts/laptop-nova.sh --root restore ~/.local/share/nova/laptop/backups/2026-12-09 --force
scripts/laptop-nova.sh track restored --as <a policy owner> --note "restored from 2026-12-09"
scripts/laptop-nova.sh verify
```

`init`, `backup` and `restore` are `nova init [--overlay O] [--owner NAME] [--force] [--if-new]`, `nova backup <dest>` and
`nova restore <src> [--force]` (`nova/cli.py`). Restore needs a user that may create collections and indexes, so it runs
as `--root`. After Phase 3B (anchors in Mongo), `NOVA_ANCHORS` is the `mongodb://` URL above, and `backup` copies the
anchors from it. `scripts/laptop-nova.sh --backup-user backup <dest>` runs it as the backup user (read-only: it makes no index and no event), and
it succeeded against the loaded data (checked 2026-12-09). The web UI of the `nova` app is the other way in: sign in through Tapas, ask to be admitted
as a person.

**Load a folder of documents.** `scripts/laptop-dms-load.py` files every file under a folder as an approved,
in-force controlled document (the `dms` module must be installed, and two people hold `document-author` and
`document-controller`). It holds no data and takes the folder as an argument; it works on any organization, and the keeper and the approver must be allowed to write (it says so when they are not):

```sh
scripts/laptop-nova.sh --run scripts/laptop-dms-load.py <folder> --keeper <person> --approver <other person> [--dry-run]
```

The owner files each document and sends it for review; the approver signs it through the `dms-document` workflow. The
folders become document folders in one document space (the documents sit in them). A file whose SHA-256 is already on a document is
skipped, so it is safe to run again. At the end it warms the sources index. Keep the folder out of the repository: it
is the owner's material.

**A fresh organization, the old one kept.** Name a new database; the app's next start sets an empty organization up there, and the earlier one
stays as it was:

```sh
scripts/laptop-data.sh db nova_1209               # the database from now on; its anchors in nova_1209_anchors
scripts/tapas-local.sh up nova --replace-secrets  # the app moves to it; its start runs `nova init --if-new`
```

`db` with no name says which database is in use. The users keep their rights on every database named before, so
`db nova` (or any earlier name) then `up nova --replace-secrets` goes back. The laptop's CLI
(`scripts/laptop-nova.sh`) follows the same name.

**Reset.** The laptop holds test data only, so a reset drops it:

```sh
scripts/laptop-data.sh reset-db --yes         # drops the database in use and its anchors; users and the replica set stay
scripts/tapas-local.sh restart nova           # its start runs `nova init --if-new`: a new, empty organization
```

It drops those two databases only, by name, as root, and asks for `--yes`. The anchors go too, because a new track
needs new anchors; this is the only time anything may drop them.

## How the twin's pods reach the data

- **The way:** a Docker network of its own, `nova-laptop` (`172.29.77.0/24`), which the data containers join at fixed
  addresses: Mongo `172.29.77.10`, S3 `172.29.77.11`. `scripts/tapas-twin.sh` joins the twin's k3s container to it too
  (`172.29.77.2`). The addresses survive a restart of any of the three containers, and `make down` then `make up` (the
  network belongs to the data, not to the twin; `tapas-twin.sh` joins the new k3s container again). Pods never use a
  name: k3s's CoreDNS does not forward to Docker's DNS.
- **The policy:** Tapas denies every private range to apps. `networkPolicy.egress.allowClusterCIDRs` is set to exactly
  `172.29.77.10/32` and `172.29.77.11/32`, never a range, as the AWS build-out will list its own addresses.
- **Who can use it:** `allowClusterCIDRs` opens those ports to **every app on the twin**, not only Nova's. What keeps
  other apps out is Mongo's and S3's passwords, as it would with Atlas. Mongo refuses a connection without credentials,
  and the anchors user can only append.

**The proof** (a throwaway app, `scripts/tapas-local.sh probe`, made as `nova-service` from `scripts/tapas-probe`; it
logs what it reaches every 20 seconds and prints no value):

| | Log line |
|---|---|
| allowed | `mongo-unauthenticated: refused (13)`, `mongo-app-user: transaction ok`, `mongo-anchors: find ok, delete and update refused`, `s3: put, get and delete ok` |
| allow removed (`NOVA_TWIN_NO_DATA_ALLOW=1 scripts/tapas-twin.sh`) | all four `unreachable (...)`: the policy is enforced |
| allow back (`scripts/tapas-twin.sh`) | the four lines above again |

## What the laptop stands in for, in AWS

Nova itself runs on powershift. The owner builds the data side in AWS; the laptop's pieces map like this.

| Laptop piece | The AWS build-out provides | What changes in Nova |
|---|---|---|
| `nova-laptop-mongo`: `mongo:7.0`, replica set `rs0`, one member, auth on, keyfile | A **dedicated MongoDB Atlas cluster** (M10 or larger, `us-east-2`): a real replica set, with transactions and GridFS (not DocumentDB or Cosmos DB). Atlas allows **no public access** (an empty IP access list). | only `NOVA_DATABASE`: Atlas's private-endpoint connection string. `mongodb+srv://` works, since pymongo brings dnspython. Drop `directConnection=true` (it does not go with `+srv`) |
| the users `nova`, `nova_anchors`, `nova_backup` (made by `laptop-mongo-users.py`) | The same three as **Atlas database users**: `readWrite` on `nova`; a **custom role** with only `find` and `insert` on `nova_anchors.anchors` (the collection made by an admin user first); the built-in `backup` role. Atlas's own continuous backups run beside Nova's. | `NOVA_DATABASE`, `NOVA_ANCHORS`, `NOVA_BACKUP_DATABASE` (Tapas secrets) |
| the root user | An Atlas admin user, for the owner's own restores and admin (never an app's) | none |
| the Docker network `nova-laptop` and the two fixed addresses | An **AWS PrivateLink interface endpoint** to Atlas, in powershift's subnet. Its **private addresses, each as a /32, go in powershift's `networkPolicy.egress.allowClusterCIDRs`**, exactly as the twin lists the laptop's two (an ask of powershift's admins). The endpoint's security group admits Atlas's ports **from the cluster's subnet only**. There is no route from the internet. | none: the URL names the endpoint |
| `nova-laptop-s3`: `rclone serve s3`, bucket `nova-backups`, one key pair | **Persistent storage in AWS: an S3 bucket** (`nova-backups`, `us-east-2`) and an IAM key restricted to that bucket. S3's addresses are public, so powershift's default egress reaches it with no `allowClusterCIDRs` entry (unless powershift limits egress with `allowCIDRs`, or the owner adds an S3 gateway endpoint). | `NOVA_BACKUP_S3_ENDPOINT` empty, `NOVA_BACKUP_S3_PATH_STYLE` unset, `NOVA_BACKUP_S3_KEY_ID` and `NOVA_BACKUP_S3_SECRET` the IAM key |
| `pod.env` | The same variable names as **Tapas secrets** entered in the browser by a holder of the owner account (Phase 4D) | none |
| the twin's `allowClusterCIDRs` for the apps | The same field in powershift's Helm values, with the endpoint's addresses. It opens those addresses to every app on powershift, so the database users' passwords are what keep others out | none |
| `nova backup` from the laptop's CLI | `nova backup` inside the app on a schedule, to `/scratch`, and rclone sends it to the bucket (Phase 4E) | none |

Atlas's own failure test and the private endpoint's address list are Phase 8's production checks. The laptop proves
the same shape: a private address in the allow list, passwords that matter, a policy that is shown to bite.

## S3: why rclone

The bucket's server is `rclone serve s3` in the official `rclone/rclone` image (1.69.1): rclone is already Nova's backup
tool (Phase 4E), so the laptop exercises the same client against a server of the same family. Its folder `s3/nova-backups`
is the bucket; the key pair is given by `RCLONE_AUTH_KEY` from a temporary env file. MinIO was not needed.

## Found while building it

- **A new app's first start must be private.** A shared app's home is read-only, and Tapas then cannot make
  `~/.cache` in a home that has no such folder yet: the pod fails with `read-only file system` at `/home/user/.cache`.
  `tapas-local.sh` starts each app private, waits for `Running`, and then shares it (which restarts it). The same may
  happen on powershift for a person whose home has never run an app; the plan's Phase 9 notes can carry it.
- **The twin's Keycloak forgets accounts when its pod restarts** (it keeps its realm in memory). `scripts/tapas-twin.sh`
  makes them again, with the same ids.
- **Proved on the laptop:** the apps' `NOVA_*` secrets, the allow list, a restart of the k3s container and of both data
  containers, and `make down` then `make up` of the twin with a marker row in Mongo that was still there after.

## What can differ from powershift

The twin's own differences are listed in Phase 4I (hosts and TLS, the cluster, sign-in, the outside network). Here
also: Tapas puts all of this twin's apps in one namespace (`javo-apps`); the data containers are reached through a
second network interface on the k3s container, where on AWS they are reached through a VPC; and the keyfile, the
passwords and the single member are for a laptop.

**A second policy owner.** The first owner is in every group a person may be in, the director group among them, and may approve alone: ask for the director group for another person on their page, then use "Approve alone, as the organization's owner" with a reason. `scripts/laptop-nova.sh owners recover --grant <member>` stays as the server holder's way when the owner is gone.
