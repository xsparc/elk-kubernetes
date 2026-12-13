# Ingestion lab evidence

Baseline `998f391d2994e04cbd7a4471954061bae6736078` has only a README. No open
PR, issue, workflow, test, formatter or type-checker configuration existed.
The selected vertical slice is real event ingestion and exploration in a
disposable local Kubernetes cluster. No existing cluster was contacted.

Local commands passed:

- `python -m unittest discover -s tests -v`: five host contract tests.
- `python -m compileall -q scripts tests`: passed.
- `ruff check scripts tests` and `ruff format --check scripts tests`: passed.
- `kubectl kustomize .`: passed with kubectl 1.37.0 / Kustomize 5.8.1; renders
  the namespace, hashed ConfigMap, three Deployments and three ClusterIP Services.
- `git diff --check`, public documentation and scope review: passed.

The exact Elastic 9.6.0 image digests were resolved from the publisher's
registry; kind 0.33.0, its node image and kubectl 1.37.0 use published digest or
checksum pins. No dependency or image safety certification is implied.

The local Docker daemon is stopped, so local static checks do not qualify the
running services. The draft PR's CI creates a fresh kind cluster, validates
manifests against its API, starts all three services and runs
`python3 scripts/smoke.py --context kind-elk-lab-ci`. It checks actual HTTP,
Logstash normalization, Elasticsearch fields/identity/rejections and Kibana's
saved data-view API, then deletes only its disposable test cluster. Hosted
results are recorded on the PR. Visual browser interaction is not part of the
automated claim.

There was no native OpenSteward registry or checker. The structured direction
brief and this evidence document record the governance review; the installed
plugin's own registry is not claimed to certify this repository.

Remaining product gates are authentication/TLS, durable storage/queues, backup,
resource characterization and upgrade/operator design. Those are deliberately
separate from a synthetic-data local lab. The owner must choose a source
license before a licensed distribution is claimed.

The correction exercise uses a fresh template and six invalid requests.
The smoke test checks the redacted category vocabulary, confirms that an
invalid level created no accepted document and resends the corrected event
twice under its original ID. Success requires one matching indexed document.
The host test separately rejects leaked fields and inconsistent categories.
