---
title: VPS par pehla deploy
topic: devops-basics
level: beginner
---

# VPS par pehla deploy

## Chhota example
Naye ghar me shift hona ho to kram zaroori hai: pehle dekho ghar me jagah hai ya nahi, phir bijli aur taala, phir saaman, aur chaabi ki copy sabse aakhir me nahi bhoolni.
VPS par pehla deploy bhi aise hi hota hai.

## Safar
| Kadam | Ghar wali baat | Yahan |
|---|---|---|
| 0 | Jagah hai? | RAM, swap, disk dekho. LifeOS bhi usi ghar me rehta hai |
| 1 | Kamra taiyar | `/opt/vajra` folder, swap |
| 2 | Private raasta | Tailscale, port 8443 |
| 3 | Saaman bhejo | `release-vps.sh` |
| 4 | Taala-chaabi | `.env`, shadow model |
| 5 | Shift | preflight, phir `deploy.sh` |
| 6 | Sab dekh lo | Phone se login, bahar se ports band |
| 7 | Chaabi ki copy | Backup aur laptop par copy |
| 8 | Do din baad phir dekho | Restart ya RAM ki dikkat to nahi? |

## Kuch "kyun"
- **8443 kyun, 443 kyun nahi?** VPS par Caddy pehle se LifeOS ke liye 443 par baitha hai. Ek darwaze par do chowkidar nahi baith sakte.
- **Hamesha wahi user kyun?** Files sirf banane wala padh sakta hai. Ek baar root se aur ek baar apne user se chalaya, to agli baar "permission denied".
- **`.env` password manager me kyun?** Backup me wo nahi hoti. VPS gaya aur `.env` bhi gayi, to sab naye sire se banana padega.
- **`down -v` kabhi nahi:** `-v` database bhi mita deta hai.

Poore commands: `../0047-vps-runbook-first-deploy.md`.
