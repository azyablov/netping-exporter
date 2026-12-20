# netping-exporter

Prometheus exporter for [NetPing](https://www.netping.ru/) monitoring devices.

The exporter polls the device's sensor endpoints (`/io.cgi`, `/thermo.cgi`, `/relhum.cgi`) over
HTTP Basic Auth on a fixed interval and serves the readings as Prometheus gauges:

| Endpoint   | Purpose                                                                      |
| ---------- | ---------------------------------------------------------------------------- |
| `/metrics` | `npe_up` plus one gauge per sensor, named `npe_<sensor>_<unit>`              |
| `/livez`   | Liveness: fails when sensors stop updating for too long                      |
| `/readyz`  | Readiness: `503` until enough sensors (`NPE_STATUS_RATIO_THRESHOLD`) are OK  |

All endpoints listen on port `9090` by default.

## Configuration

Configuration comes from environment variables.

| Variable                           | Default     | Description                                            |
| ---------------------------------- | ----------- | ------------------------------------------------------ |
| `NPE_HOST`                         | `127.0.0.1` | NetPing device address                                 |
| `NPE_PORT`                         | `80`        | NetPing device HTTP port                               |
| `NETPING_USER`                     | `admin`     | Device Basic Auth user                                 |
| `NETPING_PASSWORD`                 | `password`  | Device Basic Auth password                             |
| `NPE_POLL_INTERVAL`                | `90.0`      | Seconds between polls                                  |
| `NPE_TIMEOUT`                      | `10.0`      | HTTP timeout per request, seconds                      |
| `NPE_PROMETHEUS_PORT`              | `9090`      | Port for `/metrics`, `/livez`, `/readyz`               |
| `NPE_LOG_LEVEL`                    | `INFO`      | `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL`        |
| `NPE_LIVEZ_MAX_UPDATE_AGE_SECONDS` | `900.0`     | Max age of a sensor's last good update                 |
| `NPE_LIVEZ_UNHEALTHY_SECONDS`      | `600.0`     | How long sensors may stay failed before `/livez` fails |
| `NPE_STATUS_RATIO_THRESHOLD`       | `0.60`      | Fraction of sensors that must be OK, `[0.0, 1.0)`      |

## Run with Docker Compose

1. Create a `.env` file next to `docker-compose.yml` with your device settings:

   ```dotenv
   NPE_HOST=192.0.2.10
   NETPING_USER=admin
   NETPING_PASSWORD=changeme
   NPE_POLL_INTERVAL=60
   ```

   Do not commit this file.

2. Start the exporter. This pulls `ghcr.io/azyablov/netping-exporter:latest`; add `--build` to
   build the image from source instead.

   ```zsh
   docker compose up -d
   ```

3. Check that it works:

   ```zsh
   curl -s localhost:9090/readyz
   curl -s localhost:9090/metrics | grep '^npe_'
   ```

To publish the exporter on another host port, change the left side of the `ports` mapping in
`docker-compose.yml` (for example `"9100:9090"`).

## Run on Kubernetes

The `k8s/` directory is a [kpt](https://kpt.dev/) package with a `ConfigMap`, `Secret`,
`Deployment` (with `/livez` and `/readyz` probes) and a `ClusterIP` `Service` annotated for
Prometheus scraping.

1. Set your values in `k8s/setters.yaml`:

   ```yaml
   data:
     namespace: "monitoring"
     netping-host: "192.0.2.10"
     poll-interval: "90.0"
     netping-user: "admin"
     netping-password: "changeme"
     image-version: "latest"   # or a release tag, e.g. "0.2.0"
   ```

2. Render the manifests with those values:

   ```zsh
   kpt fn render k8s
   ```

3. Apply them to the cluster. The namespace must already exist.

   ```zsh
   kpt live init k8s      # first time only
   kpt live apply k8s --reconcile-timeout=2m
   ```

   Without `kpt live`, apply the resources directly with `kubectl`. Leave out `Kptfile` and
   `setters.yaml`: they are local configuration, and `setters.yaml` contains the password.

   ```zsh
   kubectl apply -f k8s/configmap.yaml -f k8s/secret.yaml \
     -f k8s/deployment.yaml -f k8s/service.yaml
   ```

4. Check that it works:

   ```zsh
   kubectl -n monitoring rollout status deploy/netping-exporter
   kubectl -n monitoring port-forward svc/netping-exporter 9090:9090
   curl -s localhost:9090/metrics | grep '^npe_'
   ```

Other settings (log level, probe thresholds, device port) are in `k8s/configmap.yaml`.

## Local development

Requires Python 3.14+ and [uv](https://docs.astral.sh/uv/).

```zsh
uv sync
NPE_HOST=192.0.2.10 NETPING_USER=admin NETPING_PASSWORD=changeme \
  uv run python -m netping_exporter
```

Run all checks before submitting changes:

```zsh
uv run black --check src tests && uv run flake8 src tests && uv run pyright src && uv run pytest
```

See [CHANGELOG.md](CHANGELOG.md) for release history.
