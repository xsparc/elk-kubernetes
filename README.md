# ELK Kubernetes ingestion lab

Run a complete disposable Logstash → Elasticsearch → Kibana learning environment
on a **new local kind cluster**. Send a JSON event to Logstash, find its normalized
document in Elasticsearch, and explore the saved data view in Kibana. Invalid
events produce redacted rejection records instead of polluting the event index.

This lab deliberately disables Elastic authentication/TLS and uses ephemeral
storage. Use only synthetic data in an isolated local cluster. Services are
ClusterIP; access is through localhost port forwarding. It is not a production
or shared-cluster configuration. Container downloads follow Elastic's licensing
terms; the repository does not grant a license to those images.

## Start the lab

Prerequisites: Docker with at least 6 GiB available memory and 10 GiB free disk,
kind 0.33.0, kubectl 1.37.0, and Python 3.11+. Images pin Elastic 9.6.0 by digest.
Do not use an existing cluster or ambient kubectl context.

```sh
kind create cluster --name elk-lab --config kind.yaml --wait 120s \
  --image kindest/node:v1.37.0@sha256:a1ed56cfb0e7b93589bdf97c8cd566405a265939e3620fc4f5de89adff580ae5
kubectl --context kind-elk-lab create namespace elk-lab
kubectl --context kind-elk-lab apply --dry-run=server -k .
kubectl --context kind-elk-lab apply -k .
python3 scripts/smoke.py --context kind-elk-lab
```

The smoke run waits for all three deployments, posts and queries real events,
checks duplicate identity, malformed/schema-invalid/oversized inputs, verifies
redacted rejection records, and creates the `ELK lab events` Kibana data view.
It uses local ports 18080, 19200 and 15601, then closes its port forwards. A test
failure is not evidence of successful ingestion; inspect the failing stage.

To explore the saved data view, keep this command running:

```sh
kubectl --context kind-elk-lab -n elk-lab port-forward --address=127.0.0.1 service/kibana 5601:5601
```

Open `http://127.0.0.1:5601`, select **Discover**, then **ELK lab events**. Use the
last 15 minutes time range. The test inserts a UTF-8 checkout event.

## Send your own synthetic event

In a separate terminal:

```sh
kubectl --context kind-elk-lab -n elk-lab port-forward --address=127.0.0.1 service/logstash 8080:8080
```

```sh
curl --fail -H 'Content-Type: application/json' --data-binary @examples/event.json http://127.0.0.1:8080/
```

An event has four required fields:

| Field | Accepted value |
| --- | --- |
| `event_id` | 1–64 ASCII letters, digits, underscores or hyphens |
| `service` | String, 1–64 characters |
| `level` | `info`, `warn` or `error` |
| `message` | String, 1–2048 characters |

Requests are bounded to 64 KiB. HTTP 202 acknowledges receipt into Logstash,
**not** successful indexing. Queue pressure can return 429; retry with backoff
and the same event ID. IDs select the Elasticsearch document: identical retries
do not create duplicates; changed content with the same ID replaces the prior
document. This is not an exactly-once or durable queue guarantee. Array payloads
follow the JSON codec's per-element event behavior; prefer one object per request.

Successful events go to `elk-lab-events`, with `service` normalized to
`service.name`, a server ingestion timestamp and a strict explicit mapping.
Unknown payload fields are omitted. Malformed JSON and invalid schemas go to
`elk-lab-rejected`, containing timestamp/version, `error.code`
(`invalid_json` or `invalid_event`) and a fixed `error.field` category. Rejected raw bodies and HTTP headers are
not stored in that index. Logstash itself can log parse errors; keep inputs
synthetic and do not send credentials.

## Confirm what was indexed

After sending the sample, forward Elasticsearch in a separate terminal with
`kubectl --context kind-elk-lab -n elk-lab port-forward --address=127.0.0.1 service/elasticsearch 19200:9200`.
Run `python scripts/confirm.py examples/event.json`. Exit 0 means the current
document matches all four normalized fields. Exit 1 means absent or changed,
including a later replacement. Retry after ingestion catches up. Exit 2
means the input or lookup failed. The read-only check sends only the event
ID and prints no log body. Matching a prior identical event cannot prove
delivery of the latest attempt.

