---
title: Deploy, preflight aur rollback
topic: devops-basics
level: beginner
---

# Deploy, preflight aur rollback

## Chhota example
Pilot udaan se pehle checklist dekhta hai: tel, darwaze, mausam. Ek bhi cheez galat ho to plane **zameen par hi** rukta hai. Hawa me galti pakadna mehenga padta hai.
**Preflight** wahi checklist hai, aur **deploy** wo udaan.

## Teen kadam
1. **Bhejo** (laptop se): `scripts/release-vps.sh <ssh-host>`. Images aur zaroori files VPS par pahunchti hain. Chalta system waisa hi rehta hai.
2. **Jaancho** (VPS par, apne aap): mode PAPER hai? `.env` poori hai? RAM, swap, disk, port theek hain? Shadow model sahi hai?
3. **Chalao** (VPS par): `deploy.sh <version>`. Pehle database ki copy (dump), phir naya version, phir jaanch.

## Naya version kharab nikla to?
| Halat | Kya hota hai |
|---|---|
| Database nahi badla tha | Purana version apne aap wapas |
| Database badla tha (migration) | Vajra ki services ruk jaati hain, Postgres chalta rehta hai, aap faisla karte ho |

Kyun? Socho almaari ke khaane badal diye. Purana aadmi purani jagah par saaman dhoondhega aur galat cheez uthayega. Isliye pehle purani almaari (dump) wapas laani padti hai.

**Dhyan do:** dump wapas laane par uske baad ka saara data chala jaata hai.

## Yaad rakho
- Commit kiye bina release nahi hota, taaki har version ka matlab ek hi commit ho.
- "No fresh quotes" se deploy fail ho to pehle network dekho, code nahi.

Formal record: `../0045-release-preflight-deploy-and-rollback.md`.
