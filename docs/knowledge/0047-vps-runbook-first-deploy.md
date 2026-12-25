---
number: 0047
title: "Runbook: first PAPER deploy on the VPS, daily care and emergencies (VPS deploy part 4)"
type: design
created: 2026-12-24
status: current
---

# Runbook: first PAPER deploy on the VPS, daily care and emergencies (VPS deploy part 4)

How the scripts work: 0044 (images), 0045 (deploy, rollback), 0046 (backup, restore). Written before the first real deploy; correct it with what really happened.

**[L]** = on the laptop, in the repo. **[V]** = on the VPS, as the user you log in with over SSH. Always the same user, never one time with `sudo` and one time without: the scripts make files that only their owner can read. Run the blocks one by one. Placeholders: `<vps>` is the SSH name, `<version>` is `current` in `docs/releases/VERSION`.

## 0. Go or no-go
[V], reads only:
```
free -m; swapon --show; df -h /; uname -m; id
python3 --version; docker version --format '{{.Server.Version}}'; docker compose version
systemctl is-enabled docker; command -v flock openssl gzip
sudo ss -tlnp
```
| Look at | Go when |
|---|---|
| `available` memory | 1,900 MB or more, while LifeOS runs normally |
| Swap | about 2 GB; if not, step 1 |
| Free disk | 10 GB or more |
| `uname -m` | `x86_64` or `aarch64` |
| Python | 3.9 or newer |
| Compose | v2.17 or newer (reads two env files) |
| Docker at boot | `enabled` |
| `id` | the `docker` group is listed, or the user is root |
| Ports | 8088 and 8443 are free |

**Memory spikes:** the VPS showed spikes of about 1 to 1.5 GB around 22 Nov, 28-29 Nov, 2-3, 6-7 and 9-10 Dec. The LifeOS commits fall on the same days (21 and 28 Nov, 2, 5-6 and 9 Dec, most of them on 6 Dec, the highest spike), and none in the quiet days after. Its `scripts/deploy.sh` runs `npm ci` and `ng build` on the VPS. So the cause is almost certainly the LifeOS build; `deploy-lifeos-history.log` on the VPS gives the exact times. It is not ScriptedMind, as first thought: that had no build between 14 Aug and 19 Dec. It does build on the VPS too, though, last on 19 and 24 Dec.

Do not start Vajra before both builds run somewhere else: together they do not fit in 4 GB. Until then, one of them during trading can make Linux kill core or risk-service.

## 1. Prepare the VPS (once)
Swap, only if there is none. [V]
```
sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
```
Folder. [V]
```
sudo install -d -m 755 -o "$(id -un)" -g "$(id -gn)" /opt/vajra
mkdir -p /opt/vajra/models/shadow /opt/vajra/models/paper
```
SSH key without a prompt. [L] This must print the user name and ask nothing:
```
ssh -o BatchMode=yes <vps> 'id -un'
```

## 2. Tailscale (once)
Install it on the VPS, the laptop and the phone with the same account (0030, steps 4 and 5). In the Tailscale admin console MagicDNS and HTTPS certificates must be on. Then [V]:
```
sudo tailscale serve --bg --https=8443 http://127.0.0.1:8088
tailscale serve status
```
- The status shows `https://<name>.<tailnet>.ts.net:8443`. Note the name.
- Port 8443, not 443: Caddy on this VPS holds 443 for LifeOS (0019).
- Never use `tailscale funnel`. It would open the terminal to the internet.

## 3. Send the release
[L], from a clean `main`. The first upload is about 550 MB.
```
scripts/release-vps.sh <vps>
```

## 4. Settings
Shadow bundle. [L]
```
scp -r research-artifacts/export/sma_regime_filter-v3 <vps>:/opt/vajra/models/shadow/
```
Password hash for the terminal; choose a new password, not the laptop's. [L]
```
scripts/gateway-password-hash.sh
```
Settings file. `new-env.sh` asks for the username, the hash and the Tailscale name, so run it alone, not pasted together with other lines. [V]
```
/opt/vajra/releases/<version>/new-env.sh
```
Then turn shadow on. [V]
```
chmod -R a+rX /opt/vajra/models
sed -i 's/^SHADOW_MODEL=.*/SHADOW_MODEL=enabled/' /opt/vajra/.env
```
Now copy `/opt/vajra/.env` into the password manager. No backup contains it. Do not change a database password in it later: Postgres keeps the ones from its first start.