## Correcting a rejected event

Use a fresh disposable cluster with the updated strict index template.
Existing strict rejection indexes do not gain new mappings automatically.
In Kibana Dev Tools, run `GET elk-lab-rejected/_search` and inspect
`error.field`. The pipeline reports the first failure in parsing, object
shape, event ID, service, message or level order. The category comes from
a fixed list. It never copies a submitted key or value.

For example, correct `fatal` to `error` in the sender's synthetic event,
resend using the same valid ID and search `elk-lab-events` for that ID.
HTTP 202 only acknowledges intake. Repeated corrected deliveries replace
one document. The rejection stays redacted, so the sender must retain the
original. Categories are aggregate clues and cannot identify individual
requests in a shared lab.

## Find the most frequent rejected fields

After sending invalid samples, forward Elasticsearch on loopback in another terminal.

```sh
kubectl --context kind-elk-lab -n elk-lab port-forward --address=127.0.0.1 service/elasticsearch 19200:9200
python scripts/rejections.py --minutes 60
```

The report ranks rejection attempts by their first invalid field. Retries count
separately. It queries only the rejection index and requests no documents.
Choose 1–1440 minutes (default 15). An empty window prints the heading alone.
A missing index, incomplete aggregation or unfamiliar category exits 2.

The stack smoke test checks the real aggregation after six synthetic
rejections, including two invalid event identifiers.

## Verification and teardown

```sh
python3 -m unittest discover -s tests -v
python3 -m compileall -q scripts tests
kubectl kustomize .
```

CI performs those host checks, Kubernetes server-side validation and the real
end-to-end smoke run in a newly created kind cluster. It removes that test
cluster afterward. A stopped local Docker daemon prevents integration checks;
static manifest checks alone do not prove runtime compatibility.

To discard **this lab's data and cluster** when finished:

```sh
kind delete cluster --name elk-lab
```

There are no persistent volumes, backups, high availability, ingress, external
load balancer or release/deployment automation for other clusters. Kubernetes
pods share the lab network; ClusterIP is not an authentication boundary. A
production direction requires a separate operator, TLS/authentication, storage,
resource and upgrade design.

The editable Logstash files are under `config/`; Kustomize generates a hashed
ConfigMap and updates pod references. No generated config copy is maintained.
The [delivery evidence](docs/governance/validation.md) records the tested scope.

Implementation references: [Elastic container settings](https://www.elastic.co/docs/deploy-manage/deploy/self-managed/install-elasticsearch-docker-configure),
[HTTP input semantics](https://www.elastic.co/docs/reference/logstash/plugins/plugins-inputs-http),
[index output](https://www.elastic.co/docs/reference/logstash/plugins/plugins-outputs-elasticsearch),
and [Kibana data views](https://www.elastic.co/docs/api/kibana/operation/operation-createdataviewdefaultw).

## Investigate service errors

After ingesting events, forward Elasticsearch to loopback in a separate terminal.

```sh
kubectl --context kind-elk-lab -n elk-lab port-forward --address=127.0.0.1 service/elasticsearch 19200:9200
python scripts/service_errors.py --minutes 15
```

The report groups accepted documents by service over the last 1–1440 minutes
of ingestion time. It shows event counts, error counts and percentages, ordered
by descending errors then service name. A retry with the same ID counts once.
Warnings stay in the denominator. Rejected records and message contents are
excluded. An empty window returns an empty list. An absent index, partial search,
or more than 100 services returns exit 2 instead of a misleading ranking.
The smoke test sends three events for a fresh service and checks the real
Elasticsearch aggregation returns two errors and 66.67 percent.

## Reconcile a delivery batch

With the Elasticsearch port forward active, run
`python scripts/confirm.py --batch events.json` against a JSON array of
1–16 synthetic events with distinct IDs, at most 64 KiB in total. The
single read-only multi-get sends only IDs to the loopback endpoint. It
compares each indexed source against the expected fields locally. Exit 0
means every event matches, 1 means missing or different and 2 means invalid
input or an incomplete lookup. Retry after ingestion settles. This observes
current documents and cannot establish delivery order or an atomic snapshot.
