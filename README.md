# Plex-k3s

Production server on `k3s-worker-01`, promoted from the existing trial by user
approval on 2026-11-06. Historical preparation and Apple compatibility tests
are retained in [TRIAL.md](TRIAL.md).

## Endpoints and placement

- User-facing URL: **https://plex.styxut.net/web**.
- Server name: **Plex-k3s**. Select this server in Plex clients; the former
  Synology-Plex remains a separate server, not an automatically merged identity.
- Backend/fallback: `http://192.168.50.221:32400/web`; Service `default/plex`,
  NodePort 32400 with `externalTrafficPolicy: Local`, one Ready replica pinned
  to worker-01 and NVIDIA runtime. Do not proxy to another node's Local-policy
  NodePort if it has no Plex endpoint.
- Existing HAProxy backend `Plex_ipvANY` targets the uniquely named
  `plex-k3s-worker01` server at `192.168.50.221:32400` over HTTP. Existing
  frontend, certificate, Host/forwarded headers and access policies are retained.
  No new inbound NAT or firewall permit is part of this cutover.

## GPU limits and resource boundaries

Plex and Frigate share one physical Quadro P400 using **two** device-plugin
time-sliced allocations, one per application. Three Plex transcodes do **not**
require three additional Kubernetes GPU allocations. Sharing provides no VRAM,
compute-throughput or GPU-fault isolation.

Persistent application preferences, set/read back through authenticated
`PUT /:/prefs` / `GET /:/prefs`:

| Preference | Production value |
|---|---|
| `FriendlyName` | `Plex-k3s` |
| `TranscodeCountLimit` | `3` overall video transcodes |
| discovered NVIDIA `_<device-id>-TranscodeCountLimit` | `3` hardware transcodes |
| `_CPU-TranscodeCountLimit` | `1` CPU fallback |
| `TranscoderThrottleBuffer` | `30` seconds of read-ahead, reduced from 120 to limit shared-GPU bursts |
| `customConnections` | `https://plex.styxut.net/,http://192.168.50.221:32400/` |
| `PublishServerOnPlexOnlineKey` | `1` |
| `ManualPortMappingMode` / `RelayEnabled` | `1` / `0` |

`TranscoderMaxTranscodeSessions` is not this release's effective cap setting.
These preferences live on the configuration PVC, not in Kubernetes environment
variables. The image's `ADVERTISE_IP` mirrors the production/fallback URLs for
reproduction, but is not a substitute for verifying persistent preferences.

Keep the existing two-CPU, 5 GiB pod-memory and 2 GiB RAM-transcode-scratch
bounds. Preserve user settings: HDR tone mapping was already **enabled** at
preflight; automatic library scans and scheduled/background generation were
not enabled by this cutover. Use manual scans until a separate scan policy is
chosen. HDR/4K tone mapping, subtitle burn-in, AV1 and busy-scene reliability
are not implied by ordinary SDR hardware-transcode tests.

## Image, codecs, networking and storage

No image update is part of going live. Official Plex `1.43.5.11079-b3b13e506`
remains pinned to:

`192.168.50.222:32050/plexinc/pms-docker@sha256:6d778d41daae68f89115aa87a44ae14a96b23e71a2093da173b5a9aac4091336`

Matching NVIDIA driver/video libraries are 580.178.04. `offline-codecs.json`
and `scripts/download-codecs.py` retain the reviewed offline H.264/HEVC/AAC
codec assets; acquire only via worker-02 and verify hashes before staging.

The existing logged IPv4 egress exception remains unchanged: pfSense tracker
`1793395227`, `SERV-PLEX-TRIAL-HTTPS-01`, source worker-01 `/32`, TCP/443 to
DNS-backed `PLEX_TRIAL_CLOUD_HOSTS` (`plex.tv`, `clients.plex.tv`,
`servers.plex.tv`, `pubsub.plex.tv`). Despite the historical names this is
the retained narrow Plex service exception. It matches resolved/shared IPs,
not TLS hostnames, and is node-scoped after Kubernetes SNAT. No general
internet access or full metadata/artwork connectivity is claimed.

