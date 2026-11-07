# Historical Plex / P400 trial — 2026-10-30

These are historical trial notes. Current production settings, endpoints and
rollback instructions are in [README.md](README.md).

## Scope

One Plex replica is pinned to `k3s-worker-01` with the NVIDIA runtime. The P400
is shared with Frigate through two device-plugin time-sliced allocations;
neither workload has reserved VRAM, GPU throughput, or fault isolation.

Trial UI/backend: `http://192.168.50.221:32400/web`. Service `plex` uses
NodePort 32400 and `externalTrafficPolicy: Local`. No host networking, legacy
externalIPs, unauthenticated LAN bypass, or inbound firewall rule is configured.
`https://plex.styxut.net` remains on the NAS until a separately approved cutover.
Worker-01 remains internet-restricted except for the narrow Plex HTTPS
exception documented below. A full metadata/library refresh is not accepted
merely from successful account discovery or local playback.

## Image

Plex `1.43.5.11079-b3b13e506`, official `docker.io/plexinc/pms-docker`, promoted
through worker-02. Source and destination manifest-list digest:
`sha256:6d778d41daae68f89115aa87a44ae14a96b23e71a2093da173b5a9aac4091336`.
The release image includes the server; do not use `public`/`beta` images that
download Plex during startup. Pull credentials are the existing
`image-registry-credentials` Secret, never an inline claim token.

### Offline runtime codecs

The server release still requires separately downloaded playback codecs. The
first trial reached NVENC successfully but failed playback because the old
copied cache lacked the current HEVC decoder and worker-01 could not reach
`servers.plex.tv`. No firewall exception was added during initial playback
testing; a later explicitly approved account-discovery exception is below.

Current H.264/HEVC decoders and AAC decoder/encoder were acquired **on worker-02**
from HTTPS vendor URLs, verified against SHA-256 values returned by the vendor's
HTTPS codec manifest, transferred through Bastion and verified again in the
Plex container. They persist under:
`/config/Library/Application Support/Plex Media Server/Codecs/a336ba9-16a9aaf440ee9a92b75f070b-linux-x86_64/`.

`offline-codecs.json` records the exact URLs/checksums. To acquire them again,
copy it and `scripts/download-codecs.py` to worker-02 and run there:

```sh
python3 download-codecs.py offline-codecs.json /tmp/opencode/plex-codecs
```

Transfer the verified files through Bastion, then use `kubectl cp` into the
matching cache directory and set file ownership to `444:321`. Do not overwrite
unrelated cached codecs, download directly from worker-01, or assume that these
assets are compatible with a future Plex release. Additional formats may need
more reviewed, checksum-pinned assets. Revalidate codec acquisition as part of
every image update; successful image promotion alone is not playback readiness.

## Storage and migration

- Media is unchanged: PVC `synology-media`, Synology `/volume1/data/media`,
  mounted at `/data/media`, read-only during the trial.
- Configuration is PVC `plex-config`, 30 GiB RWO using
  `synology-iscsi-storage`, mounted at `/config` (UID 444/GID 321).
- The legacy NFS source `synology-k8s-pv01:plex/config` was copied, not moved.
  It contains an older `Plex-k3s` library and a server identity verified to be
  different from the currently running NAS server. It is not a fresh migration
  of the NAS's current database.
- `/transcode` is disposable RAM-backed storage bounded to 2 GiB. It counts
  toward the pod's 5 GiB memory limit. Do not use unbounded root-disk scratch.
- The migration Job is one-time administration, not part of Kustomize. Never
  rerun it against populated configuration. The original NFS data is retained.

The copied Preferences.xml caps simultaneous video transcodes at one, enables
hardware decoding/encoding, disables HDR tone mapping and automatic library
scans/background media generation, disables relay, and removes
the legacy unauthenticated network bypass. These are persistent application
preferences, not environment-variable settings; verify effective settings via
Plex before extending the trial. No claim token is committed or required when
the copied server token remains valid. If re-claiming is necessary, obtain a
fresh short-lived token and use a protected Kubernetes Secret, not Git.

On Plex 1.43.5, the verified cap preferences are `TranscodeCountLimit=1`,
`_CPU-TranscodeCountLimit=1`, and the discovered NVIDIA device's
`_<device-id>-TranscodeCountLimit=1`. Set these through the authenticated
`PUT /:/prefs` API and confirm them with `GET /:/prefs`. The legacy-looking
`TranscoderMaxTranscodeSessions` key is not an exposed setting in this release
and must not be relied upon as the cap. These three effective caps were set
and read back after startup.

### Account discovery and secure local access — approved 2026-10-30

The initial offline trial did not appear in the user's server selector. With
explicit approval, `PublishServerOnPlexOnlineKey` was changed to `1` through
the authenticated Plex API; `ManualPortMappingMode=1`, `RelayEnabled=0` and
the worker-01 custom connection were preserved. The cloud resource registry
was verified to contain **Plex-k3s GPU Trial**, matched by the server API's
`machineIdentifier` (the processed identity, not the raw Preferences.xml UUID).

pfSense rule `SERV-PLEX-TRIAL-HTTPS-01`, tracker `1793395227`, allows only
IPv4 TCP/443 from `192.168.50.221/32` to DNS-backed alias
`PLEX_TRIAL_CLOUD_HOSTS`: `plex.tv`, `clients.plex.tv`, `servers.plex.tv`,
`pubsub.plex.tv`. It is a logged floating quick ingress pass on Services
`opt14`. This is **node-scoped**, not per-pod isolation, and matches resolved
IP addresses, including shared CDN addresses, not TLS hostnames. IPv6 remains
blocked. There is no general web-egress rule for worker-01.

