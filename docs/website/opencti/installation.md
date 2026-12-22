# Installation

Add the Whisper connector to an OpenCTI deployment you already run. The
whole process is three steps: choose the image, add one service to your
compose file, and verify the connector registered.

Before you start, check the [Requirements](./requirements.md).

## 1. Choose the image

The connector is listed on the [Filigran XTM Hub](https://hub.filigran.io/en/cybersecurity-solutions/opencti-integrations/whisper),
and its image is public on Docker Hub. Filigran publishes it with each OpenCTI
release, so use the tag that matches your OpenCTI version:

```bash
docker pull opencti/connector-whisper:7.261215.0
```

No login or token is needed.

Whisper can also give you access to its own registry, where new connector
releases appear before they reach the public image. That registry is private:
create a GitHub personal access token with the `read:packages` scope, ask
Whisper to authorize your account, then:

```bash
echo "$GHCR_TOKEN" | docker login ghcr.io -u <your-github-username> --password-stdin
docker pull ghcr.io/whisper-sec/whisper-opencti:<version>
```

## 2. Add the service to your compose file

Paste this into the compose file that runs your OpenCTI platform, on the
same Docker network as the platform and RabbitMQ:

```yaml
services:
  connector-whisper:
    image: opencti/connector-whisper:7.261215.0
    restart: unless-stopped
    environment:
      - OPENCTI_URL=http://opencti:8080
      - OPENCTI_TOKEN=${OPENCTI_TOKEN}
      - CONNECTOR_ID=${CONNECTOR_ID}
      - WHISPER_API_URL=https://graph.whisper.security
      - WHISPER_API_KEY=${WHISPER_API_KEY}
```

Generate `CONNECTOR_ID` once with `uuidgen` and keep it stable across
restarts; OpenCTI uses it to identify this connector instance. The
[Configuration](./configuration.md) page covers every variable, including
the optional ones (scope, auto-enrichment, log level, TLP ceiling).

Then start it:

```bash
docker compose up -d connector-whisper
```

The container runs as a non-root user and includes a built-in healthcheck,
so `docker ps` shows its health state alongside your other services.

## Verify the installation

1. Check the logs: `docker logs connector-whisper`. On a good start you
   see the connector register and begin listening for jobs. Startup errors
   here are almost always a missing `OPENCTI_URL`, `OPENCTI_TOKEN`, or
   `CONNECTOR_ID`.
2. In the OpenCTI UI, open **Data → Ingestion → Connectors** and confirm
   `Whisper` is listed as `Started` with the scope you configured.
3. Optional, from the command line:

```bash
curl -fsS -X POST http://localhost:8080/graphql \
  -H "Authorization: Bearer $OPENCTI_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"query":"{ connectors { name active connector_scope } }"}'
```

## Next steps

- [Configuration](./configuration.md) — set the TLP ceiling, scope, and log level
- [Enriching Observables](./enrichment.md) — run your first enrichment