- Configuration: `default/plex-config`, 30 GiB RWO Synology iSCSI, `/config`,
  UID 444/GID 321. PV `pvc-dd1b0ae2-e3b1-44bd-9ee4-069200b97eba`, LUN UUID
  `eb3e27c5-ccb4-44f3-a702-44be44d7613b`, Retain policy.
- Media: unchanged PVC `synology-media`, NAS `/volume1/data/media`, mounted
  **read-only** at `/data/media`. No movie or TV files were moved or deleted.
- This uses the existing k3s database, originally copied from its older NFS
  config. NAS Plex's latest database/watch history was **not** copied over it.
- `Plex Compatibility Tests` was removed from this server's library list.
  Its four isolated media samples under `/data/media/plex-trial-20261030`
  were deliberately retained, not deleted.

## Validation and operation

```sh
kubectl apply --dry-run=server -k .
kubectl apply -k .
kubectl rollout status deployment/plex --timeout=1200s
kubectl get pods -l app=plex -o wide
kubectl get endpointslice -l kubernetes.io/service-name=plex
```

The cutover requires three concurrent NVDEC/NVENC video sessions, Frigate
health monitoring and verified proxy identity/auth checks. Read-ahead tuning
matters: the first three-stream test with 120-second buffers saturated GPU
compute and reached ~108 ms Frigate inference, so it was aborted. Do not treat
the P400's available VRAM or encoder-session ceiling as reserved performance.
The retest passed for 150 seconds with 29 samples showing three concurrent
NVDEC/NVENC/full-hardware pipelines and ~429 MB consumed. Frigate inference
median/max was 30.885/49.86 ms versus a 22.79 ms baseline; active cameras
remained at least 5 FPS with zero skipped frames. GPU memory peaked at 652 MiB.
This was 1920×960 non-DV HEVC/AAC to H.264, not three 4K/HDR streams.

After the Plex-only rollout, limits/name/library removal persisted. TLS proxy
identity matched k3s; Web UI returned 200, unauthenticated libraries 401,
authenticated libraries 200, and a 1 MiB media range 206. Cloud registration
confirmed Plex-k3s with the production HTTPS hostname. Saved/generated/runtime
HAProxy targets agree; previously-UP unrelated backends remained UP. Native
configuration comparison found only Plex address/name plus revision metadata
changed; firewall rules, NAT, aliases and remaining HAProxy fields were intact.

Plex's Apple clients still fail on the tested Dolby Vision Profile 5 content;
standard H.264/SDR and 4K HEVC Main 10/HDR10 controls played. This deployment
does not fix that client/format limitation. Do not strip DV metadata and call
it an HDR10 conversion. No verified native Prometheus endpoint/ServiceMonitor
is provided. Seerr/other integrations may need explicit selection of the k3s
server identity; changing the HTTPS backend alone does not migrate credentials
or integration selections.

## Backups and rollback

Pre-cutover Preferences.xml and online SQLite database checkpoints are under
`/config/.admin-backups/go-live-20261106` on the Plex PVC, protected from the
application user. This is a **same-volume rollback checkpoint**, not off-volume
disaster recovery. An off-PVC copy was also saved on Bastion at
`~/.config/plex-backups/go-live-20261106/preferences-and-databases.tar.gz`
(307,278,201 bytes; SHA-256
`437e61e7ab2c1a830e038d2f6c365a0bda5042de1cd854188af3fb6d51ba8829`).
This is a one-time checkpoint, not a recurring disaster-recovery backup plan.

Protected pfSense checkpoint on Bastion:
`~/.config/pfsense/plex-live-20261106/config-before.xml`. Restore only the
affected backend fields through native/package-supported configuration, then
apply through `POST /api/v2/services/haproxy/apply`. Do not overwrite the entire
firewall configuration or delete global HAProxy server state.

The NAS server is retained. For proxy rollback, target `synology.home:32400`
with a distinct server-entry name so stale runtime state cannot pin the wrong
address. Preserve all other backend fields. Stop only k3s Plex if it harms
Frigate, and return its cap to the previously accepted value if needed; never
take the GPU away from Frigate or delete the configuration PVC/PV/LUN.