Both host and Plex-pod HTTPS to the account service succeeded (expected 401
without credentials); an authenticated resource lookup returned 200 and the
trial server entry. Unrelated HTTPS and Plex TCP/80 from worker-01, and Plex
HTTPS from worker-03, remained blocked. All preexisting pfSense rules/aliases,
NAT, package settings including HAProxy, interfaces and system settings were
compared to the protected checkpoint and remained unchanged. Runtime NAT has
no port-32400 mapping. No incoming forward or NAS proxy cutover was added.

An expired Plex certificate inherited from the old configuration initially
prevented a verified-TLS local connection. Restarting **only Plex** after the
egress grant renewed it. The exact secure local URI advertised by Plex's cloud
API then resolved to worker-01 and returned identity HTTP 200 with normal
certificate validation. No DNS-rebinding exception or TLS bypass was needed.
Frigate was not restarted, and the one-transcode cap survived the Plex restart.

Refresh Plex Web and choose **More → Plex-k3s GPU Trial**. Pin its libraries
only after selecting the intended server; opening the locally hosted Web app
does not itself select that server instead of Synology-Plex.

Plex settings checkpoint on worker-01:
`/home/ai/.config/plex-backups/registration-20261030/Preferences.xml` (secret).
Firewall checkpoints on Bastion:
`~/.config/pfsense/plex-registration-20261030/` (secret). Roll back only the
publication/custom-connection preferences through the API, and remove only
the rule identified by its tracker plus its dedicated alias if no longer used;
do not restore an entire older firewall configuration. Disabling publication
or removing egress can hide the trial again and prevent certificate renewal.

## Deployment and validation

```sh
kubectl apply --dry-run=server -k .
kubectl apply -k .
kubectl rollout status deployment/plex --timeout=1200s
kubectl get pods -l app=plex -o wide
kubectl get endpointslice -l kubernetes.io/service-name=plex
```

Shared GPU prerequisites are maintained in the infrastructure repository:
`k3s-worker-01-gpu-sharing.yaml` and
`k3s-worker-01-gpu-device-plugin.yaml`. Apply the ConfigMap before the DaemonSet.
The worker has matching `libnvidia-decode-580` and `libnvidia-encode-580`
`580.178.04-0ubuntu0.26.04.1`; packages were acquired on worker-02, verified
against APT SHA-256 metadata, then installed offline without a kernel/driver
upgrade or reboot. Preserve version alignment during future driver updates.

Validate actual `(hw)` decoding and encoding with one representative 1080p SDR
transcode while watching Frigate inference latency, skipped frames, camera FPS,
restarts, GPU memory and node CPU. Compare with the baseline (~24 ms inference,
three cameras near 5 FPS with zero skipped frames). Stop Plex if camera FPS
degrades, skipped frames persist, GPU faults occur, or inference latency rises
substantially. Do not raise the one-transcode cap until approved. HDR,
subtitle burn-in, AV1, busy-scene load and long-running reliability are separate
acceptance gates.

Plex has no verified native Prometheus endpoint; no ServiceMonitor is claimed.

### Initial trial result — 2026-10-30

The two-minute, one-stream HLS test passed after offline codec staging:

| Measurement | Result |
|---|---|
| Source / output | Existing 1920×960 HEVC/AAC → H.264 |
| Hardware pipeline | NVDEC + NVENC; full hardware video pipeline confirmed |
| Media actually read | 47.7 MB |
| Frigate inference | Median 25.06 ms; peak 37.18 ms (baseline median 23.54 ms) |
| Active camera FPS | 5.0–5.3; zero skipped frames |
| Total GPU VRAM | 313 MiB during transcode; 167 MiB after stop |
| Restarts / NVIDIA faults | None observed |

The initial burst encoded at 6.5–8.3× realtime and then normally throttled;
this is not a sustained saturation benchmark. Transient inference latency
increased, even though camera throughput stayed healthy. The test session was
stopped, with zero transcoder sessions verified afterward. Both applications
remain Ready, and the one-transcode cap remains in place. NodePort identity
returns 200; unauthenticated library access returns 401. The NAS HTTPS endpoint
still serves its separate original server identity.

Full 1080p/4K, HDR, subtitle burn-in, AV1, peak camera activity and long-duration
operation are not accepted by this test. The copied older k3s library and
full metadata/library-refresh acceptance remain separate migration concerns.

## Rollback and backups

```sh
kubectl scale deployment/plex --replicas=0
```

Keep `plex-config` and its Retain-policy PV/LUN; do not delete storage as a
rollback. The NAS Plex and its HAProxy backend are unchanged. To disable sharing,
first stop Plex, then restore the protected pre-trial device-plugin snapshot
on Bastion under `~/.config/plex-backups/pre-trial-20261030/device-plugin-before.json`
(runtime fields were stripped for reapplication). Never remove the physical GPU from
Frigate. Driver video libraries can remain installed; no reboot is required.

Pre-change Plex manifests and the user's uncommitted diff are protected on Arch
under `~/.config/plex-backups/pre-trial-20261030/`. They contain old sensitive
values and must not be committed. Snapshot/backup the new block-backed config
before future upgrades; the retained NFS source is only a pre-trial checkpoint,
not a current backup of subsequent library changes.