## 5. Check, then deploy
[V]
```
/opt/vajra/releases/<version>/preflight.py /opt/vajra/releases/<version>
/opt/vajra/releases/<version>/deploy.sh <version>
```
Preflight only reads. Repeat it until it says `OK`. The deploy ends with `OK: <version> runs`, or says what failed and what runs now.

## 6. Look at it yourself
- Phone, on mobile data with Tailscale on: open `https://<name>.<tailnet>.ts.net:8443` and log in. The badge says PAPER, prices move, the Shadow panel shows v3.
- [L] with Tailscale **off**, this must print nothing with `OPEN`:
```
for port in 8088 8443 5432 9092; do nc -z -G 5 <public ip> $port && echo "OPEN: $port"; done
```
- LifeOS still answers normally.
- Kill-switch: type `KILL`, check that it says halted, then `RESUME`.

## 7. Backups
Timer, as your own user, because the laptop could not copy root's files. [V]
```
sed "s/^Type=oneshot/&\nUser=$(id -un)/" /opt/vajra/current/vajra-backup.service | sudo tee /etc/systemd/system/vajra-backup.service
sudo cp /opt/vajra/current/vajra-backup.timer /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now vajra-backup.timer
sudo systemctl start vajra-backup.service && ls -l /opt/vajra/backups
```
Copy and proof. [L]
```
scripts/pull-backups.sh <vps> --install
scripts/check-backup.sh ~/vajra-backups/<newest daily file>.dump
```

## 8. After 48 hours, and after the first memory spike
[V]
```
free -m
docker ps --filter label=com.docker.compose.project=vajra --format '{{.Names}} {{.Status}}'
docker inspect -f '{{.Name}} restarts={{.RestartCount}} oom={{.State.OOMKilled}}' $(docker ps -q --filter label=com.docker.compose.project=vajra)
sudo journalctl -k --since -48h | grep -i 'out of memory'
systemctl list-timers vajra-backup.timer
```
Done when: 48 hours without a restart or an out-of-memory line, a paper order went from signal to fill (Orders screen), and a backup passed `check-backup.sh`. At the next release, go back once by hand and forward again, so the rollback is proven on the VPS too.

The laptop stack is for development from then on. Turn Telegram on (0034) only on the VPS, or every alert arrives twice.

## Later releases
[L] `scripts/release-vps.sh <vps>`, then [V] `/opt/vajra/releases/<version>/deploy.sh <version>`. After a change in `.env`, run `deploy.sh` with the version that already runs.

## Emergencies
| What | Do |
|---|---|
| Stop trading | the kill-switch in the terminal |
| New version misbehaves | [V] `/opt/vajra/releases/<old>/deploy.sh <old>`; over a migration it prints the `restore.sh` command |
| LifeOS suffers | [V] stop Vajra's own services, below |
| Deploy says "no fresh quotes" | test the network first: `curl -sI https://cdn-ind.testnet.deltaex.org/v2/tickers` |
| Mac says "no daily backup" | [V] `systemctl status vajra-backup.service` and `journalctl -u vajra-backup.service -n 50` |

Stop and start. [V] Data stays; never use `down -v`, that deletes the database.
```
vajra() { docker compose -f /opt/vajra/active/infra/compose/compose.yaml --env-file /opt/vajra/.env --env-file /opt/vajra/current/versions.env "$@"; }
vajra stop core-service risk-service gateway-bff signal-service ui
vajra start core-service risk-service gateway-bff signal-service ui
```

## The VPS is lost
1. Steps 0 to 4 on the new VPS, but put the saved `.env` in place (mode 600) instead of running `new-env.sh`. If the Tailscale name changed, change `GATEWAY_UI_ORIGIN` in it.
2. Step 5 with the version that wrote the last backup (it is in the file name), or a newer one.
3. [L] `scp ~/vajra-backups/<newest>.* <vps>:/opt/vajra/`, then [V] `/opt/vajra/current/restore.sh <version> /opt/vajra/<newest>.dump`.
4. Steps 6 and 7.

## Not proven yet
Everything that needs the real VPS: Tailscale on 8443 beside Caddy, SSH speed, memory beside LifeOS, the timer. `new-env.sh`, preflight, deploy, backup and restore were tested on the laptop.
